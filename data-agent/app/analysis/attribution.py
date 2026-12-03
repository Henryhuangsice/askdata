"""Change attribution / driver analysis (异动归因).

"Why did the NPL ratio rise?" → compare a current period with a baseline, break the change down by
every suitable dimension, and rank the members that explain it.

- Additive metric V = Σ v_i:   contribution_i = Δv_i  (sums exactly to ΔV)
- Ratio metric R = N / D (parsed from the governed formula `N / NULLIF(D, 0)`), shift-share split:
      rate effect_i = w_i¹ · (r_i¹ − r_i⁰)
      mix effect_i  = (w_i¹ − w_i⁰) · (r_i⁰ − R⁰)          with w_i = d_i / D, r_i = n_i / d_i
  rate + mix sums exactly to ΔR, so "member X explains 62% of the rise" is well defined.
- Dimensions are ranked by how much of the change their single largest member explains, which surfaces
  concentrated drivers (one branch, one industry) instead of diffuse ones.

All queries are compiled by the semantic layer and pass through the SQL guard (incl. row-level security).
"""
from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable, Literal

import sqlglot
from pydantic import BaseModel, Field
from sqlglot import exp

from app.semantic.advanced import _comparison_range
from app.semantic.compiler import CompileError, Filter, SemanticQuery, TimeRange, compile_query
from app.semantic.model import Column, Metric, SemanticModel, Table

MAX_DIMENSIONS = 8
MAX_MEMBERS = 30
TOP_DIMENSIONS = 3
TOP_MEMBERS = 3


class AttributionPlan(BaseModel):
    metric: str
    current: TimeRange | None = None
    baseline: TimeRange | None = None
    comparison: Literal["pop", "yoy"] = "pop"
    filters: list[Filter] = Field(default_factory=list)
    dimensions: list[str] = Field(default_factory=list)


@dataclass
class Member:
    value: Any
    base: float | None
    cur: float | None
    contribution: float
    rate_effect: float = 0.0
    mix_effect: float = 0.0


@dataclass
class DimensionResult:
    field: str
    label: str
    score: float
    members: list[Member]


@dataclass
class AttributionResult:
    metric: Metric
    kind: str  # additive | ratio | other
    current: TimeRange
    baseline: TimeRange
    base_total: float | None
    cur_total: float | None
    dimensions: list[DimensionResult] = field(default_factory=list)
    sqls: list[str] = field(default_factory=list)

    @property
    def change(self) -> float | None:
        if self.base_total is None or self.cur_total is None:
            return None
        return self.cur_total - self.base_total


# ---------------------------------------------------------------------------- metric decomposition
def decompose(metric: Metric) -> tuple[str, str] | None:
    """`N / NULLIF(D, 0)` or `N / D` with aggregate N and D → (N, D) SQL. 比率指标拆成分子分母。"""
    try:
        root = sqlglot.parse_one(metric.expression, read="mysql")
    except sqlglot.errors.ParseError:
        return None
    if not isinstance(root, exp.Div):
        return None
    num, den = root.this, root.expression
    if isinstance(den, exp.Nullif):
        den = den.this
    if not (num.find(exp.AggFunc) and den.find(exp.AggFunc)):
        return None
    return num.sql("mysql"), den.sql("mysql")


def metric_kind(metric: Metric) -> str:
    if decompose(metric):
        return "ratio"
    try:
        root = sqlglot.parse_one(metric.expression, read="mysql")
    except sqlglot.errors.ParseError:
        return "other"
    return "additive" if isinstance(root, (exp.Sum, exp.Count)) else "other"


_component_cache: dict[tuple[int, str], SemanticModel] = {}


def with_components(model: SemanticModel, metric: Metric) -> SemanticModel:
    """A copy of the model with hidden numerator/denominator metrics `<name>__num` / `<name>__den`."""
    key = (id(model), metric.name)
    if key not in _component_cache:
        num, den = decompose(metric)
        base = metric.model_dump()
        extra = [{**base, "name": f"{metric.name}__num", "expression": num},
                 {**base, "name": f"{metric.name}__den", "expression": den}]
        data = model.model_dump()
        data["metrics"] = data["metrics"] + extra
        _component_cache[key] = SemanticModel.model_validate(data)
    return _component_cache[key]


# ---------------------------------------------------------------------------- dimensions & periods
def candidate_dimensions(model: SemanticModel, metric: Metric, values: dict[str, list], lang: str,
                         filters: list[Filter], requested: list[str]) -> list[tuple[Table, Column]]:
    if requested:
        out = [model.resolve_column(r) for r in requested]
        return [h for h in out if h and not h[1].sensitive][:MAX_DIMENSIONS]
    fixed = {f.field.split(".")[-1] for f in filters if f.op == "="}
    in_formula = {c.split(".")[-1] for c in model.metric_columns(metric.name)}
    out = []
    for t, c in model.iter_columns():
        base_name = c.name[:-3] if c.name.endswith("_en") else c.name
        if c.role != "dimension" or not c.sync_values or {c.name, base_name} & (in_formula | fixed):
            continue  # a column used inside the metric formula explains it tautologically
        twin_en = t.column(c.name + "_en")
        if lang == "en" and twin_en is not None:
            continue  # use the English twin instead
        if lang == "zh" and c.name.endswith("_en") and t.column(c.name[:-3]) is not None:
            continue  # use the Chinese original instead
        n = len(values.get(f"{t.name}.{c.name}", []))
        if not 2 <= n <= MAX_MEMBERS:
            continue
        try:
            model.join_path(metric.table, {t.name})
        except ValueError:
            continue
        out.append((t, c))
    return out[:MAX_DIMENSIONS]


