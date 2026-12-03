"""Observability: LLM usage, per-step timings, rolling service metrics, audit log (可观测性与审计)."""
from __future__ import annotations

import asyncio
import json
import statistics
import time
from collections import Counter, deque
from pathlib import Path
from typing import Any

from langchain_core.callbacks import AsyncCallbackHandler

from app.conf.app_config import ROOT


class LLMUsage(AsyncCallbackHandler):
    """Counts LLM calls and tokens for one request (propagated through LangGraph's run config)."""

    def __init__(self):
        self.calls = 0
        self.input_tokens = 0
        self.output_tokens = 0
        self.models: Counter = Counter()

    async def on_llm_end(self, response, **kwargs) -> None:
        self.calls += 1
        for gens in response.generations:
            for g in gens:
                usage = getattr(getattr(g, "message", None), "usage_metadata", None) or {}
                self.input_tokens += usage.get("input_tokens", 0) or 0
                self.output_tokens += usage.get("output_tokens", 0) or 0
        name = (response.llm_output or {}).get("model_name") if response.llm_output else None
        if name:
            self.models[name] += 1

    def summary(self) -> dict:
        return {"llm_calls": self.calls, "input_tokens": self.input_tokens, "output_tokens": self.output_tokens}


class StepTimer:
    """Turns progress events into per-step durations. 记录各步骤耗时。"""

    def __init__(self):
        self.started: dict[str, float] = {}
        self.durations: dict[str, float] = {}

    def observe(self, event: dict) -> None:
        if event.get("type") != "progress":
            return
        key = event["step"] + (f"#{event['attempt']}" if event.get("attempt") else "")
        if event["status"] == "running":
            self.started[key] = time.perf_counter()
        elif key in self.started:
            self.durations[key] = round((time.perf_counter() - self.started.pop(key)) * 1000)


class ServiceMetrics:
    """Rolling in-memory metrics for /api/metrics (last N requests). 服务指标。"""

    def __init__(self, window: int = 1000):
        self.records: deque[dict] = deque(maxlen=window)
        self.started_at = time.time()

    def add(self, record: dict) -> None:
        self.records.append(record)

    def snapshot(self, cache_stats: dict | None = None) -> dict:
        rs = list(self.records)
        lat = sorted(r["latency_ms"] for r in rs)

        def pct(p):
            return lat[min(len(lat) - 1, int(p * len(lat)))] if lat else None

        steps: dict[str, list[float]] = {}
        for r in rs:
            for k, v in (r.get("steps") or {}).items():
                steps.setdefault(k.split("#")[0], []).append(v)
        return {
            "uptime_s": round(time.time() - self.started_at),
            "requests": len(rs),
            "status": dict(Counter(r["status"] for r in rs)),
            "path": dict(Counter(r.get("path") or "none" for r in rs)),
            "domains": dict(Counter(r["domain"] for r in rs)),
            "languages": dict(Counter(r.get("lang") or "?" for r in rs)),
            "latency_ms": {"p50": pct(0.5), "p95": pct(0.95), "max": lat[-1] if lat else None},
            "avg_llm_calls": round(statistics.mean(r.get("llm_calls", 0) for r in rs), 2) if rs else None,
            "avg_tokens": round(statistics.mean(r.get("input_tokens", 0) + r.get("output_tokens", 0) for r in rs))
            if rs else None,
            "step_latency_ms_p50": {k: statistics.median(v) for k, v in steps.items()},
            "cache": cache_stats,
        }


class AuditLog:
    """Append-only JSONL audit trail: who asked what, which SQL ran, how many rows. 审计日志。"""

    def __init__(self, path: str):
        p = Path(path)
        self.path = p if p.is_absolute() else ROOT / p
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = asyncio.Lock()

    async def write(self, record: dict[str, Any]) -> None:
        line = json.dumps(record, ensure_ascii=False, default=str) + "\n"
        async with self._lock:
            await asyncio.to_thread(self._append, line)

    def _append(self, line: str) -> None:
        with open(self.path, "a", encoding="utf-8") as f:
            f.write(line)
