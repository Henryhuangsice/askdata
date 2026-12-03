"""Domain registry (数据域注册中心): one runtime per domain pack."""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml
from app.core.log import logger

from app.retrieval.documents import Example, build_documents
from app.retrieval.hybrid import HybridRetriever, KeywordIndex, VectorIndex
from app.retrieval.lexical import LexicalRetriever
from app.semantic.model import SemanticModel, load_semantic_model
from app.warehouse.executor import Warehouse


def load_examples(path: Path) -> list[Example]:
    if not path.exists():
        return []
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    return [Example(id=e["id"], question=e["question"], plan=e.get("plan"), sql=e.get("sql"))
            for e in data.get("examples", [])]


async def introspect(model: SemanticModel, warehouse: Warehouse, example_limit: int = 5,
                     value_limit: int = 5000) -> tuple[dict[str, dict], dict[str, list]]:
    """Read column types, example values and distinct values of synced columns from the warehouse.

    从数仓读取字段类型、示例值，以及需要同步的维度字段的全部取值。
    """
    catalog: dict[str, dict[str, Any]] = {}
    values: dict[str, list] = {}
    for t in model.tables:
        types = await warehouse.column_types(t.name)
        for c in t.columns:
            cid = f"{t.name}.{c.name}"
            info: dict[str, Any] = {"data_type": types.get(c.name), "examples": []}
            if not c.sensitive and c.role in ("dimension", "time", "attribute", "primary_key"):
                info["examples"] = (await warehouse.distinct_values(t.name, c.name, example_limit))
            catalog[cid] = info
            if c.sync_values and not c.sensitive:
                values[cid] = await warehouse.distinct_values(t.name, c.name, value_limit)
    return catalog, values


@dataclass
class DomainRuntime:
    model: SemanticModel
    examples: list[Example]
    warehouse: Warehouse
    retriever: HybridRetriever
    values: dict[str, list] = field(default_factory=dict)
    ready: bool = True
    error: str | None = None
    max_dates: dict[str, str] = field(default_factory=dict)  # time column id -> last date with data
    twin_values: dict[str, dict[str, str]] = field(default_factory=dict)  # column id -> {value: twin-language value}
    _repairer: Any = None

    @property
    def repairer(self):
        if self._repairer is None:
            from app.semantic.repair import QuestionGroundedRepairer
            self._repairer = QuestionGroundedRepairer(self.model, self.values, self.max_dates, self.twin_values)
        return self._repairer


async def build_runtime(model: SemanticModel, examples: list[Example], warehouse: Warehouse,
                        vector: VectorIndex | None = None, keyword: KeywordIndex | None = None,
                        threshold: float = 0.5) -> DomainRuntime:
    values: dict[str, list] = {}
    error = None
    try:
        catalog, values = await introspect(model, warehouse)
        model.apply_catalog(catalog)
    except Exception as e:  # warehouse down: keep serving schema-only retrieval
        error = f"warehouse introspection failed: {e}"
        logger.warning(f"[{model.domain.name}] {error}")
    max_dates: dict[str, str] = {}
    if error is None:
        for t in model.tables:
            c = t.column(t.time_column) if t.time_column else None
            if not c:
                continue
            try:
                _, rows = await warehouse.execute(f"SELECT MAX({c.name}) FROM {t.name}")
                v = rows[0][0] if rows else None
                if v is not None:
                    s = str(int(v)) if c.time_format == "yyyymmdd_int" else str(v)[:10]
                    max_dates[f"{t.name}.{c.name}"] = (f"{s[:4]}-{s[4:6]}-{s[6:8]}" if c.time_format == "yyyymmdd_int"
                                                      else s)
            except Exception as e:  # pragma: no cover - informational only
                logger.warning(f"[{model.domain.name}] max date of {t.name}.{c.name} unavailable: {e}")
    # Aligned Chinese/English values of twin columns (x / x_en), e.g. 华东 ↔ East China. 中英取值对照。
    twin_values: dict[str, dict[str, str]] = {}
    if error is None:
        for t in model.tables:
            for c in t.columns:
                en = t.column(c.name + "_en")
                if en is None or c.sensitive:
                    continue
                try:
                    _, rows = await warehouse.execute(
                        f"SELECT DISTINCT {c.name}, {en.name} FROM {t.name} WHERE {c.name} IS NOT NULL LIMIT 2000")
                except Exception as e:  # pragma: no cover
                    logger.warning(f"[{model.domain.name}] twin values of {t.name}.{c.name} unavailable: {e}")
                    continue
                zh_id, en_id = f"{t.name}.{c.name}", f"{t.name}.{en.name}"
                twin_values[zh_id] = {str(a): str(b) for a, b in rows if b is not None}
                twin_values[en_id] = {str(b): str(a) for a, b in rows if b is not None}
    lexical = LexicalRetriever(build_documents(model, values, examples))
    retriever = HybridRetriever(model.domain.name, vector, keyword, lexical, threshold)
    return DomainRuntime(model, examples, warehouse, retriever, values, ready=error is None, error=error,
                         max_dates=max_dates, twin_values=twin_values)


class DomainRegistry:
    def __init__(self):
        self.domains: dict[str, DomainRuntime] = {}

    def get(self, name: str) -> DomainRuntime | None:
        return self.domains.get(name)

    def add(self, runtime: DomainRuntime) -> None:
        self.domains[runtime.model.domain.name] = runtime

    @staticmethod
    def discover(domains_dir: Path) -> list[tuple[SemanticModel, list[Example]]]:
        out = []
        for p in sorted(domains_dir.glob("*/semantic_model.yaml")):
            out.append((load_semantic_model(p), load_examples(p.parent / "examples.yaml")
                        + load_examples(p.parent / "examples_learned.yaml")))
        return out


registry = DomainRegistry()
