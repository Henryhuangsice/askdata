"""Result cache (查询结果缓存).

Keyed by (database, executed SQL). The executed SQL is the *guarded* SQL, which already contains the
caller's row-level-security filters, so users with different entitlements never share entries.
"""
from __future__ import annotations

import time
from collections import OrderedDict
from typing import Any


class TTLCache:
    def __init__(self, ttl_s: int = 300, max_entries: int = 512):
        self.ttl_s = ttl_s
        self.max_entries = max_entries
        self._data: OrderedDict[Any, tuple[float, Any]] = OrderedDict()
        self.hits = 0
        self.misses = 0

    def get(self, key):
        item = self._data.get(key)
        if item is None or time.monotonic() - item[0] > self.ttl_s:
            if item is not None:
                del self._data[key]
            self.misses += 1
            return None
        self._data.move_to_end(key)
        self.hits += 1
        return item[1]

    def put(self, key, value) -> None:
        self._data[key] = (time.monotonic(), value)
        self._data.move_to_end(key)
        while len(self._data) > self.max_entries:
            self._data.popitem(last=False)

    def stats(self) -> dict:
        total = self.hits + self.misses
        return {"entries": len(self._data), "hits": self.hits, "misses": self.misses,
                "hit_rate": round(self.hits / total, 3) if total else None}


class CachedWarehouse:
    """Wraps a warehouse executor; caches `execute` results. 带缓存的数仓执行器。"""

    def __init__(self, inner, cache: TTLCache, namespace: str):
        self.inner = inner
        self.cache = cache
        self.namespace = namespace
        self.dialect = inner.dialect

    async def execute(self, sql: str):
        key = (self.namespace, sql)
        hit = self.cache.get(key)
        if hit is not None:
            return hit
        result = await self.inner.execute(sql)
        self.cache.put(key, result)
        return result

    def __getattr__(self, name):  # explain, column_types, distinct_values, version
        return getattr(self.inner, name)
