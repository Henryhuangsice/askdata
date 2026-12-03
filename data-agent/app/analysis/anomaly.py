"""Anomaly detection on time-series results (时间序列异动检测).

Robust z-score (median / MAD) of period-over-period changes, so a single spike does not inflate the
scale the way a mean/std z-score would. Deterministic and cheap; findings are passed to the answer.
"""
from __future__ import annotations

import statistics
from typing import Any

MIN_POINTS = 5
Z_THRESHOLD = 3.0
MIN_REL_CHANGE = 0.10


def _num(v: Any) -> float | None:
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else None


def detect_anomalies(columns: list[str], rows: list[list], chart: dict, output_columns: list[dict] | None = None,
                     limit: int = 3) -> list[dict]:
    if chart.get("type") != "line" or chart.get("series") or len(rows) < MIN_POINTS:
        return []
    x = chart["x"]
    xi = columns.index(x)
    meta = {c["alias"]: c for c in (output_columns or [])}
    found = []
    for col in chart.get("y", []):
        ref = meta.get(col, {}).get("ref", "")
        if ":" in ref:  # derived columns (growth, share) are already changes
            continue
        i = columns.index(col)
        values = [_num(r[i]) for r in rows]
        diffs = [(k, values[k] - values[k - 1]) for k in range(1, len(values))
                 if values[k] is not None and values[k - 1] is not None]
        if len(diffs) < MIN_POINTS - 1:
            continue
        d = [v for _, v in diffs]
        med = statistics.median(d)
        mad = statistics.median([abs(v - med) for v in d]) * 1.4826
        if mad == 0:
            continue
        for k, diff in diffs:
            z = (diff - med) / mad
            prev = values[k - 1]
            rel = diff / abs(prev) if prev else None
            if abs(z) >= Z_THRESHOLD and (rel is None or abs(rel) >= MIN_REL_CHANGE):
                found.append({"x": rows[k][xi], "column": col, "value": values[k], "previous": prev,
                              "change": diff, "relative_change": rel, "z": round(z, 2),
                              "direction": "up" if diff > 0 else "down"})
    found.sort(key=lambda a: -abs(a["z"]))
    return found[:limit]


def describe(anomalies: list[dict], lang: str) -> str:
    out = []
    for a in anomalies:
        rel = f"{a['relative_change'] * 100:+.1f}%" if a.get("relative_change") is not None else ""
        if lang == "zh":
            out.append(f"{a['x']} 的「{a['column']}」异常{'上升' if a['direction'] == 'up' else '下降'} {rel}"
                       f"（稳健Z值 {a['z']}）")
        else:
            out.append(f"unusual {'rise' if a['direction'] == 'up' else 'drop'} in {a['column']} at {a['x']} "
                       f"{rel} (robust z {a['z']})")
    return "; ".join(out)
