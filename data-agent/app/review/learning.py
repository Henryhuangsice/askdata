"""Promote analyst-resolved questions into few-shot examples and golden eval cases (反馈闭环).

Learned items live in separate files (examples_learned.yaml / eval_learned.yaml) so curated packs stay
reviewable; both are loaded together with the hand-written ones.
"""
from __future__ import annotations

from pathlib import Path

import yaml

from app.retrieval.documents import Example, build_documents
from app.retrieval.lexical import LexicalRetriever


def _append(path: Path, key: str, item: dict) -> None:
    data = yaml.safe_load(path.read_text(encoding="utf-8")) if path.exists() else None
    data = data or {key: []}
    data.setdefault(key, [])
    data[key] = [x for x in data[key] if x.get("id") != item["id"]] + [item]
    path.write_text("# Learned from analyst-resolved questions / 由人工审核沉淀，可人工复核后并入主文件\n"
                    + yaml.safe_dump(data, allow_unicode=True, sort_keys=False, width=200), encoding="utf-8")


def promote(domains_dir: Path, runtime, ticket: dict, plan: dict | None, sql: str | None, gold_sql: str | None,
            to_examples: bool, to_eval: bool) -> list[str]:
    domain = ticket["domain"]
    lang = ticket.get("lang") or "zh"
    item_id = f"learned_{ticket['id']}"
    question = {lang: ticket["question"]}
    done = []
    if to_examples:
        ex = {"id": item_id, "question": question, **({"plan": plan} if plan else {"sql": sql})}
        _append(domains_dir / domain / "examples_learned.yaml", "examples", ex)
        runtime.examples = [e for e in runtime.examples if e.id != item_id] + [
            Example(id=item_id, question=question, plan=plan, sql=None if plan else sql)]
        runtime.retriever.lexical = LexicalRetriever(build_documents(runtime.model, runtime.values, runtime.examples))
        done.append("examples")
    if to_eval and gold_sql:
        case = {"id": item_id, "question": question, "gold_sql": gold_sql, "tags": ["learned"], "difficulty": "hard"}
        if plan:
            case["gold_plan"] = plan
        _append(domains_dir / domain / "eval_learned.yaml", "cases", case)
        done.append("eval")
    return done
