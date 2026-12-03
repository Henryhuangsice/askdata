"""Deterministic repair of LLM-produced semantic plans (查询计划规则纠偏).

Baseline error analysis showed that most failures were not wrong metrics but malformed plans:
inclusive end dates, dimensions nobody asked for, filters listing every value, contradictory equality
filters, made-up values, time filters on the time column, calendar-table columns used instead of a
time grain. Each rule below fixes one of those patterns and records a bilingual note, so the user sees
what was adjusted (the notes are shown with the query interpretation).

基线评测显示失败主要来自“计划不规范”而不是指标选错；这里用规则逐类纠正，并把每处修改告诉用户。
"""
from __future__ import annotations

import calendar
import datetime as dt
import re
from typing import Any

from app.semantic.model import SemanticModel

CALENDAR_GRAINS = {"year": "year", "quarter": "quarter", "month": "month", "day": "day", "date_id": "day"}
_CJK = re.compile(r"[一-鿿]")


def _date(v: Any) -> dt.date | None:
    try:
        return dt.date.fromisoformat(str(v)[:10]) if v else None
    except ValueError:
        return None


def _is_month_end(d: dt.date) -> bool:
    return d.day == calendar.monthrange(d.year, d.month)[1]


def _norm(s: Any) -> str:
    return str(s).strip().lower()


def _mentioned(text: str, terms: list[str]) -> bool:
    """Whether any term appears in the question (substring; single CJK chars only as exact values)."""
    low = text.lower()
    for t in terms:
        t = str(t or "").strip().lower()
        if not t:
            continue
        if len(t) == 1 and not _CJK.match(t):
            continue
        if re.fullmatch(r"[a-z0-9 &'\-]+", t):
            forms = {t, t + "s", t + "es"} | ({t[:-1] + "ies"} if t.endswith("y") else set())
            if any(re.search(rf"(?<![a-z]){re.escape(f)}(?![a-z])", low) for f in forms):
                return True
        elif t in low:
            return True
    return False


