"""Authentication & data-access entitlements (认证与数据权限).

The role and row-level-security attributes used by the SQL guard must come from a trusted identity, not
from the request body. In `jwt` mode they are read from the token claim `data_access`:

    {"sub": "u123", "name": "...", "data_access": {"finance": {"role": "branch_manager",
                                                               "attributes": {"branch_id": "B03"}}}}
"""
from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import jwt
import yaml
from fastapi import HTTPException, Request

from app.conf.app_config import ROOT, AuthConfig, app_config


@dataclass
class Principal:
    user: str
    name: str = ""
    data_access: dict[str, dict[str, Any]] | None = None  # None = unrestricted (auth mode "none")
    claims: dict[str, Any] = field(default_factory=dict)

    @property
    def is_reviewer(self) -> bool:
        """Analysts who work the review queue (claim `reviewer: true`); everyone in dev mode."""
        return self.data_access is None or bool(self.claims.get("reviewer"))

    def access(self, domain: str) -> dict[str, Any] | None:
        if self.data_access is None:
            return None
        if domain not in self.data_access:
            raise HTTPException(403, f"no access to domain {domain!r} / 无权访问该数据域")
        return self.data_access[domain]


ANONYMOUS = Principal(user="anonymous")


def load_demo_users(path: Path = ROOT / "conf" / "demo_users.yaml") -> list[dict]:
    return (yaml.safe_load(path.read_text(encoding="utf-8")) or {}).get("users", []) if path.exists() else []


def _secret(cfg: AuthConfig) -> str:
    if not cfg.jwt_secret:
        raise HTTPException(500, "JWT_SECRET is not configured")
    return cfg.jwt_secret


def issue_token(user: dict, cfg: AuthConfig = app_config.auth) -> str:
    now = dt.datetime.now(dt.timezone.utc)
    claims = {"sub": user["username"], "name": user.get("name"), "data_access": user.get("data_access", {}),
              "reviewer": bool(user.get("reviewer")),
              "iat": now, "exp": now + dt.timedelta(minutes=cfg.token_ttl_minutes)}
    if cfg.jwt_audience:
        claims["aud"] = cfg.jwt_audience
    return jwt.encode(claims, _secret(cfg), algorithm=cfg.jwt_algorithm)


def verify_token(token: str, cfg: AuthConfig = app_config.auth) -> Principal:
    try:
        claims = jwt.decode(token, _secret(cfg), algorithms=[cfg.jwt_algorithm],
                            audience=cfg.jwt_audience or None,
                            options={"require": ["exp", "sub"], "verify_aud": bool(cfg.jwt_audience)})
    except jwt.PyJWTError as e:
        raise HTTPException(401, f"invalid token: {e}") from e
    name = claims.get("name")
    if isinstance(name, dict):
        name = name.get("zh") or name.get("en")
    return Principal(user=str(claims["sub"]), name=name or "", data_access=claims.get("data_access") or {},
                     claims=claims)


async def current_principal(request: Request) -> Principal:
    cfg = app_config.auth
    if cfg.mode == "none":
        return ANONYMOUS
    header = request.headers.get("authorization", "")
    if not header.lower().startswith("bearer "):
        raise HTTPException(401, "missing bearer token / 未登录")
    return verify_token(header.split(" ", 1)[1].strip(), cfg)
