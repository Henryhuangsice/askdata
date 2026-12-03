"""Plan repair rules, built from malformed plans glm-4-flash actually produced in the baseline evaluation."""
import asyncio

import pytest

from app.core.registry import build_runtime
from app.eval.datasets import domain_duckdb
from app.warehouse.executor import DuckDBWarehouse


@pytest.fixture(scope="module")
def runtimes(models):
    async def go():
        return {d: await build_runtime(models[d], [], DuckDBWarehouse(domain_duckdb(d)))
                for d in ("ecommerce", "medical", "finance")}
    return asyncio.run(go())


def fix(runtimes, domain, plan, question):
    return runtimes[domain].repairer.repair(plan, question)


def test_inclusive_year_end_becomes_exclusive(runtimes):
    p, notes = fix(runtimes, "medical", {"metrics": ["discharges"], "dimensions": ["dim_department.department_name"],
                                         "time_range": {"start": "2025-01-01", "end": "2025-12-31"}}, "2025年各科室的出院人次")
    assert p["time_range"] == {"start": "2025-01-01", "end": "2026-01-01"} and notes


def test_unrequested_dimension_and_time_filter_removed(runtimes):
    p, _ = fix(runtimes, "finance", {
        "metrics": ["loan_balance"], "dimensions": ["dim_branch.branch_name"],
        "time_range": {"start": "2026-11-01", "end": "2026-12-01"},
        "filters": [{"field": "fact_loan_balance.snapshot_date", "op": "=", "value": "2026-11-30"}]}, "上个月末的贷款余额")
    assert p["dimensions"] == [] and p["filters"] == []


def test_contradictory_equalities_and_all_values_filters(runtimes):
    p, _ = fix(runtimes, "ecommerce", {"metrics": ["revenue_per_buyer"], "dimensions": ["dim_customer.gender"],
                                       "filters": [{"field": "dim_customer.gender", "op": "=", "value": "男"},
                                                   {"field": "dim_customer.gender", "op": "=", "value": "女"}]},
               "Revenue per buyer for male vs female customers")
    assert p["filters"] == [] and p["dimensions"] == ["dim_customer.gender"]


def test_made_up_values_dropped_and_synonyms_mapped(runtimes):
    p, _ = fix(runtimes, "medical", {"metrics": ["discharges"], "dimensions": ["dim_department.department_name"],
                                     "filters": [{"field": "dim_department.department_name", "op": "=", "value": "科室名称"}]},
               "各科室出院人次")
    assert p["filters"] == []
    p, _ = fix(runtimes, "ecommerce", {"metrics": ["units_sold"], "filters": [
        {"field": "dim_region.region_name", "op": "=", "value": "East China"}]}, "units sold in East China")
    assert p["filters"] == [{"field": "dim_region.region_name", "op": "=", "value": "华东"}]
    p, _ = fix(runtimes, "medical", {"metrics": ["discharges"], "filters": [
        {"field": "dim_department.department_name", "op": "=", "value": "Cardiology"}]}, "Cardiology discharges")
    assert p["filters"] == [{"field": "dim_department.department_name_en", "op": "=", "value": "Cardiology"}]


def test_calendar_dimension_becomes_time_grain(runtimes):
    p, _ = fix(runtimes, "ecommerce", {"metrics": ["units_sold"], "dimensions": ["dim_date.month"],
                                       "filters": [{"field": "dim_date.quarter", "op": "=", "value": "Q1"}]},
               "Units sold per month")
    assert p["time_grain"] == "month" and p["dimensions"] == [] and p["filters"] == []


def test_range_after_latest_data_falls_back_to_latest(runtimes):
    p, notes = fix(runtimes, "finance", {"metrics": ["loan_balance", "npl_ratio"],
                                         "dimensions": ["dim_branch.branch_name"],
                                         "time_range": {"start": "2026-12-01", "end": "2026-12-03"}},
                   "Latest loan balance and NPL ratio by branch")
    assert p["time_range"] is None and any("latest" in n["en"] for n in notes)


def test_dimension_pinned_by_filter_is_dropped(runtimes):
    p, _ = fix(runtimes, "medical", {"metrics": ["avg_length_of_stay"], "dimensions": ["dim_diagnosis.diagnosis_name"],
                                     "filters": [{"field": "dim_diagnosis.diagnosis_name", "op": "=", "value": "肺炎"}]},
               "各诊断中肺炎患者的平均住院日")
    assert p["dimensions"] == []


def test_requested_dimensions_survive(runtimes):
    for domain, dim, q in [("finance", "dim_branch.branch_name", "Branches that disbursed more than 300 million"),
                           ("ecommerce", "dim_product.category", "Which categories have GMV above 50,000?"),
                           ("medical", "dim_patient.insurance_type", "不同医保类型患者的出院人次")]:
        metric = {"finance": "disbursement_amount", "ecommerce": "gmv", "medical": "discharges"}[domain]
        p, _ = fix(runtimes, domain, {"metrics": [metric], "dimensions": [dim]}, q)
        assert p["dimensions"] == [dim], (domain, q)


