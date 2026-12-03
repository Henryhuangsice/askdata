"""LangGraph nodes of the bilingual data agent (问数智能体节点).

understand → retrieve → build_context → plan → compile ─┐
                                          └→ generate_sql ┴→ guard ⇄ correct_sql → execute → answer
non-data intents (chitchat / clarify / out of scope) → respond
"""
from __future__ import annotations

import asyncio
import json
import re
import time
from typing import Any

import yaml
from langgraph.runtime import Runtime
from app.core.log import logger
from pydantic import ValidationError

from app.agent.charts import recommend_chart
from app.agent.confidence import assess as assess_confidence
from app.agent.confidence import plan_signature
from app.analysis.anomaly import describe as describe_anomalies
from app.analysis.anomaly import detect_anomalies
from app.analysis.attribution import AttributionPlan, present
from app.analysis.attribution import attribute as attribute_change
from app.agent.context import DataAgentContext
from app.agent.llm import LANG_NAME, ask, ask_stream, parse_json, render
from app.agent.state import DataAgentState
from app.core.i18n import detect_language, message, step_label, tokenize
from app.safety.privacy import size_metrics_to_add, suppress
from app.safety.sql_guard import SQLGuardError, guard_sql, strip_sql
from app.semantic.compiler import CompileError, SemanticQuery, compile_query
from app.semantic.explain import explain_both
from app.semantic.repair import normalize_range
from app.semantic.model import SemanticModel

TERMINAL_GUARD_CODES = {"missing_attribute"}


# ---------------------------------------------------------------------------- helpers
def emit(runtime: Runtime[DataAgentContext], event: dict) -> None:
    runtime.stream_writer(event)


def progress(runtime, step: str, status: str, **extra) -> float:
    emit(runtime, {"type": "progress", "step": step, "label": step_label(step), "status": status, **extra})
    return time.perf_counter()


def _date_vars(ctx: DataAgentContext) -> dict[str, str]:
    d = ctx.current_date()
    return {"today": d.isoformat(), "weekday": d.strftime("%A")}


def _catalog_text(model: SemanticModel) -> str:
    facts = [f"- {t.label.both()}: {t.description.get('en') or t.description.get('zh')}"
             for t in model.tables if t.role == "fact"]
    dims = ", ".join(t.label.both() for t in model.tables if t.role == "dim")
    metrics = ", ".join(m.label.both() for m in model.metrics)
    return "\n".join(facts) + f"\nDimensions: {dims}\nMetrics: {metrics}"


def _history_text(history: list[dict], turns: int) -> str:
    if not history:
        return "(none)"
    lines = []
    for h in history[-turns * 2:]:
        content = str(h.get("content", ""))[:600]
        lines.append(f"{h.get('role', 'user')}: {content}")
    return "\n".join(lines)


def _dedupe(items: list[str], cap: int) -> list[str]:
    seen, out = set(), []
    for x in items:
        x = str(x).strip()
        if x and x.lower() not in seen:
            seen.add(x.lower())
            out.append(x)
    return out[:cap]


# ---------------------------------------------------------------------------- understand
async def understand(state: DataAgentState, runtime: Runtime[DataAgentContext]):
    ctx = runtime.context
    model = ctx.model
    query = state["query"].strip()
    lang = detect_language(query)
    progress(runtime, "understand", "running")
    result: dict[str, Any] = {}
    try:
        prompt = render("understand", domain_label=model.domain.label.both(),
                        domain_description=model.domain.description.get(lang), catalog=_catalog_text(model),
                        history=_history_text(state.get("history") or [], ctx.settings.history_turns),
                        query=query, lang_name=LANG_NAME[lang], **_date_vars(ctx))
        result = parse_json(await ask(ctx.fast_llm, prompt))
    except Exception as e:  # degrade gracefully: treat as a data question with local keywords
        logger.warning(f"understand failed, falling back to local keywords: {e}")

    intent = result.get("intent") if result.get("intent") in (
        "data_query", "clarify", "chitchat", "out_of_scope") else "data_query"
    standalone = (result.get("standalone_query") or query).strip()
    keywords = _dedupe([standalone, query, *(result.get("keywords_zh") or []), *(result.get("keywords_en") or []),
                        *tokenize(standalone), *tokenize(query)], 28)
    progress(runtime, "understand", "success",
             detail={"lang": lang, "intent": intent, "standalone_query": standalone, "keywords": keywords})
    return {"lang": lang, "intent": intent, "standalone_query": standalone, "keywords": keywords,
            "reply": result.get("reply") or "", "attempts": 0, "error": None, "error_code": None,
            "max_attempts": ctx.settings.max_correction_attempts}


