"""Offline checks of the semantic layer against the golden sets (no LLM, no Docker).

For every eval case: the hand-written gold SQL runs, the gold semantic plan compiles, the compiled SQL
passes the guard, and compiled results equal the gold results. This proves the governed metric
definitions (incl. snapshot handling) match independent hand-written SQL.
"""
from pathlib import Path

import pytest
import yaml

from app.eval.compare import results_match
from app.eval.datasets import domain_duckdb
from app.eval.duckdb_loader import run_mysql_sql
from app.safety.sql_guard import guard_sql
from app.semantic.compiler import SemanticQuery, compile_query

ROOT = Path(__file__).parents[1]
CASES = []
for path in sorted((ROOT / "domains").glob("*/eval.yaml")):
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    for case in data["cases"]:
        if "gold_sql" not in case:  # refusal cases have no gold result
            continue
        CASES.append(pytest.param(path.parent.name, case, id=case["id"]))


@pytest.mark.parametrize("domain,case", CASES)
@pytest.mark.parametrize("lang", ["zh", "en"])
def test_gold_plan_matches_gold_sql(models, domain, case, lang):
    model = models[domain]
    con = domain_duckdb(domain)
    gold_cols, gold_rows = run_mysql_sql(con, case["gold_sql"])
    assert gold_rows, "gold SQL returned no rows; the case would not discriminate"
    compiled = compile_query(model, SemanticQuery.model_validate(case["gold_plan"]), lang)
    safe = guard_sql(compiled.sql, model)
    cols, rows = run_mysql_sql(con, safe)
    ok, reason = results_match(gold_cols, gold_rows, cols, rows, case.get("order_matters", False))
    assert ok, f"{reason}\nSQL:\n{safe}\nrows: {rows[:5]}\ngold: {gold_rows[:5]}"


@pytest.mark.parametrize("domain", ["ecommerce", "medical", "finance"])
def test_examples_compile_and_run(models, domain):
    from app.core.registry import load_examples
    con = domain_duckdb(domain)
    for ex in load_examples(ROOT / "domains" / domain / "examples.yaml"):
        sql = compile_query(models[domain], SemanticQuery.model_validate(ex.plan)).sql if ex.plan else ex.sql
        run_mysql_sql(con, guard_sql(sql, models[domain]))


def test_period_end_snapshot_is_materialised_once(models):
    """Balance metrics keep only the last snapshot of each period. The period ends must sit in a derived table:
    MySQL turns a bare `IN (SELECT MAX(..) GROUP BY ..)` into a correlated EXISTS per row, which timed out on the
    finance warehouse. 期末快照的期末日期要先物化，避免 MySQL 逐行相关子查询导致超时。"""
    model = models["finance"]
    for grain in (None, "month", "quarter"):
        q = SemanticQuery(metrics=["loan_balance"], time_grain=grain,
                          time_range={"start": "2025-01-01", "end": "2026-01-01"})
        sql = " ".join(compile_query(model, q, "zh").sql.split())
        assert "IN ( SELECT _last FROM ( SELECT MAX(" in sql and ") AS _snap_last )" in sql
