<template>
  <div class="chat">
    <!-- 顶栏：数据域与身份 / Top bar: domain and persona -->
    <header class="topbar">
      <nav class="domains" role="tablist">
        <button v-for="d in state.domains" :key="d.name" class="dtab" :class="{ on: d.name === state.domainName }"
                role="tab" :aria-selected="d.name === state.domainName" :title="pick(d.description)" @click="changeDomain(d.name)">
          <svg viewBox="0 0 24 24" v-html="ICONS[d.name] || ICONS.default"></svg>
          <span class="dlabel">{{ pick(d.label) }}</span>
          <span v-if="!d.ready" class="dwarn">!</span>
        </button>
      </nav>
      <div class="top-right">
        <TopControls />
        <PersonaMenu @switched="onPersonaSwitched" />
      </div>
    </header>

    <div ref="scroller" class="scroller">
      <!-- 空白页：问候与建议 / Empty state: greeting and suggestions -->
      <section v-if="!conv || !conv.turns.length" class="hero">
        <BrandMark :size="76" variant="hero" class="hero-mark" />
        <span class="eyebrow"><i class="pulse"></i>{{ t("heroEyebrow") }}</span>
        <h1><span class="grad-text">{{ greeting }}</span></h1>
        <p class="sub">{{ t("heroSub") }}</p>
        <p v-if="!state.domains.length" class="warn">{{ t("noAccess") }}</p>
        <p v-if="domain" class="domain-desc">{{ pick(domain.description) }}</p>
        <p v-if="domain && !domain.ready" class="warn">{{ t("notReady") }}: {{ domain.error }}</p>
        <div v-if="domain" class="stats">
          <div class="stat"><b>{{ domain.metrics.length }}</b><span>{{ t("statMetrics") }}</span></div>
          <div class="stat"><b>{{ dimCount }}</b><span>{{ t("statDims") }}</span></div>
          <div class="stat"><b>{{ state.domains.length }}</b><span>{{ t("statDomains") }}</span></div>
          <div class="stat"><b class="ok">{{ t("on") }}</b><span>{{ t("statSecure") }}</span></div>
        </div>
        <div v-if="domain" class="cards-head"><span>{{ t("tryThese") }}</span></div>
        <div v-if="domain" class="cards">
          <button v-for="(q, i) in (domain.sample_questions || []).slice(0, 3)" :key="i" class="card-q" @click="ask(pick(q))">
            <span class="card-top">
              <span class="card-icon" v-html="KIND_ICONS[cardKind(pick(q))] || KIND_ICONS.card_ask"></span>
              <span class="card-idx">0{{ i + 1 }}</span>
            </span>
            <span class="card-title">{{ t(cardKind(pick(q))) }}</span>
            <span class="card-text">{{ pick(q) }}</span>
            <span class="card-go">→</span>
          </button>
        </div>
        <div v-if="domain" class="more">
          <button v-if="(domain.sample_questions || []).length > 3" class="link" @click="moreOpen = !moreOpen">
            {{ moreOpen ? t("less") : t("moreExamples") }}</button>
          <button class="link" @click="metricsOpen = !metricsOpen">{{ t("governedCount").replace("{n}", domain.metrics.length) }}</button>
        </div>
        <div v-if="moreOpen" class="chips">
          <button v-for="(q, i) in domain.sample_questions.slice(3)" :key="i" class="chip" @click="ask(pick(q))">{{ pick(q) }}</button>
        </div>
        <div v-if="metricsOpen" class="chips">
          <span v-for="m in domain.metrics" :key="m.name" class="metric" :title="pick(m.description)">{{ pick(m.label) }}</span>
        </div>
      </section>

      <div v-else class="thread">
        <TurnView v-for="(turn, ti) in conv.turns" :key="ti" :turn="turn" :catalog="catalog" :busy="state.busy"
                  :domain-name="conv.domain" :history="historyBefore" :is-last="ti === conv.turns.length - 1" @ask="ask" />
      </div>
    </div>

    <footer class="dock">
      <Composer ref="composer" :busy="state.busy" :catalog="catalog" :domain="domain"
                :placeholder="t('placeholder')" :step-text="liveStep" @send="ask" @stop="stop" />
      <p class="disclaimer">{{ t("disclaimer") }}</p>
    </footer>
  </div>
</template>

