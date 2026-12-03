"""Retrieval documents built from a semantic model (召回文档).

Every table, column, metric, dimension value and few-shot example is expanded into short bilingual
texts (name, zh/en label, zh/en synonyms, descriptions, value synonyms). The same documents feed the
vector index, the BM25 index and the in-memory lexical retriever, so all backends agree.
"""
from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from typing import Any, Literal

from app.semantic.model import SemanticModel

Kind = Literal["table", "column", "metric", "value", "example"]


@dataclass(frozen=True)
class Doc:
    kind: Kind
    ref: str  # table name / column id / metric name / column id (value) / example id
    text: str
    value: Any = None  # canonical stored value, for value docs

    def point_id(self, domain: str) -> str:
        return str(uuid.uuid5(uuid.NAMESPACE_URL, f"{domain}|{self.kind}|{self.ref}|{self.value}|{self.text}"))


@dataclass
class Example:
    id: str
    question: dict[str, str]
    plan: dict | None = None
    sql: str | None = None


@dataclass
class Hit:
    kind: Kind
    ref: str
    score: float
    matched: str = ""
    value: Any = None


@dataclass
class RetrievalResult:
    tables: list[Hit] = field(default_factory=list)
    columns: list[Hit] = field(default_factory=list)
    metrics: list[Hit] = field(default_factory=list)
    values: list[Hit] = field(default_factory=list)
    examples: list[Hit] = field(default_factory=list)

    def summary(self) -> dict:
        return {
            "tables": [h.ref for h in self.tables],
            "columns": [h.ref for h in self.columns],
            "metrics": [h.ref for h in self.metrics],
            "values": [f"{h.ref}={h.value}" for h in self.values],
            "examples": [h.ref for h in self.examples],
        }


def _texts(*parts) -> list[str]:
    out = []
    for p in parts:
        if not p:
            continue
        if isinstance(p, (list, tuple)):
            out += [x for x in p if x]
        else:
            out.append(p)
    seen, uniq = set(), []
    for t in out:
        t = str(t).strip()
        if t and t.lower() not in seen:
            seen.add(t.lower())
            uniq.append(t)
    return uniq


def build_documents(model: SemanticModel, values: dict[str, list[Any]] | None = None,
                    examples: list[Example] | None = None) -> list[Doc]:
    docs: list[Doc] = []
    for t in model.tables:
        for text in _texts(t.name, t.label.zh, t.label.en, t.synonyms.zh, t.synonyms.en):
            docs.append(Doc("table", t.name, text))
        for c in t.columns:
            if c.sensitive:
                continue
            cid = f"{t.name}.{c.name}"
            for text in _texts(c.name, c.label.zh, c.label.en, c.synonyms.zh, c.synonyms.en,
                               c.description.zh, c.description.en):
                docs.append(Doc("column", cid, text))
            # Values: real stored values + bilingual synonyms that map to them
            for v in (values or {}).get(cid, []):
                if v is None or str(v).strip() == "":
                    continue
                docs.append(Doc("value", cid, str(v), value=v))
            for canonical, syns in c.value_synonyms.items():
                for s in syns:
                    docs.append(Doc("value", cid, s, value=canonical))
    for m in model.metrics:
        for text in _texts(m.name, m.label.zh, m.label.en, m.synonyms.zh, m.synonyms.en,
                           m.description.zh, m.description.en):
            docs.append(Doc("metric", m.name, text))
    for ex in examples or []:
        for text in _texts(ex.question.get("zh"), ex.question.get("en")):
            docs.append(Doc("example", ex.id, text))
    return docs