def route_intent(state: DataAgentState) -> str:
    return "retrieve" if state.get("intent") == "data_query" else "respond"


async def respond(state: DataAgentState, runtime: Runtime[DataAgentContext]):
    model = runtime.context.model
    lang = state.get("lang", "zh")
    reply = state.get("reply")
    if not reply:
        qs = "\n".join(f"- {q.get(lang)}" for q in model.domain.sample_questions[:3])
        reply = (f"我可以分析「{model.domain.label.zh}」数据，例如：\n{qs}" if lang == "zh"
                 else f"I can analyse {model.domain.label.en} data, for example:\n{qs}")
    emit(runtime, {"type": "message", "kind": state.get("intent"), "content": reply})
    return {"answer": reply}


# ---------------------------------------------------------------------------- retrieval & context
async def retrieve(state: DataAgentState, runtime: Runtime[DataAgentContext]):
    ctx = runtime.context
    s = ctx.settings
    progress(runtime, "retrieve", "running")
    top_k = {"table": 6, "column": s.column_top_k, "metric": s.metric_top_k, "value": s.value_top_k,
             "example": s.example_top_k}
    result = await ctx.runtime.retriever.search(state["keywords"], top_k)
    retrieval = {
        "tables": [h.ref for h in result.tables],
        "columns": [h.ref for h in result.columns],
        "metrics": [h.ref for h in result.metrics],
        "values": [{"column": h.ref, "value": h.value, "matched": h.matched} for h in result.values],
        "examples": [h.ref for h in result.examples],
    }
    progress(runtime, "retrieve", "success", detail=retrieval)
    return {"retrieval": retrieval}


def _select_schema(model: SemanticModel, retrieval: dict, full_threshold: int) -> tuple[set[str], set[str]]:
    """Choose tables/columns for the prompt. Small schemas are sent whole (most accurate);
    large ones are pruned to retrieved items plus their join keys and time columns."""
    visible = [(t, c) for t, c in model.iter_columns()]
    if len(visible) <= full_threshold:
        return {t.name for t in model.tables}, {f"{t.name}.{c.name}" for t, c in visible}

    cols: set[str] = set(retrieval.get("columns", []))
    for v in retrieval.get("values", []):
        cols.add(v["column"])
    for m in retrieval.get("metrics", []):
        cols.update(model.metric_columns(m))
    tables = {c.split(".")[0] for c in cols} | set(retrieval.get("tables", []))
    for m in retrieval.get("metrics", []):
        tables.add(model.metric(m).table)
    # A selected dimension needs a fact table to be useful: add facts that reach it.
    if not any(model.table(t).role == "fact" for t in tables):
        for t in model.tables:
            if t.role == "fact":
                try:
                    model.join_path(t.name, tables)
                    tables.add(t.name)
                except ValueError:
                    pass
    for tn in list(tables):
        t = model.table(tn)
        for c in t.columns:
            if c.sensitive:
                continue
            if c.role in ("primary_key", "foreign_key") or c.name == t.time_column:
                cols.add(f"{tn}.{c.name}")
            if t.role == "dim" and c.role == "dimension" and len([x for x in cols if x.startswith(tn + ".")]) < 4:
                cols.add(f"{tn}.{c.name}")
    return tables, {c for c in cols if c.split(".")[0] in tables and model.column(c) and not model.column(c).sensitive}


def _metrics_text(model: SemanticModel, names: list[str], lang: str) -> str:
    out = []
    for name in names:
        m = model.metric(name)
        tc = model.time_column_of(m)
        notes = []
        if m.additivity == "semi_additive_last":
            notes.append("semi-additive snapshot: value at period end, never summed over time")
        out.append(f"- name: {m.name} | {m.label.both()} | table: {m.table} | time: {tc[0].name}.{tc[1].name}"
                   f" | formula: {' '.join(m.expression.split())} | format: {m.format}"
                   + (f" | {'; '.join(notes)}" if notes else "")
                   + (f" | {m.description.get(lang)}" if m.description.get(lang) else ""))
    return "\n".join(out) or "(none)"


