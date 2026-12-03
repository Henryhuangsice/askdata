<template>
  <section class="turn">
    <div v-if="turn.question" class="user-row">
      <div class="user-bubble">{{ turn.question }}<span v-if="turn.edited" class="edited-tag">{{ t("edited") }}</span></div>
    </div>

    <div class="assistant">
      <!-- 实时状态 / Live status -->
      <div class="status-line">
        <button class="status" :class="{ open: showSteps }" @click="showSteps = !showSteps" :disabled="!turn.steps.length">
          <span class="dot" :class="turn.loading ? 'running' : turn.failed ? 'error' : 'success'"></span>
          <span v-if="turn.loading" class="shimmer">{{ currentStep ? pick(currentStep.label) + "…" : t("thinking") }}</span>
          <span v-else>{{ t("steps") }} · {{ turn.steps.length }}</span>
          <svg v-if="turn.steps.length" class="chev" viewBox="0 0 24 24"><path d="m9 6 6 6-6 6" /></svg>
        </button>
        <span v-if="turn.confidence" class="conf" :class="turn.confidence.level"
              :title="(turn.confidence.reasons || []).map(pick).join('\n')">
          {{ t("conf_" + turn.confidence.level) }} {{ Math.round(turn.confidence.score * 100) }}</span>
        <span v-if="turn.elapsed" class="meta">{{ (turn.elapsed / 1000).toFixed(1) }}s</span>
        <span v-if="turn.usage && turn.usage.llm_calls" class="meta">LLM {{ turn.usage.llm_calls }}×<template
          v-if="turn.usage.input_tokens + turn.usage.output_tokens"> · {{ (turn.usage.input_tokens + turn.usage.output_tokens).toLocaleString() }} tokens</template></span>
      </div>
      <ol v-if="showSteps && turn.steps.length" class="steps">
        <li v-for="s in turn.steps" :key="s.key">
          <span class="dot" :class="s.status"></span>
          <span>{{ pick(s.label) }}</span>
          <span v-if="s.attempt" class="muted"> #{{ s.attempt }}</span>
          <code v-if="stepNote(s)" class="note">{{ stepNote(s) }}</code>
        </li>
      </ol>

      <div v-if="turn.message" class="message" :class="turn.messageKind">{{ turn.message }}</div>

      <div v-if="turn.abstain" class="abstain">
        <div class="abstain-title">{{ t("cannotDetermine") }}</div>
        <div>{{ turn.abstain.message }}</div>
        <ul v-if="turn.abstain.reasons && turn.abstain.reasons.length">
          <li v-for="(r, ri) in turn.abstain.reasons" :key="ri">{{ pick(r) }}</li>
        </ul>
        <div class="cands" v-if="turn.abstain.candidates && turn.abstain.candidates.length">
          <button v-for="(c, ci) in turn.abstain.candidates" :key="ci" class="cand" :disabled="busy"
                  @click="$emit('ask', turn.question, c.plan)">
            <span class="cand-tag">{{ c.current ? t("asUnderstood") : t("alternative") }}</span>{{ pick(c.explanation) }}
          </button>
        </div>
      </div>

      <div v-if="turn.confidence && turn.confidence.level === 'medium' && turn.result" class="confirm">
        <span>{{ t("pleaseConfirm") }}</span>
        <span class="muted small">{{ (turn.confidence.reasons || []).map(pick).join("；") }}</span>
      </div>

      <div v-if="turn.answer || turn.answering" class="answer md" :class="{ streaming: turn.answering }">
        <p v-if="!turn.answer" class="muted shimmer">{{ t("interpreting") }}</p>
        <div v-else v-html="html"></div>
      </div>

      <div v-if="turn.explanation" class="interp">
        <span class="interp-label">{{ t("interpretation") }}</span>
        <span class="interp-text">{{ pick(turn.explanation) }}</span>
        <button v-if="catalog && turn.planQuery && !turn.loading" class="link" @click="turn.editing = !turn.editing">{{ t("editPlan") }}</button>
      </div>
      <PlanEditor v-if="turn.editing && catalog" :plan="turn.planQuery" :catalog="catalog"
                  @cancel="turn.editing = false"
                  @apply="(p) => { turn.editing = false; $emit('ask', turn.question, p); }" />

      <div v-if="turn.result && turn.result.rows.length" class="card">
        <div class="card-head">
          <div class="tabs" v-if="hasChart">
            <button :class="{ on: turn.view === 'chart' }" @click="turn.view = 'chart'">{{ t("chart") }}</button>
            <button :class="{ on: turn.view === 'table' }" @click="turn.view = 'table'">{{ t("table") }}</button>
          </div>
          <span class="muted">{{ turn.result.rows.length }} {{ t("rows") }}</span>
          <button class="link csv" @click="downloadCsv">{{ t("downloadCsv") }}</button>
        </div>
        <template v-if="turn.view === 'chart' && hasChart">
          <ChartView :spec="turn.chart" :columns="turn.result.columns" :rows="turn.result.rows"
                     :marks="(turn.anomalies || []).map((a) => String(a.x))" />
          <ul v-if="turn.anomalies && turn.anomalies.length" class="anomalies">
            <li v-for="(a, ai) in turn.anomalies" :key="ai">
              <span class="warn-dot"></span>{{ t("anomaly") }} · {{ a.x }} · {{ a.column }}
              {{ a.relative_change !== null ? (a.relative_change > 0 ? "+" : "") + (a.relative_change * 100).toFixed(1) + "%" : "" }}
            </li>
          </ul>
        </template>
        <div v-else class="table-wrap">
          <table>
            <thead><tr><th v-for="c in turn.result.columns" :key="c">{{ c }}</th></tr></thead>
            <tbody>
              <tr v-for="(r, ri) in turn.result.rows.slice(0, 200)" :key="ri">
                <td v-for="(v, ci) in r" :key="ci" :class="{ num: typeof v === 'number' }">
                  {{ formatValue(v, turn.chart?.formats?.[turn.result.columns[ci]]) }}
                </td>
              </tr>
            </tbody>
          </table>
        </div>
      </div>

      <div v-if="turn.privacy" class="privacy">{{ t("privacyNote").replace("{n}", turn.privacy.suppressed_rows).replace("{k}", turn.privacy.min_group_size) }}</div>

      <div v-if="turn.sql" class="sql-block">
        <div class="sql-head">
          <button class="link" @click="turn.showSql = !turn.showSql">{{ turn.showSql ? t("hideSql") : t("showSql") }}</button>
          <span class="badge" :class="turn.sqlSource">{{ t(turn.sqlSource === "semantic" ? "semantic" : "llm") }}</span>
          <button v-if="turn.showSql" class="link" @click="copy">{{ turn.copied ? t("copied") : t("copy") }}</button>
        </div>
        <pre v-if="turn.showSql"><code>{{ turn.sql }}</code></pre>
      </div>

      <div v-if="!turn.loading && (turn.result || turn.abstain || turn.error)" class="feedback">
        <template v-if="!turn.feedback">
          <button class="fb" :title="t('helpful')" @click="sendFeedback('up')">
            <svg viewBox="0 0 24 24"><path d="M7 10v10H4V10zM7 10l4-7a2 2 0 0 1 3 2l-1 5h5.5a2 2 0 0 1 2 2.4l-1.4 6A2 2 0 0 1 17.2 20H7" /></svg>
          </button>
          <button class="fb" :title="t('wrong')" @click="turn.fbOpen = !turn.fbOpen">
            <svg viewBox="0 0 24 24"><path d="M17 14V4h3v10zM17 14l-4 7a2 2 0 0 1-3-2l1-5H5.5a2 2 0 0 1-2-2.4l1.4-6A2 2 0 0 1 6.8 4H17" /></svg>
          </button>
          <button v-if="!turn.abstain?.ticket_id" class="link" @click="escalate">{{ t("askAnalyst") }}</button>
          <button v-if="turn.confidence?.level === 'medium' && turn.planQuery" class="link"
                  @click="turn.editing = true">{{ t("editPlan") }}</button>
        </template>
        <span v-else class="muted small">{{ turn.feedback }}</span>
        <div v-if="turn.fbOpen && !turn.feedback" class="fb-box">
          <input v-model="turn.fbComment" :placeholder="t('whatsWrong')" @keydown.enter="sendFeedback('down')" />
          <button class="btn-ghost" @click="sendFeedback('down')">{{ t("submit") }}</button>
        </div>
      </div>

      <!-- 追问建议 / Suggested follow-ups -->
      <div v-if="isLast && !turn.loading && followUps.length" class="followups">
        <span class="fu-label">{{ t("followUps") }}</span>
        <button v-for="f in followUps" :key="f.text" class="fu" :disabled="busy" @click="$emit('ask', f.text, f.plan, true)">
          <svg viewBox="0 0 24 24"><path d="M5 12h12M13 6l6 6-6 6" /></svg>{{ f.text }}</button>
      </div>

      <div v-if="turn.error" class="error-box">
        {{ pick(turn.error.message) }}
        <div v-if="turn.error.detail" class="muted small">{{ turn.error.detail }}</div>
      </div>
    </div>
  </section>
