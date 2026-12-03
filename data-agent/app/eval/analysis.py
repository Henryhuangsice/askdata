"""Error analysis for evaluation failures (失败归因).

Each failed case is put into one category by comparing what the agent did with the gold plan:
retrieval/planning (metric, dimension, filter, time, ranking), routing (should have refused / refused
wrongly / unnecessary SQL fallback) or execution (guard block, SQL error, LLM error).
"""
from __future__ import annotations

from typing import Any

CATEGORIES = {
    "should_refuse": {"zh": "应拒答却给出结果", "en": "answered an unanswerable question"},
    "wrong_refusal": {"zh": "误拒答/误澄清", "en": "refused or asked to clarify wrongly"},
    "abstained": {"zh": "低置信度未作答（已转人工）", "en": "abstained on low confidence (escalated)"},
    "unnecessary_fallback": {"zh": "本可用语义层却走了LLM写SQL", "en": "fell back to LLM SQL although expressible"},
    "wrong_metric": {"zh": "指标选错", "en": "wrong metric"},
    "wrong_dimension": {"zh": "维度/分组错", "en": "wrong dimension"},
    "wrong_filter": {"zh": "过滤条件或取值错", "en": "wrong filter or value"},
    "wrong_time": {"zh": "时间范围/粒度错", "en": "wrong time range or grain"},
    "wrong_ranking": {"zh": "排序/TopN错", "en": "wrong ordering or limit"},
    "guard_blocked": {"zh": "被安全网关拦截", "en": "blocked by the SQL guard"},
    "sql_error": {"zh": "SQL执行/校验失败", "en": "SQL failed validation or execution"},
    "llm_error": {"zh": "大模型调用失败", "en": "LLM call failed"},
    "other": {"zh": "其他（计划一致但结果不同）", "en": "other (plan matches, result differs)"},
}


def _norm_field(f: str) -> str:
    f = str(f or "")
    if "." in f:
        f = f.split(".", 1)[1]
    return f[:-3] if f.endswith("_en") else f


def _time(plan: dict) -> tuple:
    tr = plan.get("time_range") or {}
    return (str(tr.get("start") or ""), str(tr.get("end") or ""), plan.get("time_grain") or "")


def classify(record: dict[str, Any], case: dict[str, Any]) -> str:
    expect = case.get("expect", "answer")
    if expect == "refuse":
        return "should_refuse"
    if record.get("outcome") == "abstain":
        return "abstained"
    if record.get("outcome") in ("clarify", "out_of_scope", "chitchat"):
        return "wrong_refusal"
    code = record.get("error_code")
    if code in ("sensitive_column", "table_not_allowed", "forbidden_function", "not_select", "multi_statement"):
        return "guard_blocked"
    if code == "llm_error":
        return "llm_error"
    gold = case.get("gold_plan")
    plan = (record.get("plan") or {}).get("query") if (record.get("plan") or {}).get("mode") == "semantic" else None
    if gold and record.get("path") == "llm" and plan is None:
        return "unnecessary_fallback" if not code else "sql_error"
    if code:
        return "sql_error"
    if gold and plan:
        if set(gold.get("metrics", [])) != set(plan.get("metrics", [])):
            return "wrong_metric"
        if {_norm_field(d) for d in gold.get("dimensions", [])} != {_norm_field(d) for d in plan.get("dimensions", [])}:
            return "wrong_dimension"
        if _time(gold) != _time(plan):
            return "wrong_time"
        gf = {(_norm_field(f["field"]), f.get("op", "=")) for f in gold.get("filters", [])}
        pf = {(_norm_field(f["field"]), f.get("op", "=")) for f in plan.get("filters", [])}
        if gf != pf:
            return "wrong_filter"
        if (gold.get("limit"), bool(gold.get("order_by"))) != (plan.get("limit"), bool(plan.get("order_by"))):
            return "wrong_ranking"
        if any(str(a.get("value")) != str(b.get("value")) for a, b in zip(
                sorted(gold.get("filters", []), key=lambda f: f["field"]),
                sorted(plan.get("filters", []), key=lambda f: f["field"]))):
            return "wrong_filter"
    return "other"
