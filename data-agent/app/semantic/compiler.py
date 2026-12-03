"""Semantic query compiler (语义查询编译器).

The LLM does not write SQL for metric questions. It fills a small, validated `SemanticQuery`
(metrics + dimensions + filters + time range/grain), and this module compiles it into SQL
deterministically from the semantic model. Metric formulas, join paths and time logic therefore
always follow the governed definitions.

大模型不直接写指标类 SQL，而是填写结构化的语义查询；本模块按语义层确定性地编译成 SQL，
保证指标口径、关联路径、时间逻辑始终一致。
"""
from __future__ import annotations

import datetime as dt
from typing import Any, Literal

import sqlglot
from pydantic import BaseModel, Field, field_validator
from sqlglot import exp

from app.semantic.model import Column, Lang, Metric, SemanticModel, Table

TimeGrain = Literal["day", "week", "month", "quarter", "year"]
FilterOp = Literal["=", "!=", ">", ">=", "<", "<=", "in", "not_in", "contains", "between", "is_null", "not_null"]

GRAIN_LABEL = {
    "day": {"zh": "日期", "en": "Date"},
    "week": {"zh": "周", "en": "Week"},
    "month": {"zh": "月份", "en": "Month"},
    "quarter": {"zh": "季度", "en": "Quarter"},
    "year": {"zh": "年份", "en": "Year"},
}


class CompileError(ValueError):
    """The semantic query cannot be compiled; the agent falls back to free-form SQL generation."""


class Filter(BaseModel):
    field: str
    op: FilterOp = "="
    value: Any = None


class HavingFilter(BaseModel):
    metric: str
    op: Literal["=", "!=", ">", ">=", "<", "<="]
    value: float


class TimeRange(BaseModel):
    start: dt.date | None = None  # inclusive
    end: dt.date | None = None  # exclusive


class OrderBy(BaseModel):
    field: str  # metric name, dimension "table.column", or "time"
    direction: Literal["asc", "desc"] = "desc"


class SemanticQuery(BaseModel):
    metrics: list[str] = Field(min_length=1)
    dimensions: list[str] = Field(default_factory=list)
    time_grain: TimeGrain | None = None
    time_range: TimeRange | None = None
    filters: list[Filter] = Field(default_factory=list)
    having: list[HavingFilter] = Field(default_factory=list)
    order_by: list[OrderBy] = Field(default_factory=list)
    limit: int | None = None
    # Derived analytics (派生分析): compare with the same period last year / the previous period,
    # and the share of total for additive metrics.
    comparison: Literal["yoy", "pop"] | None = None
    share: bool = False

    @field_validator("limit")
    @classmethod
    def _limit(cls, v):
        if v is None:
            return v
        return max(1, min(int(v), 10000))


class OutputColumn(BaseModel):
    alias: str
    kind: Literal["dimension", "time", "metric"]
    ref: str
    format: str | None = None


class CompiledQuery(BaseModel):
    sql: str
    base_table: str
    columns: list[OutputColumn]


# ---------------------------------------------------------------------------- helpers
def _q(alias: str) -> str:
    return exp.to_identifier(alias, quoted=True).sql(dialect="mysql")


def _lit(value: Any) -> str:
    if isinstance(value, bool):
        return "1" if value else "0"
    if isinstance(value, (int, float)):
        return exp.Literal.number(value).sql(dialect="mysql")
    if isinstance(value, (dt.date, dt.datetime)):
        return exp.Literal.string(value.isoformat()).sql(dialect="mysql")
    if value is None:
        return "NULL"
    return exp.Literal.string(str(value)).sql(dialect="mysql")


def _as_date(col_sql: str, fmt: str | None) -> str:
    if fmt == "yyyymmdd_int":
        return f"STR_TO_DATE(CAST({col_sql} AS CHAR), '%Y%m%d')"
    return col_sql


def grain_expr(col_sql: str, fmt: str | None, grain: str) -> str:
    d = _as_date(col_sql, fmt)
    if grain == "day":
        return f"DATE_FORMAT({d}, '%Y-%m-%d')"
    if grain == "week":
        return f"DATE_FORMAT({d}, '%x-W%v')"
    if grain == "month":
        return f"DATE_FORMAT({d}, '%Y-%m')"
    if grain == "quarter":
        return f"CONCAT(YEAR({d}), '-Q', QUARTER({d}))"
    if grain == "year":
        return f"CAST(YEAR({d}) AS CHAR)"
    raise CompileError(f"unknown time grain {grain}")


