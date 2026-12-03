"""Explain a semantic query in plain Chinese and English (查询口径说明).

The explanation is generated deterministically from the plan, never by the LLM, so what the user
reads is exactly what was computed.
"""
from __future__ import annotations

import datetime as dt
from typing import Any

from app.semantic.compiler import GRAIN_LABEL, SemanticQuery
from app.semantic.model import SemanticModel

OPS = {
    "=": {"zh": "=", "en": "="}, "!=": {"zh": "≠", "en": "≠"}, ">": {"zh": ">", "en": ">"},
    ">=": {"zh": "≥", "en": "≥"}, "<": {"zh": "<", "en": "<"}, "<=": {"zh": "≤", "en": "≤"},
    "in": {"zh": "属于", "en": "in"}, "not_in": {"zh": "不属于", "en": "not in"},
    "contains": {"zh": "包含", "en": "contains"}, "between": {"zh": "介于", "en": "between"},
    "is_null": {"zh": "为空", "en": "is empty"}, "not_null": {"zh": "不为空", "en": "is not empty"},
}
COMPARISON = {"yoy": {"zh": "同比（对比去年同期）", "en": "year over year"},
              "pop": {"zh": "环比（对比上一期）", "en": "period over period"}}
SEP = {"zh": "；", "en": "; "}


def _field_label(model: SemanticModel, ref: str, lang: str) -> str:
    hit = model.resolve_column(ref)
    return hit[1].display(lang) if hit else ref


def _metric_label(model: SemanticModel, name: str, lang: str) -> str:
    m = model.metric(name)
    return m.display(lang) if m else name


def _value(v: Any, lang: str) -> str:
    if isinstance(v, list):
        return ("、" if lang == "zh" else ", ").join(str(x) for x in v)
    return str(v)


def explain(model: SemanticModel, q: SemanticQuery, lang: str) -> str:
    parts = []
    metrics = ("、" if lang == "zh" else ", ").join(_metric_label(model, m, lang) for m in q.metrics)
    parts.append(("指标：" if lang == "zh" else "Metrics: ") + metrics)
    if q.dimensions:
        dims = ("、" if lang == "zh" else ", ").join(_field_label(model, d, lang) for d in q.dimensions)
        parts.append(("按 " if lang == "zh" else "by ") + dims)
    if q.time_range and (q.time_range.start or q.time_range.end):
        start = q.time_range.start.isoformat() if q.time_range.start else ("最早" if lang == "zh" else "earliest")
        end = ((q.time_range.end - dt.timedelta(days=1)).isoformat() if q.time_range.end
               else ("最新" if lang == "zh" else "latest"))
        parts.append(f"时间：{start} 至 {end}" if lang == "zh" else f"time: {start} to {end}")
    else:
        snapshot = any(m and m.additivity == "semi_additive_last" for m in (model.metric(x) for x in q.metrics))
        if snapshot and not q.time_grain:
            parts.append("时间：最新时点" if lang == "zh" else "time: latest snapshot")
        else:
            parts.append("时间：全部数据" if lang == "zh" else "time: all data")
    if q.time_grain:
        parts.append(("粒度：" if lang == "zh" else "grain: ") + GRAIN_LABEL[q.time_grain][lang])
    for f in q.filters:
        op = OPS.get(f.op, {"zh": f.op, "en": f.op})[lang]
        val = "" if f.op in ("is_null", "not_null") else " " + _value(f.value, lang)
        parts.append(("筛选：" if lang == "zh" else "filter: ") + f"{_field_label(model, f.field, lang)} {op}{val}")
    for h in q.having:
        parts.append(("条件：" if lang == "zh" else "where ") +
                     f"{_metric_label(model, h.metric, lang)} {OPS[h.op][lang]} {h.value:g}")
    comparison = getattr(q, "comparison", None)
    if comparison:
        parts.append(COMPARISON[comparison][lang])
    if getattr(q, "share", False):
        parts.append("显示占比" if lang == "zh" else "with share of total")
    if q.order_by:
        o = q.order_by[0]
        label = (_metric_label(model, o.field, lang) if model.metric(o.field)
                 else (GRAIN_LABEL.get(q.time_grain or "", {}).get(lang, o.field) if o.field == "time"
                       else _field_label(model, o.field, lang)))
        d = {"desc": {"zh": "降序", "en": "descending"}, "asc": {"zh": "升序", "en": "ascending"}}[o.direction][lang]
        parts.append(("排序：" if lang == "zh" else "sorted by ") + f"{label} {d}")
    if q.limit:
        parts.append(f"取前 {q.limit} 条" if lang == "zh" else f"top {q.limit}")
    return SEP[lang].join(parts)


def explain_both(model: SemanticModel, q: SemanticQuery) -> dict[str, str]:
    return {"zh": explain(model, q, "zh"), "en": explain(model, q, "en")}


def catalog(model: SemanticModel, values: dict[str, list]) -> dict:
    """Everything the plan editor needs: metrics, fields reachable per fact table, value suggestions."""
    fields = []
    for t, c in model.iter_columns():
        if c.role in ("primary_key", "foreign_key") and not c.sync_values:
            continue
        if c.role == "measure":
            continue
        fields.append({"field": f"{t.name}.{c.name}", "label": c.label.model_dump(), "role": c.role,
                       "table": t.name, "table_label": t.label.model_dump(),
                       "values": [str(v) for v in values.get(f"{t.name}.{c.name}", [])[:200]]})
    reachable = {}
    for t in model.tables:
        if t.role != "fact":
            continue
        ok = [t.name]
        for other in model.tables:
            if other.name == t.name:
                continue
            try:
                model.join_path(t.name, {other.name})
                ok.append(other.name)
            except ValueError:
                pass
        reachable[t.name] = ok
    return {
        "metrics": [{"name": m.name, "label": m.label.model_dump(), "table": m.table, "format": m.format,
                     "additivity": m.additivity} for m in model.metrics],
        "fields": fields,
        "reachable": reachable,
        "grains": [{"name": g, "label": lab} for g, lab in GRAIN_LABEL.items()],
    }
