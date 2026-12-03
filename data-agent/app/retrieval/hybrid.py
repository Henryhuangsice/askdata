"""Hybrid retrieval: Qdrant (dense) + Elasticsearch (BM25, zh ik + en analyzers) + lexical, fused with RRF.

混合召回：向量（Qdrant）+ 关键词（ES，中文 ik / 英文 english 分词）+ 内存词法匹配，用 RRF 融合。
All embeddings for a question are computed in ONE batch call, and Qdrant / ES are queried with
batch APIs (query_batch_points / msearch) to keep latency low.
"""
from __future__ import annotations

import asyncio
from collections import defaultdict

from app.core.log import logger
from qdrant_client import AsyncQdrantClient, models

from app.retrieval.documents import Doc, Hit, RetrievalResult
from app.retrieval.lexical import LexicalRetriever

RRF_K = 60
# TEI counts every input of a request against MAX_CONCURRENT_REQUESTS (64 in deploy/docker-compose.yaml)
# and answers 429 above it: send at most EMBED_BATCH texts per call and EMBED_CALLS calls at a time.
EMBED_BATCH = 16
EMBED_CALLS = 4
KINDS = ("table", "column", "metric", "value", "example")


class VectorIndex:
    def __init__(self, client: AsyncQdrantClient, embeddings, collection: str, dim: int):
        self.client = client
        self.embeddings = embeddings
        self.collection = collection
        self.dim = dim
        self._slots = asyncio.Semaphore(EMBED_CALLS)  # shared by concurrent questions

    async def ensure(self):
        if not await self.client.collection_exists(self.collection):
            await self.client.create_collection(
                self.collection, vectors_config=models.VectorParams(size=self.dim, distance=models.Distance.COSINE))
            for f in ("domain", "kind"):
                await self.client.create_payload_index(self.collection, f, models.PayloadSchemaType.KEYWORD)

    async def _embed(self, texts: list[str]) -> list[list[float]]:
        vectors: list[list[float]] = []
        for i in range(0, len(texts), EMBED_BATCH):
            async with self._slots:  # in-flight inputs stay ≤ EMBED_BATCH × EMBED_CALLS
                vectors += await self.embeddings.aembed_documents(texts[i:i + EMBED_BATCH])
        return vectors

    async def rebuild(self, domain: str, docs: list[Doc], batch: int = EMBED_BATCH):
        await self.ensure()
        await self.client.delete(self.collection, points_selector=models.FilterSelector(filter=models.Filter(
            must=[models.FieldCondition(key="domain", match=models.MatchValue(value=domain))])))
        # values are matched lexically/BM25; embedding every value is wasteful
        docs = [d for d in docs if d.kind != "value"]
        for i in range(0, len(docs), batch):
            chunk = docs[i:i + batch]
            vectors = await self._embed([d.text for d in chunk])
            await self.client.upsert(self.collection, points=[
                models.PointStruct(id=d.point_id(domain), vector=v,
                                   payload={"domain": domain, "kind": d.kind, "ref": d.ref, "text": d.text})
                for d, v in zip(chunk, vectors)])

    async def search(self, domain: str, terms: list[str], kinds: list[str], limit: int, threshold: float):
        vectors = await self._embed(terms)
        flt = models.Filter(must=[
            models.FieldCondition(key="domain", match=models.MatchValue(value=domain)),
            models.FieldCondition(key="kind", match=models.MatchAny(any=kinds))])
        responses = await self.client.query_batch_points(self.collection, requests=[
            models.QueryRequest(query=v, filter=flt, limit=limit, score_threshold=threshold, with_payload=True)
            for v in vectors])
        lists = []
        for term, resp in zip(terms, responses):
            lists.append([Hit(p.payload["kind"], p.payload["ref"], p.score, matched=term) for p in resp.points])
        return lists