</template>

<script setup>
import MarkdownIt from "markdown-it";
import { computed, ref } from "vue";
import ChartView from "./ChartView.vue";
import PlanEditor from "./PlanEditor.vue";
import { formatValue, pick, t, uiLang } from "../i18n.js";
import { headers } from "../store.js";

// html: false — the model's text is rendered as Markdown but raw HTML is escaped.
const md = new MarkdownIt({ html: false, linkify: false, breaks: true });

const props = defineProps({ turn: Object, catalog: Object, busy: Boolean, domainName: String, history: Function, isLast: Boolean });
defineEmits(["ask"]);
const showSteps = ref(false);

// While streaming, a marker character is appended and swapped for a cursor after rendering, so the cursor sits at
// the end of the last line even inside lists. 流式输出时光标紧跟最后一个字。
const CURSOR = "\u2063";
const html = computed(() => {
  const text = props.turn.answer || "";
  if (!props.turn.answering) return md.render(text);
  return md.render(text + CURSOR).replace(CURSOR, '<span class="cursor"></span>');
});
const hasChart = computed(() => props.turn.chart && props.turn.chart.type !== "table");
const currentStep = computed(() => {
  const s = props.turn.steps;
  for (let i = s.length - 1; i >= 0; i--) if (s[i].status === "running") return s[i];
  return null;
});

