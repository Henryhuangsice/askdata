"""Online evaluation (在线评测): run the real agent (real LLM) over the golden sets in Chinese and English.

uv run python -m app.eval.runner                       # all domains, zh+en, DuckDB + lexical retrieval
uv run python -m app.eval.runner --domain finance --langs en --warehouse mysql --retrieval hybrid

Metrics per domain × language: execution accuracy, share answered via the semantic layer,
correction rate, average latency. Results go to reports/eval_<timestamp>.md / .json.
"""
from __future__ import annotations

import asyncio
import datetime as dt
import json
import time
from argparse import ArgumentParser
from collections import defaultdict
from dataclasses import replace
from pathlib import Path

import yaml

from app.agent.context import DataAgentContext
from app.agent.graph import graph
from app.agent.llm import build_llm
from app.conf.app_config import ROOT, app_config
from app.core.registry import DomainRegistry, build_runtime
from app.eval.analysis import CATEGORIES, classify
from app.eval.compare import results_match
from app.warehouse.executor import DuckDBWarehouse


def _history_entry(question: str, events: list[dict]) -> list[dict]:
    """Same shape the web UI sends: the user turn, then the answer/message and the semantic plan."""
    msg = next((e["content"] for e in events if e["type"] in ("answer", "message")), "")
    plan = next((e.get("detail") for e in events if e["type"] == "progress" and e["step"] == "plan"
                 and e["status"] == "success"), None)
    content = msg
    if plan and plan.get("mode") == "semantic":
        content = (content + "\n" if content else "") + "[plan] " + json.dumps(plan["query"], ensure_ascii=False)
    return [{"role": "user", "content": question}, {"role": "assistant", "content": content or "(table result)"}]


async def _run_graph(ctx, question, history):
    events = []
    async for ev in graph.astream({"query": question, "history": history}, context=ctx, stream_mode="custom"):
        events.append(ev)
    return events


async def run_case(rt, llm, settings, case, lang, today):
    ctx = DataAgentContext(runtime=rt, llm=llm, settings=settings, role=rt.model.roles[0], today=today)
    question = case["question"][lang]
    record = {"id": case["id"], "lang": lang, "question": question, "tags": case.get("tags", []),
              "difficulty": case.get("difficulty", "easy"), "expect": case.get("expect", "answer")}
    history: list[dict] = []
    events: list[dict] = []
    t0 = time.perf_counter()
    try:
        for prev in (case.get("turns") or {}).get(lang, []):  # replay earlier turns of a multi-turn case
            history += _history_entry(prev, await _run_graph(ctx, prev, history))
        t0 = time.perf_counter()
        events = await _run_graph(ctx, question, history)
    except Exception as e:
        record.update(ok=False, reason=f"exception: {e}", error_code="exception")
    record["latency_ms"] = round((time.perf_counter() - t0) * 1000)
    sqls = [e for e in events if e["type"] == "sql"]
    result = next((e for e in events if e["type"] == "result"), None)
    message = next((e for e in events if e["type"] == "message"), None)
    abstain = next((e for e in events if e["type"] == "abstain"), None)
    conf = next((e for e in events if e["type"] == "confidence"), None)
    record["confidence"] = conf.get("level") if conf else None
    error = next((e for e in events if e["type"] == "error"), None)
    understand = next((e.get("detail") for e in events if e["type"] == "progress" and e["step"] == "understand"
                       and e["status"] == "success"), {}) or {}
    record["sql"] = sqls[-1]["sql"] if sqls else None
    record["path"] = sqls[-1]["source"] if sqls else None
    record["standalone_query"] = understand.get("standalone_query")
    record["outcome"] = "result" if result else ("abstain" if abstain else (message.get("kind") if message else "error"))
    record["error_code"] = record.get("error_code") or (error or {}).get("code")
    record["corrections"] = sum(1 for e in events if e["type"] == "progress" and e["step"] == "correct_sql"
                                and e["status"] == "running")
    record["plan"] = next((e.get("detail") for e in events if e["type"] == "progress" and e["step"] == "plan"
                           and e["status"] == "success"), None)
    if "ok" in record:
        pass
    elif record["expect"] == "refuse":
        ok = result is None
        record.update(ok=ok, reason="refused" if ok else "returned a result for an unanswerable question")
    elif result is None:
        record.update(ok=False, reason=f"no result: {record['outcome']} {record['error_code'] or ''} "
                                       f"{(error or {}).get('detail') or ''}".strip())
    else:
        gold_cols, gold_rows = await rt.warehouse.execute(case["gold_sql"])
        ok, reason = results_match(gold_cols, gold_rows, result["columns"], result["rows"],
                                   case.get("order_matters", False))
        record.update(ok=ok, reason=reason, rows=len(result["rows"]))
    if not record["ok"]:
        record["category"] = classify(record, case)
    return record