class KeywordIndex:
    def __init__(self, client, index: str):
        self.client = client
        self.index = index

    async def ensure(self):
        if await self.client.indices.exists(index=self.index):
            return
        props = {
            "domain": {"type": "keyword"}, "kind": {"type": "keyword"}, "ref": {"type": "keyword"},
            "value": {"type": "keyword"},
            "text": {"type": "text", "analyzer": "ik_max_word", "search_analyzer": "ik_smart",
                     "fields": {"en": {"type": "text", "analyzer": "english"}, "raw": {"type": "keyword"}}},
        }
        try:
            await self.client.indices.create(index=self.index, mappings={"dynamic": False, "properties": props})
        except Exception as e:  # ik plugin missing → standard analyzer
            logger.warning(f"ik analyzer unavailable ({e}); falling back to standard analyzer")
            props["text"]["analyzer"] = props["text"]["search_analyzer"] = "standard"
            await self.client.indices.create(index=self.index, mappings={"dynamic": False, "properties": props})

    async def rebuild(self, domain: str, docs: list[Doc], batch: int = 500):
        await self.ensure()
        await self.client.delete_by_query(index=self.index, query={"term": {"domain": domain}}, refresh=True)
        for i in range(0, len(docs), batch):
            ops = []
            for d in docs[i:i + batch]:
                ops.append({"index": {"_index": self.index, "_id": d.point_id(domain)}})
                ops.append({"domain": domain, "kind": d.kind, "ref": d.ref, "text": d.text,
                            "value": None if d.value is None else str(d.value)})
            await self.client.bulk(operations=ops, refresh=True)

    async def search(self, domain: str, terms: list[str], kinds: list[str], limit: int):
        body = []
        for term in terms:
            body.append({"index": self.index})
            body.append({"size": limit, "query": {"bool": {
                "filter": [{"term": {"domain": domain}}, {"terms": {"kind": kinds}}],
                "should": [{"term": {"text.raw": {"value": term, "boost": 5}}},
                           {"multi_match": {"query": term, "fields": ["text", "text.en"]}}],
                "minimum_should_match": 1}}})
        resp = await self.client.msearch(searches=body)
        lists = []
        for term, r in zip(terms, resp["responses"]):
            hits = []
            for h in r.get("hits", {}).get("hits", []):
                s = h["_source"]
                hits.append(Hit(s["kind"], s["ref"], h["_score"], matched=term, value=s.get("value")))
            lists.append(hits)
        return lists


def rrf_fuse(lists: list[list[Hit]], top_k: dict[str, int], weights: list[float] | None = None) -> RetrievalResult:
    """Reciprocal Rank Fusion across result lists, ranked per kind. 倒数排名融合。"""
    scores: dict[tuple, float] = defaultdict(float)
    best: dict[tuple, Hit] = {}
    for i, lst in enumerate(lists):
        w = weights[i] if weights else 1.0
        per_kind_rank: dict[str, int] = defaultdict(int)
        for h in sorted(lst, key=lambda x: -x.score):
            key = (h.kind, h.ref, None if h.value is None else str(h.value))
            rank = per_kind_rank[h.kind]
            per_kind_rank[h.kind] += 1
            scores[key] += w / (RRF_K + rank + 1)
            if key not in best:
                best[key] = h
    by_kind: dict[str, list[Hit]] = defaultdict(list)
    for key, s in scores.items():
        h = best[key]
        by_kind[h.kind].append(Hit(h.kind, h.ref, s, matched=h.matched, value=h.value))
    result = RetrievalResult()
    for kind in KINDS:
        hits = sorted(by_kind.get(kind, []), key=lambda x: -x.score)
        setattr(result, kind + "s", hits[: top_k.get(kind, 10)])
    return result


class HybridRetriever:
    def __init__(self, domain: str, vector: VectorIndex | None, keyword: KeywordIndex | None,
                 lexical: LexicalRetriever, threshold: float = 0.5):
        self.domain = domain
        self.vector = vector
        self.keyword = keyword
        self.lexical = lexical
        self.threshold = threshold

    async def search(self, terms: list[str], top_k: dict[str, int]) -> RetrievalResult:
        lex = self.lexical.search(terms, top_k={k: 50 for k in KINDS})
        lists: list[list[Hit]] = [lex.tables + lex.columns + lex.metrics + lex.values + lex.examples]
        weights = [1.5]
        tasks = []
        if self.vector:
            tasks.append(self.vector.search(self.domain, terms, ["table", "column", "metric", "example"], 8,
                                            self.threshold))
        if self.keyword:
            tasks.append(self.keyword.search(self.domain, terms, list(KINDS), 8))
        for res in await asyncio.gather(*tasks, return_exceptions=True):
            if isinstance(res, Exception):
                logger.warning(f"retrieval backend failed, continuing with the others: {res}")
                continue
            lists.extend(res)
            weights.extend([1.0] * len(res))
        return rrf_fuse(lists, top_k, weights)
