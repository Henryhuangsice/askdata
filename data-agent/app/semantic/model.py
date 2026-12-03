"""Semantic model (语义层模型).

A domain pack describes one data warehouse in a bilingual (zh/en), version-controlled YAML file:
tables, columns, join keys, metrics with executable formulas, and access policies.
It is the single source of truth for retrieval, SQL compilation and the SQL guard.

领域包用一个中英双语 YAML 描述一个数仓：表、字段、关联关系、带可执行口径的指标、访问策略。
它是召回、SQL 编译和 SQL 安全校验的唯一事实来源。
"""
from __future__ import annotations

import re
from collections import deque
from pathlib import Path
from typing import Any, Literal

import sqlglot
import yaml
from pydantic import BaseModel, Field, PrivateAttr, model_validator
from sqlglot import exp

Lang = Literal["zh", "en"]
IDENT = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


class SemanticModelError(ValueError):
    """Raised when a domain pack is invalid. 领域包定义不合法。"""


class I18nText(BaseModel):
    zh: str = ""
    en: str = ""

    def get(self, lang: Lang) -> str:
        primary = self.zh if lang == "zh" else self.en
        return primary or self.en or self.zh

    def both(self) -> str:
        if self.zh and self.en and self.zh != self.en:
            return f"{self.zh} / {self.en}"
        return self.zh or self.en


class I18nList(BaseModel):
    zh: list[str] = Field(default_factory=list)
    en: list[str] = Field(default_factory=list)

    def all(self) -> list[str]:
        return [*self.zh, *self.en]


ColumnRole = Literal["primary_key", "foreign_key", "dimension", "measure", "time", "attribute"]
TimeFormat = Literal["date", "datetime", "yyyymmdd_int"]
MetricFormat = Literal["number", "count", "currency", "percent", "days", "rate"]


class Column(BaseModel):
    name: str
    role: ColumnRole
    label: I18nText = Field(default_factory=I18nText)
    description: I18nText = Field(default_factory=I18nText)
    synonyms: I18nList = Field(default_factory=I18nList)
    references: str | None = None  # "table.column" (many-to-one join target)
    time_format: TimeFormat | None = None
    sync_values: bool = False  # index distinct values into the value search index
    value_synonyms: dict[str, list[str]] = Field(default_factory=dict)  # 真实取值 -> 中英同义词
    sensitive: bool = False  # PII / 敏感字段：不进入召回、不允许查询（除非角色授权）
    # Filled from the catalog (DW introspection) at build/run time
    data_type: str | None = None
    examples: list[Any] = Field(default_factory=list)

    def display(self, lang: Lang) -> str:
        return self.label.get(lang) or self.name


class Table(BaseModel):
    name: str
    role: Literal["fact", "dim"]
    label: I18nText = Field(default_factory=I18nText)
    description: I18nText = Field(default_factory=I18nText)
    synonyms: I18nList = Field(default_factory=I18nList)
    time_column: str | None = None  # default time column for metrics on this table
    columns: list[Column]

    def column(self, name: str) -> Column | None:
        for c in self.columns:
            if c.name == name:
                return c
        return None


class Metric(BaseModel):
    name: str
    label: I18nText
    synonyms: I18nList = Field(default_factory=I18nList)
    description: I18nText = Field(default_factory=I18nText)
    table: str
    expression: str  # aggregate SQL using table.column references, e.g. SUM(fact_order.order_amount)
    time_column: str | None = None  # overrides table.time_column
    additivity: Literal["additive", "semi_additive_last"] = "additive"  # 余额类快照指标取期末
    format: MetricFormat = "number"
    unit: I18nText = Field(default_factory=I18nText)

    def display(self, lang: Lang) -> str:
        return self.label.get(lang) or self.name


class RowFilter(BaseModel):
    table: str
    condition: str  # SQL boolean expression; `:attr` placeholders are bound from the user's attributes


class Role(BaseModel):
    name: str
    label: I18nText = Field(default_factory=I18nText)
    attributes: list[str] = Field(default_factory=list)
    allow_sensitive: bool = False
    row_filters: list[RowFilter] = Field(default_factory=list)


class DomainInfo(BaseModel):
    name: str
    label: I18nText
    description: I18nText = Field(default_factory=I18nText)
    database: str
    dialect: str = "mysql"
    sample_questions: list[I18nText] = Field(default_factory=list)


class Privacy(BaseModel):
    """Small-cell suppression (小样本抑制): grouped rows whose size metric is below `min_group_size`
    are masked for roles that cannot see sensitive data, so individuals cannot be re-identified."""
    min_group_size: int = 0
    size_metrics: dict[str, str] = Field(default_factory=dict)  # fact table -> count metric measuring group size


