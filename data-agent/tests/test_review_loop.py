"""Confidence tiers, abstention + escalation, feedback, and the analyst resolve → learn loop."""
import json
import shutil

import pytest
import yaml
from fastapi.testclient import TestClient

from app.agent.confidence import assess
from app.conf.app_config import ROOT, app_config
from tests.test_production import ScriptedLLM, PLANS, ask, login

PLANS["不同科室和医保类型的出院人次"] = {"metrics": ["discharges"]}  # model forgets the breakdown
PLANS["2025年各科室出院人次"] = {"metrics": ["discharges"], "dimensions": ["dim_department.department_name"],
                           "time_range": {"start": "2025-01-01", "end": "2026-01-01"}}


@pytest.fixture(scope="module")
def client(tmp_path_factory):
    a = app_config
    tmp = tmp_path_factory.mktemp("loop")
    shutil.copytree(ROOT / "domains", tmp / "domains")
    saved = (a.agent.warehouse_backend, a.agent.retrieval_backend, a.auth.mode, a.auth.jwt_secret, a.ops.audit_log,
             a.ops.review_db, a.agent.domains_dir)
    a.agent.warehouse_backend, a.agent.retrieval_backend = "duckdb", "lexical"
    a.auth.mode, a.auth.jwt_secret = "demo", "test-secret-please-change-0123456789"
    a.ops.audit_log, a.ops.review_db = str(tmp / "audit.jsonl"), str(tmp / "review.db")
    a.agent.domains_dir = str(tmp / "domains")
    import app.core.lifespan as lf
    original = lf.build_llm
    lf.build_llm = lambda cfg: ScriptedLLM()
    import main
    with TestClient(main.app) as c:
        c.tmp = tmp
        yield c
    lf.build_llm = original
    (a.agent.warehouse_backend, a.agent.retrieval_backend, a.auth.mode, a.auth.jwt_secret, a.ops.audit_log,
     a.ops.review_db, a.agent.domains_dir) = saved


def test_confidence_levels():
    base = dict(sql_source="semantic", corrections=0, columns=["a", "b"], rows=[["x", 1]],
                output_columns=[{"alias": "b", "kind": "metric", "ref": "m"}], thresholds=(0.8, 0.6))
    assert assess(repairs=[], **base).level == "high"
    assert assess(repairs=[{"code": "metrics_replaced"}], **base).level == "medium"
    low = assess(repairs=[{"code": "missing_breakdown"}], **base)
    assert low.level == "low" and low.reasons
    assert assess(repairs=[], **{**base, "sql_source": "llm"}).level == "medium"
    assert assess(repairs=[], **{**base, "rows": []}).level == "medium"
    assert assess(repairs=[{"code": "missing_breakdown"}], **base, plan_locked=True).level == "high"


def test_low_confidence_abstains_escalates_and_learns(client):
    user = login(client, "analyst")
    events = ask(client, user, query="不同科室和医保类型的出院人次", domain="medical")
    assert not [e for e in events if e["type"] == "result"]  # no numbers when unsure
    conf = next(e for e in events if e["type"] == "confidence")
    ab = next(e for e in events if e["type"] == "abstain")
    assert conf["level"] == "low" and ab["ticket_id"] and "无法确定" in ab["message"]
    assert len(ab["candidates"]) >= 2  # the current reading + breakdowns named in the question

    # The asker is not a reviewer: sees only own tickets, cannot resolve.
    mine = client.get("/api/review/tickets", headers=user).json()
    assert [t["id"] for t in mine] == [ab["ticket_id"]]
    plan = {"metrics": ["discharges"], "dimensions": ["dim_department.department_name", "dim_patient.insurance_type"]}
    assert client.post(f"/api/review/tickets/{ab['ticket_id']}/resolve", json={"plan": plan},
                       headers=user).status_code == 403

    # The analyst resolves it and promotes it to a few-shot example and an eval case.
    rev = login(client, "data_steward")
    queue = client.get("/api/review/tickets", headers=rev).json()
    assert any(t["id"] == ab["ticket_id"] and t["source"] == "auto_low_confidence" for t in queue)
    bad = client.post(f"/api/review/tickets/{ab['ticket_id']}/resolve", json={"plan": {"metrics": ["nope"]}}, headers=rev)
    assert bad.status_code == 422
    r = client.post(f"/api/review/tickets/{ab['ticket_id']}/resolve",
                    json={"plan": plan, "note": "按科室和医保类型拆分", "add_to_examples": True, "add_to_eval": True},
                    headers=rev).json()
    assert r["promoted"] == ["examples", "eval"] and len(r["preview"]["rows"]) > 10
    learned = yaml.safe_load((client.tmp / "domains" / "medical" / "examples_learned.yaml").read_text(encoding="utf-8"))
    assert learned["examples"][0]["plan"]["dimensions"] == plan["dimensions"]
    case = yaml.safe_load((client.tmp / "domains" / "medical" / "eval_learned.yaml").read_text(encoding="utf-8"))["cases"][0]
    assert case["gold_sql"] and case["gold_plan"]["metrics"] == ["discharges"]
    from app.core.registry import registry
    assert any(e.id == f"learned_{ab['ticket_id']}" for e in registry.get("medical").examples)
    resolved = client.get("/api/review/tickets", headers=user).json()[0]
    assert resolved["status"] == "resolved" and resolved["resolution_note"] == "按科室和医保类型拆分"


def test_feedback_and_manual_escalation(client):
    user = login(client, "analyst")
    events = ask(client, user, query="2025年各科室出院人次", domain="medical")
    assert next(e for e in events if e["type"] == "confidence")["level"] == "high"
    assert client.post("/api/feedback", json={"domain": "medical", "question": "2025年各科室出院人次",
                                              "rating": "up"}, headers=user).json()["ticket_id"] is None
    down = client.post("/api/feedback", json={"domain": "medical", "question": "2025年各科室出院人次", "rating": "down",
                                              "comment": "口径不对"}, headers=user).json()
    esc = client.post("/api/review/escalate", json={"domain": "medical", "question": "x"}, headers=user).json()
    assert down["ticket_id"] and esc["ticket_id"]
    stats = client.get("/api/review/stats").json()
    assert stats["feedback"]["up"] >= 1 and stats["feedback"]["down"] >= 1
    rev = login(client, "data_steward")
    assert client.post(f"/api/review/tickets/{esc['ticket_id']}/dismiss", headers=rev).json()["ok"]


def test_consistency_sampling_is_configured_per_domain(models):
    from types import SimpleNamespace

    from app.agent.nodes import consistency_samples
    from app.conf.app_config import AgentConfig

    def ctx(domain, global_n):
        return SimpleNamespace(model=models[domain], settings=AgentConfig(consistency_samples=global_n))

    assert consistency_samples(ctx("medical", 0)) == 2 and consistency_samples(ctx("finance", 0)) == 2
    assert consistency_samples(ctx("ecommerce", 0)) == 0  # low-risk domain follows the global setting
    assert consistency_samples(ctx("ecommerce", 1)) == 1
    assert consistency_samples(ctx("medical", 5)) == 2  # the domain setting wins
