"""Startup / shutdown: build one runtime per domain pack. 启动时为每个领域包构建运行时。"""
from contextlib import asynccontextmanager

from fastapi import FastAPI
from app.core.log import logger

from app.agent.llm import build_fast_llm, build_llm
from app.core.cache import CachedWarehouse, TTLCache
from app.core.observability import AuditLog, ServiceMetrics
from app.clients.embedding_client_manager import embedding_client_manager
from app.clients.es_client_manager import es_client_manager
from app.clients.mysql_client_manager import meta_db_manager, warehouse_engines
from app.clients.qdrant_client_manager import qdrant_client_manager
from app.conf.app_config import app_config
from app.core.registry import DomainRegistry, build_runtime, registry
from app.retrieval.hybrid import KeywordIndex, VectorIndex


result_cache = TTLCache(app_config.ops.cache_ttl_s, app_config.ops.cache_max_entries)


async def init_registry(target: DomainRegistry) -> None:
    cfg = app_config
    vector = keyword = None
    if cfg.agent.retrieval_backend == "hybrid":
        embedding_client_manager.init()
        qdrant_client_manager.init()
        es_client_manager.init()
        vector = VectorIndex(qdrant_client_manager.client, embedding_client_manager.client,
                             cfg.qdrant.collection, cfg.qdrant.embedding_size)
        keyword = KeywordIndex(es_client_manager.client, cfg.es.index_name)
    for model, examples in DomainRegistry.discover(cfg.domains_path):
        if cfg.agent.warehouse_backend == "duckdb":
            from app.eval.datasets import domain_duckdb
            from app.warehouse.executor import DuckDBWarehouse
            wh = DuckDBWarehouse(domain_duckdb(model.domain.name))
        else:
            wh = warehouse_engines.warehouse(model.domain.database)
        if cfg.ops.cache_ttl_s > 0:
            wh = CachedWarehouse(wh, result_cache, model.domain.name)
        rt = await build_runtime(model, examples, wh, vector, keyword, cfg.agent.vector_score_threshold)
        target.add(rt)
        logger.info(f"domain {model.domain.name} ready={rt.ready} tables={len(model.tables)} "
                    f"metrics={len(model.metrics)} values={sum(len(v) for v in rt.values.values())}")


@asynccontextmanager
async def lifespan(app: FastAPI):
    app.state.llm = build_llm(app_config.llm)
    app.state.llm_fast = build_fast_llm(app_config.llm)
    app.state.metrics = ServiceMetrics()
    app.state.audit = AuditLog(app_config.ops.audit_log)
    app.state.cache = result_cache
    from app.review.store import ReviewStore
    db = app_config.ops.review_db
    app.state.review = ReviewStore(db if db.startswith("/") else app_config.domains_path.parent / db)
    if app_config.auth.mode == "demo":
        logger.warning("AUTH_MODE=demo: demo logins without passwords are enabled — never use in production")
    if not app_config.llm.api_key:
        logger.warning("LLM_API_KEY is empty: set it in the environment or .env / 未配置 LLM_API_KEY")
    await init_registry(registry)
    yield
    await qdrant_client_manager.close()
    await es_client_manager.close()
    await warehouse_engines.close()
    await meta_db_manager.close()
