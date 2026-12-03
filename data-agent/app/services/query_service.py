"""Runs the agent graph and streams Server-Sent Events; records audit + metrics. 运行智能体并推送 SSE。"""
from __future__ import annotations

import datetime as dt
import json
import time
from typing import AsyncIterator

from langchain_core.language_models import BaseChatModel

from app.agent.context import DataAgentContext
from app.agent.graph import graph
from app.api.schemas.query_schema import QuerySchema
from app.conf.app_config import app_config
from app.core.auth import Principal
from app.core.context import request_id_ctx_var
from app.core.i18n import detect_language, message
from app.core.log import logger
from app.core.observability import AuditLog, LLMUsage, ServiceMetrics, StepTimer
from app.core.registry import DomainRegistry


def sse(event: dict) -> str:
    return f"data: {json.dumps(event, ensure_ascii=False, default=str)}\n\n"


class QueryService:
    def __init__(self, registry: DomainRegistry, llm: BaseChatModel, llm_fast: BaseChatModel | None = None,
                 metrics: ServiceMetrics | None = None, audit: AuditLog | None = None, review=None):
        self.registry = registry
        self.llm = llm
        self.llm_fast = llm_fast
        self.metrics = metrics
        self.audit = audit
        self.review = review

    def resolve_access(self, req: QuerySchema, principal: Principal, rt):
        """Role + RLS attributes: from the identity when authenticated, from the request in dev mode."""
        granted = principal.access(rt.model.domain.name)
        if granted is None:  # auth mode "none" (development)
            role = rt.model.role(req.role)
            attrs = req.attributes
        else:
            role = rt.model.role(granted.get("role"))
            attrs = granted.get("attributes") or {}
        return role, {k: v for k, v in attrs.items() if k in role.attributes}

    async def stream(self, req: QuerySchema, principal: Principal) -> AsyncIterator[str]:
        t0 = time.perf_counter()
        domain = req.domain or app_config.agent.default_domain
        rt = self.registry.get(domain)
        lang = detect_language(req.query)
        if rt is None:
            yield sse({"type": "error", "code": "unknown_domain", "message": message("unknown_domain")})
            return
        role, attributes = self.resolve_access(req, principal, rt)
        ctx = DataAgentContext(runtime=rt, llm=self.llm, llm_fast=self.llm_fast, settings=app_config.agent,
                               role=role, attributes=attributes, review=self.review, user=principal.user)
        usage, timer = LLMUsage(), StepTimer()
        record = {"ts": dt.datetime.now().isoformat(timespec="seconds"), "request_id": str(request_id_ctx_var.get()),
                  "user": principal.user, "domain": domain, "role": role.name, "attributes": attributes,
                  "question": req.query, "lang": lang, "edited_plan": bool(req.plan), "status": "ok"}
        yield sse({"type": "start", "domain": domain, "role": role.name, "lang": lang, "user": principal.user,
                   "request_id": record["request_id"]})
        try:
            async for event in graph.astream(
                    {"query": req.query, "history": [t.model_dump() for t in req.history],
                     **({"plan": req.plan} if req.plan else {})},
                    context=ctx, stream_mode="custom", config={"callbacks": [usage]}):
                timer.observe(event)
                t = event.get("type")
                if t == "sql":
                    record["sql"], record["path"] = event["sql"], event.get("source")
                elif t == "result":
                    record["rows"] = len(event.get("rows") or [])
                elif t == "error":
                    record["status"], record["error_code"] = "error", event.get("code")
                elif t == "message":
                    record["status"] = event.get("kind") or "message"
                elif t == "confidence":
                    record["confidence"], record["confidence_score"] = event.get("level"), event.get("score")
                elif t == "abstain":
                    record["status"], record["ticket_id"] = "abstained", event.get("ticket_id")
                elif t == "privacy":
                    record["suppressed_rows"] = event.get("suppressed_rows")
                elif t == "progress" and event.get("step") == "attribute":
                    record["path"] = "attribution"
                yield sse(event)
        except Exception as e:
            logger.exception(f"query failed: {e}")
            record["status"], record["error_code"] = "error", "internal_error"
            yield sse({"type": "error", "code": "internal_error", "message": message("internal_error"),
                       "detail": str(e)})
        record.update(latency_ms=round((time.perf_counter() - t0) * 1000), steps=timer.durations, **usage.summary())
        yield sse({"type": "done", "elapsed_ms": record["latency_ms"], "steps_ms": timer.durations,
                   **usage.summary()})
        if self.metrics:
            self.metrics.add(record)
        if self.audit:
            try:
                await self.audit.write(record)
            except Exception as e:  # never fail a user request because of logging
                logger.error(f"audit write failed: {e}")
