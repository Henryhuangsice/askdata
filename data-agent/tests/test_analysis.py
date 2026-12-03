"""Attribution (driver analysis) and anomaly detection."""
import asyncio
import json

import pytest

from app.analysis.anomaly import detect_anomalies
from app.analysis.attribution import AttributionPlan, attribute, decompose, metric_kind, present
from app.core.registry import build_runtime
from app.eval.datasets import domain_duckdb
from app.safety.sql_guard import guard_sql
from app.warehouse.executor import DuckDBWarehouse
from tests.test_agent_offline import by_type, run, understand


def _attribute(models, domain, plan, lang="zh", role=None, attrs=None):
    async def go():
        m = models[domain]
        wh = DuckDBWarehouse(domain_duckdb(domain))
        rt = await build_runtime(m, [], wh)
        r = m.role(role)

        async def run_sql(sql):
            return await wh.execute(guard_sql(sql, m, r, attrs or {}))
        return await attribute(m, AttributionPlan.model_validate(plan), rt.values, lang, run_sql, run_sql)
    return asyncio.run(go())


def test_ratio_decomposition_parses_governed_formulas(models):
    assert decompose(models["finance"].metric("npl_ratio"))[1] == "SUM(fact_loan_balance.balance)"
    assert metric_kind(models["ecommerce"].metric("aov")) == "ratio"
    assert metric_kind(models["ecommerce"].metric("gmv")) == "additive"


@pytest.mark.parametrize("domain,plan", [
    ("finance", {"metric": "npl_ratio", "current": {"start": "2025-12-01", "end": "2026-01-01"}, "comparison": "yoy"}),
    ("medical", {"metric": "inpatient_drug_ratio", "current": {"start": "2025-01-01", "end": "2026-01-01"},
                 "comparison": "yoy"}),
    ("ecommerce", {"metric": "gmv", "comparison": "pop"}),
    ("ecommerce", {"metric": "aov", "comparison": "pop"}),
])
def test_contributions_sum_to_total_change(models, domain, plan):
    res = _attribute(models, domain, plan)
    assert res.dimensions
    for d in res.dimensions:
        assert sum(m.contribution for m in d.members) == pytest.approx(res.change, rel=1e-6, abs=1e-9)


def test_npl_rise_points_to_the_planted_drivers(models):
    res = _attribute(models, "finance", {"metric": "npl_ratio",
                                         "current": {"start": "2025-12-01", "end": "2026-01-01"},
                                         "comparison": "yoy"})
    assert res.change > 0
    view = present(res, "zh")
    drivers = " ".join(r[0] for r in view["rows"])
    assert "北京分行" in drivers or "建筑业" in drivers
    tables = [d.field.split(".")[0] for d in res.dimensions[:3]]
    assert len(set(tables)) == len(tables)  # diverse: one dimension per table first


def test_latest_month_is_resolved_from_data(models):
    res = _attribute(models, "ecommerce", {"metric": "gmv", "comparison": "pop"}, lang="en")
    assert res.current.start.isoformat() == "2025-03-01" and res.baseline.start.isoformat() == "2025-02-01"
    assert present(res, "en")["columns"][0] == "Driver"


def test_attribution_respects_row_level_security(models):
    res = _attribute(models, "finance", {"metric": "npl_ratio", "current": {"start": "2025-12-01", "end": "2026-01-01"},
                                         "comparison": "yoy"}, role="branch_manager", attrs={"branch_id": "B05"})
    branch = next(d for d in res.dimensions if d.field == "dim_branch.branch_name")
    assert {m.value for m in branch.members} == {"广州分行"}


def test_agent_attribution_path(models):
    events = run(models, "finance", "为什么2025年末不良率比去年同期高这么多？", [
        understand("为什么2025年末不良率比去年同期高这么多？", ["不良率"], ["NPL ratio"]),
        json.dumps({"mode": "attribution", "metric": "npl_ratio",
                    "current": {"start": "2025-12-01", "end": "2026-01-01"}, "comparison": "yoy"}),
        "不良率上升主要来自北京分行。",
    ])
    assert by_type(events, "result")[0]["columns"][0] == "驱动因素"
    assert by_type(events, "chart")[0]["spec"]["horizontal"] is True
    assert "归因" in by_type(events, "plan")[0]["explanation"]["zh"]
    assert by_type(events, "answer")


def test_anomaly_detection_flags_a_spike():
    rows = [[f"2025-{m:02d}", v] for m, v in zip(range(1, 11), [100, 103, 101, 104, 102, 180, 104, 103, 105, 104])]
    chart = {"type": "line", "x": "Month", "y": ["GMV"], "series": None}
    found = detect_anomalies(["Month", "GMV"], rows, chart)
    assert found and found[0]["x"] in ("2025-06", "2025-07")
    assert not detect_anomalies(["Month", "GMV"], [[f"2025-{m:02d}", 100 + m] for m in range(1, 11)], chart)
