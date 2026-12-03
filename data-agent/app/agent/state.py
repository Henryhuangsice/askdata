"""Agent state (智能体状态)."""
from typing import Any, TypedDict


class DataAgentState(TypedDict, total=False):
    query: str
    history: list[dict]  # [{"role": "user"|"assistant", "content": str}]
    lang: str  # zh | en, detected from the question
    intent: str  # data_query | clarify | chitchat | out_of_scope
    standalone_query: str
    keywords: list[str]
    reply: str

    retrieval: dict[str, Any]
    context: dict[str, Any]

    plan: dict | None
    plan_note: str
    plan_locked: bool  # plan supplied/edited by the user
    sql: str
    sql_source: str  # semantic | llm
    output_columns: list[dict]
    hidden_metrics: list[str]  # helper metrics for privacy checks, removed before display
    error: str | None
    error_code: str | None
    attempts: int
    max_attempts: int

    columns: list[str]
    rows: list[list]
    answer: str
    chart: dict
    attribution: dict | None  # driver-analysis plan
    chart_override: dict | None
    facts: str  # computed findings passed to the answer
    repairs: list[dict]  # deterministic plan corrections (with codes) for confidence scoring
    plan_samples: list[dict]  # extra independent planning samples (self-consistency)
    samples_disagree: bool
    alt_plans: list[dict]  # alternative interpretations offered when unsure
    confidence: dict
