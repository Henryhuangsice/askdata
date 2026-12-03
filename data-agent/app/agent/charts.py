"""Deterministic chart recommendation (图表推荐，规则化、可预期).

kpi   – a single row of numbers
line  – a time column (from the semantic plan or a date-like column) + numeric columns
bar   – one category column + 1..3 numeric columns (optionally a second category as series)
table – everything else
"""
from __future__ import annotations

import re
from typing import Any

_PERIOD = re.compile(r"^\d{4}(-\d{2}(-\d{2})?|-Q[1-4]|-W\d{2})?$")


def _is_num(v: Any) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def recommend_chart(columns: list[str], rows: list[list], output_columns: list[dict] | None = None) -> dict:
    meta = {c["alias"]: c for c in (output_columns or [])}
    formats = {a: c.get("format") for a, c in meta.items() if c.get("format")}
    if not rows or not columns:
        return {"type": "table", "formats": formats}

    numeric, category = [], []
    for i, col in enumerate(columns):
        vals = [r[i] for r in rows if r[i] is not None]
        kind = meta.get(col, {}).get("kind")
        if kind == "metric" or (kind is None and vals and all(_is_num(v) for v in vals)):
            numeric.append(col)
        else:
            category.append(col)

    if not numeric:
        return {"type": "table", "formats": formats}
    if len(rows) == 1:
        return {"type": "kpi", "y": numeric, "formats": formats}
    # One axis per chart: keep only measures in the same unit family as the first one
    # (e.g. never draw an amount and a ratio on the same axis). 同一坐标轴只放同类单位的指标。
    def family(c):
        f = formats.get(c) or "number"
        return "ratio" if f in ("percent", "rate") else f
    numeric = [c for c in numeric if family(c) == family(numeric[0])]

    def distinct(col):
        i = columns.index(col)
        return len({r[i] for r in rows})

    time_col = next((c for c in category if meta.get(c, {}).get("kind") == "time"), None)
    if time_col is None:
        for c in category:
            i = columns.index(c)
            vals = [str(r[i]) for r in rows if r[i] is not None]
            if vals and all(_PERIOD.match(v) for v in vals):
                time_col = c
                break

    others = [c for c in category if c != time_col]
    if time_col and len(rows) >= 2:
        series = others[0] if len(others) == 1 and distinct(others[0]) <= 8 else None
        if len(others) <= 1 and (series or not others):
            return {"type": "line", "x": time_col, "y": numeric[:4] if not series else numeric[:1],
                    "series": series, "formats": formats}

    if len(category) == 1 and len(rows) <= 50:
        return {"type": "bar", "x": category[0], "y": numeric[:3], "series": None, "formats": formats,
                "horizontal": len(rows) > 8 or max(len(str(r[columns.index(category[0])])) for r in rows) > 8}
    if len(category) == 2 and len(numeric) >= 1 and distinct(category[0]) <= 20 and distinct(category[1]) <= 8:
        return {"type": "bar", "x": category[0], "y": numeric[:1], "series": category[1], "formats": formats,
                "horizontal": False}
    return {"type": "table", "formats": formats}