def _fields_text(model: SemanticModel, columns: set[str]) -> str:
    out = []
    for cid in sorted(columns):
        t, c = model.resolve_column(cid)
        if c.role in ("primary_key", "foreign_key", "measure") and not c.sync_values:
            continue
        ex = ", ".join(str(x) for x in c.examples[:5])
        syn = ", ".join(c.synonyms.all()[:6])
        out.append(f"- field: {cid} | {c.label.both()} | {c.data_type or ''} | role: {c.role}"
                   + (f" | examples: {ex}" if ex else "") + (f" | synonyms: {syn}" if syn else ""))
    return "\n".join(out)


def _schema_text(model: SemanticModel, tables: set[str], columns: set[str], lang: str) -> str:
    out = []
    for t in model.tables:
        if t.name not in tables:
            continue
        cols = []
        for c in t.columns:
            if f"{t.name}.{c.name}" not in columns:
                continue
            item: dict[str, Any] = {"name": c.name, "type": c.data_type or "", "label": c.label.both(), "role": c.role}
            if c.references:
                item["references"] = c.references
            if c.examples:
                item["examples"] = [str(x) for x in c.examples[:5]]
            cols.append(item)
        out.append({"table": t.name, "role": t.role, "label": t.label.both(),
                    "description": t.description.get(lang), "columns": cols})
    return yaml.safe_dump(out, allow_unicode=True, sort_keys=False, width=200)


def _values_text(values: list[dict]) -> str:
    if not values:
        return "(none)"
    return "\n".join(f"- {v['column']} = {v['value']!r}  (matched '{v['matched']}')" for v in values)


async def build_context(state: DataAgentState, runtime: Runtime[DataAgentContext]):
    ctx = runtime.context
    model = ctx.model
    lang = state.get("lang", "zh")
    progress(runtime, "build_context", "running")
    retrieval = state.get("retrieval") or {}
    tables, columns = _select_schema(model, retrieval, ctx.settings.full_schema_column_threshold)

    metric_names = [m.name for m in model.metrics if m.table in tables]
    for m in retrieval.get("metrics", []):  # retrieved metrics first
        if m in metric_names:
            metric_names.remove(m)
            metric_names.insert(0, m)

    examples = {e.id: e for e in ctx.runtime.examples}
    chosen = [examples[i] for i in retrieval.get("examples", []) if i in examples] or ctx.runtime.examples[
        :ctx.settings.example_top_k]
    plan_examples, sql_examples = [], []
    for e in chosen:
        q = e.question.get(lang) or e.question.get("zh") or e.question.get("en")
        if e.plan:
            plan_examples.append(f"Q: {q}\nA: {json.dumps({'mode': 'semantic', 'query': e.plan}, ensure_ascii=False)}")
            try:
                sql_examples.append(f"Q: {q}\nSQL: {compile_query(model, SemanticQuery.model_validate(e.plan), lang).sql}")
            except (CompileError, ValidationError):
                pass
        if e.sql:
            sql_examples.append(f"Q: {q}\nSQL: {e.sql}")
            plan_examples.append(f"Q: {q}\nA: {json.dumps({'mode': 'sql', 'reason': 'not expressible as metrics'})}")

    context = {
        "tables": sorted(tables),
        "metrics_text": _metrics_text(model, metric_names, lang),
        "fields_text": _fields_text(model, columns),
        "schema_text": _schema_text(model, tables, columns, lang),
        "values_text": _values_text(retrieval.get("values", [])),
        "plan_examples": "\n\n".join(plan_examples) or "(none)",
        "sql_examples": "\n\n".join(sql_examples) or "(none)",
    }
    progress(runtime, "build_context", "success",
             detail={"tables": context["tables"], "columns": len(columns), "metrics": metric_names[:10]})
    return {"context": context}