<script setup>
import { computed, nextTick, onMounted, ref, watch } from "vue";
import { useRoute, useRouter } from "vue-router";
import BrandMark from "../components/BrandMark.vue";
import Composer from "../components/Composer.vue";
import TopControls from "../components/TopControls.vue";
import PersonaMenu from "../components/PersonaMenu.vue";
import TurnView from "../components/TurnView.vue";
import { cardKind, pick, t } from "../i18n.js";
import { catalog, domain, getConversation, headers, newConversation, role, selectDomain, state, touch } from "../store.js";

const route = useRoute();
const router = useRouter();
const scroller = ref(null);
const composer = ref(null);
const conv = ref(null);
const moreOpen = ref(false);
const metricsOpen = ref(false);
let controller = null;

const greeting = computed(() => {
  const h = new Date().getHours();
  return t(h < 5 ? "evening" : h < 11 ? "morning" : h < 13 ? "noon" : h < 18 ? "afternoon" : "evening");
});

const liveTurn = computed(() => conv.value?.turns.find((x) => x.loading));
const liveStep = computed(() => {
  const s = liveTurn.value?.steps || [];
  for (let i = s.length - 1; i >= 0; i--) if (s[i].status === "running") return pick(s[i].label) + "…";
  return t("thinking");
});

// Bind the view to the conversation in the URL. 按网址加载会话。
watch(() => route.params.id, async (id) => {
  if (!id) {  // new chat: start the home page at the top, not at the old thread's scroll position
    conv.value = null;
    await nextTick();
    if (scroller.value) scroller.value.scrollTop = 0;
    return;
  }
  if (conv.value?.id === id) return;
  const c = getConversation(id);
  if (!c) { router.replace("/"); return; }
  conv.value = c;
  if (c.domain && c.domain !== state.domainName) await selectDomain(c.domain);
  await scrollDown(true, "auto");
}, { immediate: true });

onMounted(() => composer.value?.focus());

const dimCount = computed(() => (catalog.value?.fields || []).filter((f) => f.role === "dimension").length || "—");

// Suggestion card icons by question kind (keys from cardKind). 卡片图标按问题类型。
const KIND_ICONS = {
  card_trend: '<svg viewBox="0 0 24 24"><path d="M3 17l5.5-5.5 4 4L21 7"/><path d="M15 7h6v6"/></svg>',
  card_rank: '<svg viewBox="0 0 24 24"><path d="M4 20V10M10 20V4M16 20v-7M22 20H2"/></svg>',
  card_share: '<svg viewBox="0 0 24 24"><path d="M12 3a9 9 0 1 0 9 9h-9Z"/><path d="M15 3.5A9 9 0 0 1 20.5 9H15Z"/></svg>',
  card_compare: '<svg viewBox="0 0 24 24"><path d="M7 4v16M17 4v16M3 8l4-4 4 4M13 16l4 4 4-4"/></svg>',
  card_why: '<svg viewBox="0 0 24 24"><circle cx="12" cy="12" r="9"/><path d="M9.5 9.5a2.5 2.5 0 1 1 3.5 2.3c-.6.3-1 .9-1 1.6v.6M12 17.3v.2"/></svg>',
  card_ask: '<svg viewBox="0 0 24 24"><circle cx="11" cy="11" r="6.5"/><path d="m20 20-4.2-4.2"/></svg>',
};

const ICONS = {
  ecommerce: '<path d="M3 4h2l2.2 10.2a1.5 1.5 0 0 0 1.5 1.2h8.6a1.5 1.5 0 0 0 1.5-1.1L21 8H6"/><circle cx="9.5" cy="19.5" r="1.3"/><circle cx="17" cy="19.5" r="1.3"/>',
  medical: '<rect x="3.5" y="3.5" width="17" height="17" rx="4"/><path d="M12 8v8M8 12h8"/>',
  finance: '<path d="M3 9.5 12 4l9 5.5M5 10v8M9.5 10v8M14.5 10v8M19 10v8M3 20.5h18"/>',
  default: '<ellipse cx="12" cy="6" rx="7" ry="2.8"/><path d="M5 6v12c0 1.5 3.1 2.8 7 2.8s7-1.3 7-2.8V6"/>',
};

async function changeDomain(name) {
  if (state.busy) return;
  await selectDomain(name);
  if (conv.value && conv.value.turns.length && conv.value.domain !== name) router.push("/");
}

// A different persona may not see this conversation's domain: start over on what it can see.
function onPersonaSwitched() {
  if (conv.value && conv.value.domain !== state.domainName) router.push("/");
}

function nearBottom() {
  const el = scroller.value;
  return !el || el.scrollHeight - el.scrollTop - el.clientHeight < 160;
}