def _gold_cases():
    import glob
    import yaml
    for p in sorted(glob.glob("domains/*/eval.yaml")):
        spec = yaml.safe_load(open(p, encoding="utf-8"))
        for c in spec["cases"]:
            for lang in ("zh", "en"):
                yield p.split("/")[1], c, lang


@pytest.mark.parametrize("domain,case,lang", [pytest.param(d, c, l, id=f"{c['id']}-{l}") for d, c, l in _gold_cases()])
def test_question_grounding_never_breaks_gold_plans(runtimes, domain, case, lang):
    """Every answerable gold question names its metrics; every unanswerable one names none (or the model
    has no valid metric). Gold plans must pass the grounded repair unchanged in meaning."""
    import datetime as dt
    import yaml
    rt = runtimes[domain]
    today = dt.date.fromisoformat(str(yaml.safe_load(open(f"domains/{domain}/eval.yaml", encoding="utf-8"))["today"]))
    history = (case.get("turns") or {}).get(lang, [])
    q = case["question"][lang]
    if case.get("expect") == "refuse":
        return
    gold = case["gold_plan"]
    named = rt.repairer.linked_metrics(q) or rt.repairer.linked_metrics("\n".join([q, *history]))
    assert set(gold["metrics"]) <= set(named), f"metrics not grounded: {named}"
    fixed, notes = rt.repairer.repair_question(gold, q, history, today)
    for k in ("metrics", "time_grain", "comparison", "limit"):
        assert (fixed.get(k) or None) == (gold.get(k) or None), (k, fixed.get(k), gold.get(k), notes)
    assert (fixed.get("time_range") or None) == (gold.get("time_range") or None), (fixed.get("time_range"), notes)
    assert {f["field"] for f in fixed.get("filters", [])} == {f["field"] for f in gold.get("filters", [])}, notes
    assert set(fixed.get("dimensions", [])) == set(gold.get("dimensions", [])), notes


TODAY = __import__("datetime").date(2026, 12, 3)


def grounded(runtimes, domain, plan, q, history=(), retrieved=None, today=TODAY):
    return runtimes[domain].repairer.repair_question(plan, q, list(history), today, retrieved)


def test_metric_condition_in_filters_becomes_having(runtimes):
    p, _ = grounded(runtimes, "ecommerce", {"metrics": ["gmv"], "dimensions": ["dim_product.category"],
                                            "filters": [{"field": "gmv", "op": ">", "value": "50000"}]},
                    "Which categories have GMV above 50,000?", today=__import__("datetime").date(2025, 4, 1))
    assert p["filters"] == [] and p["having"] == [{"metric": "gmv", "op": ">", "value": 50000}]


def test_relative_time_overrides_the_model(runtimes):
    p, _ = grounded(runtimes, "finance", {"metrics": ["disbursement_amount", "weighted_avg_rate"],
                                          "dimensions": ["dim_loan_product.product_name"],
                                          "time_range": {"start": "2023-01-01", "end": "2026-12-01"}},
                    "今年各产品的放款金额和加权平均利率")
    assert p["time_range"] == {"start": "2026-01-01", "end": "2027-01-01"}
    p, _ = grounded(runtimes, "medical", {"metrics": ["discharges"], "time_grain": "month",
                                          "time_range": {"start": "2024-10-01", "end": "2025-01-01"}},
                    "上个季度每月的出院人次")
    assert p["time_range"] == {"start": "2026-07-01", "end": "2026-10-01"} and p["time_grain"] == "month"


def test_no_time_words_means_all_data(runtimes):
    p, _ = grounded(runtimes, "medical", {"metrics": ["inpatient_mortality_rate"], "dimensions": ["dim_diagnosis.icd_chapter"],
                                          "time_range": {"start": "2024-01-01", "end": "2026-12-01"},
                                          "filters": [{"field": "fact_inpatient_visit.discharge_status", "op": "=", "value": "死亡"}]},
                    "各ICD章节的住院死亡率")
    assert p["time_range"] is None and p["filters"] == []


@pytest.mark.parametrize("domain,plan,q", [
    ("finance", {"metrics": ["loan_balance"], "dimensions": ["dim_branch.branch_name"]}, "各分行的存款余额"),
    ("finance", {"metrics": ["loan_balance"]}, "Deposit balance by branch"),
    ("medical", {"metrics": ["patient_satisfaction"], "dimensions": ["dim_department.department_name"]}, "各科室的患者满意度"),
    ("ecommerce", {"metrics": ["units_sold", "order_count"], "dimensions": ["dim_product.product_name"]}, "Return rate by product"),
    ("medical", {"dimensions": ["dim_patient.patient_name"]}, "列出心衰患者的姓名"),
    ("finance", {"metrics": ["disbursement_amount"]}, "Disbursements by relationship manager"),
    ("finance", {"metrics": ["disbursement_amount"]}, "各客户经理的放款业绩"),
    ("ecommerce", {"metrics": []}, "Age distribution of customers"),
])
def test_unanswerable_questions_are_refused(runtimes, domain, plan, q):
    p, notes = grounded(runtimes, domain, plan, q)
    assert p["metrics"] == [] and notes


