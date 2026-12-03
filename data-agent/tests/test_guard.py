import pytest

from app.safety.sql_guard import SQLGuardError, guard_sql

BLOCKED = [
    ("DELETE FROM fact_inpatient_visit", "not_select"),
    ("UPDATE dim_patient SET gender = 'x'", "not_select"),
    ("DROP TABLE dim_patient", "not_select"),
    ("SELECT 1; DROP TABLE dim_patient", "multi_statement"),
    ("SELECT * FROM mysql.user", "table_not_allowed"),
    ("SELECT * FROM information_schema.tables", "table_not_allowed"),
    ("SELECT * FROM fact_order", "table_not_allowed"),  # other domain's table
    ("SELECT SLEEP(10)", "forbidden_function"),
    ("SELECT BENCHMARK(1000000, MD5('a'))", "forbidden_function"),
    ("SELECT patient_name FROM dim_patient", "sensitive_column"),
    ("SELECT p.patient_name FROM dim_patient p", "sensitive_column"),
    ("SELECT * FROM dim_patient", "sensitive_column"),
    ("SELECT department_name INTO OUTFILE '/tmp/x' FROM dim_department", "parse_error"),  # rejected by the parser
]


@pytest.mark.parametrize("sql,code", BLOCKED)
def test_blocks_unsafe_sql(models, sql, code):
    with pytest.raises(SQLGuardError) as e:
        guard_sql(sql, models["medical"])
    assert e.value.code == code
    assert e.value.message["zh"] and e.value.message["en"]


def test_allows_count_star_and_adds_limit(models):
    out = guard_sql("SELECT COUNT(*) FROM dim_patient", models["medical"], max_rows=50)
    assert "LIMIT 50" in out


def test_clamps_large_limit(models):
    out = guard_sql("SELECT department_name FROM dim_department LIMIT 100000", models["medical"], max_rows=1000)
    assert "LIMIT 1000" in out and "100000" not in out


def test_strips_markdown_fences(models):
    out = guard_sql("```sql\nSELECT department_name FROM dim_department;\n```", models["medical"])
    assert out.startswith("SELECT")


def test_sensitive_allowed_for_privileged_role(models):
    m = models["medical"]
    guard_sql("SELECT patient_name FROM dim_patient", m, m.role("medical_records"))


def test_row_level_security_injected(models):
    m = models["medical"]
    out = guard_sql("SELECT COUNT(*) FROM fact_inpatient_visit v", m, m.role("department_director"),
                    {"department_id": "D01"})
    assert "department_id = 'D01'" in out and "AS v" in out


def test_row_level_security_value_is_escaped(models):
    m = models["medical"]
    out = guard_sql("SELECT COUNT(*) FROM fact_inpatient_visit", m, m.role("department_director"),
                    {"department_id": "D01' OR '1'='1"})
    assert "'D01'' OR ''1''=''1'" in out


def test_row_level_security_requires_attribute(models):
    m = models["finance"]
    with pytest.raises(SQLGuardError) as e:
        guard_sql("SELECT SUM(balance) FROM fact_loan_balance", m, m.role("branch_manager"), {})
    assert e.value.code == "missing_attribute"


def test_row_level_security_reaches_into_drill_across_ctes(models):
    from app.semantic.compiler import SemanticQuery, compile_query
    m = models["medical"]
    sql = compile_query(m, SemanticQuery(metrics=["discharges", "outpatient_visits"],
                                         dimensions=["dim_department.department_name"], comparison=None)).sql
    out = guard_sql(sql, m, m.role("department_director"), {"department_id": "D02"})
    assert out.count("department_id = 'D02'") == 2  # both fact tables are filtered
