"""Build the metadata knowledge base for one or all domains (构建元数据知识库).

1. validate the domain pack (semantic_model.yaml / examples.yaml)
2. introspect the warehouse: column types, example values, distinct values of synced columns
3. write the catalog to the meta DB (semantic_object)
4. (hybrid backend) rebuild the Qdrant vector index and the Elasticsearch BM25 index for the domain

uv run python -m app.scripts.build_meta_knowledge --domain all
"""
from __future__ import annotations

import asyncio
import json
from argparse import ArgumentParser

from sqlalchemy import text

from app.clients.embedding_client_manager import embedding_client_manager
from app.clients.es_client_manager import es_client_manager
from app.clients.mysql_client_manager import meta_db_manager, warehouse_engines
from app.clients.qdrant_client_manager import qdrant_client_manager
from app.conf.app_config import app_config
from app.core.log import logger
from app.core.registry import DomainRegistry, introspect
from app.retrieval.documents import build_documents
from app.retrieval.hybrid import KeywordIndex, VectorIndex
from app.semantic.model import SemanticModel


def catalog_rows(model: SemanticModel) -> list[dict]:
    d = model.domain.name
    rows = []
    for t in model.tables:
        rows.append({"kind": "table", "object_id": t.name, "name": t.name, "label": t.label,
                     "payload": t.model_dump(exclude={"columns"})})
        for c in t.columns:
            rows.append({"kind": "column", "object_id": f"{t.name}.{c.name}", "name": c.name, "label": c.label,
                         "payload": {**c.model_dump(exclude={"examples"} if c.sensitive else set()), "table": t.name}})
    for m in model.metrics:
        rows.append({"kind": "metric", "object_id": m.name, "name": m.name, "label": m.label,
                     "payload": {**m.model_dump(), "columns": model.metric_columns(m.name)}})
    for r in model.roles:
        rows.append({"kind": "role", "object_id": r.name, "name": r.name, "label": r.label, "payload": r.model_dump()})
    return [{"domain": d, "kind": r["kind"], "object_id": r["object_id"], "name": r["name"],
             "label_zh": r["label"].zh, "label_en": r["label"].en,
             "payload": json.dumps(r["payload"], ensure_ascii=False, default=str)} for r in rows]


async def build(domain: str, skip_index: bool) -> None:
    meta_db_manager.init()
    hybrid = app_config.agent.retrieval_backend == "hybrid" and not skip_index
    vector = keyword = None
    if hybrid:
        embedding_client_manager.init()
        qdrant_client_manager.init()
        es_client_manager.init()
        vector = VectorIndex(qdrant_client_manager.client, embedding_client_manager.client,
                             app_config.qdrant.collection, app_config.qdrant.embedding_size)
        keyword = KeywordIndex(es_client_manager.client, app_config.es.index_name)
    try:
        for model, examples in DomainRegistry.discover(app_config.domains_path):
            name = model.domain.name
            if domain not in ("all", name):
                continue
            logger.info(f"[{name}] validating pack and introspecting warehouse {model.domain.database}")
            wh = warehouse_engines.warehouse(model.domain.database)
            catalog, values = await introspect(model, wh)
            model.apply_catalog(catalog)

            rows = catalog_rows(model)
            async with meta_db_manager.engine.begin() as conn:
                await conn.execute(text("DELETE FROM semantic_object WHERE domain = :d"), {"d": name})
                await conn.execute(text(
                    "INSERT INTO semantic_object (domain, kind, object_id, name, label_zh, label_en, payload) "
                    "VALUES (:domain, :kind, :object_id, :name, :label_zh, :label_en, :payload)"), rows)
            logger.info(f"[{name}] catalog saved: {len(rows)} objects")

            if hybrid:
                docs = build_documents(model, values, examples)
                await vector.rebuild(name, docs)
                await keyword.rebuild(name, docs)
                logger.info(f"[{name}] indexed {len(docs)} documents "
                            f"({sum(1 for d in docs if d.kind == 'value')} values) into Qdrant + Elasticsearch")
    finally:
        await warehouse_engines.close()
        await meta_db_manager.close()
        await qdrant_client_manager.close()
        await es_client_manager.close()
    logger.info("metadata knowledge base built / 元数据知识库构建完成")


if __name__ == "__main__":
    p = ArgumentParser()
    p.add_argument("--domain", default="all")
    p.add_argument("--skip-index", action="store_true", help="only refresh the meta DB catalog")
    args = p.parse_args()
    asyncio.run(build(args.domain, args.skip_index))
