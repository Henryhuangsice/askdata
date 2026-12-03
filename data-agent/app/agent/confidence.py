"""Answer confidence (回答置信度).

The score is built from observable signals, not from the LLM's opinion of itself:
- grounding: how much of the plan had to be corrected to match the question (repair notes and their codes),
- route: governed semantic compilation vs. free-form SQL written by the LLM, and SQL self-corrections,
- agreement: whether independent planning samples agree (optional self-consistency),
- result sanity: empty results, metric columns that are entirely null.

Levels use per-domain thresholds (stricter for healthcare and finance):
  high   → answer directly
  medium → answer, marked "please confirm" with the interpretation and an edit button
  low    → do not show numbers; say it cannot be determined, offer interpretations, escalate to an analyst
"""
from __future__ import annotations

from dataclasses import dataclass, field

PENALTIES = {
    "metrics_replaced": (0.30, {"zh": "大模型选的指标与问题不符，已按问题原文更换", "en": "the model's metric did not match the question and was replaced"}),
    "metrics_dropped": (0.10, {"zh": "去掉了问题未提及的指标", "en": "metrics the question did not mention were removed"}),
    "dims_dropped": (0.08, {"zh": "去掉了问题未要求的分组", "en": "groupings the question did not ask for were removed"}),
    "dims_added": (0.05, {"zh": "按问题补充了分组维度", "en": "a grouping named in the question was added"}),
    "missing_breakdown": (0.45, {"zh": "问题像是要求拆分，但无法确定按哪个维度", "en": "the question seems to ask for a breakdown, but by what is unclear"}),
    "filter_dropped": (0.05, {"zh": "去掉了问题未提及的筛选取值", "en": "filter values not in the question were removed"}),
    "value_linked": (0.10, {"zh": "筛选取值是按数据近似匹配的", "en": "a filter value was matched approximately"}),
    "followup_inherit": (0.05, {"zh": "追问沿用了上一轮的分组", "en": "the follow-up reused the previous grouping"}),
}
CAPS = {"dims_dropped": 0.16, "filter_dropped": 0.15}


@dataclass
class Assessment:
    score: float
    level: str
    reasons: list[dict[str, str]] = field(default_factory=list)

    def to_event(self) -> dict:
        return {"type": "confidence", "level": self.level, "score": round(self.score, 2), "reasons": self.reasons}


def assess(*, repairs: list[dict], sql_source: str | None, corrections: int, columns: list[str], rows: list[list],
           output_columns: list[dict], thresholds: tuple[float, float], plan_locked: bool = False,
           samples_disagree: bool = False) -> Assessment:
    if plan_locked:  # the user (or an analyst) specified the plan explicitly
        return Assessment(1.0, "high")
    score, reasons = 1.0, []
    used: dict[str, float] = {}
    for r in repairs or []:
        code = r.get("code")
        if code not in PENALTIES:
            continue
        pen, why = PENALTIES[code]
        cap = CAPS.get(code, pen)
        take = min(pen, cap - used.get(code, 0.0))
        if take <= 0:
            continue
        used[code] = used.get(code, 0.0) + take
        score -= take
        if why not in reasons:
            reasons.append(why)
    if sql_source == "llm":
        score -= 0.25
        reasons.append({"zh": "该问题未能用治理过的指标表达，SQL 由大模型编写", "en": "the SQL was written by the LLM, not compiled from governed metrics"})
    if corrections:
        score -= 0.10 * corrections
        reasons.append({"zh": f"SQL 经过 {corrections} 次自动修正", "en": f"the SQL needed {corrections} automatic correction(s)"})
    if samples_disagree:
        score -= 0.30
        reasons.append({"zh": "多次独立规划的理解不一致", "en": "independent planning attempts disagreed"})
    if not rows:
        score -= 0.30
        reasons.append({"zh": "查询结果为空", "en": "the query returned no rows"})
    else:
        metric_idx = [i for i, c in enumerate(output_columns or []) if c.get("kind") == "metric"
                      and ":" not in str(c.get("ref", ""))]
        if metric_idx and all(all(r[i] is None for r in rows) for i in metric_idx if i < len(columns)):
            score -= 0.30
            reasons.append({"zh": "指标结果全部为空值", "en": "all metric values are empty"})
    score = max(0.0, min(1.0, score))
    high, medium = thresholds
    level = "high" if score >= high else ("medium" if score >= medium else "low")
    return Assessment(score, level, reasons)


def plan_signature(plan: dict | None) -> tuple:
    """What two plans must share to count as the same interpretation."""
    if not plan:
        return ()
    tr = plan.get("time_range") or {}
    return (tuple(sorted(plan.get("metrics") or [])),
            tuple(sorted(str(d).removesuffix("_en") for d in plan.get("dimensions") or [])),
            (tr.get("start"), tr.get("end")), plan.get("time_grain"),
            tuple(sorted((str(f.get("field")).removesuffix("_en"), f.get("op")) for f in plan.get("filters") or [])),
            plan.get("comparison"), bool(plan.get("share")))