# ---------------------------------------------------------------------------- plan & compile
async def plan(state: DataAgentState, runtime: Runtime[DataAgentContext]):
    ctx = runtime.context
    model = ctx.model
    lang = state.get("lang", "zh")
    c = state["context"]
    progress(runtime, "plan", "running")
    try:
        prompt = render("plan_query", domain_label=model.domain.label.both(),
                        domain_description=model.domain.description.get(lang), metrics=c["metrics_text"],
                        fields=c["fields_text"], values=c["values_text"], examples=c["plan_examples"],
                        question=state["standalone_query"], lang_name=LANG_NAME[lang], **_date_vars(ctx))
        out = parse_json(await ask(ctx.llm, prompt))
    except Exception as e:
        logger.warning(f"plan failed: {e}")
        progress(runtime, "plan", "error", detail={"error": str(e)})
        return {"plan": None, "plan_note": f"plan failed: {e}"}
    if out.get("mode") == "unsupported":
        progress(runtime, "plan", "success", detail={"mode": "unsupported"})
        reply = out.get("reply") or ("当前数据中没有这个指标。" if lang == "zh" else "This is not available in the data.")
        return {"plan": None, "intent": "out_of_scope", "reply": reply, "plan_note": "unsupported"}
    if out.get("mode") == "attribution" and out.get("metric"):
        for k in ("current", "baseline"):
            out[k] = normalize_range(out.get(k))
        progress(runtime, "plan", "success", detail={"mode": "attribution", "query": out})
        return {"plan": None, "attribution": out, "plan_note": ""}
    if out.get("mode") != "semantic" or not isinstance(out.get("query"), dict):
        progress(runtime, "plan", "success", detail={"mode": "sql", "reason": out.get("reason", "")})
        return {"plan": None, "plan_note": out.get("reason", "")}
    samples: list[dict] = []
    n = consistency_samples(ctx)
    if n:  # self-consistency: independent samples at a higher temperature (one LLM call each)
        hot = ctx.llm.bind(temperature=0.7)
        outs = await asyncio.gather(*[ask(hot, prompt) for _ in range(n)], return_exceptions=True)
        for o in outs:
            try:
                so = parse_json(o) if isinstance(o, str) else {}
            except ValueError:
                so = {}
            if so.get("mode") == "semantic" and isinstance(so.get("query"), dict):
                samples.append(so["query"])
    progress(runtime, "plan", "success", detail={"mode": "semantic", "query": out["query"], "samples": len(samples)})
    return {"plan": out["query"], "plan_note": "", "plan_samples": samples}


def consistency_samples(ctx: DataAgentContext) -> int:
    """Domain setting wins over the global one. 领域配置优先于全局配置。"""
    per_domain = ctx.model.confidence.consistency_samples
    return max(0, int(per_domain if per_domain is not None else (ctx.settings.consistency_samples or 0)))


def route_plan(state: DataAgentState) -> str:
    if state.get("intent") == "out_of_scope":
        return "respond"
    if state.get("attribution"):
        return "attribute"
    return "compile" if state.get("plan") else "generate_sql"


async def attribute(state: DataAgentState, runtime: Runtime[DataAgentContext]):
    """Driver analysis for "why did X change" questions. 异动归因。"""
    ctx = runtime.context
    model = ctx.model
    lang = state.get("lang", "zh")
    progress(runtime, "attribute", "running")
    raw = dict(state["attribution"])
    raw.pop("mode", None)
    wh = ctx.runtime.warehouse

    async def run_sql(sql: str):
        return await wh.execute(guard_sql(sql, model, ctx.role, ctx.attributes, ctx.settings.max_rows))

    async def run_raw(sql: str):
        return await run_sql(sql)

    try:
        plan_obj = AttributionPlan.model_validate(raw)
        res = await attribute_change(model, plan_obj, ctx.runtime.values, lang, run_sql, run_raw,
                                     allow_sensitive=ctx.role.allow_sensitive)
    except (SQLGuardError, CompileError, ValidationError, ValueError) as e:
        msg = e.message.get(lang) if isinstance(e, SQLGuardError) else str(e)
        progress(runtime, "attribute", "error", detail={"error": msg})
        return {"error": msg, "error_code": getattr(e, "code", "attribution_error"), "sql": ""}
    view = present(res, lang)
    other = present(res, "en" if lang == "zh" else "zh")
    emit(runtime, {"type": "plan", "query": None,
                   "explanation": {lang: view["explanation"], ("en" if lang == "zh" else "zh"): other["explanation"]}})
    sql_text = "\n\n".join(f"-- {i + 1}\n{s}" for i, s in enumerate(res.sqls))
    emit(runtime, {"type": "sql", "sql": sql_text, "source": "semantic"})
    progress(runtime, "attribute", "success", detail={"queries": len(res.sqls), "dimensions": len(res.dimensions)})
    return {"columns": view["columns"], "rows": view["rows"], "output_columns": view["output_columns"],
            "chart_override": view["chart"], "facts": json.dumps(view["facts"], ensure_ascii=False, default=str),
            "sql": sql_text, "sql_source": "semantic", "error": None, "error_code": None}