class ConfidencePolicy(BaseModel):
    """Answer directly at >= high; answer but ask for confirmation at >= medium; otherwise abstain and escalate.
    回答置信度阈值：高于 high 直接回答；介于两者之间请用户确认；低于 medium 不给数字并转人工。"""
    high: float = 0.75
    medium: float = 0.50
    # Extra independent planning samples for self-consistency in this domain (None = global
    # CONSISTENCY_SAMPLES). Costs one LLM call each; worth it where a wrong number is expensive.
    # 本领域的多次规划一致性校验次数（None 表示用全局配置）。
    consistency_samples: int | None = None


class Join(BaseModel):
    from_table: str
    from_column: str
    to_table: str
    to_column: str


class SemanticModel(BaseModel):
    domain: DomainInfo
    tables: list[Table]
    metrics: list[Metric] = Field(default_factory=list)
    roles: list[Role] = Field(default_factory=lambda: [Role(name="default", label=I18nText(zh="默认", en="Default"))])
    privacy: Privacy = Field(default_factory=Privacy)
    confidence: ConfidencePolicy = Field(default_factory=ConfidencePolicy)

    _tables: dict[str, Table] = PrivateAttr(default_factory=dict)
    _metrics: dict[str, Metric] = PrivateAttr(default_factory=dict)
    _metric_columns: dict[str, list[str]] = PrivateAttr(default_factory=dict)

    # ------------------------------------------------------------------ validation
    @model_validator(mode="after")
    def _validate(self) -> "SemanticModel":
        errors: list[str] = []
        self._tables = {}
        for t in self.tables:
            if not IDENT.match(t.name):
                errors.append(f"invalid table name {t.name!r}")
            if t.name in self._tables:
                errors.append(f"duplicate table {t.name}")
            self._tables[t.name] = t
            seen = set()
            for c in t.columns:
                if not IDENT.match(c.name):
                    errors.append(f"invalid column name {t.name}.{c.name!r}")
                if c.name in seen:
                    errors.append(f"duplicate column {t.name}.{c.name}")
                seen.add(c.name)
                if c.role == "time" and c.time_format is None:
                    errors.append(f"time column {t.name}.{c.name} needs time_format")
            if t.time_column and not t.column(t.time_column):
                errors.append(f"time_column {t.name}.{t.time_column} not found")
        for t in self.tables:
            for c in t.columns:
                if c.references and self.column(c.references) is None:
                    errors.append(f"{t.name}.{c.name} references unknown column {c.references}")

        self._metrics = {}
        self._metric_columns = {}
        for m in self.metrics:
            if not IDENT.match(m.name):
                errors.append(f"invalid metric name {m.name!r}")
            if m.name in self._metrics:
                errors.append(f"duplicate metric {m.name}")
            self._metrics[m.name] = m
            table = self._tables.get(m.table)
            if table is None:
                errors.append(f"metric {m.name} uses unknown table {m.table}")
                continue
            try:
                parsed = sqlglot.parse_one(m.expression, read="mysql")
            except sqlglot.errors.ParseError as e:
                errors.append(f"metric {m.name} expression does not parse: {e}")
                continue
            cols = []
            for col in parsed.find_all(exp.Column):
                if col.table != m.table or table.column(col.name) is None:
                    errors.append(f"metric {m.name} must reference columns as {m.table}.<column>, got {col.sql()}")
                cols.append(f"{m.table}.{col.name}")
            self._metric_columns[m.name] = sorted(set(cols))
            if self.time_column_of(m) is None:
                errors.append(f"metric {m.name} has no time column (set table.time_column or metric.time_column)")
            if m.additivity == "semi_additive_last":
                tc = self.time_column_of(m)
                if tc and tc[1].time_format not in ("date", "datetime", "yyyymmdd_int"):
                    errors.append(f"semi-additive metric {m.name} needs a typed time column")

        role_names = set()
        for r in self.roles:
            if r.name in role_names:
                errors.append(f"duplicate role {r.name}")
            role_names.add(r.name)
            for rf in r.row_filters:
                if rf.table not in self._tables:
                    errors.append(f"role {r.name} row filter uses unknown table {rf.table}")
                try:
                    sqlglot.parse_one(re.sub(r":([A-Za-z_]\w*)", "'x'", rf.condition), read="mysql")
                except sqlglot.errors.ParseError as e:
                    errors.append(f"role {r.name} row filter does not parse: {e}")
                for p in re.findall(r":([A-Za-z_]\w*)", rf.condition):
                    if p not in r.attributes:
                        errors.append(f"role {r.name} row filter uses undeclared attribute :{p}")
        if not self.roles:
            errors.append("at least one role is required")
        for table, metric_name in self.privacy.size_metrics.items():
            m = self._metrics.get(metric_name)
            if m is None or m.table != table:
                errors.append(f"privacy size metric {metric_name} must be a metric on {table}")
        if errors:
            raise SemanticModelError(f"[{self.domain.name}] " + "; ".join(errors))
        return self

    # ------------------------------------------------------------------ lookups
    def table(self, name: str) -> Table | None:
        return self._tables.get(name)

    def column(self, column_id: str) -> Column | None:
        if "." not in column_id:
            return None
        t, c = column_id.split(".", 1)
        table = self._tables.get(t)
        return table.column(c) if table else None

    def resolve_column(self, ref: str) -> tuple[Table, Column] | None:
        """Resolve "table.column" or an unambiguous bare "column". 解析字段引用。"""
        if "." in ref:
            t, c = ref.split(".", 1)
            table = self._tables.get(t)
            col = table.column(c) if table else None
            return (table, col) if col else None
        hits = [(t, t.column(ref)) for t in self.tables if t.column(ref)]
        non_key = [h for h in hits if h[1].role not in ("primary_key", "foreign_key")]
        if len(hits) == 1:
            return hits[0]
        if len(non_key) == 1:
            return non_key[0]
        return None

    def metric(self, name: str) -> Metric | None:
        if name in self._metrics:
            return self._metrics[name]
        low = name.strip().lower()
        for m in self.metrics:
            names = [m.name, m.label.zh, m.label.en, *m.synonyms.all()]
            if any(low == n.lower() for n in names if n):
                return m
        return None

    def metric_columns(self, metric_name: str) -> list[str]:
        return self._metric_columns.get(metric_name, [])

    def role(self, name: str | None) -> Role:
        for r in self.roles:
            if r.name == name:
                return r
        return self.roles[0]

    def time_column_of(self, metric: Metric) -> tuple[Table, Column] | None:
        table = self._tables[metric.table]
        name = metric.time_column or table.time_column
        col = table.column(name) if name else None
        return (table, col) if col else None

    def sensitive_columns(self) -> set[str]:
        return {f"{t.name}.{c.name}" for t in self.tables for c in t.columns if c.sensitive}

    def iter_columns(self, include_sensitive: bool = False):
        for t in self.tables:
            for c in t.columns:
                if c.sensitive and not include_sensitive:
                    continue
                yield t, c

    # ------------------------------------------------------------------ joins
    def join_path(self, base: str, targets: set[str]) -> list[Join]:
        """Many-to-one join path from `base` to every target table (BFS along foreign keys).

        Only follows foreign-key direction (fact -> dim), which avoids the fan-out trap that
        double-counts additive measures. 只沿外键方向（多对一）关联，避免扇出导致指标重复累加。
        """
        targets = set(targets) - {base}
        parent: dict[str, Join] = {}
        seen = {base}
        queue = deque([base])
        while queue and not targets.issubset(seen):
            cur = queue.popleft()
            for c in self._tables[cur].columns:
                if not c.references:
                    continue
                to_table, to_col = c.references.split(".", 1)
                if to_table in seen:
                    continue
                seen.add(to_table)
                parent[to_table] = Join(from_table=cur, from_column=c.name, to_table=to_table, to_column=to_col)
                queue.append(to_table)
        missing = targets - seen
        if missing:
            raise SemanticModelError(f"no many-to-one join path from {base} to {sorted(missing)}")
        ordered: list[Join] = []
        added: set[str] = set()

        def add(table: str):
            if table == base or table in added:
                return
            j = parent[table]
            add(j.from_table)
            ordered.append(j)
            added.add(table)

        for t in sorted(targets):
            add(t)
        return ordered

    # ------------------------------------------------------------------ catalog enrichment
    def apply_catalog(self, catalog: dict[str, dict[str, Any]]) -> None:
        """Merge introspected types/examples (from the meta DB) into columns. 合并元数据目录信息。"""
        for t in self.tables:
            for c in t.columns:
                info = catalog.get(f"{t.name}.{c.name}")
                if info:
                    c.data_type = info.get("data_type") or c.data_type
                    c.examples = list(info.get("examples") or c.examples)

    def all_table_names(self) -> set[str]:
        return set(self._tables)


def load_semantic_model(path: Path) -> SemanticModel:
    with open(path, encoding="utf-8") as f:
        data = yaml.safe_load(f)
    return SemanticModel.model_validate(data)


def load_domain_models(domains_dir: Path) -> dict[str, SemanticModel]:
    models: dict[str, SemanticModel] = {}
    for p in sorted(domains_dir.glob("*/semantic_model.yaml")):
        m = load_semantic_model(p)
        models[m.domain.name] = m
    return models
