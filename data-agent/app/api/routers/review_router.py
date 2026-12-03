"""Feedback, escalation and the analyst review queue (反馈、转人工与人工审核)."""
from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from app.conf.app_config import app_config
from app.core.auth import Principal, current_principal
from app.core.registry import registry
from app.review.learning import promote
from app.safety.sql_guard import SQLGuardError, guard_sql
from app.semantic.compiler import CompileError, SemanticQuery, compile_query
from app.semantic.explain import explain_both

review_router = APIRouter(prefix="/api")


class Feedback(BaseModel):
    domain: str
    question: str
    rating: Literal["up", "down"]
    comment: str | None = None
    lang: str | None = None
    plan: dict[str, Any] | None = None
    sql: str | None = None
    history: list[dict] = Field(default_factory=list)


class Escalation(BaseModel):
    domain: str
    question: str
    comment: str | None = None
    lang: str | None = None
    plan: dict[str, Any] | None = None
    sql: str | None = None
    history: list[dict] = Field(default_factory=list)


class Resolution(BaseModel):
    plan: dict[str, Any] | None = None  # preferred: a governed semantic query
    sql: str | None = None  # or SQL (checked by the guard)
    note: str | None = None  # reply to the person who asked
    add_to_examples: bool = True
    add_to_eval: bool = False


def _store(request: Request):
    store = getattr(request.app.state, "review", None)
    if store is None:
        raise HTTPException(503, "review store not available")
    return store


def _reviewer(principal: Principal):
    if not principal.is_reviewer:
        raise HTTPException(403, "reviewer only / 仅数据分析师可操作")


@review_router.post("/feedback")
async def feedback(body: Feedback, request: Request, principal: Principal = Depends(current_principal)):
    """👍 / 👎 on an answer. A 👎 opens a review ticket. 点踩自动生成工单。"""
    principal.access(body.domain)
    store = _store(request)
    ticket_id = None
    if body.rating == "down":
        ticket_id = await store.create_ticket(source="user_feedback", user=principal.user, domain=body.domain,
                                              lang=body.lang, question=body.question, history=body.history,
                                              ai_plan=body.plan, ai_sql=body.sql, comment=body.comment)
    await store.add_feedback(user=principal.user, domain=body.domain, question=body.question, rating=body.rating,
                             comment=body.comment, plan=body.plan, sql=body.sql, ticket_id=ticket_id)
    return {"ok": True, "ticket_id": ticket_id}


@review_router.post("/review/escalate")
async def escalate(body: Escalation, request: Request, principal: Principal = Depends(current_principal)):
    """'Ask an analyst' on any question. 转人工。"""
    principal.access(body.domain)
    tid = await _store(request).create_ticket(source="user_escalation", user=principal.user, domain=body.domain,
                                              lang=body.lang, question=body.question, history=body.history,
                                              ai_plan=body.plan, ai_sql=body.sql, comment=body.comment)
    return {"ticket_id": tid}


@review_router.get("/review/tickets")
async def tickets(request: Request, status: str | None = "open", domain: str | None = None,
                  principal: Principal = Depends(current_principal)):
    """Reviewers see the queue; everyone else sees their own tickets. 分析师看队列，提问人看自己的工单。"""
    store = _store(request)
    if principal.is_reviewer:
        rows = await store.list_tickets(status=status or None, domain=domain)
        if principal.data_access is not None:
            rows = [r for r in rows if r["domain"] in principal.data_access]
        return rows
    return await store.list_tickets(status=None, user=principal.user)


@review_router.get("/review/stats")
async def review_stats(request: Request):
    return await _store(request).stats()


@review_router.post("/review/tickets/{tid}/resolve")
async def resolve(tid: int, body: Resolution, request: Request, principal: Principal = Depends(current_principal)):
    """Answer a ticket with a corrected plan or SQL; optionally promote it to examples / eval cases.
    用正确的口径或 SQL 处理工单，并可沉淀为示例与评测用例。"""
    _reviewer(principal)
    store = _store(request)
    t = await store.get(tid)
    if t is None:
        raise HTTPException(404, "unknown ticket")
    rt = registry.get(t["domain"])
    if rt is None:
        raise HTTPException(404, "unknown domain")
    if not body.plan and not body.sql:
        raise HTTPException(422, "plan or sql is required")
    model = rt.model
    lang = t.get("lang") or "zh"
    try:  # validate exactly the way the agent would run it
        if body.plan:
            q = SemanticQuery.model_validate(body.plan)
            gold_sql = compile_query(model, q, lang, allow_sensitive=False).sql
            plan = q.model_dump(mode="json", exclude_defaults=True)
        else:
            gold_sql, plan = body.sql, None
        safe = guard_sql(gold_sql, model, model.roles[0], {}, app_config.agent.max_rows)
        cols, rows = await rt.warehouse.execute(safe)
    except (CompileError, SQLGuardError, ValueError) as e:
        msg = e.message.get(lang) if isinstance(e, SQLGuardError) else str(e)
        raise HTTPException(422, f"resolution does not run: {msg}") from e
    promoted = promote(app_config.domains_path, rt, t, plan, body.sql, gold_sql, body.add_to_examples, body.add_to_eval)
    await store.resolve(tid, plan=plan, sql=None if plan else body.sql, note=body.note, by=principal.user,
                        promoted=promoted)
    return {"ok": True, "promoted": promoted, "preview": {"columns": cols, "rows": rows[:20]},
            "explanation": explain_both(model, SemanticQuery.model_validate(plan)) if plan else None}


@review_router.post("/review/tickets/{tid}/dismiss")
async def dismiss(tid: int, request: Request, principal: Principal = Depends(current_principal)):
    _reviewer(principal)
    store = _store(request)
    if await store.get(tid) is None:
        raise HTTPException(404, "unknown ticket")
    await store.resolve(tid, plan=None, sql=None, note=None, by=principal.user, status="dismissed")
    return {"ok": True}
