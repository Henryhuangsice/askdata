"""Runtime context injected into every node (运行时上下文)."""
from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, field
from typing import Any

from langchain_core.language_models import BaseChatModel

from app.conf.app_config import AgentConfig
from app.core.registry import DomainRuntime
from app.semantic.model import Role


@dataclass
class DataAgentContext:
    runtime: DomainRuntime
    llm: BaseChatModel
    settings: AgentConfig
    role: Role
    attributes: dict[str, Any] = field(default_factory=dict)
    today: dt.date | None = None  # fixed date for reproducible evaluation
    llm_fast: BaseChatModel | None = None  # understanding & answer writing; planning/SQL use `llm`
    review: Any = None  # ReviewStore: low-confidence questions are escalated here
    user: str = "anonymous"

    @property
    def fast_llm(self) -> BaseChatModel:
        return self.llm_fast or self.llm

    @property
    def model(self):
        return self.runtime.model

    def current_date(self) -> dt.date:
        return self.today or dt.date.today()
