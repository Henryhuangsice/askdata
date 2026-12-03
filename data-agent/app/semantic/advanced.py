"""Advanced semantic compilation (高级语义编译): drill-across, period comparisons and share of total.

Every metric group (metrics sharing a fact table) is aggregated in its own CTE at the requested grain,
then the groups are aligned on the shared dimensions and period key. This is the standard
"drill-across" pattern: never join two fact tables row by row (that would multiply measures).

- comparison = "yoy" | "pop": the same CTE is computed over an extended range and self-joined on the
  shifted period key (with a time grain), or computed for the current and the comparison range
  (without a grain). Ratios get a change in percentage points; other metrics a relative growth rate.
- share = true: metric / SUM(metric) OVER (PARTITION BY period) for additive metrics.

每个事实表的指标单独聚合成 CTE，再按共同维度和时间键对齐（钻取合并），避免事实表直接相连导致重复计算；
同比/环比通过扩展时间范围后按偏移的时间键自关联实现；占比通过窗口函数实现。
"""
from __future__ import annotations

import datetime as dt
from collections import OrderedDict

import sqlglot
from sqlglot import exp

from app.semantic.compiler import (GRAIN_LABEL, CompiledQuery, CompileError, OutputColumn, SemanticQuery,
                                   TimeRange, _as_date, _filter_sql, _lit, _q, _unique, grain_expr,
                                   time_range_sql)
from app.semantic.model import Column, Metric, SemanticModel, Table

INT_KEY_GRAINS = {"month", "quarter", "year"}
PERIODS_PER_YEAR = {"month": 12, "quarter": 4, "year": 1}
MONTHS_PER_PERIOD = {"month": 1, "quarter": 3, "year": 12}
COMPARE_LABELS = {
    "yoy": {"prev": {"zh": "去年同期", "en": "Same Period Last Year"},
            "growth": {"zh": "同比", "en": "YoY"}, "pp": {"zh": "同比变化(百分点)", "en": "YoY Change (pp)"}},
    "pop": {"prev": {"zh": "上期", "en": "Previous Period"},
            "growth": {"zh": "环比", "en": "PoP"}, "pp": {"zh": "环比变化(百分点)", "en": "PoP Change (pp)"}},
}
SHARE_LABEL = {"zh": "占比", "en": "Share"}