// Follow the stream only while the reader is at the bottom; never pull them away while they read above.
async function scrollDown(force = false, behavior = "smooth") {
  const follow = force || nearBottom();
  await nextTick();
  if (follow) scroller.value?.scrollTo({ top: scroller.value.scrollHeight, behavior: force ? behavior : "auto" });
}

// History sent with a question: the turns before it in this conversation.
function historyBefore(upto = null) {
  const turns = conv.value?.turns || [];
  const end = upto ? turns.indexOf(upto) : turns.length;
  const out = [];
  for (const tr of turns.slice(0, end < 0 ? turns.length : end).slice(-6)) {
    if (!tr.question || tr.loading) continue;
    out.push({ role: "user", content: tr.question });
    const parts = [tr.answer || tr.message || ""];
    const plan = tr.planQuery || tr.plan;
    if (plan) parts.push(`[plan] ${JSON.stringify(plan)}`);
    out.push({ role: "assistant", content: parts.filter(Boolean).join("\n").slice(0, 1200) || "(table result)" });
  }
  return out;
}

function stop() {
  controller?.abort();
}

// plan: a semantic query executed directly without LLM planning (an edited interpretation or a suggested follow-up).
// suggested: the plan came from a follow-up chip, not from the user editing it.
async function ask(text, plan = null, suggested = false) {
  const q = (text || "").trim();
  if (!q || state.busy || !state.domainName) return;
  if (!conv.value) {
    conv.value = newConversation(state.domainName);
    router.replace(`/c/${conv.value.id}`);
  }
  const c = conv.value;
  if (!c.title) c.title = q.slice(0, 40);
  state.busy = true;
  const history = historyBefore();
  c.turns.push({ question: q, steps: [], loading: true, view: "chart", showSql: false, edited: !!plan && !suggested });
  const turn = c.turns[c.turns.length - 1];
  touch(c);
  await scrollDown(true);

  controller = new AbortController();
  try {
    const attrs = {};
    for (const a of role.value?.attributes || []) if (state.attributes[a]) attrs[a] = state.attributes[a];
    const res = await fetch("/api/query", {
      method: "POST",
      signal: controller.signal,
      headers: headers({ "Content-Type": "application/json" }),
      body: JSON.stringify({ query: q, domain: c.domain, role: state.roleName, attributes: attrs, history,
        ...(plan ? { plan } : {}) }),
    });
    if (!res.ok || !res.body) throw new Error(`${t("requestFailed")} (${res.status})`);
    const reader = res.body.getReader();
    const decoder = new TextDecoder("utf-8");
    let buffer = "";
    for (;;) {
      const { value, done } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true });
      const chunks = buffer.split("\n\n");
      buffer = chunks.pop();
      for (const chunk of chunks) {
        const line = chunk.trim();
        if (!line.startsWith("data:")) continue;
        let ev;
        try { ev = JSON.parse(line.slice(5).trim()); } catch { continue; }
        handle(turn, ev);
      }
      await scrollDown();
    }
  } catch (e) {
    if (e?.name === "AbortError") {
      turn.message = t("stopped");
      turn.messageKind = "stopped";
    } else {
      turn.error = { message: { zh: t("requestFailed"), en: t("requestFailed") }, detail: e?.message };
      turn.failed = true;
    }
  } finally {
    turn.loading = false;
    turn.answering = false;
    state.busy = false;
    controller = null;
    for (const s of turn.steps) if (s.status === "running") s.status = turn.failed ? "error" : "success";
    touch(c);
    await scrollDown();
  }
}

function handle(turn, ev) {
  switch (ev.type) {
    case "progress": {
      if (ev.step === "answer") turn.answering = ev.status === "running";
      const key = ev.step + (ev.attempt ? `#${ev.attempt}` : "");
      let s = turn.steps.find((x) => x.key === key);
      if (!s) { s = { key, step: ev.step, label: ev.label, attempt: ev.attempt }; turn.steps.push(s); }
      s.status = ev.status;
      if (ev.detail) s.detail = ev.detail;
      if (ev.step === "plan" && ev.detail?.mode === "semantic") turn.plan = ev.detail.query;
      break;
    }
    case "plan": turn.planQuery = ev.query; turn.explanation = ev.explanation; break;
    case "start": turn.requestId = ev.request_id; break;
    case "confidence": turn.confidence = ev; break;
    case "abstain": turn.abstain = ev; break;
    case "insights": turn.anomalies = ev.anomalies; break;
    case "message": turn.message = ev.content; turn.messageKind = ev.kind; break;
    case "sql": turn.sql = ev.sql; turn.sqlSource = ev.source; break;
    case "result": turn.result = { columns: ev.columns, rows: ev.rows }; break;
    case "chart": turn.chart = ev.spec; turn.view = ev.spec.type === "table" ? "table" : "chart"; break;
    case "answer_delta": turn.answer = (turn.answer || "") + ev.delta; turn.answering = true; break;
    case "answer": turn.answer = ev.content; turn.answering = false; break;
    case "error": turn.error = ev; turn.failed = true; break;
    case "privacy": turn.privacy = ev; break;
    case "done": turn.elapsed = ev.elapsed_ms; turn.usage = ev; break;
  }
}
</script>