def _to_date(v: Any, fmt: str | None) -> dt.date | None:
    if v is None:
        return None
    if fmt == "yyyymmdd_int":
        s = str(int(v))
        return dt.date(int(s[:4]), int(s[4:6]), int(s[6:8]))
    return dt.date.fromisoformat(str(v)[:10])


async def resolve_periods(plan: AttributionPlan, model: SemanticModel, metric: Metric,
                          execute: Callable[[str], Awaitable[tuple[list, list]]]) -> tuple[TimeRange, TimeRange]:
    current = plan.current
    if current is None or current.start is None or current.end is None:
        t, c = model.time_column_of(metric)
        _, rows = await execute(f"SELECT MAX({t.name}.{c.name}) FROM {t.name}")
        last = _to_date(rows[0][0] if rows else None, c.time_format)
        if last is None:
            raise CompileError("no data to attribute")
        current = TimeRange(start=last.replace(day=1), end=last + dt.timedelta(days=1))
    baseline = plan.baseline or _comparison_range(current, plan.comparison)
    return current, baseline


# ---------------------------------------------------------------------------- analysis
def _f(v: Any) -> float | None:
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else None


async def attribute(model: SemanticModel, plan: AttributionPlan, values: dict[str, list], lang: str,
                    run_sql: Callable[[str], Awaitable[tuple[list, list]]],
                    execute_raw: Callable[[str], Awaitable[tuple[list, list]]],
                    allow_sensitive: bool = False) -> AttributionResult:
    """`run_sql` must guard + execute (used for every analytic query); `execute_raw` reads MAX(date)."""
    metric = model.metric(plan.metric)
    if metric is None:
        raise CompileError(f"unknown metric {plan.metric!r}")
    kind = metric_kind(metric)
    current, baseline = await resolve_periods(plan, model, metric, execute_raw)
    m2 = with_components(model, metric) if kind == "ratio" else model
    names = [f"{metric.name}__num", f"{metric.name}__den"] if kind == "ratio" else [metric.name]
    result = AttributionResult(metric, kind, current, baseline, None, None)

    async def query(dims: list[str], tr: TimeRange) -> dict[Any, list[float | None]]:
        q = SemanticQuery(metrics=names, dimensions=dims, time_range=tr, filters=plan.filters)
        sql = compile_query(m2, q, lang, allow_sensitive=allow_sensitive).sql
        result.sqls.append(sql)
        _, rows = await run_sql(sql)
        k = len(dims)
        return {tuple(r[:k]) if k else (): [_f(x) for x in r[k:]] for r in rows}

    def value(parts: list[float | None] | None) -> float | None:
        if not parts:
            return None
        if kind == "ratio":
            n, d = parts
            return n / d if n is not None and d else None
        return parts[0]

    base_tot, cur_tot = await query([], baseline), await query([], current)
    result.base_total, result.cur_total = value(base_tot.get(())), value(cur_tot.get(()))
    delta = result.change
    if delta is None or abs(delta) < 1e-12:
        return result
    N0, D0 = (base_tot.get(()) or [None, None]) if kind == "ratio" else (None, None)
    N1, D1 = (cur_tot.get(()) or [None, None]) if kind == "ratio" else (None, None)
    R0 = result.base_total

    for t, c in candidate_dimensions(model, metric, values, lang, plan.filters, plan.dimensions):
        ref = f"{t.name}.{c.name}"
        b, cu = await query([ref], baseline), await query([ref], current)
        members = []
        for key in set(b) | set(cu):
            pb, pc = b.get(key), cu.get(key)
            if kind == "ratio":
                n0, d0 = pb or (0.0, 0.0)
                n1, d1 = pc or (0.0, 0.0)
                n0, d0, n1, d1 = n0 or 0.0, d0 or 0.0, n1 or 0.0, d1 or 0.0
                w0, w1 = (d0 / D0 if D0 else 0.0), (d1 / D1 if D1 else 0.0)
                r0 = n0 / d0 if d0 else R0
                r1 = n1 / d1 if d1 else r0
                rate, mix = w1 * (r1 - r0), (w1 - w0) * (r0 - R0)
                members.append(Member(key[0], n0 / d0 if d0 else None, n1 / d1 if d1 else None,
                                      rate + mix, rate, mix))
            else:
                v0, v1 = value(pb) or 0.0, value(pc) or 0.0
                members.append(Member(key[0], value(pb), value(pc), v1 - v0))
        if kind == "other":
            for mbr in members:  # not decomposable: rank by change, no share of total
                mbr.contribution = (mbr.cur or 0) - (mbr.base or 0)
        members.sort(key=lambda m: -(m.contribution / delta))
        score = members[0].contribution / delta if members and kind != "other" else 0.0
        twin_base = t.column(c.name[:-3]) if c.name.endswith("_en") else None
        label = (twin_base or c).display(lang)  # "Branch", not "Branch (EN)"
        result.dimensions.append(DimensionResult(ref, label, score, members))
    result.dimensions.sort(key=lambda d: -d.score)
    # Prefer diverse explanations: one dimension per table first (branch / city / region of the same
    # dimension table tell the same story), the rest after. 同一维表只取一个维度优先展示，避免重复。
    seen, first, rest = set(), [], []
    for d in result.dimensions:
        table = d.field.split(".")[0]
        (rest if table in seen else first).append(d)
        seen.add(table)
    result.dimensions = first + rest
    return result