def route_attribute(state: DataAgentState) -> str:
    return "fail" if state.get("error") else "answer"


async def compile_sql(state: DataAgentState, runtime: Runtime[DataAgentContext]):
    ctx = runtime.context
    progress(runtime, "compile", "running")
    try:
        raw, repairs = state["plan"], []
        if not state.get("plan_locked"):  # LLM plans get deterministic repairs; user-edited plans run as given
            history = state.get("history") or []
            earlier = [h.get("content", "") for h in history if h.get("role") == "user"][-3:]
            previous = _previous_plan(history)
            retrieved = (state.get("retrieval") or {}).get("values")
            raw, repairs = ctx.runtime.repairer.repair_question(
                raw, state.get("query", ""), earlier, ctx.current_date(), retrieved, previous)
            alt_plans, disagree = [], False
            for sample in state.get("plan_samples") or []:
                try:
                    fixed, _ = ctx.runtime.repairer.repair_question(
                        sample, state.get("query", ""), earlier, ctx.current_date(), retrieved, previous)
                except Exception:
                    continue
                if fixed.get("metrics") and plan_signature(fixed) != plan_signature(raw):
                    disagree = True
                    alt_plans.append(fixed)
            if any(r.get("code") == "missing_breakdown" for r in repairs) and raw.get("metrics"):
                named = ctx.runtime.repairer.named_dimensions(state.get("query", ""), raw["metrics"],
                                                              raw.get("filters") or [])[:3]
                if len(named) > 1:  # the question names several breakdowns: offer them together first
                    alt_plans.append({**raw, "dimensions": named})
                for d in named:
                    alt_plans.append({**raw, "dimensions": [d]})
            if not raw.get("metrics"):  # nothing in the data matches what was asked: refuse, never substitute
                lang = state.get("lang", "zh")
                names = "、".join(m.display("zh") for m in ctx.model.metrics[:6]) if lang == "zh" else \
                    ", ".join(m.display("en") for m in ctx.model.metrics[:6])
                reply = (f"当前数据中没有与问题对应的指标。可以查询的指标包括：{names} 等。" if lang == "zh" else
                         f"This data has no metric matching the question. Available metrics include: {names}.")
                progress(runtime, "compile", "success", detail={"unsupported": True})
                emit(runtime, {"type": "message", "kind": "out_of_scope", "content": reply})
                return {"sql": "", "intent": "out_of_scope", "answer": reply}
        q = SemanticQuery.model_validate(raw)
        # Privacy: compute group sizes alongside the query so small cells can be masked afterwards.
        hidden = size_metrics_to_add(ctx.model, q, ctx.role)
        q_exec = q.model_copy(update={"metrics": [*q.metrics, *hidden]}) if hidden else q
        compiled = compile_query(ctx.model, q_exec, state.get("lang", "zh"), allow_sensitive=ctx.role.allow_sensitive)
    except (CompileError, ValidationError, ValueError) as e:
        progress(runtime, "compile", "error", detail={"error": str(e)})
        if state.get("plan_locked"):
            return {"sql": "", "error": str(e), "error_code": "compile_error"}
        return {"plan": None, "plan_note": f"compile failed: {e}", "sql": ""}
    progress(runtime, "compile", "success")
    # The executed plan + a deterministic bilingual explanation, so users can verify and edit it.
    emit(runtime, {"type": "plan", "query": q.model_dump(mode="json", exclude_defaults=True),
                   "explanation": explain_both(ctx.model, q), "repairs": repairs})
    out = {"sql": compiled.sql, "sql_source": "semantic", "hidden_metrics": hidden,
           "output_columns": [c.model_dump() for c in compiled.columns], "plan": q.model_dump(mode="json"),
           "repairs": repairs}
    if not state.get("plan_locked"):
        out.update(alt_plans=alt_plans, samples_disagree=disagree)
    return out


