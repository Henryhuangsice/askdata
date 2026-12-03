from typing import Any, Literal

from pydantic import BaseModel, Field


class Turn(BaseModel):
    role: Literal["user", "assistant"]
    content: str


class QuerySchema(BaseModel):
    query: str = Field(min_length=1, max_length=2000)
    domain: str | None = None
    history: list[Turn] = Field(default_factory=list, max_length=40)
    # Demo only: in production the role and attributes come from the authenticated user, not the request.
    # 演示用：生产环境中角色与属性应来自登录身份，而不是请求参数。
    role: str | None = None
    attributes: dict[str, Any] = Field(default_factory=dict)
    # A semantic query edited by the user; when given it is executed directly (no LLM planning).
    # 用户编辑后的语义查询；提供时直接执行，不再经过大模型规划。
    plan: dict[str, Any] | None = None