class PlanRepairer:
    def __init__(self, model: SemanticModel, values: dict[str, list], max_dates: dict[str, str] | None = None):
        self.model = model
        self.max_dates = {k: _date(v) for k, v in (max_dates or {}).items()}
        self.values = {k: [str(v) for v in vs] for k, vs in values.items()}
        # value synonym → (column id, canonical value)
        self.synonyms: dict[str, tuple[str, str]] = {}
        for t, c in model.iter_columns():
            for canonical, syns in c.value_synonyms.items():
                for s in syns:
                    self.synonyms.setdefault(_norm(s), (f"{t.name}.{c.name}", str(canonical)))

    # ------------------------------------------------------------------ helpers
    def _resolve(self, ref: str) -> str | None:
        hit = self.model.resolve_column(ref)
        if hit is None and "." in ref:  # right column, wrong table (dim_patient.age_at_admission)
            hit = self.model.resolve_column(ref.split(".", 1)[1])
        return f"{hit[0].name}.{hit[1].name}" if hit else None

    def _twin(self, field: str) -> str | None:
        t, c = field.split(".", 1)
        table = self.model.table(t)
        name = c[:-3] if c.endswith("_en") else c + "_en"
        return f"{t}.{name}" if table and table.column(name) else None

    def _time_columns(self, metrics: list[str]) -> tuple[set[str], set[str]]:
        """Metric time columns, and the calendar table(s) they reference."""
        cols, cal = set(), set()
        for name in metrics:
            m = self.model.metric(name)
            if not m:
                continue
            t, c = self.model.time_column_of(m)
            cols.add(f"{t.name}.{c.name}")
            if c.references:
                cal.add(c.references.split(".")[0])
        return cols, cal

    def _canonical(self, field: str, value: Any) -> tuple[str, Any] | None:
        """Map a filter value to a stored value (exact, case-insensitive, synonym, or the zh/en twin column).
        Returns None when the column has known values and none matches."""
        known = self.values.get(field)
        if not known:
            return field, value  # free-form / numeric column: keep as given
        sv = str(value).strip()
        if sv in known:
            return field, sv
        low = {_norm(k): k for k in known}
        if _norm(sv) in low:
            return field, low[_norm(sv)]
        syn = self.synonyms.get(_norm(sv))
        if syn and (syn[0] == field or syn[0] == self._twin(field)):
            return syn
        twin = self._twin(field)
        if twin and self.values.get(twin):
            tlow = {_norm(k): k for k in self.values[twin]}
            if _norm(sv) in tlow:
                return twin, tlow[_norm(sv)]
        # "华东地区" → 华东, "B级客户" → B: the longest stored value the given value starts with.
        prefix = sorted((k for k in known if sv.startswith(k) and len(sv) > len(k)), key=len, reverse=True)
        if prefix and not re.match(r"[A-Za-z0-9]", sv[len(prefix[0]):]):
            return field, prefix[0]
        return None

    def _dimension_terms(self, field: str) -> list[str]:
        t, c = self.model.resolve_column(field)
        # Table labels ("客户", "Customer") are too generic to count as a request to break down by a column.
        terms = [c.name, c.label.zh, c.label.en, *c.synonyms.all()]
        base = t.column(c.name[:-3]) if c.name.endswith("_en") else None
        if base:
            terms += [base.label.zh, base.label.en, *base.synonyms.all()]
        terms += [s for syns in c.value_synonyms.values() for s in syns]
        terms += list(c.value_synonyms)
        return terms

    # ------------------------------------------------------------------ main
    def repair(self, plan: dict, question: str) -> tuple[dict, list[dict[str, str]]]:
        p = {k: v for k, v in plan.items() if v is not None}
        notes: list[dict[str, str]] = []

        def note(zh: str, en: str):
            notes.append({"zh": zh, "en": en})

        metrics = [m for m in p.get("metrics", []) if self.model.metric(m)]
        time_cols, cal_tables = self._time_columns(metrics)

        # 1. Time range: inclusive month/year-end end dates → exclusive; empty ranges dropped.
        tr = p.get("time_range") or None
        if isinstance(tr, dict):
            start, end = _date(tr.get("start")), _date(tr.get("end"))
            if end and _is_month_end(end):
                end = end + dt.timedelta(days=1)
                note(f"结束日期按包含当天处理，调整为 {end.isoformat()}（不含）",
                     f"treated the end date as inclusive; using {end.isoformat()} (exclusive)")
            if start and end and end <= start:
                end = start + dt.timedelta(days=1)
            last = max((self.max_dates[c] for c in time_cols if self.max_dates.get(c)), default=None)
            if start and last and start > last:
                note(f"时间范围晚于最新数据（{last.isoformat()}），改为使用最新数据",
                     f"the time range is after the latest data ({last.isoformat()}); using the latest data instead")
                start = end = None
            p["time_range"] = {"start": start.isoformat() if start else None,
                               "end": end.isoformat() if end else None} if (start or end) else None

        # 2. Filters: time-column filters → time range; values → stored values; merge / drop.
        filters: list[dict] = []
        for f in p.get("filters") or []:
            field = self._resolve(str(f.get("field", "")))
            if not field:
                note(f"忽略未知字段的筛选：{f.get('field')}", f"ignored a filter on an unknown field: {f.get('field')}")
                continue
            op = f.get("op", "=")
            table = field.split(".")[0]
            if field in time_cols or table in cal_tables:
                d = _date(f.get("value")) if op == "=" else None
                if d and not p.get("time_range"):
                    p["time_range"] = {"start": d.isoformat(), "end": (d + dt.timedelta(days=1)).isoformat()}
                note("时间条件改由时间范围表达", "time conditions are expressed through the time range")
                continue
            if op in ("=", "!=", "in", "not_in"):
                vals = f.get("value") if isinstance(f.get("value"), list) else [f.get("value")]
                mapped, target = [], field
                for v in vals:
                    hit = self._canonical(field, v)
                    if hit is None:
                        note(f"忽略数据中不存在的取值：{v}", f"ignored a value that does not exist in the data: {v}")
                        continue
                    target, mv = hit
                    mapped.append(mv)
                if not mapped:
                    continue
                if target != field:
                    note(f"取值 {mapped[0]} 改用字段 {target}", f"matched {mapped[0]} on field {target}")
                filters.append({"field": target, "op": op, "value": mapped if op in ("in", "not_in") else mapped[0]}
                               if len(mapped) == 1 else {"field": target, "op": "in" if op in ("=", "in") else "not_in",
                                                         "value": mapped})
            else:
                filters.append({**f, "field": field})
        merged: dict[tuple, dict] = {}
        for f in filters:  # several "=" on one field mean "any of them"
            key = (f["field"], "pos" if f["op"] in ("=", "in") else ("neg" if f["op"] in ("!=", "not_in") else f["op"]))
            if key in merged and key[1] in ("pos", "neg"):
                prev = merged[key]
                pv = prev["value"] if isinstance(prev["value"], list) else [prev["value"]]
                nv = f["value"] if isinstance(f["value"], list) else [f["value"]]
                prev.update(op="in" if key[1] == "pos" else "not_in", value=list(dict.fromkeys(pv + nv)))
                note(f"同一字段的多个等值条件合并为“属于”：{f['field']}", f"merged equality filters on {f['field']} into IN")
            else:
                merged[key] = dict(f)
        filters = []
        for f in merged.values():
            known = set(self.values.get(f["field"]) or [])
            vals = f["value"] if isinstance(f["value"], list) else [f["value"]]
            if f["op"] in ("in", "=") and known and len(vals) > 1 and set(map(str, vals)) >= known:
                note(f"去掉覆盖全部取值的筛选：{f['field']}", f"dropped a filter that selects every value of {f['field']}")
                continue
            if f["op"] == "in" and len(vals) == 1:
                f = {**f, "op": "=", "value": vals[0]}
            filters.append(f)
        p["filters"] = filters

        # 3. Dimensions: calendar columns → time grain; drop dimensions pinned by a filter or not asked for.
        dims = []
        for d in p.get("dimensions") or []:
            field = self._resolve(str(d))
            if not field or field in dims:
                continue
            t, c = field.split(".", 1)
            if t in cal_tables or field in time_cols:
                grain = CALENDAR_GRAINS.get(c)
                if grain and not p.get("time_grain"):
                    p["time_grain"] = grain
                    note(f"按日期表字段分组改为时间粒度：{grain}", f"grouping by a calendar column became time grain {grain}")
                continue
            pinned = [f for f in filters if f["field"] in (field, self._twin(field)) and f["op"] == "="]
            if pinned:
                note(f"维度 {c} 已被筛选为单一取值，去掉该分组", f"dropped dimension {c}: it is fixed by a filter")
                continue
            if not _mentioned(question, self._dimension_terms(field)):
                notes.append({"zh": f"问题未要求按 {c} 拆分，去掉该维度",
                              "en": f"dropped dimension {c}: the question does not ask for it", "code": "dims_dropped"})
                continue
            dims.append(field)
        p["dimensions"] = dims

        # 4. Ordering / having must refer to things that are still in the result.
        valid = set(metrics) | set(dims) | ({"time"} if p.get("time_grain") else set())
        order = [o for o in p.get("order_by") or [] if o.get("field") in valid
                 or self.model.metric(str(o.get("field"))) and self.model.metric(str(o.get("field"))).name in metrics]
        if len(order) != len(p.get("order_by") or []):
            note("去掉引用了不存在字段的排序", "dropped ordering on fields that are not in the result")
        p["order_by"] = order
        if not dims and not p.get("time_grain") and p.get("limit"):
            p["limit"] = None
        p["metrics"] = metrics or p.get("metrics", [])
        return p, notes