# ---------------------------------------------------------------------------- presentation
LABELS = {
    "driver": {"zh": "驱动因素", "en": "Driver"},
    "base": {"zh": "基期", "en": "Baseline"},
    "cur": {"zh": "本期", "en": "Current"},
    "contribution": {"zh": "贡献", "en": "Contribution"},
    "share": {"zh": "贡献占比", "en": "Share of Change"},
}


def _period(tr: TimeRange) -> str:
    end = tr.end - dt.timedelta(days=1)
    if tr.start.day == 1 and tr.end.day == 1:
        months = (tr.end.year - tr.start.year) * 12 + tr.end.month - tr.start.month
        if months == 1:
            return tr.start.strftime("%Y-%m")
        if months == 12 and tr.start.month == 1:
            return str(tr.start.year)
    return f"{tr.start.isoformat()}~{end.isoformat()}"


def present(res: AttributionResult, lang: str) -> dict:
    m = res.metric
    fmt = m.format
    change_fmt = fmt
    cols = [LABELS["driver"][lang], LABELS["base"][lang], LABELS["cur"][lang], LABELS["contribution"][lang],
            LABELS["share"][lang]]
    out_cols = [{"alias": cols[0], "kind": "dimension", "ref": "driver", "format": None},
                {"alias": cols[1], "kind": "metric", "ref": f"{m.name}:base", "format": fmt},
                {"alias": cols[2], "kind": "metric", "ref": f"{m.name}:cur", "format": fmt},
                {"alias": cols[3], "kind": "metric", "ref": f"{m.name}:contribution", "format": change_fmt},
                {"alias": cols[4], "kind": "metric", "ref": f"{m.name}:share", "format": "percent"}]
    rows = []
    delta = res.change
    for d in res.dimensions[:TOP_DIMENSIONS]:
        for mb in d.members[:TOP_MEMBERS]:
            if delta and mb.contribution / delta <= 0:
                continue
            rows.append([f"{d.label}·{mb.value}", mb.base, mb.cur, mb.contribution,
                         mb.contribution / delta if delta and res.kind != "other" else None])
    period = f"{_period(res.baseline)} → {_period(res.current)}"
    if lang == "zh":
        headline = f"归因：{m.display(lang)} {period}"
        dims = "、".join(d.label for d in res.dimensions[:TOP_DIMENSIONS])
        explanation = f"{headline}；拆解维度：{dims or '无可用维度'}；方法：{'比率拆分（费率效应+结构效应）' if res.kind == 'ratio' else '增量贡献'}"
    else:
        headline = f"Attribution: {m.display(lang)} {period}"
        dims = ", ".join(d.label for d in res.dimensions[:TOP_DIMENSIONS])
        explanation = (f"{headline}; dimensions: {dims or 'none suitable'}; method: "
                       f"{'ratio shift-share (rate + mix effects)' if res.kind == 'ratio' else 'incremental contribution'}")
    facts = {
        "metric": m.display(lang), "baseline_period": _period(res.baseline), "current_period": _period(res.current),
        "baseline": res.base_total, "current": res.cur_total, "change": delta, "format": fmt,
        "top_drivers": [{"dimension": d.label, "member": str(mb.value), "contribution": mb.contribution,
                         "share_of_change": (mb.contribution / delta) if delta and res.kind != "other" else None,
                         "rate_effect": mb.rate_effect, "mix_effect": mb.mix_effect,
                         "baseline": mb.base, "current": mb.cur}
                        for d in res.dimensions[:TOP_DIMENSIONS] for mb in d.members[:TOP_MEMBERS]
                        if delta and mb.contribution / delta > 0],
    }
    chart = {"type": "bar", "x": cols[0], "y": [cols[3]], "series": None, "horizontal": True,
             "formats": {c["alias"]: c["format"] for c in out_cols if c["format"]}}
    return {"columns": cols, "rows": rows, "output_columns": out_cols, "chart": chart,
            "explanation": explanation, "facts": facts}
