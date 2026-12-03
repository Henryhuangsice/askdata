"""Execution-result comparison for evaluation (执行结果比对).

Execution accuracy in the spirit of Spider/BIRD, made tolerant of presentation differences:
- column order, column names and extra columns in the prediction are ignored;
- row order is ignored unless the case says order matters (rankings);
- numbers are compared with a small relative tolerance (Decimal vs float, MySQL vs DuckDB);
- when the gold result has numeric columns, those are the columns that must match (labels such as
  '2025-Q1' vs 1 may legitimately be formatted differently); otherwise all gold columns must match.
"""
from __future__ import annotations

import math
import numbers
from typing import Any


def _num(v: Any) -> float | None:
    if isinstance(v, bool):
        return float(v)
    if isinstance(v, numbers.Number):
        return float(v)
    try:
        return float(str(v)) if v is not None and str(v).strip() != "" else None
    except ValueError:
        return None


def _is_numeric_col(values: list[Any]) -> bool:
    vals = [v for v in values if v is not None]
    return bool(vals) and all(isinstance(v, numbers.Number) and not isinstance(v, bool) for v in vals)


def _eq(a: Any, b: Any) -> bool:
    if a is None and b is None:
        return True
    if a is None or b is None:  # SUM over no rows: NULL vs 0
        other = b if a is None else a
        return _num(other) == 0
    na, nb = _num(a), _num(b)
    if na is not None and nb is not None:
        return math.isclose(na, nb, rel_tol=1e-6, abs_tol=1e-6)
    return str(a).strip() == str(b).strip()


def _sort_key(v: Any):
    n = _num(v)
    return (0, n, "") if n is not None else (1, 0.0, "" if v is None else str(v))


def _vectors_match(gold: list[Any], pred: list[Any], ordered: bool) -> bool:
    if len(gold) != len(pred):
        return False
    if not ordered:
        gold, pred = sorted(gold, key=_sort_key), sorted(pred, key=_sort_key)
    return all(_eq(a, b) for a, b in zip(gold, pred))


def results_match(gold_cols: list[str], gold_rows: list[list], pred_cols: list[str], pred_rows: list[list],
                  order_matters: bool = False) -> tuple[bool, str]:
    if len(gold_rows) != len(pred_rows):
        return False, f"row count {len(pred_rows)} != gold {len(gold_rows)}"
    if not gold_rows:
        return True, "both empty"
    gold_vectors = [[r[i] for r in gold_rows] for i in range(len(gold_cols))]
    pred_vectors = [[r[i] for r in pred_rows] for i in range(len(pred_cols))]
    numeric = [i for i, v in enumerate(gold_vectors) if _is_numeric_col(v)]
    required = numeric or list(range(len(gold_cols)))
    used: set[int] = set()
    for gi in required:
        hit = next((pi for pi, pv in enumerate(pred_vectors)
                    if pi not in used and _vectors_match(gold_vectors[gi], pv, order_matters)), None)
        if hit is None:
            return False, f"no predicted column matches gold column {gold_cols[gi]!r}"
        used.add(hit)
    return True, "match"
