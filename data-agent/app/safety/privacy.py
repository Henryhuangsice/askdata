"""Small-cell suppression applied to grouped results (小样本抑制)."""
from __future__ import annotations

from app.semantic.compiler import SemanticQuery
from app.semantic.model import Role, SemanticModel


def size_metrics_to_add(model: SemanticModel, q: SemanticQuery, role: Role) -> list[str]:
    """Size metrics that must be computed alongside the query (hidden unless the user asked for them)."""
    p = model.privacy
    if p.min_group_size <= 0 or role.allow_sensitive or not (q.dimensions or q.time_grain):
        return []
    needed = []
    for name in q.metrics:
        m = model.metric(name)
        size = p.size_metrics.get(m.table) if m else None
        if size and size not in q.metrics and size not in needed:
            needed.append(size)
    return needed


def suppress(columns: list[str], rows: list[list], output_columns: list[dict], model: SemanticModel,
             hidden: set[str]) -> tuple[list[str], list[list], list[dict], int]:
    """Mask every metric of a row whose group size is below the threshold; drop hidden helper columns."""
    k = model.privacy.min_group_size
    size_refs = set(model.privacy.size_metrics.values())
    size_idx = [i for i, c in enumerate(output_columns) if c.get("kind") == "metric" and c.get("ref") in size_refs]
    metric_idx = [i for i, c in enumerate(output_columns) if c.get("kind") == "metric"]
    suppressed = 0
    if k > 0 and size_idx and len(output_columns) == len(columns):
        new_rows = []
        for r in rows:
            r = list(r)
            small = any(isinstance(r[i], (int, float)) and 0 < r[i] < k for i in size_idx)
            if small:
                suppressed += 1
                for i in metric_idx:
                    r[i] = None
            new_rows.append(r)
        rows = new_rows
    keep = [i for i, c in enumerate(output_columns) if c.get("ref", "").split(":")[0] not in hidden] \
        if hidden and len(output_columns) == len(columns) else list(range(len(columns)))
    return ([columns[i] for i in keep], [[r[i] for i in keep] for r in rows],
            [output_columns[i] for i in keep] if output_columns else output_columns, suppressed)
