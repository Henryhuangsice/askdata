"""LLM helpers (大模型工具)."""
from __future__ import annotations

import json
import re
from pathlib import Path
from string import Template

from langchain.chat_models import init_chat_model
from langchain_core.language_models import BaseChatModel

from app.conf.app_config import LLMConfig

PROMPT_DIR = Path(__file__).parents[2] / "prompts"
LANG_NAME = {"zh": "Chinese (简体中文)", "en": "English"}


_limiter = None


def _rate_limiter(cfg: LLMConfig):
    """Shared client-side limiter for rate-limited (e.g. free-tier) APIs; LLM_RPS=0 disables it."""
    global _limiter
    if cfg.requests_per_second and _limiter is None:
        from langchain_core.rate_limiters import InMemoryRateLimiter
        _limiter = InMemoryRateLimiter(requests_per_second=cfg.requests_per_second, check_every_n_seconds=0.05,
                                       max_bucket_size=1)
    return _limiter


def build_llm(cfg: LLMConfig) -> BaseChatModel:
    return init_chat_model(model=cfg.model_name, model_provider="openai", api_key=cfg.api_key or "EMPTY",
                           base_url=cfg.base_url, temperature=cfg.temperature, timeout=cfg.timeout_s,
                           max_retries=6,  # free tiers rate-limit (HTTP 429); the client backs off and retries
                           rate_limiter=_rate_limiter(cfg), stream_usage=True)


def build_fast_llm(cfg: LLMConfig) -> BaseChatModel | None:
    """Optional second model for understanding/answers (any OpenAI-compatible endpoint, e.g. a private
    Qwen served by vLLM or Ollama). 可选快模型，可指向私有化部署的 OpenAI 兼容接口。"""
    if not cfg.fast_model_name:
        return None
    return init_chat_model(model=cfg.fast_model_name, model_provider="openai",
                           api_key=cfg.fast_api_key or cfg.api_key or "EMPTY",
                           base_url=cfg.fast_base_url or cfg.base_url, temperature=cfg.temperature,
                           timeout=cfg.timeout_s, max_retries=6, rate_limiter=_rate_limiter(cfg), stream_usage=True)


def render(name: str, **kwargs) -> str:
    """Prompts use $placeholders (string.Template) so JSON braces need no escaping."""
    return Template((PROMPT_DIR / f"{name}.prompt").read_text(encoding="utf-8")).safe_substitute(**kwargs)


async def ask(llm: BaseChatModel, prompt: str) -> str:
    msg = await llm.ainvoke(prompt)
    content = msg.content
    if isinstance(content, list):  # some providers return content blocks
        content = "".join(p.get("text", "") if isinstance(p, dict) else str(p) for p in content)
    return str(content).strip()


async def ask_stream(llm: BaseChatModel, prompt: str):
    """Yield text deltas as the model produces them (used for the user-facing answer). 流式返回文本增量。"""
    async for chunk in llm.astream(prompt):
        content = chunk.content
        if isinstance(content, list):
            content = "".join(p.get("text", "") if isinstance(p, dict) else str(p) for p in content)
        if content:
            yield str(content)


def parse_json(text: str):
    """Parse the first JSON object in an LLM reply (tolerates ``` fences and prose). 解析 JSON。"""
    m = re.search(r"```(?:json)?\s*(.*?)```", text, flags=re.S)
    if m:
        text = m.group(1)
    start = text.find("{")
    if start < 0:
        raise ValueError("no JSON object in LLM output")
    depth, in_str, esc = 0, False, False
    for i in range(start, len(text)):
        ch = text[i]
        if in_str:
            if esc:
                esc = False
            elif ch == "\\":
                esc = True
            elif ch == '"':
                in_str = False
        elif ch == '"':
            in_str = True
        elif ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                return json.loads(text[start:i + 1])
    raise ValueError("unterminated JSON object in LLM output")
