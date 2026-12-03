"""End-to-end agent flow with a scripted LLM, the lexical retriever and DuckDB (no network, no Docker)."""
import asyncio
import datetime as dt
import json

import pytest
from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
from langchain_core.messages import AIMessage

from app.agent.context import DataAgentContext
from app.agent.graph import graph
from app.conf.app_config import AgentConfig
from app.core.registry import build_runtime
from app.eval.datasets import domain_duckdb
from app.warehouse.executor import DuckDBWarehouse


def run(models, domain, query, replies, role=None, attributes=None, history=None, plan=None):
    async def go():
        model = models[domain]
        rt = await build_runtime(model, [], DuckDBWarehouse(domain_duckdb(domain)))
        llm = GenericFakeChatModel(messages=iter([AIMessage(content=r) for r in replies]))
        ctx = DataAgentContext(runtime=rt, llm=llm, settings=AgentConfig(), role=model.role(role),
                               attributes=attributes or {}, today=dt.date(2026, 12, 3))
        events = []
        state = {"query": query, "history": history or [], **({"plan": plan} if plan else {})}
        async for ev in graph.astream(state, context=ctx, stream_mode="custom"):
            events.append(ev)
        return events
    return asyncio.run(go())


def by_type(events, t):
    return [e for e in events if e["type"] == t]


def understand(standalone, zh=(), en=(), intent="data_query", reply=""):
    return json.dumps({"intent": intent, "standalone_query": standalone, "keywords_zh": list(zh),
                       "keywords_en": list(en), "reply": reply}, ensure_ascii=False)


def test_semantic_path_english(models):
    events = run(models, "ecommerce", "GMV by region in Q1 2025", [
        understand("GMV by region in Q1 2025", ["成交总额", "大区"], ["GMV", "region"]),
        json.dumps({"mode": "semantic", "query": {"metrics": ["gmv"], "dimensions": ["dim_region.region_name"],
                                                  "time_range": {"start": "2025-01-01", "end": "2025-04-01"}}}),
        "East China leads with 107,373 CNY.",
    ])
    sql = by_type(events, "sql")[0]
    assert sql["source"] == "semantic"
    result = by_type(events, "result")[0]
    assert result["columns"] == ["Region", "GMV"] and len(result["rows"]) == 5
    assert by_type(events, "chart")[0]["spec"]["type"] == "bar"
    assert by_type(events, "answer")[0]["content"].startswith("East China")


def test_chinese_columns_and_rls(models):
    events = run(models, "finance", "各分行最新的贷款余额", [
        understand("各分行最新的贷款余额", ["分行", "贷款余额"], ["branch", "loan balance"]),
        json.dumps({"mode": "semantic", "query": {"metrics": ["loan_balance"], "dimensions": ["dim_branch.branch_name"]}}),
        "南京分行最新贷款余额约8.4亿元。",
    ], role="branch_manager", attributes={"branch_id": "B03"})
    result = by_type(events, "result")[0]
    assert result["columns"] == ["分行名称", "贷款余额"]
    assert [r[0] for r in result["rows"]] == ["南京分行"]  # row-level security


def test_fallback_to_llm_sql_and_self_correction(models):
    bad = "SELECT department_nam FROM dim_department"
    good = "SELECT department_name AS `科室`, bed_count AS `床位数` FROM dim_department ORDER BY bed_count DESC LIMIT 3"
    events = run(models, "medical", "床位数最多的3个科室", [
        understand("床位数最多的3个科室", ["床位数", "科室"], ["beds", "department"]),
        json.dumps({"mode": "sql", "reason": "bed_count is an attribute, not a metric"}),
        bad, good, "心血管内科床位最多。",
    ])
    steps = [(e["step"], e["status"]) for e in by_type(events, "progress")]
    assert ("guard", "error") in steps and ("correct_sql", "success") in steps
    assert by_type(events, "sql")[-1]["source"] == "llm"
    assert by_type(events, "result")[0]["rows"][0][0] == "心血管内科"


def test_guard_blocks_pii_then_gives_up(models):
    pii = "SELECT patient_name FROM dim_patient LIMIT 5"
    events = run(models, "medical", "list patient names", [
        understand("list patient names", ["患者姓名"], ["patient name"]),
        json.dumps({"mode": "sql", "reason": "record listing"}), pii, pii, pii,
    ])
    err = by_type(events, "error")[0]
    assert err["code"] == "sensitive_column" and err["message"]["en"]
    assert not by_type(events, "result")


def test_chitchat_and_clarify(models):
    events = run(models, "medical", "你好，你能做什么？", [
        understand("你好，你能做什么？", intent="chitchat", reply="我可以分析医院运营数据。")])
    assert by_type(events, "message")[0]["content"] == "我可以分析医院运营数据。"
    events = run(models, "finance", "show me the ratio", [
        understand("show me the ratio", intent="clarify", reply="Which ratio: NPL ratio or provision coverage?")])
    msg = by_type(events, "message")[0]
    assert msg["kind"] == "clarify"


def test_llm_failure_degrades_gracefully(models):
    events = run(models, "ecommerce", "各品类销量", ["not json", "still not json", "SELECT 1 FROM dim_product LIMIT 1", "ok"])
    assert by_type(events, "result")  # understand + plan failed, fallback SQL still ran


def test_plan_event_has_bilingual_explanation(models):
    events = run(models, "ecommerce", "GMV by region in Q1 2025", [
        understand("GMV by region in Q1 2025"),
        json.dumps({"mode": "semantic", "query": {"metrics": ["gmv"], "dimensions": ["dim_region.region_name"],
                                                  "time_range": {"start": "2025-01-01", "end": "2025-04-01"}}}),
        "ok",
    ])
    plan = by_type(events, "plan")[0]
    assert plan["explanation"]["zh"] == "指标：成交总额；按 大区；时间：2025-01-01 至 2025-03-31"
    assert plan["explanation"]["en"] == "Metrics: GMV; by Region; time: 2025-01-01 to 2025-03-31"


def test_edited_plan_runs_without_llm_planning(models):
    edited = {"metrics": ["gmv"], "dimensions": ["dim_product.category"],
              "filters": [{"field": "dim_region.region_name", "op": "=", "value": "华南"}]}
    events = run(models, "ecommerce", "各品类的成交总额", ["只用于解读"], plan=edited)
    steps = [e["step"] for e in by_type(events, "progress")]
    assert "understand" not in steps and "plan" not in steps
    assert by_type(events, "sql")[0]["source"] == "semantic"
    assert by_type(events, "result")[0]["columns"] == ["品类", "成交总额"]


def test_invalid_edited_plan_fails_cleanly(models):
    events = run(models, "ecommerce", "x", [], plan={"metrics": ["no_such_metric"]})
    assert by_type(events, "error")[0]["code"] == "compile_error"


def test_answer_is_streamed_as_deltas(models):
    events = run(models, "ecommerce", "GMV by region in Q1 2025", [
        understand("GMV by region in Q1 2025", ["成交总额"], ["GMV"]),
        json.dumps({"mode": "semantic", "query": {"metrics": ["gmv"], "dimensions": ["dim_region.region_name"],
                                                  "time_range": {"start": "2025-01-01", "end": "2025-04-01"}}}),
        "East China leads with 107,373 CNY, followed by South China.",
    ])
    deltas = by_type(events, "answer_delta")
    assert len(deltas) > 3  # several chunks, not one block
    final = by_type(events, "answer")[0]["content"]
    assert "".join(d["delta"] for d in deltas).strip() == final
    types = [e["type"] for e in events]
    assert types.index("result") < types.index("answer_delta")  # data first, then the streamed explanation