// Follow-ups are built from this answer's plan, so clicking one runs exactly that interpretation (no LLM planning,
// no guesswork); the text is what the user would have typed. 追问建议直接带上确定的口径，点击后按该口径执行。
const followUps = computed(() => {
  const turn = props.turn, cat = props.catalog, plan = turn.planQuery;
  if (!plan || !cat || !turn.result?.rows?.length || turn.abstain) return [];
  const zh = uiLang.value === "zh";
  const out = [];
  const metrics = plan.metrics || [];
  const dims = plan.dimensions || [];
  const table = cat.metrics.find((m) => m.name === metrics[0])?.table;
  const reach = cat.reachable?.[table] || [];
  const used = dims.map((d) => String(d).replace(/_en$/, ""));
  const label = (x) => (zh ? x.label?.zh : x.label?.en) || pick(x.label);
  const base = () => JSON.parse(JSON.stringify(plan));

  // Only one value of the first grouping: "只看华南呢"
  const dim = dims[0];
  const dimField = dim && cat.fields.find((f) => f.field === dim || f.field === String(dim).replace(/_en$/, ""));
  if (dimField && dimField.role === "dimension" && !(plan.filters || []).length) {
    const ci = turn.result.columns.findIndex((c) => c === dimField.label?.zh || c === dimField.label?.en);
    const v = ci >= 0 ? turn.result.rows[0][ci] : null;
    if (v !== null && v !== undefined && typeof v !== "number") {
      const p = base();
      p.dimensions = dims.slice(1);
      p.filters = [{ field: dim, op: "=", value: v }];
      p.order_by = []; p.limit = null; p.share = false;
      out.push({ text: zh ? `只看${v}呢` : `What about ${v} only?`, plan: p });
    }
  }
  // Break it down by another grouping: "按品类拆分"
  const candidates = cat.fields.filter((f) => f.role === "dimension" && f.table !== "dim_date" && reach.includes(f.table)
    && !used.includes(f.field) && !f.field.endsWith("_en") && (f.values || []).length > 1)
    .sort((a, b) => (a.values.length > 12) - (b.values.length > 12));
  for (const f of candidates.slice(0, used.length ? 1 : 2)) {
    const p = base();
    const twin = !zh && cat.fields.some((x) => x.field === f.field + "_en") ? f.field + "_en" : f.field;
    p.dimensions = [...dims, twin];
    out.push({ text: zh ? `按${label(f)}拆分` : `Split it by ${label(f).toLowerCase()}`, plan: p });
  }
  // A monthly trend: "按月看"
  if (plan.time_range && !plan.time_grain && !dims.length) {
    const p = base();
    p.time_grain = "month";
    out.push({ text: zh ? "按月看" : "Break it down by month", plan: p });
  }
  // Another metric on the same fact table: "换成订单数"
  const other = cat.metrics.find((m) => m.table === table && !metrics.includes(m.name));
  if (other) {
    const p = base();
    p.metrics = [other.name];
    p.order_by = []; p.having = [];
    out.push({ text: zh ? `换成${label(other)}` : `Show ${label(other).toLowerCase()} instead`, plan: p });
  }
  return out.slice(0, 4);
});