def test_wrong_metric_replaced_by_the_named_one(runtimes):
    p, _ = grounded(runtimes, "ecommerce", {"metrics": ["units_sold"], "filters": [
        {"field": "dim_product.brand", "op": "=", "value": "苹果"}]}, "Total sales of Apple products",
        today=__import__("datetime").date(2025, 4, 1))
    assert p["metrics"] == ["gmv"]
    p, _ = grounded(runtimes, "medical", {"metrics": ["outpatient_visits", "emergency_visits"], "time_grain": "month"},
                    "2026年每月的门急诊人次")
    assert p["metrics"] == ["outpatient_visits"]


def test_values_grounded_linked_and_prefixed(runtimes):
    p, _ = grounded(runtimes, "finance", {"metrics": ["npl_balance"], "dimensions": ["dim_customer.credit_rating"],
                                          "filters": [{"field": "dim_customer.credit_rating", "op": "in", "value": ["BB", "B级客户"]}]},
                    "BB和B级客户最新的不良贷款余额")
    assert p["filters"] == [{"field": "dim_customer.credit_rating", "op": "in", "value": ["BB", "B"]}]
    assert p["dimensions"] == [] and p["time_range"] is None
    p, _ = grounded(runtimes, "medical", {"metrics": ["avg_length_of_stay"],
                                          "filters": [{"field": "dim_diagnosis.diagnosis_name", "op": "contains", "value": "heart"}]},
                    "How long do heart attack patients stay in hospital on average?",
                    retrieved=[{"column": "dim_diagnosis.diagnosis_name", "value": "急性心肌梗死", "matched": "heart attack"}])
    assert p["filters"] == [{"field": "dim_diagnosis.diagnosis_name", "op": "=", "value": "急性心肌梗死"}]
    p, _ = grounded(runtimes, "medical", {"metrics": ["outpatient_visits"], "filters": [
        {"field": "dim_doctor.title_en", "op": "in", "value": ["Chief Physician", "Associate Chief Physician"]}]},
        "Outpatient visits handled by chief physicians")
    assert p["filters"] == [{"field": "dim_doctor.title_en", "op": "=", "value": "Chief Physician"}]


def test_copied_example_values_are_removed(runtimes):
    p, _ = grounded(runtimes, "medical", {"metrics": ["discharges"], "dimensions": ["dim_department.department_name"],
                                          "time_range": {"start": "2025-01-01", "end": "2026-01-01"},
                                          "filters": [{"field": "dim_department.department_name", "op": "in",
                                                       "value": ["心血管内科", "呼吸内科", "消化内科"]}], "share": True},
                    "2025年各科室出院人次占比")
    assert p["filters"] == [] and p["share"] is True


def test_dimension_given_as_dict_and_superlative_limit(runtimes):
    p, _ = grounded(runtimes, "ecommerce", {"metrics": ["revenue_per_buyer"], "dimensions": [
        {"field": "dim_customer.gender", "op": "in", "value": ["男", "女"]}]}, "男性和女性客户的人均消费分别是多少",
        today=__import__("datetime").date(2025, 4, 1))
    assert p["dimensions"] == ["dim_customer.gender"]
    p, _ = grounded(runtimes, "medical", {"metrics": ["avg_inpatient_cost"], "dimensions": ["dim_department.department_name"],
                                          "filters": [{"field": "dim_patient.insurance_type", "op": "=", "value": "自费"}],
                                          "limit": 10}, "自费患者次均住院费用最高的科室")
    assert p["limit"] == 1 and p["order_by"][0]["direction"] == "desc"


def test_empty_or_object_metrics_are_recovered(runtimes):
    p, _ = grounded(runtimes, "ecommerce", {"metrics": [], "dimensions": ["dim_region.province"],
                                            "order_by": [{"field": "order_count", "direction": "desc"}]},
                    "Which province has the most orders?", today=__import__("datetime").date(2025, 4, 1))
    assert p["metrics"] == ["order_count"] and p["limit"] == 1
    p, _ = grounded(runtimes, "medical", {"metrics": [{"name": "readmission_rate_30d"}], "time_grain": "quarter"},
                    "2025年心力衰竭的30天再入院率按季度变化")
    assert p["metrics"] == ["readmission_rate_30d"] and p["time_grain"] == "quarter"