def time_literal(value: dt.date, fmt: str | None) -> str:
    if fmt == "yyyymmdd_int":
        return str(int(value.strftime("%Y%m%d")))
    if fmt == "datetime":
        return _lit(f"{value.isoformat()} 00:00:00")
    return _lit(value.isoformat())


def time_range_sql(col_sql: str, fmt: str | None, tr: TimeRange | None) -> list[str]:
    if tr is None:
        return []
    out = []
    if tr.start:
        out.append(f"{col_sql} >= {time_literal(tr.start, fmt)}")
    if tr.end:
        out.append(f"{col_sql} < {time_literal(tr.end, fmt)}")
    return out


def _filter_sql(col_sql: str, f: Filter) -> str:
    op, v = f.op, f.value
    if op in ("=", "!=", ">", ">=", "<", "<="):
        if isinstance(v, list):
            if op in ("=", "!=") and v:
                return _filter_sql(col_sql, Filter(field=f.field, op="in" if op == "=" else "not_in", value=v))
            raise CompileError(f"operator {op} needs a scalar value")
        sql_op = "<>" if op == "!=" else op
        return f"{col_sql} {sql_op} {_lit(v)}"
    if op in ("in", "not_in"):
        values = v if isinstance(v, list) else [v]
        if not values:
            raise CompileError("empty IN list")
        neg = "NOT " if op == "not_in" else ""
        return f"{col_sql} {neg}IN ({', '.join(_lit(x) for x in values)})"
    if op == "contains":
        s = str(v).replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        return f"{col_sql} LIKE {_lit('%' + s + '%')}"
    if op == "between":
        if not isinstance(v, list) or len(v) != 2:
            raise CompileError("between needs [low, high]")
        return f"{col_sql} BETWEEN {_lit(v[0])} AND {_lit(v[1])}"
    if op == "is_null":
        return f"{col_sql} IS NULL"
    if op == "not_null":
        return f"{col_sql} IS NOT NULL"
    raise CompileError(f"unsupported operator {op}")


def _unique(alias: str, used: set[str], suffix: str) -> str:
    out = alias
    if out in used:
        out = f"{alias}({suffix})"
    n = 2
    while out in used:
        out = f"{alias}_{n}"
        n += 1
    used.add(out)
    return out