def normalize_range(tr: dict | None) -> dict | None:
    """Inclusive month-end → exclusive end (used for attribution periods too)."""
    if not isinstance(tr, dict):
        return tr
    end = _date(tr.get("end"))
    if end and _is_month_end(end):
        return {**tr, "end": (end + dt.timedelta(days=1)).isoformat()}
    return tr


# ============================================================================ question-grounded repair
_LATIN = re.compile(r"[A-Za-z0-9 &'.+\-]+")


def _evidence(text: str, term: str) -> bool:
    """Is `term` present in the question? Latin terms need word boundaries (plurals allowed);
    one/two-letter codes such as "B" or "BB" are matched case-sensitively."""
    term = str(term or "").strip()
    if not term:
        return False
    if _LATIN.fullmatch(term):
        flags = 0 if len(term) <= 2 else re.I
        forms = {term, term + "s", term + "es"} | ({term[:-1] + "ies"} if term.lower().endswith("y") else set())
        return any(re.search(rf"(?<![A-Za-z0-9]){re.escape(f)}(?![A-Za-z0-9])", text, flags) for f in forms)
    return term.lower() in text.lower()


def _spans(text: str, term: str) -> list[tuple[int, int]]:
    term = str(term or "").strip()
    if not term or len(term) < 2 and not _CJK.match(term):
        return []
    if _LATIN.fullmatch(term):
        pat = rf"(?<![A-Za-z0-9]){re.escape(term)}(?:s|es)?(?![A-Za-z0-9])"
        return [m.span() for m in re.finditer(pat, text, re.I)]
    return [m.span() for m in re.finditer(re.escape(term.lower()), text.lower())]


