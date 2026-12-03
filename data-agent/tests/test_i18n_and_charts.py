import pytest

from app.agent.charts import recommend_chart
from app.core.i18n import detect_language, tokenize
from app.retrieval.documents import build_documents
from app.retrieval.lexical import LexicalRetriever


@pytest.mark.parametrize("text,lang", [
    ("统计去年各地区的销售总额", "zh"), ("GMV by region last year", "en"), ("GMV按地区", "zh"),
    ("NPL ratio of 房地产 customers", "en"), ("心衰 readmission rate", "zh"), ("2025", "en"),
])
def test_detect_language(text, lang):
    assert detect_language(text) == lang


def test_tokenize_bilingual():
    toks = tokenize("华东地区的average order value")
    assert "华东" in toks or "华东地区" in toks
    assert "average order" in toks or "average" in toks


@pytest.mark.parametrize("domain,terms,kind,expected", [
    ("ecommerce", ["East China"], "values", ("dim_region.region_name", "华东")),
    ("ecommerce", ["Apple"], "values", ("dim_product.brand", "苹果")),
    ("medical", ["心衰"], "values", ("dim_diagnosis.diagnosis_name", "心力衰竭")),
    ("medical", ["heart attack"], "values", ("dim_diagnosis.diagnosis_name", "急性心肌梗死")),
    ("finance", ["mortgage"], "values", ("dim_loan_product.product_name", "个人住房贷款")),
    ("finance", ["real estate"], "values", ("dim_customer.industry", "房地产业")),
])
def test_cross_lingual_value_synonyms(models, domain, terms, kind, expected):
    r = LexicalRetriever(build_documents(models[domain])).search(terms, {"value": 5})
    assert expected in [(h.ref, h.value) for h in r.values]


@pytest.mark.parametrize("domain,term,metric", [
    ("ecommerce", "客单价", "aov"), ("ecommerce", "average order value", "aov"),
    ("medical", "药占比", "inpatient_drug_ratio"), ("medical", "ALOS", "avg_length_of_stay"),
    ("finance", "不良率", "npl_ratio"), ("finance", "provision coverage", "provision_coverage_ratio"),
])
def test_bilingual_metric_retrieval(models, domain, term, metric):
    r = LexicalRetriever(build_documents(models[domain])).search([term], {"metric": 3})
    assert metric in [h.ref for h in r.metrics]


def test_charts():
    assert recommend_chart(["v"], [[1.5]])["type"] == "kpi"
    line = recommend_chart(["月份", "GMV"], [["2025-01", 1], ["2025-02", 2]])
    assert line["type"] == "line" and line["x"] == "月份"
    bar = recommend_chart(["Region", "GMV", "AOV"], [["East", 1, 2], ["South", 3, 4]])
    assert bar["type"] == "bar" and bar["y"] == ["GMV", "AOV"]
    grouped = recommend_chart(["Dept", "Gender", "N"], [["A", "M", 1], ["A", "F", 2], ["B", "M", 3]])
    assert grouped["type"] == "bar" and grouped["series"] == "Gender"
    assert recommend_chart(["id", "name"], [["1", "x"]])["type"] == "table"


def test_chart_keeps_one_unit_family_and_single_row_is_kpi():
    meta = [{"alias": "Branch", "kind": "dimension"}, {"alias": "Balance", "kind": "metric", "format": "currency"},
            {"alias": "NPL", "kind": "metric", "format": "percent"}]
    spec = recommend_chart(["Branch", "Balance", "NPL"], [["A", 1e9, 0.01], ["B", 2e9, 0.02]], meta)
    assert spec["type"] == "bar" and spec["y"] == ["Balance"]
    assert recommend_chart(["Branch", "Balance", "NPL"], [["A", 1e9, 0.01]], meta)["type"] == "kpi"