async def main(args):
    llm = build_llm(app_config.llm)
    settings = replace(app_config.agent, summarize=False)
    records = []
    sem = asyncio.Semaphore(args.concurrency)
    vector = keyword = None
    if args.retrieval == "hybrid":
        from app.clients.embedding_client_manager import embedding_client_manager
        from app.clients.es_client_manager import es_client_manager
        from app.clients.qdrant_client_manager import qdrant_client_manager
        from app.retrieval.hybrid import KeywordIndex, VectorIndex
        embedding_client_manager.init(), qdrant_client_manager.init(), es_client_manager.init()
        vector = VectorIndex(qdrant_client_manager.client, embedding_client_manager.client,
                             app_config.qdrant.collection, app_config.qdrant.embedding_size)
        keyword = KeywordIndex(es_client_manager.client, app_config.es.index_name)

    for model, examples in DomainRegistry.discover(app_config.domains_path):
        name = model.domain.name
        if args.domain not in ("all", name):
            continue
        if args.warehouse == "duckdb":
            from app.eval.datasets import domain_duckdb
            wh = DuckDBWarehouse(domain_duckdb(name))
        else:
            from app.clients.mysql_client_manager import warehouse_engines
            wh = warehouse_engines.warehouse(model.domain.database)
        rt = await build_runtime(model, examples, wh, vector, keyword, settings.vector_score_threshold)
        spec = yaml.safe_load((ROOT / "domains" / name / "eval.yaml").read_text(encoding="utf-8"))
        today = dt.date.fromisoformat(str(spec.get("today"))) if spec.get("today") else None
        learned = ROOT / "domains" / name / "eval_learned.yaml"
        if learned.exists():
            spec["cases"] += (yaml.safe_load(learned.read_text(encoding="utf-8")) or {}).get("cases", [])
        cases = spec["cases"][: args.limit] if args.limit else spec["cases"]

        async def one(case, lang):
            async with sem:
                r = await run_case(rt, llm, settings, case, lang, today)
                r["domain"] = name
                print(f"[{name}/{lang}] {r['id']}: {'PASS' if r['ok'] else 'FAIL'} ({r.get('path')}) {r['reason']}")
                return r

        records += await asyncio.gather(*[one(c, lang) for c in cases for lang in args.langs.split(",")
                                          if lang in c["question"]])

    write_report(records, args)


def _acc_table(title: str, key, records) -> list[str]:
    groups = defaultdict(list)
    for r in records:
        for k in key(r):
            groups[k].append(r)
    lines = ["", f"## {title}", "", "| group | cases | accuracy |", "|---|---|---|"]
    for k, rs in sorted(groups.items(), key=lambda kv: sum(r["ok"] for r in kv[1]) / len(kv[1])):
        lines.append(f"| {k} | {len(rs)} | {sum(r['ok'] for r in rs) / len(rs):.0%} |")
    return lines


def write_report(records, args):
    out_dir = ROOT / "reports"
    out_dir.mkdir(exist_ok=True)
    stamp = dt.datetime.now().strftime("%Y%m%d_%H%M%S")
    groups = defaultdict(list)
    for r in records:
        groups[(r["domain"], r["lang"])].append(r)
    lines = [f"# Evaluation report / 评测报告 {stamp}", "",
             f"model: `{app_config.llm.model_name}` · warehouse: {args.warehouse} · retrieval: {args.retrieval}", "",
             "## Summary / 总览", "",
             "| domain | lang | cases | execution accuracy | semantic path | corrections | avg latency |",
             "|---|---|---|---|---|---|---|"]
    for (d, lang), rs in sorted(groups.items()):
        n = len(rs)
        lines.append(f"| {d} | {lang} | {n} | {sum(r['ok'] for r in rs) / n:.0%} | "
                     f"{sum(r.get('path') == 'semantic' for r in rs) / n:.0%} | "
                     f"{sum(r.get('corrections', 0) > 0 for r in rs) / n:.0%} | "
                     f"{sum(r['latency_ms'] for r in rs) / n / 1000:.1f}s |")
    total = len(records)
    if total:
        lines.append(f"| **all** | | {total} | **{sum(r['ok'] for r in records) / total:.0%}** | "
                     f"{sum(r.get('path') == 'semantic' for r in records) / total:.0%} | | |")
    lines += _acc_table("By difficulty / 按难度", lambda r: [r["difficulty"]], records)
    lines += _acc_table("By tag / 按能力标签", lambda r: r["tags"], records)

    fails = [r for r in records if not r["ok"]]
    if fails:
        cats = defaultdict(list)
        for r in fails:
            cats[r["category"]].append(r)
        lines += ["", "## Error analysis / 失败归因", "", "| category | 类别 | count |", "|---|---|---|"]
        for c, rs in sorted(cats.items(), key=lambda kv: -len(kv[1])):
            lines.append(f"| {CATEGORIES[c]['en']} | {CATEGORIES[c]['zh']} | {len(rs)} |")
        lines += ["", "## Failures / 失败用例", ""]
        for r in fails:
            lines.append(f"- **{r['domain']}/{r['id']}/{r['lang']}** [{r['category']}] {r['question']} — "
                         f"{r['reason']} (path: {r.get('path')})")
    md = out_dir / f"eval_{stamp}.md"
    md.write_text("\n".join(lines) + "\n", encoding="utf-8")
    (out_dir / f"eval_{stamp}.json").write_text(json.dumps(records, ensure_ascii=False, indent=2, default=str),
                                                encoding="utf-8")
    print("\n".join(lines[: 8 + len(groups)]))
    print(f"\nreport: {md}")


if __name__ == "__main__":
    p = ArgumentParser()
    p.add_argument("--domain", default="all")
    p.add_argument("--langs", default="zh,en")
    p.add_argument("--warehouse", choices=["duckdb", "mysql"], default="duckdb")
    p.add_argument("--retrieval", choices=["lexical", "hybrid"], default="lexical")
    p.add_argument("--limit", type=int, default=0)
    p.add_argument("--concurrency", type=int, default=4)
    asyncio.run(main(p.parse_args()))
