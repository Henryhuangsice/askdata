from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel
from starlette.responses import StreamingResponse

from app.api.schemas.query_schema import QuerySchema
from app.conf.app_config import app_config
from app.core.auth import Principal, current_principal, issue_token, load_demo_users
from app.core.registry import registry
from app.semantic.explain import catalog
from app.services.query_service import QueryService

query_router = APIRouter(prefix="/api")


@query_router.post("/query")
async def query(req: QuerySchema, request: Request, principal: Principal = Depends(current_principal)):
    s = request.app.state
    service = QueryService(registry, s.llm, getattr(s, "llm_fast", None), getattr(s, "metrics", None),
                           getattr(s, "audit", None), getattr(s, "review", None))
    if req.domain and registry.get(req.domain):
        principal.access(req.domain)  # 403 before streaming if not entitled
    return StreamingResponse(service.stream(req, principal), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


@query_router.get("/domains")
async def domains(principal: Principal = Depends(current_principal)):
    """Domains the caller may use, with bilingual labels, sample questions and roles. 可访问的数据域。"""
    out = []
    for name, rt in registry.domains.items():
        if principal.data_access is not None and name not in principal.data_access:
            continue
        granted = principal.data_access.get(name) if principal.data_access is not None else None
        roles = [r for r in rt.model.roles if granted is None or r.name == granted.get("role")]
        d = rt.model.domain
        out.append({
            "name": name, "label": d.label.model_dump(), "description": d.description.model_dump(),
            "ready": rt.ready, "error": rt.error,
            "sample_questions": [q.model_dump() for q in d.sample_questions],
            "metrics": [{"name": m.name, "label": m.label.model_dump(), "description": m.description.model_dump()}
                        for m in rt.model.metrics],
            "roles": [{"name": r.name, "label": r.label.model_dump(), "attributes": r.attributes,
                       "allow_sensitive": r.allow_sensitive} for r in roles],
            "granted_attributes": (granted or {}).get("attributes") if granted else None,
            "locked": granted is not None,
        })
    return out


@query_router.get("/domains/{name}/catalog")
async def domain_catalog(name: str, principal: Principal = Depends(current_principal)):
    """Metrics, fields and value suggestions for the plan editor. 口径编辑器所需的目录。"""
    rt = registry.get(name)
    if rt is None:
        raise HTTPException(404, "unknown domain")
    principal.access(name)
    return catalog(rt.model, rt.values)


class DemoLogin(BaseModel):
    username: str


@query_router.get("/auth/config")
async def auth_config():
    users = [{"username": u["username"], "name": u.get("name"), "reviewer": bool(u.get("reviewer")),
              "access": _describe_access(u.get("data_access") or {})}
             for u in load_demo_users()] if app_config.auth.mode == "demo" else []
    return {"mode": app_config.auth.mode, "demo_users": users}


def _describe_access(data_access: dict) -> list[dict]:
    """What a demo persona may see, with labels, for the persona picker. 演示身份的可见范围（用于身份选择）。"""
    out = []
    for name, grant in data_access.items():
        rt = registry.get(name)
        if rt is None:
            continue
        role = next((r for r in rt.model.roles if r.name == grant.get("role")), None)
        out.append({"domain": name, "domain_label": rt.model.domain.label.model_dump(),
                    "role": grant.get("role"), "role_label": role.label.model_dump() if role else None,
                    "attributes": grant.get("attributes") or {}})
    return out


@query_router.post("/auth/demo-login")
async def demo_login(body: DemoLogin):
    """Demo only: issue a token for a predefined persona (no password). 仅演示：为预置身份签发令牌。"""
    if app_config.auth.mode != "demo":
        raise HTTPException(404, "demo login is disabled")
    user = next((u for u in load_demo_users() if u["username"] == body.username), None)
    if user is None:
        raise HTTPException(404, "unknown demo user")
    return {"token": issue_token(user), "user": {"username": user["username"], "name": user.get("name")}}


@query_router.get("/auth/me")
async def me(principal: Principal = Depends(current_principal)):
    return {"user": principal.user, "name": principal.name, "data_access": principal.data_access,
            "is_reviewer": principal.is_reviewer}


@query_router.get("/metrics")
async def metrics(request: Request):
    """Rolling service metrics (latency percentiles, paths, LLM usage, cache). 服务运行指标。"""
    s = request.app.state
    return s.metrics.snapshot(s.cache.stats() if getattr(s, "cache", None) else None)


@query_router.get("/health")
async def health():
    return {"status": "ok", "domains": {n: rt.ready for n, rt in registry.domains.items()}}