def route_compile(state: DataAgentState) -> str:
    if state.get("intent") == "out_of_scope":
        return "end"
    if state.get("sql"):
        return "guard"
    return "fail" if state.get("plan_locked") else "generate_sql"


async def use_plan(state: DataAgentState, runtime: Runtime[DataAgentContext]):
    """Entry point when the user edited the plan: skip understanding/planning, run the plan as given.

    用户编辑口径后直接执行该语义查询，不再经过大模型理解与规划。
    """
    query = state["query"].strip()
    return {"lang": detect_language(query), "intent": "data_query", "standalone_query": query,
            "attempts": 0, "max_attempts": 0, "error": None, "error_code": None, "plan_locked": True}


def route_start(state: DataAgentState) -> str:
    return "use_plan" if state.get("plan") else "understand"


# ---------------------------------------------------------------------------- free-form SQL fallback
async def generate_sql(state: DataAgentState, runtime: Runtime[DataAgentContext]):
    ctx = runtime.context
    model = ctx.model
    lang = state.get("lang", "zh")
    c = state["context"]
    progress(runtime, "generate_sql", "running")
    db_version = await _db_version(ctx)
    prompt = render("generate_sql", dialect=model.domain.dialect, db_version=db_version,
                    domain_label=model.domain.label.both(), domain_description=model.domain.description.get(lang),
                    schema=c["schema_text"], metrics=c["metrics_text"], values=c["values_text"],
                    examples=c["sql_examples"], question=state["standalone_query"], lang_name=LANG_NAME[lang],
                    **_date_vars(ctx))
    try:
        sql = strip_sql(await ask(ctx.llm, prompt))
    except Exception as e:
        progress(runtime, "generate_sql", "error", detail={"error": str(e)})
        return {"sql": "", "error": str(e), "error_code": "llm_error", "sql_source": "llm"}
    progress(runtime, "generate_sql", "success")
    return {"sql": sql, "sql_source": "llm", "output_columns": []}


async def _db_version(ctx: DataAgentContext) -> str:
    try:
        return await ctx.runtime.warehouse.version()
    except Exception:
        return ctx.model.domain.dialect


# ---------------------------------------------------------------------------- guard / correct / execute
async def guard(state: DataAgentState, runtime: Runtime[DataAgentContext]):
    ctx = runtime.context
    progress(runtime, "guard", "running")
    sql = state.get("sql") or ""
    try:
        safe = guard_sql(sql, ctx.model, ctx.role, ctx.attributes, ctx.settings.max_rows)
        await ctx.runtime.warehouse.explain(safe)
    except SQLGuardError as e:
        progress(runtime, "guard", "error", detail={"code": e.code, "message": e.message})
        return {"error": e.message.get(state.get("lang", "zh")), "error_code": e.code}
    except Exception as e:
        progress(runtime, "guard", "error", detail={"code": "explain_error", "message": str(e)})
        return {"error": str(e), "error_code": "explain_error"}
    progress(runtime, "guard", "success")
    emit(runtime, {"type": "sql", "sql": safe, "source": state.get("sql_source", "llm")})
    return {"sql": safe, "error": None, "error_code": None}


def route_after_check(next_step: str):
    def _route(state: DataAgentState) -> str:
        if not state.get("error"):
            return next_step
        max_attempts = state.get("max_attempts", 2)
        if state.get("plan_locked"):
            return "fail"
        if state.get("error_code") in TERMINAL_GUARD_CODES or state.get("attempts", 0) >= max_attempts:
            return "fail"
        if not state.get("sql"):
            return "fail"
        return "correct_sql"

    return _route