# ---------------------------------------------------------------------------- compiler
def compile_query(model: SemanticModel, q: SemanticQuery, lang: Lang = "zh",
                  allow_sensitive: bool = False) -> CompiledQuery:
    metrics: list[Metric] = []
    for name in q.metrics:
        m = model.metric(name)
        if m is None:
            raise CompileError(f"unknown metric {name!r}")
        if m not in metrics:
            metrics.append(m)

    base = {m.table for m in metrics}
    if len(base) != 1 or q.comparison or q.share:
        from app.semantic.advanced import compile_advanced  # drill-across / comparisons / share
        return compile_advanced(model, q, metrics, lang, allow_sensitive)
    base_table = base.pop()

    additivity = {m.additivity for m in metrics}
    if len(additivity) > 1:
        raise CompileError("cannot mix snapshot (semi-additive) and additive metrics in one query")
    semi_additive = additivity == {"semi_additive_last"}

    tcs = {(t.name, c.name) for t, c in (model.time_column_of(m) for m in metrics)}
    if len(tcs) != 1:
        raise CompileError("metrics use different time columns")
    time_table_name, time_col_name = tcs.pop()
    time_table = model.table(time_table_name)
    time_col = time_table.column(time_col_name)
    time_col_sql = f"{time_table_name}.{time_col_name}"

    def resolve(ref: str) -> tuple[Table, Column]:
        hit = model.resolve_column(ref)
        if hit is None:
            raise CompileError(f"unknown field {ref!r}")
        t, c = hit
        if c.sensitive and not allow_sensitive:
            raise CompileError(f"field {t.name}.{c.name} is sensitive")
        return hit

    needed_tables: set[str] = {base_table}
    used_aliases: set[str] = set()
    select: list[str] = []
    group_by: list[str] = []
    out_cols: list[OutputColumn] = []
    order_alias: dict[str, str] = {}

    for ref in q.dimensions:
        t, c = resolve(ref)
        needed_tables.add(t.name)
        col_sql = f"{t.name}.{c.name}"
        alias = _unique(c.display(lang), used_aliases, t.label.get(lang) or t.name)
        select.append(f"{col_sql} AS {_q(alias)}")
        group_by.append(col_sql)
        out_cols.append(OutputColumn(alias=alias, kind="dimension", ref=f"{t.name}.{c.name}"))
        order_alias[f"{t.name}.{c.name}"] = alias
        order_alias[c.name] = alias

    if q.time_grain:
        g = grain_expr(time_col_sql, time_col.time_format, q.time_grain)
        alias = _unique(GRAIN_LABEL[q.time_grain][lang], used_aliases, "time")
        select.append(f"{g} AS {_q(alias)}")
        group_by.append(g)
        out_cols.append(OutputColumn(alias=alias, kind="time", ref=q.time_grain))
        order_alias["time"] = alias

    for m in metrics:
        alias = _unique(m.display(lang), used_aliases, m.name)
        select.append(f"{m.expression} AS {_q(alias)}")
        out_cols.append(OutputColumn(alias=alias, kind="metric", ref=m.name, format=m.format))
        for key in (m.name, m.label.zh, m.label.en):
            if key:
                order_alias[key] = alias

    where: list[str] = time_range_sql(time_col_sql, time_col.time_format, q.time_range)
    for f in q.filters:
        t, c = resolve(f.field)
        needed_tables.add(t.name)
        where.append(_filter_sql(f"{t.name}.{c.name}", f))

    if semi_additive:
        snap_sql = f"_snap.{time_col_name}"
        inner_where = time_range_sql(snap_sql, time_col.time_format, q.time_range)
        inner = f"SELECT MAX({snap_sql}) AS _last FROM {time_table_name} AS _snap"
        if inner_where:
            inner += " WHERE " + " AND ".join(inner_where)
        if q.time_grain:
            inner += " GROUP BY " + grain_expr(snap_sql, time_col.time_format, q.time_grain)
        # The extra derived table makes MySQL materialise the period ends once instead of turning the IN into a
        # correlated EXISTS per row (timeouts on ~50k snapshot rows). 多包一层派生表，避免 MySQL 逐行相关子查询。
        where.append(f"{time_col_sql} IN (SELECT _last FROM ({inner}) AS _snap_last)")

    try:
        joins = model.join_path(base_table, needed_tables)
    except ValueError as e:
        raise CompileError(str(e)) from e

    having: list[str] = []
    for h in q.having:
        m = model.metric(h.metric)
        if m is None or m not in metrics:
            raise CompileError(f"having uses a metric not selected: {h.metric}")
        sql_op = "<>" if h.op == "!=" else h.op
        having.append(f"{m.expression} {sql_op} {_lit(h.value)}")

    order: list[str] = []
    for o in q.order_by:
        alias = order_alias.get(o.field)
        if alias is None:
            m = model.metric(o.field)
            alias = order_alias.get(m.name) if m else None
        if alias is None:
            raise CompileError(f"order_by field {o.field!r} is not in the result")
        order.append(f"{_q(alias)} {o.direction.upper()}")
    if not order:
        if q.time_grain:
            order.append(f"{_q(order_alias['time'])} ASC")
        elif q.dimensions:
            first_metric = next(c for c in out_cols if c.kind == "metric")
            order.append(f"{_q(first_metric.alias)} DESC")

    sql = "SELECT " + ", ".join(select) + f" FROM {base_table}"
    for j in joins:
        sql += f" LEFT JOIN {j.to_table} ON {j.from_table}.{j.from_column} = {j.to_table}.{j.to_column}"
    if where:
        sql += " WHERE " + " AND ".join(where)
    if group_by:
        sql += " GROUP BY " + ", ".join(group_by)
    if having:
        sql += " HAVING " + " AND ".join(having)
    if order:
        sql += " ORDER BY " + ", ".join(order)
    if q.limit:
        sql += f" LIMIT {q.limit}"

    dialect = model.domain.dialect
    try:
        tree = sqlglot.parse_one(sql, read="mysql")
    except sqlglot.errors.ParseError as e:  # pragma: no cover - indicates a compiler bug
        raise CompileError(f"compiled SQL does not parse: {e}") from e
    return CompiledQuery(sql=tree.sql(dialect=dialect, pretty=True), base_table=base_table, columns=out_cols)