<style scoped>
.chat { height: 100%; display: flex; flex-direction: column; }
.topbar { display: flex; align-items: center; justify-content: space-between; gap: 12px; padding: 10px 20px 10px 24px;
  border-bottom: 1px solid var(--border); background: color-mix(in srgb, var(--bg) 55%, transparent);
  backdrop-filter: blur(16px) saturate(140%); -webkit-backdrop-filter: blur(16px) saturate(140%); position: relative; z-index: 5; }
.top-right { display: flex; align-items: center; gap: 10px; }
.domains { display: flex; gap: 4px; background: var(--surface); border: 1px solid var(--border); border-radius: 12px; padding: 3px;
  overflow-x: auto; }
.dtab { position: relative; display: inline-flex; align-items: center; gap: 7px; border: 0; background: none; padding: 6px 14px; border-radius: 9px;
  font-size: 13.5px; color: var(--muted); cursor: pointer; white-space: nowrap; transition: color .15s, background .15s; }
.dtab svg { width: 16px; height: 16px; fill: none; stroke: currentColor; stroke-width: 1.7; stroke-linecap: round; stroke-linejoin: round; }
.dtab:hover { color: var(--text); }
.dtab.on { background: var(--accent-soft); color: var(--text); box-shadow: inset 0 0 0 1px color-mix(in srgb, var(--accent) 35%, transparent); }
.dtab.on svg { color: var(--accent-text); }
.dwarn { font-size: 10px; background: var(--warn-soft); color: var(--warn); border-radius: 50%; width: 15px; height: 15px; display: grid; place-items: center; }
.domain-desc { margin: 12px 0 0; color: var(--text-2); font-size: 13px; max-width: 560px; }
.scroller { flex: 1; overflow-y: auto; }
.thread { max-width: 820px; margin: 0 auto; padding: 40px 24px 24px; }

.hero { min-height: 100%; max-width: 860px; margin: 0 auto; padding: 48px 24px 24px; display: flex; flex-direction: column;
  align-items: center; justify-content: center; text-align: center; }
.hero-mark { margin-bottom: 30px; }
.eyebrow { display: inline-flex; align-items: center; gap: 8px; font-family: var(--mono); font-size: 11.5px; letter-spacing: .06em;
  color: var(--accent-text); border: 1px solid color-mix(in srgb, var(--accent) 30%, transparent); background: var(--accent-soft);
  padding: 5px 12px; border-radius: 999px; }
.pulse { width: 6px; height: 6px; border-radius: 50%; background: var(--accent-3); 
  animation: blink 2.6s ease-in-out infinite; }
@keyframes blink { 50% { opacity: .3; } }
.hero h1 { margin: 16px 0 8px; font-size: 40px; font-weight: 750; letter-spacing: .01em; line-height: 1.15; }
.grad-text { background: var(--grad-text); -webkit-background-clip: text; background-clip: text; color: transparent; }
.sub { margin: 0; color: var(--text-2); font-size: 16px; }
.warn { color: var(--warn); background: var(--warn-soft); padding: 8px 12px; border-radius: 8px; font-size: 13px; margin-top: 16px; }

.stats { display: grid; grid-template-columns: repeat(4, 1fr); width: 100%; max-width: 640px; margin-top: 28px;
  border: 1px solid var(--border); border-radius: 14px; background: var(--surface); overflow: hidden;
  backdrop-filter: blur(14px); -webkit-backdrop-filter: blur(14px); }
.stat { display: flex; flex-direction: column; gap: 3px; padding: 12px 8px; }
.stat + .stat { border-left: 1px solid var(--border); }
.stat b { font-family: var(--mono); font-size: 20px; font-weight: 650; background: var(--grad-text); -webkit-background-clip: text;
  background-clip: text; color: transparent; }