async def correct_sql(state: DataAgentState, runtime: Runtime[DataAgentContext]):
    ctx = runtime.context
    model = ctx.model
    c = state["context"]
    attempt = state.get("attempts", 0) + 1
    progress(runtime, "correct_sql", "running", attempt=attempt)
    prompt = render("correct_sql", dialect=model.domain.dialect, db_version=await _db_version(ctx),
                    question=state["standalone_query"], schema=c["schema_text"], metrics=c["metrics_text"],
                    sql=state.get("sql", ""), error=state.get("error", ""))
    try:
        sql = strip_sql(await ask(ctx.llm, prompt))
    except Exception as e:
        progress(runtime, "correct_sql", "error", attempt=attempt, detail={"error": str(e)})
        return {"attempts": attempt, "error_code": "llm_error"}
    progress(runtime, "correct_sql", "success", attempt=attempt)
    return {"sql": sql, "sql_source": "llm", "attempts": attempt, "output_columns": []}


async def execute(state: DataAgentState, runtime: Runtime[DataAgentContext]):
    ctx = runtime.context
    progress(runtime, "execute", "running")
    t0 = time.perf_counter()
    try:
        columns, rows = await ctx.runtime.warehouse.execute(state["sql"])
    except Exception as e:
        progress(runtime, "execute", "error", detail={"message": str(e)})
        return {"error": str(e), "error_code": "execution_error"}
    progress(runtime, "execute", "success", detail={"rows": len(rows), "ms": round((time.perf_counter() - t0) * 1000)})
    out_cols = state.get("output_columns") or []
    hidden = set(state.get("hidden_metrics") or [])
    if out_cols and (hidden or (ctx.model.privacy.min_group_size and not ctx.role.allow_sensitive)):
        columns, rows, out_cols, n = suppress(columns, rows, out_cols, ctx.model, hidden)
        if n:
            emit(runtime, {"type": "privacy", "suppressed_rows": n,
                           "min_group_size": ctx.model.privacy.min_group_size})
    return {"columns": columns, "rows": rows, "output_columns": out_cols, "error": None, "error_code": None}


def _previous_plan(history: list[dict]) -> dict | None:
    """The semantic plan of the previous assistant turn (the UI sends it as '[plan] {...}')."""
    for h in reversed(history or []):
        if h.get("role") != "assistant":
            continue
        m = re.search(r"\[plan\]\s*(\{.*\})", str(h.get("content", "")), re.S)
        if m:
            try:
                return json.loads(m.group(1))
            except ValueError:
                return None
        return None
    return None


async def assess(state: DataAgentState, runtime: Runtime[DataAgentContext]):
    """Score the answer; abstain and escalate to a human when confidence is low. 置信度评估与人工兜底。"""
    ctx = runtime.context
    model = ctx.model
    lang = state.get("lang", "zh")
    a = assess_confidence(repairs=state.get("repairs") or [], sql_source=state.get("sql_source"),
                          corrections=state.get("attempts", 0), columns=state.get("columns") or [],
                          rows=state.get("rows") or [], output_columns=state.get("output_columns") or [],
                          thresholds=(model.confidence.high, model.confidence.medium),
                          plan_locked=bool(state.get("plan_locked")), samples_disagree=bool(state.get("samples_disagree")))
    emit(runtime, a.to_event())
    if a.level != "low":
        return {"confidence": {"level": a.level, "score": a.score}}
    # Low confidence: no numbers. Offer interpretations and hand the question to an analyst.
    candidates = []
    seen = set()
    for alt in state.get("alt_plans") or []:
        try:
            q = SemanticQuery.model_validate(alt)
            compile_query(model, q, lang, allow_sensitive=ctx.role.allow_sensitive)
        except (CompileError, ValidationError, ValueError):
            continue
        sig = plan_signature(q.model_dump(mode="json"))
        if sig in seen or sig == plan_signature(state.get("plan")):
            continue
        seen.add(sig)
        candidates.append({"plan": q.model_dump(mode="json", exclude_defaults=True), "explanation": explain_both(model, q)})
        if len(candidates) >= 3:
            break
    if state.get("plan"):
        try:
            q = SemanticQuery.model_validate(state["plan"])
            candidates.insert(0, {"plan": q.model_dump(mode="json", exclude_defaults=True),
                                  "explanation": explain_both(model, q), "current": True})
        except ValidationError:
            pass
    ticket_id = None
    if ctx.review is not None:
        try:
            ticket_id = await ctx.review.create_ticket(
                source="auto_low_confidence", user=ctx.user, domain=model.domain.name, role=ctx.role.name, lang=lang,
                question=state.get("query", ""), history=state.get("history") or [], ai_plan=state.get("plan"),
                ai_sql=state.get("sql"), confidence=round(a.score, 2), reasons=a.reasons)
        except Exception as e:  # escalation must not break the answer
            logger.error(f"could not create review ticket: {e}")
    msg = ("这个问题我无法确定该怎么理解，为避免给出错误数字，暂不返回结果。" if lang == "zh" else
           "I can't determine how to interpret this question reliably, so I'm not returning numbers.")
    if ticket_id:
        msg += (f"已转交数据分析师处理（工单 #{ticket_id}）。" if lang == "zh" else
                f" It has been passed to a data analyst (ticket #{ticket_id}).")
    if len(candidates) > 1:
        msg += ("也可以从下面选择一种理解直接查询：" if lang == "zh" else " You can also pick an interpretation below:")
    emit(runtime, {"type": "abstain", "message": msg, "reasons": a.reasons, "candidates": candidates,
                   "ticket_id": ticket_id})
    return {"confidence": {"level": a.level, "score": a.score}, "answer": msg}