def _add_months(d: dt.date, months: int) -> dt.date:
    y, m = divmod(d.month - 1 + months, 12)
    year, month = d.year + y, m + 1
    last = (dt.date(year + (month // 12), month % 12 + 1, 1) - dt.timedelta(days=1)).day
    return dt.date(year, month, min(d.day, last))


def key_expr(col_sql: str, fmt: str | None, grain: str) -> str:
    """Integer period key (month: y*12+m-1, quarter: y*4+q-1, year: y) — shifting is simple arithmetic."""
    d = _as_date(col_sql, fmt)
    if grain == "month":
        return f"(YEAR({d}) * 12 + MONTH({d}) - 1)"
    if grain == "quarter":
        return f"(YEAR({d}) * 4 + QUARTER({d}) - 1)"
    if grain == "year":
        return f"YEAR({d})"
    return grain_expr(col_sql, fmt, grain)  # day / week: string label key


def key_label(key_sql: str, grain: str) -> str:
    if grain == "month":
        return f"CONCAT(CAST({key_sql} DIV 12 AS CHAR), '-', LPAD(CAST({key_sql} MOD 12 + 1 AS CHAR), 2, '0'))"
    if grain == "quarter":
        return f"CONCAT(CAST({key_sql} DIV 4 AS CHAR), '-Q', CAST({key_sql} MOD 4 + 1 AS CHAR))"
    if grain == "year":
        return f"CAST({key_sql} AS CHAR)"
    return key_sql


def key_of_date(d: dt.date, grain: str) -> int:
    if grain == "month":
        return d.year * 12 + d.month - 1
    if grain == "quarter":
        return d.year * 4 + (d.month - 1) // 3
    return d.year


def _is_additive(m: Metric) -> bool:
    try:
        root = sqlglot.parse_one(m.expression, read="mysql")
    except sqlglot.errors.ParseError:
        return False
    # Snapshot balances are additive across members at one date, so they qualify too.
    return isinstance(root, (exp.Sum, exp.Count))


def _comparison_range(tr: TimeRange, kind: str) -> TimeRange:
    """Range to compare a grain-less period with: last year, or the immediately preceding period."""
    if kind == "yoy":
        return TimeRange(start=_add_months(tr.start, -12), end=_add_months(tr.end, -12))
    whole_months = tr.start.day == 1 and tr.end.day == 1
    if whole_months:
        n = (tr.end.year - tr.start.year) * 12 + tr.end.month - tr.start.month
        return TimeRange(start=_add_months(tr.start, -n), end=tr.start)
    days = (tr.end - tr.start).days
    return TimeRange(start=tr.start - dt.timedelta(days=days), end=tr.start)


class _Group:
    """Metrics that live on one fact table. 同一事实表上的一组指标。"""

    def __init__(self, model: SemanticModel, table: str, metrics: list[Metric]):
        self.model = model
        self.table = table
        self.metrics = metrics
        additivity = {m.additivity for m in metrics}
        if len(additivity) > 1:
            raise CompileError("cannot mix snapshot and additive metrics of the same fact table")
        self.semi = additivity == {"semi_additive_last"}
        tcs = {(model.time_column_of(m)[0].name, model.time_column_of(m)[1].name) for m in metrics}
        if len(tcs) != 1:
            raise CompileError(f"metrics of {table} use different time columns")
        tname, cname = tcs.pop()
        self.time_col: Column = model.table(tname).column(cname)
        self.time_sql = f"{tname}.{cname}"
        self.time_name = cname

    def cte(self, dims: list[tuple[Table, Column]], filters, tr: TimeRange | None, grain: str | None,
            metric_alias: dict[str, str]) -> str:
        fmt = self.time_col.time_format
        select, group_by = [], []
        tables = {self.table}
        for i, (t, c) in enumerate(dims):
            tables.add(t.name)
            select.append(f"{t.name}.{c.name} AS d{i}")
            group_by.append(f"{t.name}.{c.name}")
        if grain:
            k = key_expr(self.time_sql, fmt, grain)
            select.append(f"{k} AS t_key")
            group_by.append(k)
        for m in self.metrics:
            select.append(f"{m.expression} AS {metric_alias[m.name]}")
        where = time_range_sql(self.time_sql, fmt, tr)
        for (t, c), f in filters:
            tables.add(t.name)
            where.append(_filter_sql(f"{t.name}.{c.name}", f))
        if self.semi:
            snap = f"_snap.{self.time_name}"
            inner = f"SELECT MAX({snap}) AS _last FROM {self.table} AS _snap"
            iw = time_range_sql(snap, fmt, tr)
            if iw:
                inner += " WHERE " + " AND ".join(iw)
            if grain:
                inner += " GROUP BY " + key_expr(snap, fmt, grain)
            # Materialised once on MySQL (see compiler.py). 避免 MySQL 逐行相关子查询。
            where.append(f"{self.time_sql} IN (SELECT _last FROM ({inner}) AS _snap_last)")
        try:
            joins = self.model.join_path(self.table, tables)
        except ValueError as e:
            raise CompileError(f"{e} (needed by metrics on {self.table})") from e
        sql = "SELECT " + ", ".join(select) + f" FROM {self.table}"
        for j in joins:
            sql += f" LEFT JOIN {j.to_table} ON {j.from_table}.{j.from_column} = {j.to_table}.{j.to_column}"
        if where:
            sql += " WHERE " + " AND ".join(where)
        if group_by:
            sql += " GROUP BY " + ", ".join(group_by)
        return sql


def compile_advanced(model: SemanticModel, q: SemanticQuery, metrics: list[Metric], lang: str,
                     allow_sensitive: bool) -> CompiledQuery:
    grain = q.time_grain
    cmp_kind = q.comparison
    if cmp_kind and grain in ("day", "week"):
        raise CompileError("comparisons are supported for month, quarter and year grains, or without a grain")
    if cmp_kind and not grain and not (q.time_range and q.time_range.start and q.time_range.end):
        raise CompileError("a comparison without a time grain needs a closed time range")

    groups: "OrderedDict[str, _Group]" = OrderedDict()
    by_table: dict[str, list[Metric]] = OrderedDict()
    for m in metrics:
        by_table.setdefault(m.table, []).append(m)
    for table, ms in by_table.items():
        groups[table] = _Group(model, table, ms)

    def resolve(ref: str):
        hit = model.resolve_column(ref)
        if hit is None:
            raise CompileError(f"unknown field {ref!r}")
        if hit[1].sensitive and not allow_sensitive:
            raise CompileError(f"field {hit[0].name}.{hit[1].name} is sensitive")
        return hit

    dims = [resolve(d) for d in q.dimensions]
    filters = [(resolve(f.field), f) for f in q.filters]
    malias = {m.name: f"m{i}" for i, m in enumerate(metrics)}

    # Ranges: what to load, and which periods to show.
    tr = q.time_range
    load_tr, prev_tr, offset = tr, None, 0
    if cmp_kind and grain:
        offset = PERIODS_PER_YEAR[grain] if cmp_kind == "yoy" else 1
        if tr and tr.start:
            back = offset * MONTHS_PER_PERIOD[grain]
            load_tr = TimeRange(start=_add_months(tr.start, -back), end=tr.end)
    elif cmp_kind:
        prev_tr = _comparison_range(tr, cmp_kind)

    ctes: list[str] = []
    names: dict[str, tuple[str, str | None]] = {}  # table -> (current cte, previous cte)
    for i, (table, g) in enumerate(groups.items()):
        cur = f"g{i}"
        ctes.append(f"{cur} AS ({g.cte(dims, filters, load_tr, grain, malias)})")
        prev = None
        if prev_tr:
            prev = f"p{i}"
            ctes.append(f"{prev} AS ({g.cte(dims, filters, prev_tr, grain, malias)})")
        names[table] = (cur, prev)

    key_cols = [f"d{i}" for i in range(len(dims))] + (["t_key"] if grain else [])
    first_cur = next(iter(names.values()))[0]
    if len(groups) > 1 and key_cols:
        cols = ", ".join(key_cols)
        ctes.append("k AS (" + " UNION ".join(f"SELECT {cols} FROM {c}" for c, _ in names.values()) + ")")
        base_from = "k"
    else:
        base_from = first_cur

    def on(left: str, right: str, shift: int = 0) -> str:
        conds = [f"{right}.d{i} <=> {left}.d{i}" for i in range(len(dims))]
        if grain:
            conds.append(f"{right}.t_key = {left}.t_key - {shift}" if shift else f"{right}.t_key = {left}.t_key")
        return " AND ".join(conds) or "1 = 1"

    from_sql = f"{base_from} AS b"
    src: dict[str, str] = {}  # table -> alias of its current values
    for i, (table, (cur, prev)) in enumerate(names.items()):
        if cur == base_from:
            src[table] = "b"
        else:
            from_sql += f" LEFT JOIN {cur} AS c{i} ON {on('b', f'c{i}')}"
            src[table] = f"c{i}"
    prev_src: dict[str, str] = {}
    if cmp_kind:
        for i, (table, (cur, prev)) in enumerate(names.items()):
            if grain:
                from_sql += f" LEFT JOIN {cur} AS s{i} ON {on('b', f's{i}', offset)}"
            else:
                from_sql += f" LEFT JOIN {prev} AS s{i} ON {on('b', f's{i}')}"
            prev_src[table] = f"s{i}"

    # Output columns
    used: set[str] = set()
    select: list[str] = []
    out: list[OutputColumn] = []
    order_alias: dict[str, str] = {}
    for i, (t, c) in enumerate(dims):
        alias = _unique(c.display(lang), used, t.label.get(lang) or t.name)
        select.append(f"b.d{i} AS {_q(alias)}")
        out.append(OutputColumn(alias=alias, kind="dimension", ref=f"{t.name}.{c.name}"))
        order_alias[f"{t.name}.{c.name}"] = order_alias[c.name] = alias
    if grain:
        alias = _unique(GRAIN_LABEL[grain][lang], used, "time")
        select.append(f"{key_label('b.t_key', grain)} AS {_q(alias)}")
        out.append(OutputColumn(alias=alias, kind="time", ref=grain))
        order_alias["time"] = alias
    share_ok = False
    metric_value_sql: dict[str, str] = {}
    for m in metrics:
        col = f"{src[m.table]}.{malias[m.name]}"
        metric_value_sql[m.name] = col
        alias = _unique(m.display(lang), used, m.name)
        select.append(f"{col} AS {_q(alias)}")
        out.append(OutputColumn(alias=alias, kind="metric", ref=m.name, format=m.format))
        for key in (m.name, m.label.zh, m.label.en):
            if key:
                order_alias[key] = alias
        if cmp_kind:
            pcol = f"{prev_src[m.table]}.{malias[m.name]}"
            labels = COMPARE_LABELS[cmp_kind]
            p_alias = _unique(f"{m.display(lang)}·{labels['prev'][lang]}", used, m.name)
            select.append(f"{pcol} AS {_q(p_alias)}")
            out.append(OutputColumn(alias=p_alias, kind="metric", ref=f"{m.name}:prev", format=m.format))
            if m.format in ("percent", "rate"):
                g_alias = _unique(f"{m.display(lang)}·{labels['pp'][lang]}", used, m.name)
                select.append(f"{col} - {pcol} AS {_q(g_alias)}")
            else:
                g_alias = _unique(f"{m.display(lang)}·{labels['growth'][lang]}", used, m.name)
                select.append(f"{col} / NULLIF({pcol}, 0) - 1 AS {_q(g_alias)}")
            out.append(OutputColumn(alias=g_alias, kind="metric", ref=f"{m.name}:change", format="percent"))
            order_alias[f"{m.name}:change"] = g_alias
        if q.share and _is_additive(m):
            share_ok = True
            part = "PARTITION BY b.t_key" if grain else ""
            s_alias = _unique(f"{m.display(lang)}·{SHARE_LABEL[lang]}", used, m.name)
            select.append(f"{col} / NULLIF(SUM({col}) OVER ({part}), 0) AS {_q(s_alias)}")
            out.append(OutputColumn(alias=s_alias, kind="metric", ref=f"{m.name}:share", format="percent"))
            order_alias[f"{m.name}:share"] = s_alias
    if q.share and not share_ok:
        raise CompileError("share of total needs an additive metric (a SUM or COUNT)")

    where: list[str] = []
    if cmp_kind and grain and tr and tr.start:
        where.append(f"b.t_key >= {key_of_date(tr.start, grain)}")
    for h in q.having:
        m = model.metric(h.metric)
        if m is None or m.name not in metric_value_sql:
            raise CompileError(f"having uses a metric not selected: {h.metric}")
        sql_op = "<>" if h.op == "!=" else h.op
        where.append(f"{metric_value_sql[m.name]} {sql_op} {_lit(h.value)}")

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
        if grain:
            order.append(f"{_q(order_alias['time'])} ASC")
        elif dims:
            order.append(f"{_q(next(c.alias for c in out if c.kind == 'metric'))} DESC")

    sql = "WITH " + ", ".join(ctes) + " SELECT " + ", ".join(select) + " FROM " + from_sql
    if where:
        sql += " WHERE " + " AND ".join(where)
    if order:
        sql += " ORDER BY " + ", ".join(order)
    if q.limit:
        sql += f" LIMIT {q.limit}"
    try:
        tree = sqlglot.parse_one(sql, read="mysql")
    except sqlglot.errors.ParseError as e:  # pragma: no cover
        raise CompileError(f"compiled SQL does not parse: {e}") from e
    return CompiledQuery(sql=tree.sql(dialect=model.domain.dialect, pretty=True),
                         base_table=next(iter(groups)), columns=out)