.stat b.ok { background: none; color: var(--ok); font-size: 15px; line-height: 27px; }
.stat span { font-size: 11.5px; color: var(--muted); }

.cards-head { width: 100%; display: flex; align-items: center; gap: 12px; margin-top: 34px; font-family: var(--mono); font-size: 11px;
  letter-spacing: .12em; text-transform: uppercase; color: var(--muted); }
.cards-head::before, .cards-head::after { content: ""; flex: 1; height: 1px; background: linear-gradient(90deg, transparent, var(--border-strong)); }
.cards-head::after { background: linear-gradient(90deg, var(--border-strong), transparent); }
.cards { display: grid; grid-template-columns: repeat(3, 1fr); gap: 12px; width: 100%; margin-top: 14px; }
.card-q { position: relative; text-align: left; border: 1px solid var(--border); background: var(--surface); border-radius: 16px;
  padding: 16px 16px 14px; cursor: pointer; display: flex; flex-direction: column; gap: 8px; overflow: hidden;
  backdrop-filter: blur(14px); -webkit-backdrop-filter: blur(14px); transition: transform .2s, box-shadow .2s, border-color .2s; }
.card-q::before { content: ""; position: absolute; inset: 0; border-radius: inherit; padding: 1px; background: var(--grad); opacity: 0;
  -webkit-mask: linear-gradient(#000 0 0) content-box, linear-gradient(#000 0 0); -webkit-mask-composite: xor; mask-composite: exclude;
  transition: opacity .2s; pointer-events: none; }
.card-q::after { content: ""; position: absolute; width: 140px; height: 140px; right: -50px; top: -60px; border-radius: 50%;
  background: radial-gradient(var(--aurora-2), transparent 70%); opacity: 0; transition: opacity .25s; pointer-events: none; }
.card-q:hover { background: var(--surface-solid); border-color: transparent; }
.card-q:hover::before { opacity: .7; }
.card-top { display: flex; align-items: center; justify-content: space-between; }
.card-icon { width: 32px; height: 32px; border-radius: 9px; display: grid; place-items: center; color: var(--accent-text);
  background: var(--accent-soft); border: 1px solid color-mix(in srgb, var(--accent) 22%, transparent); }
.card-icon :deep(svg) { width: 17px; height: 17px; fill: none; stroke: currentColor; stroke-width: 1.8; stroke-linecap: round; stroke-linejoin: round; }
.card-idx { font-family: var(--mono); font-size: 11px; color: var(--muted); letter-spacing: .08em; }
.card-title { font-size: 14px; font-weight: 650; margin-top: 4px; }
.card-text { font-size: 13px; color: var(--text-2); line-height: 1.55; padding-right: 14px; }
.card-go { position: absolute; right: 14px; bottom: 12px; color: var(--accent-text); opacity: 0; transform: translateX(-6px);
  transition: opacity .2s, transform .2s; }
.card-q:hover .card-go { opacity: 1; transform: none; }
.more { display: flex; gap: 18px; margin-top: 16px; }
.chips { display: flex; flex-wrap: wrap; gap: 8px; justify-content: center; margin-top: 12px; }
.chip { border: 1px solid var(--border); background: var(--surface); border-radius: 999px; padding: 6px 13px; cursor: pointer; font-size: 13px; color: var(--text-2); }
.chip:hover { border-color: var(--accent); color: var(--text); }
.metric { background: var(--accent-soft); color: var(--accent-text); border-radius: 6px; padding: 3px 8px; font-size: 12px; cursor: help; }

.dock { padding: 8px 24px 10px; }
.dock > * { max-width: 820px; margin-left: auto; margin-right: auto; }
.disclaimer { text-align: center; font-size: 11.5px; color: var(--muted); margin-top: 8px; margin-bottom: 0; }

@media (max-width: 720px) {
  .cards { grid-template-columns: 1fr; }
  .hero h1 { font-size: 28px; }
  .stats { grid-template-columns: repeat(2, 1fr); }
  .stat:nth-child(3) { border-left: 0; }
  .stat:nth-child(n+3) { border-top: 1px solid var(--border); }
  .top-right { gap: 6px; }
  .thread, .hero { padding: 56px 14px 16px; }
  .dock { padding: 6px 12px 8px; }
  .topbar { padding: 8px 10px 8px 56px; flex-wrap: wrap; row-gap: 8px; }
  .top-right { margin-left: auto; }
  .domains { order: 2; flex: 1 1 100%; margin-left: -46px; }
  .dtab span:not(.dwarn) { display: none; }
  .dtab.on span { display: inline; }
}
</style>
