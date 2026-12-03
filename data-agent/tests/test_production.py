"""API-level production features: auth & entitlements, audit, LLM usage, cache, privacy, metrics."""
import datetime as dt
import json

import jwt
import pytest
from fastapi.testclient import TestClient
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage
from langchain_core.outputs import ChatGeneration, ChatResult

from app.conf.app_config import app_config

PLANS = {
    "各科室出院人次": {"metrics": ["discharges"], "dimensions": ["dim_department.department_name"]},
    "2026年11月各病种平均住院日": {"metrics": ["avg_length_of_stay"], "dimensions": ["dim_diagnosis.diagnosis_name"],
                          "time_range": {"start": "2026-11-01", "end": "2026-12-01"}},
    "最新不良率": {"metrics": ["npl_ratio"]},
}


class ScriptedLLM(BaseChatModel):
    @property
    def _llm_type(self):
        return "scripted"

    def _generate(self, messages, stop=None, run_manager=None, **kw):
        p = messages[-1].content
        if "question-understanding" in p:
            q = p.split("Current user message", 1)[1].split("\n", 1)[1].split("\n\nTasks")[0].strip()
            text = json.dumps({"intent": "data_query", "standalone_query": q, "keywords_zh": [], "keywords_en": []},
                              ensure_ascii=False)
        elif "governed semantic layer" in p:
            q = p.split("\nQuestion: ", 1)[1].split("\n")[0].strip()
            text = json.dumps({"mode": "semantic", "query": PLANS[q]}, ensure_ascii=False)
        else:
            text = "summary"
        msg = AIMessage(content=text, usage_metadata={"input_tokens": 100, "output_tokens": 10, "total_tokens": 110})
        return ChatResult(generations=[ChatGeneration(message=msg)])


@pytest.fixture(scope="module")
def client(tmp_path_factory):
    a = app_config
    saved = (a.agent.warehouse_backend, a.agent.retrieval_backend, a.auth.mode, a.auth.jwt_secret, a.ops.audit_log)
    a.agent.warehouse_backend, a.agent.retrieval_backend = "duckdb", "lexical"
    a.auth.mode, a.auth.jwt_secret = "demo", "test-secret-please-change-0123456789"
    a.ops.audit_log = str(tmp_path_factory.mktemp("audit") / "audit.jsonl")
    import app.core.lifespan as lf
    original = lf.build_llm
    lf.build_llm = lambda cfg: ScriptedLLM()
    import main
    with TestClient(main.app) as c:
        yield c
    lf.build_llm = original
    (a.agent.warehouse_backend, a.agent.retrieval_backend, a.auth.mode, a.auth.jwt_secret, a.ops.audit_log) = saved


def login(client, user):
    r = client.post("/api/auth/demo-login", json={"username": user})
    assert r.status_code == 200
    return {"Authorization": f"Bearer {r.json()['token']}"}


def ask(client, headers, **body):
    r = client.post("/api/query", json=body, headers=headers)
    assert r.status_code == 200, r.text
    return [json.loads(line[5:]) for line in r.text.split("\n\n") if line.startswith("data:")]


def test_requires_token(client):
    assert client.get("/api/domains").status_code == 401
    assert client.post("/api/query", json={"query": "x", "domain": "medical"}).status_code == 401
    bad = jwt.encode({"sub": "x", "exp": dt.datetime.now(dt.timezone.utc) + dt.timedelta(minutes=5)}, "wrong-secret-0123456789abcdefghij")
    assert client.get("/api/domains", headers={"Authorization": f"Bearer {bad}"}).status_code == 401


def test_persona_picker_describes_each_personas_access(client):
    users = {u["username"]: u for u in client.get("/api/auth/config").json()["demo_users"]}
    east = users["east_manager"]["access"]
    assert east == [{"domain": "ecommerce", "domain_label": east[0]["domain_label"], "role": "regional_manager",
                     "role_label": east[0]["role_label"], "attributes": {"region_name": "华东"}}]
    assert east[0]["domain_label"]["zh"] and east[0]["role_label"]["en"]
    assert {a["domain"] for a in users["analyst"]["access"]} == {"ecommerce", "medical", "finance"}
    assert users["data_steward"]["reviewer"] and not users["analyst"]["reviewer"]