def route_assess(state: DataAgentState) -> str:
    return "answer" if (state.get("confidence") or {}).get("level") != "low" else "end"


async def fail(state: DataAgentState, runtime: Runtime[DataAgentContext]):
    msg = message("failed")
    emit(runtime, {"type": "error", "code": state.get("error_code") or "failed", "message": msg,
                   "detail": state.get("error")})
    return {}


# ---------------------------------------------------------------------------- answer
async def answer(state: DataAgentState, runtime: Runtime[DataAgentContext]):
    ctx = runtime.context
    model = ctx.model
    lang = state.get("lang", "zh")
    columns, rows = state.get("columns") or [], state.get("rows") or []
    out_cols = state.get("output_columns") or []
    emit(runtime, {"type": "result", "columns": columns, "rows": rows, "output_columns": out_cols})
    chart = state.get("chart_override") or recommend_chart(columns, rows, out_cols)
    emit(runtime, {"type": "chart", "spec": chart})
    anomalies = detect_anomalies(columns, rows, chart, out_cols)
    if anomalies:
        emit(runtime, {"type": "insights", "anomalies": anomalies})
    facts = state.get("facts") or ""
    if anomalies:
        facts = (facts + "\n" if facts else "") + "Anomalies detected: " + describe_anomalies(anomalies, lang)
    if not rows:
        text = message("no_result")[lang]
        emit(runtime, {"type": "answer", "content": text})
        return {"chart": chart, "answer": text}
    if not ctx.settings.summarize:
        return {"chart": chart}

    progress(runtime, "answer", "running")
    metric_notes = "; ".join(
        f"{model.metric(c['ref']).display(lang)}: {model.metric(c['ref']).description.get(lang)}"
        for c in out_cols if c.get("kind") == "metric" and model.metric(c["ref"])) or "(see SQL)"
    shown = rows[:30]
    result_text = json.dumps([dict(zip(columns, r)) for r in shown], ensure_ascii=False, default=str)
    try:
        prompt = render(
            "answer", lang_name=LANG_NAME[lang], question=state["standalone_query"], metric_notes=metric_notes,
            row_count=len(rows), truncated=" (showing the first 30)" if len(rows) > 30 else "", result=result_text,
            facts=facts or "(none)")
        # Stream the answer to the user token by token; the final event carries the full text.
        parts: list[str] = []
        async for delta in ask_stream(ctx.fast_llm, prompt):
            parts.append(delta)
            emit(runtime, {"type": "answer_delta", "delta": delta})
        text = "".join(parts).strip()
    except Exception as e:
        logger.warning(f"answer generation failed: {e}")
        progress(runtime, "answer", "error")
        return {"chart": chart}
    progress(runtime, "answer", "success")
    emit(runtime, {"type": "answer", "content": text})
    return {"chart": chart, "answer": text}