def _to_number(v: Any) -> Any:
    if isinstance(v, (int, float)) or v is None:
        return v
    s = str(v).replace(",", "").strip()
    try:
        return int(s) if re.fullmatch(r"-?\d+", s) else float(s)
    except ValueError:
        return v


class QuestionGroundedRepairer(PlanRepairer):
    """Adds checks that tie the plan to the words of the question: metric evidence (refuse when nothing
    matches), filter-value evidence with value linking, and the rule-parsed time/grain/comparison/share/top-N.
    把计划与问题原文对齐：指标与筛选取值必须在问题中有依据，时间等意图以规则解析为准。"""

    def __init__(self, model: SemanticModel, values: dict[str, list], max_dates: dict[str, str] | None = None,
                 twin_values: dict[str, dict[str, str]] | None = None):
        super().__init__(model, values, max_dates)
        self.twin_values = twin_values or {}
        self.metric_phrases: dict[str, list[str]] = {
            m.name: [x for x in {m.name, m.label.zh, m.label.en, *m.synonyms.all()} if x] for m in model.metrics}

    def linked_metrics(self, text: str) -> list[str]:
        """Metrics named in the text: longest non-overlapping phrase matches, in order of appearance."""
        found = []
        for name, phrases in self.metric_phrases.items():
            for ph in phrases:
                for a, b in _spans(text, ph):
                    found.append((a, b, name))
        found.sort(key=lambda x: (-(x[1] - x[0]), x[0]))
        taken: list[tuple[int, int]] = []
        picked: list[tuple[int, str]] = []
        for a, b, name in found:
            if any(a < tb and ta < b for ta, tb in taken):
                continue
            taken.append((a, b))
            picked.append((a, name))
        out: list[str] = []
        for _, name in sorted(picked):
            if name not in out:
                out.append(name)
        return out

    def unknown_breakdown(self, question: str) -> str | None:
        """'各客户经理的…' / '… by relationship manager': a breakdown by something the data does not have.
        Returns the phrase when no column, value or metric matches it (then the agent refuses)."""
        phrases = [m.group(1) for m in re.finditer(r"各(?:个)?([^\s，,。？?的]{1,8}?)的", question)]
        phrases += [m.group(1) for m in re.finditer(
            r"\bby ([a-z][a-z \-]{1,40}?)(?=\s+(?:in|for|of|on|at|this|last|over|during|since|from|and|with)\b|[?.!,，。]|$)",
            question, re.I)]
        if not phrases:
            return None
        terms: list[str] = []
        for t, c in self.model.iter_columns():
            terms += [c.name, c.label.zh, c.label.en, *c.synonyms.all(), *map(str, c.value_synonyms)]
            terms += [x for syns in c.value_synonyms.values() for x in syns]
            terms += self.values.get(f"{t.name}.{c.name}", [])[:200]
        terms += [x for ph in self.metric_phrases.values() for x in ph]
        time_words = r"月|季|年|天|日|周|month|quarter|year|day|week|date|time|period"
        for ph in phrases:
            if re.search(time_words, ph, re.I):
                continue
            if not any(term and len(str(term)) >= 2 and (_evidence(ph, str(term)) or str(term).lower() in ph.lower())
                       for term in terms):
                return ph.strip()
        return None

    def _metric_ref(self, ref: Any) -> str | None:
        s = str(ref or "")
        cand = [s, s.split(".")[-1]]
        for c in cand:
            m = self.model.metric(c)
            if m:
                return m.name
        return None

    def _value_evidence(self, field: str, value: Any, text: str) -> bool:
        if _evidence(text, str(value)):
            return True
        translated = self.twin_values.get(field, {}).get(str(value))
        if translated and _evidence(text, translated):
            return True
        t, c = field.split(".", 1)
        col = self.model.table(t).column(c)
        twin = self._twin(field)
        cols = [col] + ([self.model.column(twin)] if twin else [])
        for cc in cols:
            for canonical, syns in (cc.value_synonyms if cc else {}).items():
                if str(canonical) == str(value) and any(_evidence(text, s) for s in syns):
                    return True
        return False

    def repair_question(self, plan: dict, question: str, history: list[str], today: dt.date,
                        retrieved: list[dict] | None = None,
                        previous_plan: dict | None = None) -> tuple[dict, list[dict[str, str]]]:
        from app.semantic.timeparse import parse_intent

        notes: list[dict[str, str]] = []

        def note(zh: str, en: str, code: str = "adjust"):
            notes.append({"zh": zh, "en": en, "code": code})

        evidence = "\n".join([question, *history])
        p = {k: v for k, v in plan.items() if v is not None}

        # 0. Structure: dimension dicts, metric conditions in filters → having, numeric strings.
        dims = []
        for d in p.get("dimensions") or []:
            dims.append(d.get("field") if isinstance(d, dict) else d)
        p["dimensions"] = [d for d in dims if isinstance(d, str)]
        filters, having = [], list(p.get("having") or [])
        for f in p.get("filters") or []:
            if not isinstance(f, dict):
                continue
            mref = self._metric_ref(f.get("field"))
            if mref and not self.model.resolve_column(str(f.get("field"))):
                if f.get("op") in ("=", "!=", ">", ">=", "<", "<="):
                    having.append({"metric": mref, "op": f["op"], "value": _to_number(f.get("value"))})
                    note("指标条件改为分组后筛选（HAVING）", "a metric condition became a HAVING filter")
                continue
            filters.append(f)
        p["filters"] = filters
        p["having"] = [h for h in having if isinstance(h, dict) and self._metric_ref(h.get("metric") or h.get("field"))
                       and isinstance(_to_number(h.get("value")), (int, float))]
        for h in p["having"]:
            h["metric"] = self._metric_ref(h.get("metric") or h.get("field"))
            h["value"] = _to_number(h["value"])
            h.pop("field", None)
        for o in p.get("order_by") or []:
            mref = self._metric_ref(o.get("field"))
            if mref and not self.model.resolve_column(str(o.get("field"))):
                o["field"] = mref

        # 1. Metrics must be grounded in the question; otherwise refuse instead of answering something else.
        raw_metrics = [x.get("name") or x.get("metric") if isinstance(x, dict) else x for x in p.get("metrics") or []]
        llm_metrics = [m for m in (self._metric_ref(x) for x in raw_metrics) if m]
        named = self.linked_metrics(question) or self.linked_metrics(evidence)
        unknown_breakdown = self.unknown_breakdown(question)
        if unknown_breakdown:
            p["metrics"] = []
            note(f"数据中没有“{unknown_breakdown}”这个维度", f"there is no '{unknown_breakdown}' dimension in this data",
                 "unsupported")
            return p, notes
        if not llm_metrics and named:
            llm_metrics = list(named)  # the model left metrics empty but the question names them
        if not llm_metrics:
            p["metrics"] = []
            note("问题中的指标在数据中不存在", "the metric asked for does not exist in this data", "unsupported")
            return p, notes
        grounded = [m for m in llm_metrics if m in named]
        if grounded:
            if len(grounded) < len(llm_metrics):
                note("去掉问题未提及的指标", "dropped metrics the question does not mention", "metrics_dropped")
            p["metrics"] = grounded
        elif named:
            note(f"指标按问题原文改为：{'、'.join(named)}", f"metrics taken from the question: {', '.join(named)}",
                 "metrics_replaced")
            p["metrics"] = named
        else:
            p["metrics"] = []
            note("问题中的指标在数据中不存在", "the metric asked for does not exist in this data", "unsupported")
            return p, notes

        # 2. Value linking for values the model invented (e.g. "heart" → 急性心肌梗死 via retrieval).
        for f in p["filters"]:
            field = self._resolve(str(f.get("field", "")))
            if not field or f.get("op") not in ("=", "contains", "in"):
                continue
            vals = f.get("value") if isinstance(f.get("value"), list) else [f.get("value")]
            if all(self._canonical(field, v) is not None and str(v) in (self.values.get(field) or [str(v)]) for v in vals):
                continue
            hits = [r for r in retrieved or [] if r.get("column") in (field, self._twin(field))
                    and _evidence(evidence, str(r.get("matched", "")))]
            if hits and f.get("op") != "in":
                f.update(field=hits[0]["column"], op="=", value=hits[0]["value"])
                note(f"取值按数据匹配为：{hits[0]['value']}", f"value matched in the data: {hits[0]['value']}",
                     "value_linked")

        # 3. Base rules (dates, time filters, value canonicalisation, merging, dimension evidence).
        p, base_notes = self.repair(p, evidence)
        notes += base_notes

        # 4. Filter values must be stated in the question (models copy example values). Words that are part of
        #    a metric's own name ("死亡" in "住院死亡率") do not count, and filters on columns the metric formula
        #    already conditions on are redundant.
        value_text = evidence
        for m in p["metrics"]:
            for ph in sorted(self.metric_phrases.get(m, []), key=len, reverse=True):
                for a, b in reversed(_spans(value_text, ph)):
                    value_text = value_text[:a] + " " * (b - a) + value_text[b:]
        formula_cols = {c for m in p["metrics"] for c in self.model.metric_columns(m)}
        kept = []
        for f in p["filters"]:
            if f["field"] in formula_cols:
                note(f"指标口径已包含 {f['field']} 的条件，去掉重复筛选",
                     f"dropped a filter on {f['field']}: the metric definition already covers it")
                continue
            if f["op"] not in ("=", "!=", "in", "not_in"):
                kept.append(f)
                continue
            vals = f["value"] if isinstance(f["value"], list) else [f["value"]]
            ok = [v for v in vals if self._value_evidence(f["field"], v, value_text)]
            if not ok:
                note(f"问题未提及取值 {', '.join(map(str, vals))}，去掉该筛选",
                     f"dropped a filter on values the question does not mention: {', '.join(map(str, vals))}",
                     "filter_dropped")
                continue
            if len(ok) < len(vals):
                f = {**f, "value": ok if len(ok) > 1 else ok[0],
                     "op": f["op"] if len(ok) > 1 else ("=" if f["op"] in ("=", "in") else "!=")}
            kept.append(f)
        p["filters"] = kept
        for f in p["filters"]:
            col = self.model.column(f["field"])
            if col and col.data_type and re.search(r"int|dec|float|double|num", col.data_type, re.I):
                f["value"] = [_to_number(v) for v in f["value"]] if isinstance(f["value"], list) else _to_number(f["value"])

        # 5. Time, grain, comparison, share and top-N from the question itself.
        phrases = [x for m in p["metrics"] for x in self.metric_phrases.get(m, [])]
        it = parse_intent(question, today, phrases)
        if not it.has_time_words:
            for prev in reversed(history):
                h = parse_intent(prev, today, phrases)
                if h.has_time_words:
                    it.start, it.end, it.latest, it.has_time_words = h.start, h.end, h.latest, True
                    break
        before = p.get("time_range")
        if it.range:
            p["time_range"] = {"start": it.start.isoformat(), "end": it.end.isoformat()}
        elif it.latest or not it.has_time_words:
            p["time_range"] = None
        if before != p.get("time_range") and (before or p.get("time_range")):
            tr = p.get("time_range")
            note("时间范围按问题原文解析为：" + (f"{tr['start']} 至 {tr['end']}（不含）" if tr else "全部/最新数据"),
                 "time range parsed from the question: " + (f"{tr['start']} to {tr['end']} (exclusive)" if tr
                                                             else "all / latest data"))
        if it.grain:
            p["time_grain"] = it.grain
        elif not it.trend and p.get("time_grain"):
            note("问题未要求按时间拆分，去掉时间粒度", "the question does not ask for a time breakdown")
            p["time_grain"] = None
        if (p.get("comparison") or None) != it.comparison:
            p["comparison"] = it.comparison
        if bool(p.get("share")) != it.share:
            p["share"] = it.share
        if it.ranking and p["metrics"]:
            if it.limit:
                p["limit"] = it.limit
            if not p.get("order_by"):
                p["order_by"] = [{"field": p["metrics"][0], "direction": "asc" if it.ascending else "desc"}]
            else:
                p["order_by"][0]["direction"] = "asc" if it.ascending else "desc"
        elif not it.ranking and p.get("limit"):
            p["limit"] = None
        if p.get("comparison") and not p.get("time_grain") and not p.get("time_range"):
            p["comparison"] = None  # a single-period comparison needs a closed range

        # 6. Breakdowns: follow-ups keep the previous turn's grouping; a breakdown the question names is added.
        masked = question
        for ph in sorted({x for v in self.metric_phrases.values() for x in v}, key=len, reverse=True):
            for a, b in reversed(_spans(masked, ph)):
                masked = masked[:a] + " " * (b - a) + masked[b:]
        for f in p["filters"]:  # "handled by chief physicians" names a filter value, not a breakdown
            vals = f["value"] if isinstance(f["value"], list) else [f["value"]]
            words = [str(v) for v in vals] + [self.twin_values.get(f["field"], {}).get(str(v), "") for v in vals]
            col = self.model.column(f["field"])
            twin_col = self.model.column(self._twin(f["field"]) or "")
            for cc in (col, twin_col):
                for canonical, syns in ((cc.value_synonyms if cc else {}) or {}).items():
                    if str(canonical) in map(str, vals):
                        words += syns
            for w in sorted({w for w in words if w}, key=len, reverse=True):
                for a, b in reversed(_spans(masked, w)):
                    masked = masked[:a] + " " * (b - a) + masked[b:]
        cue = bool(BREAKDOWN_CUE.search(masked))
        if not p["dimensions"] and previous_plan and previous_plan.get("dimensions") and not cue \
                and FOLLOW_UP_CUE.search(question):
            inherited = [d for d in previous_plan["dimensions"] if self._reachable(p["metrics"], d)
                         and not any(f["field"] in (d, self._twin(d)) and f["op"] == "=" for f in p["filters"])]
            if inherited:
                p["dimensions"] = inherited
                note("追问沿用上一轮的分组：" + "、".join(inherited), "follow-up keeps the previous grouping: "
                     + ", ".join(inherited), "followup_inherit")
        if not p["dimensions"] and not p.get("time_grain") and cue:
            cands = self.named_dimensions(question, p["metrics"], p["filters"])
            if len(cands) == 1:
                p["dimensions"] = cands
                note(f"问题要求按 {cands[0]} 拆分，已补充该维度", f"added the breakdown the question asks for: {cands[0]}",
                     "dims_added")
            else:
                note("问题像是要求拆分，但无法确定按哪个维度", "the question seems to ask for a breakdown but it is unclear by what",
                     "missing_breakdown")
        return p, notes

    def _reachable(self, metrics: list[str], field: str) -> bool:
        table = field.split(".")[0]
        for m in metrics:
            mm = self.model.metric(m)
            try:
                self.model.join_path(mm.table, {table})
            except (ValueError, AttributeError):
                return False
        return True

    def named_dimensions(self, question: str, metrics: list[str], filters: list[dict]) -> list[str]:
        """Dimension columns the question names (labels / synonyms), reachable from the metrics, one per zh/en pair."""
        lang_en = not _CJK.search(question)
        filtered = {f["field"] for f in filters if f["op"] == "="}
        out: list[str] = []
        for t, c in self.model.iter_columns():
            field = f"{t.name}.{c.name}"
            if c.role != "dimension" or field in filtered or not self._reachable(metrics, field):
                continue
            terms = [c.label.zh, c.label.en, *c.synonyms.all()]
            base = t.column(c.name[:-3]) if c.name.endswith("_en") else None
            if base:
                terms += [base.label.zh, base.label.en, *base.synonyms.all()]
            if not any(len(x) >= 2 and _evidence(question, x) for x in terms if x):
                continue
            twin = self._twin(field)
            preferred = field if (field.endswith("_en") == lang_en or not twin) else twin
            if preferred not in out:
                out.append(preferred)
        # keep the most specific: drop a column whose label is contained in another chosen column's label
        return out


BREAKDOWN_CUE = re.compile(r"各(?![月年季天周日])|每个(?![月季年])|每家|分别|不同|哪些|哪个|排名|排行|"
                           r"\bby (?=[a-z])(?!month|quarter|year|day|week)|\bper (?=[a-z])(?!month|quarter|year|day|week)|"
                           r"\b(?:for )?each (?!month|quarter|year|day|week)|\bwhich\b|\brank", re.I)
FOLLOW_UP_CUE = re.compile(r"换成|改成|改为|那|呢|只看|仅看|单看|instead|what about|how about|^and\b|\bonly\b|"
                           r"same for|switch to", re.I)
