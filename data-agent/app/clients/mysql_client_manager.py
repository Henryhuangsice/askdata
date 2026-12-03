"""MySQL engines: one metadata engine (read/write) and one read-only engine per warehouse database."""
from __future__ import annotations

from sqlalchemy.ext.asyncio import AsyncEngine

from app.conf.app_config import DBConfig, app_config
from app.warehouse.executor import MySQLWarehouse, mysql_async_engine


class MetaDBManager:
    def __init__(self, cfg: DBConfig):
        self.cfg = cfg
        self.engine: AsyncEngine | None = None

    def init(self):
        c = self.cfg
        self.engine = mysql_async_engine(
            f"mysql+asyncmy://{c.user}:{c.password}@{c.host}:{c.port}/{c.database}?charset=utf8mb4")

    async def close(self):
        if self.engine:
            await self.engine.dispose()


class WarehouseEngines:
    """Lazily creates a read-only engine per domain database. 每个数据域一个只读连接池。"""

    def __init__(self, cfg: DBConfig, timeout_ms: int):
        self.cfg = cfg
        self.timeout_ms = timeout_ms
        self.engines: dict[str, AsyncEngine] = {}

    def warehouse(self, database: str) -> MySQLWarehouse:
        if database not in self.engines:
            self.engines[database] = MySQLWarehouse.create_engine(self.cfg, database, self.timeout_ms)
        return MySQLWarehouse(self.engines[database], self.timeout_ms)

    async def close(self):
        for e in self.engines.values():
            await e.dispose()
        self.engines.clear()


meta_db_manager = MetaDBManager(app_config.db_meta)
warehouse_engines = WarehouseEngines(app_config.db_dw, app_config.agent.query_timeout_ms)