function stepNote(s) {
  const d = s.detail;
  if (!d) return "";
  if (s.step === "understand") return d.standalone_query;
  if (s.step === "plan") return d.mode === "semantic" ? JSON.stringify(d.query) : `SQL · ${d.reason || d.error || ""}`;
  if (s.step === "retrieve") return [...(d.metrics || []), ...(d.values || []).map((v) => `${v.column}=${v.value}`)].slice(0, 6).join(", ");
  if (s.step === "guard" || s.step === "compile") return d.message ? pick(d.message) : d.error || "";
  if (s.step === "execute") return d.rows !== undefined ? `${d.rows} rows · ${d.ms} ms` : d.message || "";
  return "";
}

async function copy() {
  await navigator.clipboard.writeText(props.turn.sql);
  props.turn.copied = true;
  setTimeout(() => (props.turn.copied = false), 1500);
}

function downloadCsv() {
  const { columns, rows } = props.turn.result;
  const esc = (v) => (v === null || v === undefined ? "" : /[",\n]/.test(String(v)) ? `"${String(v).replace(/"/g, '""')}"` : String(v));
  const csv = "﻿" + [columns, ...rows].map((r) => r.map(esc).join(",")).join("\n");
  const a = document.createElement("a");
  a.href = URL.createObjectURL(new Blob([csv], { type: "text/csv;charset=utf-8" }));
  a.download = (props.turn.question || "result").slice(0, 40).replace(/[\\/:*?"<>|]/g, "_") + ".csv";
  a.click();
  URL.revokeObjectURL(a.href);
}

function feedbackBody(extra = {}) {
  const turn = props.turn;
  return { domain: props.domainName, question: turn.question, lang: uiLang.value, plan: turn.planQuery || null,
    sql: turn.sql || null, history: props.history(turn), ...extra };
}

async function sendFeedback(rating) {
  const turn = props.turn;
  const res = await fetch("/api/feedback", { method: "POST", headers: headers({ "Content-Type": "application/json" }),
    body: JSON.stringify(feedbackBody({ rating, comment: turn.fbComment || null })) });
  const data = res.ok ? await res.json() : {};
  turn.feedback = rating === "up" ? t("thanks") : `${t("sentToAnalyst")} #${data.ticket_id ?? "?"}`;
  turn.fbOpen = false;
}

async function escalate() {
  const res = await fetch("/api/review/escalate", { method: "POST", headers: headers({ "Content-Type": "application/json" }),
    body: JSON.stringify(feedbackBody()) });
  const data = res.ok ? await res.json() : {};
  props.turn.feedback = `${t("sentToAnalyst")} #${data.ticket_id ?? "?"}`;
}
</script>

<style scoped>
.turn { margin-bottom: 36px; }
.user-row { display: flex; justify-content: flex-end; margin-bottom: 14px; }
.user-bubble { background: var(--surface-2); border: 1px solid var(--border); color: var(--text); padding: 10px 16px; border-radius: 18px; max-width: 78%;
  white-space: pre-wrap; line-height: 1.55; font-size: 15px; }
.edited-tag { margin-left: 8px; font-size: 11px; background: var(--accent-soft); color: var(--accent-text); border-radius: 4px; padding: 1px 6px; }
.assistant { display: flex; flex-direction: column; gap: 12px; font-size: 14.5px; }
svg { width: 15px; height: 15px; fill: none; stroke: currentColor; stroke-width: 1.8; stroke-linecap: round; stroke-linejoin: round; }

.status-line { display: flex; align-items: center; gap: 10px; flex-wrap: wrap; font-size: 13px; color: var(--muted); }
.status { display: inline-flex; align-items: center; gap: 8px; border: 0; background: none; padding: 0; cursor: pointer; color: var(--text-2); font-size: 13px; }
.status:disabled { cursor: default; }
.status .chev { transition: transform .2s; color: var(--muted); }
.status.open .chev { transform: rotate(90deg); }
.meta { font-size: 12px; }
.shimmer { background: linear-gradient(90deg, var(--muted) 0%, var(--muted) 40%, var(--text) 50%, var(--muted) 60%, var(--muted) 100%);
  background-size: 250% 100%; -webkit-background-clip: text; background-clip: text; color: transparent; animation: shimmer 1.8s linear infinite; }
@keyframes shimmer { from { background-position: 100% 0; } to { background-position: -150% 0; } }
.steps { list-style: none; margin: -4px 0 0; padding: 10px 12px; display: flex; flex-direction: column; gap: 5px;
  font-size: 12.5px; color: var(--text-2); background: var(--surface); border: 1px solid var(--border); border-radius: 10px; }
.steps li { display: flex; align-items: baseline; gap: 7px; flex-wrap: wrap; }
.note { font-size: 11.5px; color: var(--muted); background: var(--surface-2); padding: 1px 6px; border-radius: 4px; max-width: 100%; overflow-wrap: anywhere; }
.dot { width: 7px; height: 7px; border-radius: 50%; display: inline-block; background: var(--border-strong); flex: none; }
.dot.running { background: var(--warn); animation: pulse 1s infinite; }
.dot.success { background: var(--ok); }
.dot.error { background: var(--bad); }
@keyframes pulse { 50% { opacity: .35; } }
.conf { font-size: 11.5px; border-radius: 999px; padding: 1px 9px; }
.conf.high { background: var(--ok-soft); color: var(--ok); }
.conf.medium { background: var(--warn-soft); color: var(--warn); }
.conf.low { background: var(--bad-soft); color: var(--bad); }

.message { line-height: 1.7; white-space: pre-wrap; }
.message.clarify { border-left: 3px solid var(--warn); padding-left: 12px; }
.abstain { background: var(--bad-soft); border-radius: 12px; padding: 12px 14px; font-size: 13.5px; line-height: 1.6; }
.abstain-title { font-weight: 650; color: var(--bad); margin-bottom: 4px; }
.abstain ul { margin: 6px 0; padding-left: 18px; color: var(--text-2); font-size: 12.5px; }
.cands { display: flex; flex-direction: column; gap: 6px; margin-top: 6px; }
.cand { text-align: left; border: 1px solid var(--border); background: var(--surface); border-radius: 8px; padding: 8px 10px; cursor: pointer; font-size: 12.5px; }
.cand:hover { border-color: var(--accent); }
.cand-tag { font-size: 11px; background: var(--accent-soft); color: var(--accent-text); border-radius: 4px; padding: 1px 6px; margin-right: 8px; }
.confirm { font-size: 12.5px; color: var(--warn); background: var(--warn-soft); border-radius: 8px; padding: 7px 10px; display: flex; gap: 8px; flex-wrap: wrap; }

.answer { line-height: 1.75; }
.md :deep(p) { margin: 0 0 .6em; }
.md :deep(p:last-child) { margin-bottom: 0; }
.md :deep(ul), .md :deep(ol) { margin: .3em 0 .6em; padding-left: 1.4em; }
.md :deep(strong) { color: var(--text); font-weight: 650; }
.md :deep(code) { background: var(--surface-2); padding: 1px 5px; border-radius: 4px; font-size: .9em; }
.md :deep(table) { border-collapse: collapse; margin: .5em 0; }
.md :deep(th), .md :deep(td) { border: 1px solid var(--border); padding: 4px 10px; }
.answer :deep(.cursor) { display: inline-block; width: 8px; height: 1.05em; margin-left: 3px; vertical-align: -2px;
  border-radius: 2px; background: var(--accent); animation: blink 1s steps(2) infinite; }
@keyframes blink { 50% { opacity: 0; } }

.interp { font-size: 12.5px; color: var(--text-2); display: flex; gap: 8px; align-items: baseline; flex-wrap: wrap; }
.interp-label { background: var(--ok-soft); color: var(--ok); border-radius: 4px; padding: 1px 6px; font-size: 11.5px; flex: none; }
.interp-text { flex: 1; min-width: 200px; }

.card { background: var(--surface); border: 1px solid var(--border); border-radius: 14px; padding: 12px 14px;
  backdrop-filter: blur(14px); -webkit-backdrop-filter: blur(14px); box-shadow: inset 0 1px 0 rgba(255, 255, 255, .04); }
.card-head { display: flex; align-items: center; gap: 12px; margin-bottom: 10px; font-size: 12px; }
.card-head .csv { margin-left: auto; font-size: 12px; }
.tabs { display: flex; background: var(--surface-2); border-radius: 8px; padding: 2px; }
.tabs button { border: 0; background: none; padding: 3px 12px; font-size: 12px; cursor: pointer; border-radius: 6px; color: var(--muted); }
.tabs button.on { background: var(--hover); color: var(--text); }
.table-wrap { overflow: auto; max-height: 420px; }
table { border-collapse: collapse; width: 100%; font-size: 13px; }
th { position: sticky; top: 0; background: var(--surface-2); text-align: left; font-weight: 600; color: var(--text-2); }
th, td { padding: 7px 10px; border-bottom: 1px solid var(--border); white-space: nowrap; }
td.num { text-align: right; font-variant-numeric: tabular-nums; }
.anomalies { list-style: none; padding: 0; margin: 8px 0 0; font-size: 12.5px; color: var(--warn); }
.warn-dot { display: inline-block; width: 7px; height: 7px; border-radius: 50%; background: var(--bad); margin-right: 6px; }
.privacy { font-size: 12.5px; color: var(--warn); background: var(--warn-soft); border-radius: 8px; padding: 7px 10px; }

.sql-block { font-size: 12.5px; }
.sql-head { display: flex; align-items: center; gap: 10px; }
.badge { font-size: 11px; padding: 1px 8px; border-radius: 999px; background: var(--warn-soft); color: var(--warn); }
.badge.semantic { background: var(--ok-soft); color: var(--ok); }
pre { background: var(--code-bg); color: var(--code-text); padding: 12px 14px; border-radius: 10px; overflow: auto;
  margin: 8px 0 0; font-size: 12.5px; line-height: 1.55; border: 1px solid var(--border); }

.followups { display: flex; flex-wrap: wrap; gap: 8px; align-items: center; margin-top: 2px; }
.fu-label { font-size: 12px; color: var(--muted); }
.fu { display: inline-flex; align-items: center; gap: 6px; border: 1px solid var(--border); background: transparent;
  border-radius: 999px; padding: 5px 12px; font-size: 13px; cursor: pointer; color: var(--text-2); }
.fu svg { width: 13px; height: 13px; color: var(--accent-text); }
.fu:hover:not(:disabled) { border-color: var(--accent); color: var(--text); background: var(--accent-soft); }
.fu:disabled { opacity: .5; cursor: default; }
.feedback { display: flex; gap: 6px; align-items: center; flex-wrap: wrap; font-size: 12.5px; }
.fb { border: 0; background: none; color: var(--muted); border-radius: 6px; width: 28px; height: 28px; display: grid; place-items: center; cursor: pointer; }
.fb:hover { background: var(--hover); color: var(--text); }
.fb-box { display: flex; gap: 6px; width: 100%; }
.fb-box input { flex: 1; }
</style>
