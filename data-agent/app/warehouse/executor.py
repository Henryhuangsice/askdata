"""Warehouse executors (数仓执行器).

`MySQLWarehouse` runs on a read-only session with a server-side statement timeout.
`DuckDBWarehouse` runs the same MySQL-dialect SQL on an in-memory DuckDB (offline tests / eval).
"""
from __future__ import annotations

import asyncio
import datetime as dt
import re
from decimal import Decimal
from typing import Any, Protocol

import sqlglot
from sqlalchemy import event, text
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine

from app.conf.app_config import DBConfig

IDENT = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


def _ident(name: str) -> str:
    if not IDENT.match(name):
        raise ValueError(f"invalid identifier {name!r}")
    return name


def jsonable(v: Any) -> Any:
    if isinstance(v, Decimal):
        f = float(v)
        return int(f) if f.is_integer() and v == v.to_integral_value() and abs(f) < 2 ** 53 else f
    if isinstance(v, (dt.datetime, dt.date, dt.time)):
        return v.isoformat()
    if isinstance(v, bytes):
        return v.decode("utf-8", errors="replace")
    return v


class Warehouse(Protocol):
    dialect: str

    async def explain(self, sql: str) -> None: ...

    async def execute(self, sql: str) -> tuple[list[str], list[list[Any]]]: ...

    async def column_types(self, table: str) -> dict[str, str]: ...

    async def distinct_values(self, table: str, column: str, limit: int) -> list[Any]: ...

    async def version(self) -> str: ...


def mysql_async_engine(url: str, **kw) -> AsyncEngine:
    """asyncmy engine with a working pre-ping.

    SQLAlchemy's pymysql-based dialect decides how to call ``ping()`` by inspecting the
    installed *pymysql* package; with pymysql >= 2.2.8 it calls ``ping()`` with no argument,
    which asyncmy's adapter rejects, so every reused pooled connection fails. asyncmy always
    accepts ``ping(False)``, so pin that.
    """
    engine = create_async_engine(url, pool_size=5, pool_pre_ping=True, **kw)
    engine.sync_engine.dialect._send_false_to_ping = True
    return engine


class MySQLWarehouse:
    dialect = "mysql"

    def __init__(self, engine: AsyncEngine, timeout_ms: int = 15000):
        self.engine = engine
        self.timeout_s = timeout_ms / 1000 + 2

    @staticmethod
    def create_engine(cfg: DBConfig, database: str, timeout_ms: int) -> AsyncEngine:
        url = (f"mysql+asyncmy://{cfg.user}:{cfg.password}@{cfg.host}:{cfg.port}/{_ident(database)}"
               f"?charset=utf8mb4")
        engine = mysql_async_engine(url, pool_recycle=1800)

        @event.listens_for(engine.sync_engine, "connect")
        def _session_guard(dbapi_conn, _record):  # 只读会话 + 服务器端超时
            cur = dbapi_conn.cursor()
            cur.execute("SET SESSION TRANSACTION READ ONLY")
            cur.execute(f"SET SESSION max_execution_time = {int(timeout_ms)}")
            cur.close()

        return engine

    async def _run(self, sql: str, params: dict | None = None):
        async with self.engine.connect() as conn:
            result = await asyncio.wait_for(conn.execute(text(sql), params or {}), timeout=self.timeout_s)
            cols = list(result.keys())
            rows = [[jsonable(v) for v in r] for r in result.fetchall()]
            await conn.rollback()
            return cols, rows

    async def explain(self, sql: str) -> None:
        await self._run(f"EXPLAIN {sql}")

    async def execute(self, sql: str):
        return await self._run(sql)

    async def column_types(self, table: str) -> dict[str, str]:
        cols, rows = await self._run(f"SHOW COLUMNS FROM {_ident(table)}")
        return {r[0]: str(r[1]) for r in rows}

    async def distinct_values(self, table: str, column: str, limit: int) -> list[Any]:
        _, rows = await self._run(
            f"SELECT DISTINCT {_ident(column)} FROM {_ident(table)} WHERE {_ident(column)} IS NOT NULL "
            f"LIMIT {int(limit)}")
        return [r[0] for r in rows]

    async def version(self) -> str:
        _, rows = await self._run("SELECT VERSION()")
        return f"MySQL {rows[0][0]}"


class DuckDBWarehouse:
    """Executes MySQL-dialect SQL on DuckDB by transpiling with sqlglot. 用于离线测试与评测。"""
    dialect = "mysql"

    def __init__(self, con):
        self.con = con
        self._lock = asyncio.Lock()

    def _sync(self, sql: str):
        duck = sqlglot.transpile(sql, read="mysql", write="duckdb")[0]
        cur = self.con.cursor()
        cur.execute(duck)
        cols = [d[0] for d in cur.description] if cur.description else []
        rows = [[jsonable(v) for v in r] for r in cur.fetchall()] if cur.description else []
        return cols, rows

    async def _run(self, sql: str):
        async with self._lock:
            return await asyncio.to_thread(self._sync, sql)

    async def explain(self, sql: str) -> None:
        duck = sqlglot.transpile(sql, read="mysql", write="duckdb")[0]
        async with self._lock:
            await asyncio.to_thread(lambda: self.con.cursor().execute(f"EXPLAIN {duck}").fetchall())

    async def execute(self, sql: str):
        return await self._run(sql)

    async def column_types(self, table: str) -> dict[str, str]:
        async with self._lock:
            rows = await asyncio.to_thread(
                lambda: self.con.execute(f"DESCRIBE {_ident(table)}").fetchall())
        return {r[0]: str(r[1]) for r in rows}

    async def distinct_values(self, table: str, column: str, limit: int) -> list[Any]:
        _, rows = await self._run(
            f"SELECT DISTINCT {_ident(column)} FROM {_ident(table)} WHERE {_ident(column)} IS NOT NULL "
            f"LIMIT {int(limit)}")
        return [r[0] for r in rows]

    async def version(self) -> str:
        return "MySQL 8.0 (simulated on DuckDB)"
