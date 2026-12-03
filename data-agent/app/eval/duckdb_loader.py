"""Load MySQL init scripts into an in-memory DuckDB (offline tests / eval without Docker).

把 MySQL 初始化脚本转译后装入内存 DuckDB，用于离线测试与评测（无需 Docker）。
"""
from __future__ import annotations

from pathlib import Path

import logging

import duckdb
import sqlglot

logging.getLogger("sqlglot").setLevel(logging.ERROR)

SKIP_PREFIXES = ("SET ", "CREATE DATABASE", "GRANT ", "USE ", "CREATE USER", "FLUSH ", "ALTER USER", "DROP USER")


def load_mysql_script(con: "duckdb.DuckDBPyConnection", path: Path) -> None:
    text = path.read_text(encoding="utf-8")
    for stmt in sqlglot.parse(text, read="mysql"):
        if stmt is None:
            continue
        raw = stmt.sql(dialect="mysql")
        if raw.upper().startswith(SKIP_PREFIXES) or stmt.key in ("set", "use", "command", "grant"):
            continue
        con.execute(stmt.sql(dialect="duckdb"))


def duckdb_for(script: Path) -> "duckdb.DuckDBPyConnection":
    con = duckdb.connect(":memory:")
    load_mysql_script(con, script)
    return con


def run_mysql_sql(con: "duckdb.DuckDBPyConnection", sql: str) -> tuple[list[str], list[tuple]]:
    """Execute MySQL-dialect SQL on DuckDB by transpiling it first. 先转译再执行。"""
    duck_sql = sqlglot.transpile(sql, read="mysql", write="duckdb")[0]
    cur = con.execute(duck_sql)
    cols = [d[0] for d in cur.description]
    return cols, cur.fetchall()
