"""The eval runner itself: multi-turn replay, refusal scoring and failure classification."""
import asyncio
import datetime as dt
import json
from dataclasses import replace
from pathlib import Path

import pytest
import yaml
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage
from langchain_core.outputs import ChatGeneration, ChatResult

from app.conf.app_config import AgentConfig
from app.core.registry import build_runtime
from app.eval.analysis import classify
from app.eval.datasets import domain_duckdb
from app.eval.runner import run_case
from app.warehouse.executor import DuckDBWarehouse

ROOT = Path(__file__).parents[1]


class OracleLLM(BaseChatModel):
    """Answers like a perfect model: gold plans for known questions, refuses unanswerable ones."""
    plans: dict = {}
    refuse: set = set()
    wrong: dict = {}

    @property
    def _llm_type(self):
        return "oracle"

    def _generate(self, messages, stop=None, run_manager=None, **kw):
        p = messages[-1].content
        if "question-understanding" in p:
            q = p.split("Current user message", 1)[1].split("\n", 1)[1].split("\n\nTasks")[0].strip()
            out = {"intent": "out_of_scope" if q in self.refuse else "data_query", "standalone_query": q,
                   "keywords_zh": [], "keywords_en": [], "reply": "no such data"}
        elif "governed semantic layer" in p:
            q = p.split("\nQuestion: ", 1)[1].split("\n")[0].strip()
            plan = self.wrong.get(q) or self.plans.get(q)
            out = {"mode": "semantic", "query": plan} if plan else {"mode": "sql", "reason": "-"}
        else:
            return ChatResult(generations=[ChatGeneration(message=AIMessage(content="SELECT 1 AS x"))])
        return ChatResult(generations=[ChatGeneration(message=AIMessage(content=json.dumps(out, ensure_ascii=False)))])


@pytest.mark.parametrize("domain", ["ecommerce", "medical", "finance"])
def test_oracle_scores_100_percent(models, domain):
    spec = yaml.safe_load((ROOT / "domains" / domain / "eval.yaml").read_text(encoding="utf-8"))
    llm = OracleLLM()
    for c in spec["cases"]:
        for lang in ("zh", "en"):
            if c.get("gold_plan"):
                llm.plans[c["question"][lang]] = c["gold_plan"]
            if c.get("expect") == "refuse":
                llm.refuse.add(c["question"][lang])

    async def go():
        rt = await build_runtime(models[domain], [], DuckDBWarehouse(domain_duckdb(domain)))
        settings = replace(AgentConfig(), summarize=False)
        today = dt.date.fromisoformat(str(spec["today"]))
        return [await run_case(rt, llm, settings, c, lang, today) for c in spec["cases"] for lang in ("zh", "en")]

    records = asyncio.run(go())
    failed = [(r["id"], r["lang"], r["reason"]) for r in records if not r["ok"]]
    assert not failed, failed
    assert any(r["expect"] == "refuse" for r in records)


def test_classify_categories():
    gold = {"metrics": ["gmv"], "dimensions": ["dim_region.region_name"],
            "time_range": {"start": "2025-01-01", "end": "2025-04-01"}}
    case = {"gold_plan": gold}

    def rec(plan, **kw):
        return {"plan": {"mode": "semantic", "query": plan}, "path": "semantic", "outcome": "result", **kw}

    assert classify(rec({**gold, "metrics": ["aov"]}), case) == "wrong_metric"
    assert classify(rec({**gold, "dimensions": ["dim_region.province"]}), case) == "wrong_dimension"
    assert classify(rec({**gold, "dimensions": ["dim_region.region_name_en"]}), case) == "other"
    assert classify(rec({**gold, "time_range": None}), case) == "wrong_time"
    assert classify(rec({**gold, "filters": [{"field": "dim_region.region_name", "op": "=", "value": "x"}]}),
                    case) == "wrong_filter"
    assert classify({"plan": {"mode": "sql"}, "path": "llm", "outcome": "result"}, case) == "unnecessary_fallback"
    assert classify({"outcome": "out_of_scope"}, case) == "wrong_refusal"
    assert classify({"outcome": "result"}, {"expect": "refuse"}) == "should_refuse"
    assert classify({"outcome": "error", "error_code": "sensitive_column"}, case) == "guard_blocked"