def test_entitlements_come_from_the_token_not_the_request(client):
    h = login(client, "cardiology_director")
    domains = client.get("/api/domains", headers=h).json()
    assert [d["name"] for d in domains] == ["medical"]
    assert [r["name"] for r in domains[0]["roles"]] == ["department_director"] and domains[0]["locked"]
    # Trying to escalate through the request body has no effect: RLS still limits to D01.
    events = ask(client, h, query="各科室出院人次", domain="medical", role="hospital_admin",
                 attributes={"department_id": "D05"})
    rows = next(e for e in events if e["type"] == "result")["rows"]
    assert [r[0] for r in rows] == ["心血管内科"]
    assert client.post("/api/query", json={"query": "最新不良率", "domain": "finance"}, headers=h).status_code == 403


def test_usage_timings_audit_and_cache(client):
    h = login(client, "analyst")
    first = ask(client, h, query="最新不良率", domain="finance")
    done = first[-1]
    # finance runs 2 extra planning samples (domain setting): understand + plan + 2 samples + answer
    assert done["type"] == "done" and done["llm_calls"] == 5 and done["input_tokens"] == 500
    assert "plan" in done["steps_ms"] and "execute" in done["steps_ms"]
    before = client.get("/api/metrics").json()["cache"]["hits"]
    ask(client, h, query="最新不良率", domain="finance")
    m = client.get("/api/metrics").json()
    assert m["cache"]["hits"] > before and m["requests"] >= 2 and m["latency_ms"]["p50"] is not None
    lines = open(app_config.ops.audit_log, encoding="utf-8").read().strip().split("\n")
    rec = json.loads(lines[-1])
    assert rec["user"] == "analyst" and rec["domain"] == "finance" and "fact_loan_balance" in rec["sql"]
    assert rec["llm_calls"] == 5 and rec["status"] == "ok"


def test_small_cells_are_suppressed(client):
    h = login(client, "analyst")
    events = ask(client, h, query="2026年11月各病种平均住院日", domain="medical")
    priv = next(e for e in events if e["type"] == "privacy")
    assert priv["min_group_size"] == 10 and priv["suppressed_rows"] > 0
    result = next(e for e in events if e["type"] == "result")
    assert result["columns"] == ["诊断名称", "平均住院日"]  # hidden size column removed
    assert any(r[1] is None for r in result["rows"]) and any(r[1] is not None for r in result["rows"])


def test_mysql_engine_pings_with_explicit_argument():
    """asyncmy's ping() requires an argument; SQLAlchemy may omit it when pymysql >= 2.2.8 is installed."""
    from app.warehouse.executor import mysql_async_engine

    engine = mysql_async_engine("mysql+asyncmy://u:p@localhost:3306/db")
    calls = []

    class Conn:
        def ping(self, reconnect):
            calls.append(reconnect)

    assert engine.sync_engine.dialect.do_ping(Conn()) is True
    assert calls == [False]


def test_embeddings_are_sent_in_batches_tei_accepts():
    import asyncio

    from app.retrieval.hybrid import EMBED_BATCH, VectorIndex

    sizes = []

    class FakeEmbeddings:
        async def aembed_documents(self, texts):
            sizes.append(len(texts))
            return [[float(len(t))] for t in texts]

    index = VectorIndex(client=None, embeddings=FakeEmbeddings(), collection="c", dim=1)
    texts = [str(i) * (i % 3 + 1) for i in range(EMBED_BATCH * 2 + 5)]
    vectors = asyncio.run(index._embed(texts))
    assert max(sizes) <= EMBED_BATCH and sum(sizes) == len(texts)
    assert vectors == [[float(len(t))] for t in texts]
