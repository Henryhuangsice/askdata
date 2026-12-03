<template>
  <div class="composer-wrap" ref="root">
    <!-- 输入提示 / Type-ahead hints -->
    <div v-if="showHints" class="popup hints">
      <div class="popup-head">
        <span>{{ t("hintsTitle") }}</span><span class="muted">{{ t("hintsKeys") }}</span>
      </div>
      <button v-for="(h, i) in hints" :key="h.kind + h.text" class="hint-item" :class="{ on: i === active }"
              @mousedown.prevent="applyHint(h)" @mouseenter="active = i">
        <span class="kind" :class="h.kind">{{ t("kind_" + h.kind) }}</span>
        <span class="hint-text">{{ h.text }}</span>
        <span v-if="h.sub" class="hint-sub">{{ h.sub }}</span>
      </button>
    </div>

    <!-- 指标与维度字典 / Metric and dimension dictionary -->
    <div v-if="dictOpen" class="popup dict">
      <div class="popup-head"><span>{{ t("dictTitle") }}</span>
        <button class="x" @click="dictOpen = false">×</button></div>
      <div class="dict-sec">{{ t("metricsLabel") }}</div>
      <div class="dict-chips">
        <button v-for="m in catalog?.metrics || []" :key="m.name" class="dchip metric" :title="pick(descOf(m.name))"
                @click="insert(pick(m.label))">{{ pick(m.label) }}</button>
      </div>
      <div class="dict-sec">{{ t("dimensionsLabel") }}</div>
      <div class="dict-chips">
        <button v-for="f in dims" :key="f.field" class="dchip" :title="(f.values || []).slice(0, 8).join(' · ')"
                @click="insert(t('byPrefix') + pick(f.label))">{{ pick(f.label) }}</button>
      </div>
      <div class="dict-sec">{{ t("timeAndAnalysis") }}</div>
      <div class="dict-chips">
        <button v-for="w in timeWords" :key="w" class="dchip time" @click="insert(w)">{{ w }}</button>
      </div>
    </div>

    <div class="composer-box" :class="{ busy }">
      <!-- 回答未完成时绕边框流转的亮光 / A light that runs around the border while an answer is in progress -->
      <div class="glow" aria-hidden="true"></div>
      <div class="glow blur" aria-hidden="true"></div>
      <div class="inner">
        <textarea ref="ta" v-model="text" rows="1" :placeholder="placeholder" @input="onInput" @keydown="onKey"
                  @focus="focused = true" @blur="focused = false"
                  @compositionstart="composing = true" @compositionend="composing = false; onInput()"></textarea>
        <div class="toolbar">
          <button class="tool" :class="{ on: dictOpen }" :disabled="!catalog" @click="dictOpen = !dictOpen" :title="t('dictTitle')">
            <svg viewBox="0 0 24 24"><path d="M4 5.5A1.5 1.5 0 0 1 5.5 4H19v14H5.5A1.5 1.5 0 0 0 4 19.5zM4 19.5A1.5 1.5 0 0 0 5.5 21H19v-3" /><path d="M8 8h7M8 11.5h5" /></svg>
            {{ t("dictButton") }}
          </button>
          <span class="hint" :class="{ live: busy }">{{ busy ? stepText : t("enterHint") }}</span>
          <button v-if="busy" class="send stop" :title="t('stop')" @click="$emit('stop')">
            <svg viewBox="0 0 24 24"><rect x="7" y="7" width="10" height="10" rx="2" /></svg>
          </button>
          <button v-else class="send" :disabled="!text.trim()" :title="t('send')" @click="submit">
            <svg viewBox="0 0 24 24"><path d="M12 19V5M5.5 11.5 12 5l6.5 6.5" /></svg>
          </button>
        </div>
      </div>
    </div>
  </div>
</template>

<script setup>
import { computed, nextTick, onBeforeUnmount, onMounted, ref } from "vue";
import { pick, t, uiLang } from "../i18n.js";

const props = defineProps({ busy: Boolean, placeholder: String, stepText: String, catalog: Object, domain: Object });
const emit = defineEmits(["send", "stop"]);
const text = ref("");
const ta = ref(null);
const root = ref(null);
const composing = ref(false);
const focused = ref(false);
const dictOpen = ref(false);
const active = ref(-1);
const dismissed = ref(false);

const TIME_WORDS = {
  zh: ["本月", "上月", "今年", "去年", "近7天", "近30天", "第一季度", "按月", "按周", "同比", "环比", "占比", "前5名", "为什么"],
  en: ["this month", "last month", "this year", "last year", "last 7 days", "last 30 days", "Q1", "by month", "by week",
    "year over year", "month over month", "share", "top 5", "why"],
};
const timeWords = computed(() => TIME_WORDS[uiLang.value] || TIME_WORDS.en);
const dims = computed(() => (props.catalog?.fields || []).filter((f) => f.role === "dimension"));
const descOf = (name) => props.domain?.metrics?.find((m) => m.name === name)?.description;

// Everything a hint can complete to. 可补全的词条。
const terms = computed(() => {
  const out = [];
  const seen = new Set();
  const add = (kind, label, sub) => {
    for (const s of typeof label === "string" ? [label] : [label?.zh, label?.en]) {
      if (s && !seen.has(kind + s)) { seen.add(kind + s); out.push({ kind, text: s, sub }); }
    }
  };
  for (const m of props.catalog?.metrics || []) add("metric", m.label);
  for (const f of dims.value) {
    add("dimension", f.label, pick(f.table_label));
    for (const v of f.values || []) add("value", String(v), pick(f.label));
  }
  for (const w of [...TIME_WORDS.zh, ...TIME_WORDS.en]) add("time", w);
  return out;
});

// The longest tail of the text that starts a term, e.g. "华东的成交" → "成交" → 成交总额. 至少两个字符才提示。
const match = computed(() => {
  const s = text.value;
  if (!s || dismissed.value) return null;
  for (let k = Math.min(10, s.length); k >= 2; k--) {
    const tail = s.slice(-k);
    if (/^\s/.test(tail)) continue;
    const low = tail.toLowerCase();
    const found = terms.value.filter((x) => x.text.toLowerCase().startsWith(low) && x.text.toLowerCase() !== low);
    if (found.length) return { tail, items: found.slice(0, 6) };
  }
  return null;
});

const questionHints = computed(() => {
  const s = text.value.trim().toLowerCase();
  if (s.length < 2 || dismissed.value) return [];
  return (props.domain?.sample_questions || []).map(pick).filter((q) => q.toLowerCase().includes(s) && q.toLowerCase() !== s)
    .slice(0, 3).map((q) => ({ kind: "question", text: q, whole: true }));
});

const hints = computed(() => [...(match.value?.items || []), ...questionHints.value].slice(0, 8));
const showHints = computed(() => focused.value && !composing.value && !props.busy && hints.value.length > 0 && !dictOpen.value);

function autosize() {
  const el = ta.value;
  if (!el) return;
  el.style.height = "auto";
  el.style.height = Math.min(el.scrollHeight, 200) + "px";
  el.style.overflowY = el.scrollHeight > 200 ? "auto" : "hidden";
}

function onInput() {
  dismissed.value = false;
  active.value = -1;
  autosize();
}

function applyHint(h) {
  if (h.whole) text.value = h.text;
  else {
    const tail = match.value?.tail || "";
    text.value = text.value.slice(0, text.value.length - tail.length) + h.text;
  }
  active.value = -1;
  dismissed.value = true; // until the next keystroke
  nextTick(() => { autosize(); ta.value?.focus(); });
}

function insert(word) {
  const s = text.value;
  const cjk = /[一-鿿]$/.test(s) && /^[一-鿿]/.test(word);
  const sep = !s || /[\s，,、]$/.test(s) || cjk ? "" : " ";
  text.value = s + sep + word;
  dismissed.value = true;
  nextTick(() => { autosize(); ta.value?.focus(); });
}

function onKey(e) {
  if (composing.value || e.isComposing) return; // 中文输入法选词时的按键交给输入法
  if (showHints.value) {
    const n = hints.value.length;
    if (e.key === "ArrowDown") { e.preventDefault(); active.value = (active.value + 1) % n; return; }
    if (e.key === "ArrowUp") { e.preventDefault(); active.value = (active.value - 1 + n) % n; return; }
    if (e.key === "Tab") { e.preventDefault(); applyHint(hints.value[Math.max(0, active.value)]); return; }
    if (e.key === "Escape") { dismissed.value = true; return; }
    if (e.key === "Enter" && !e.shiftKey && active.value >= 0) { e.preventDefault(); applyHint(hints.value[active.value]); return; }
  }
  if (e.key === "Escape") dictOpen.value = false;
  if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); submit(); }
}

function submit() {
  const q = text.value.trim();
  if (!q || props.busy) return;
  emit("send", q);
  text.value = "";
  dictOpen.value = false;
  nextTick(autosize);
}

function onDoc(e) { if (dictOpen.value && root.value && !root.value.contains(e.target)) dictOpen.value = false; }
onMounted(() => document.addEventListener("mousedown", onDoc));
onBeforeUnmount(() => document.removeEventListener("mousedown", onDoc));

defineExpose({ focus: () => ta.value?.focus(), set: (v) => { text.value = v; nextTick(autosize); } });
</script>

<style scoped>
@property --glow-angle { syntax: "<angle>"; inherits: false; initial-value: 0deg; }

.composer-wrap { position: relative; }
.composer-box { position: relative; border-radius: 22px; }
.inner { position: relative; z-index: 1; background: var(--surface); border: 1px solid var(--border-strong);
  backdrop-filter: blur(18px) saturate(140%); -webkit-backdrop-filter: blur(18px) saturate(140%);
  border-radius: 22px; padding: 14px 14px 10px 18px; box-shadow: var(--shadow); transition: border-color .3s; }
.composer-box:focus-within .inner { border-color: color-mix(in srgb, var(--accent) 55%, transparent); box-shadow: var(--shadow), 0 0 0 3px var(--accent-soft); }
.busy .inner { border-color: color-mix(in srgb, var(--accent) 22%, var(--border)); }

/* The running light: a conic gradient whose angle animates, masked to a ring so only the border shows. */
.glow { position: absolute; inset: -2px; border-radius: 24px; padding: 2px; z-index: 2; pointer-events: none;
  opacity: 0; transition: opacity .4s;
  background: conic-gradient(from var(--glow-angle), transparent 0deg, transparent 140deg,
    color-mix(in srgb, var(--accent) 35%, transparent) 230deg, var(--accent) 320deg,
    color-mix(in srgb, var(--accent) 50%, #fff) 352deg, transparent 360deg);
  -webkit-mask: linear-gradient(#000 0 0) content-box, linear-gradient(#000 0 0);
  -webkit-mask-composite: xor; mask-composite: exclude; }
.glow.blur { z-index: 0; inset: -6px; border-radius: 28px; padding: 7px; filter: blur(14px); }
.busy .glow { opacity: 1; animation: run 2.4s linear infinite; }
.busy .glow.blur { opacity: 1; }
@keyframes run { to { --glow-angle: 360deg; } }

textarea { width: 100%; border: 0; outline: none; resize: none; background: transparent; font-size: 15px;
  line-height: 1.55; max-height: 200px; padding: 0; display: block; overflow-y: hidden; }
textarea::placeholder { color: var(--muted); }
.toolbar { display: flex; align-items: center; gap: 10px; margin-top: 10px; }
svg { width: 16px; height: 16px; fill: none; stroke: currentColor; stroke-width: 1.8; stroke-linecap: round; stroke-linejoin: round; }
.tool { display: inline-flex; align-items: center; gap: 6px; border: 1px solid var(--border); background: none; border-radius: 999px;
  padding: 5px 12px; font-size: 12.5px; color: var(--text-2); cursor: pointer; }
.tool:hover, .tool.on { background: var(--hover); color: var(--text); }
.tool:disabled { opacity: .4; cursor: default; }
.hint { flex: 1; text-align: right; font-size: 12px; color: var(--muted); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.send { width: 34px; height: 34px; border-radius: 50%; border: 0; display: grid; place-items: center; cursor: pointer;
  background: var(--accent); color: var(--on-accent); flex: none; transition: opacity .2s, filter .15s; }
.send:not(:disabled):hover { filter: brightness(1.1); }
.send svg { width: 18px; height: 18px; stroke-width: 2.2; }
.send:disabled { opacity: .3; cursor: default; }
.send.stop { background: var(--surface-2); color: var(--text); border: 1px solid var(--border-strong); }
.send.stop svg { fill: currentColor; stroke: none; width: 14px; height: 14px; }

.popup { position: absolute; left: 0; right: 0; bottom: calc(100% + 8px); z-index: 25; background: var(--surface-solid);
  border: 1px solid var(--border-strong); border-radius: 14px; box-shadow: var(--shadow); padding: 6px; }
.popup-head { display: flex; justify-content: space-between; align-items: center; font-size: 12px; color: var(--muted); padding: 4px 8px 6px; }
.hint-item { width: 100%; display: flex; align-items: center; gap: 10px; border: 0; background: none; text-align: left;
  padding: 7px 8px; border-radius: 8px; cursor: pointer; font-size: 13.5px; }
.hint-item.on, .hint-item:hover { background: var(--hover); }
.kind { font-size: 10.5px; border-radius: 4px; padding: 1px 6px; flex: none; min-width: 34px; text-align: center; }
.kind.metric { background: var(--accent-soft); color: var(--accent-text); }
.kind.dimension { background: var(--ok-soft); color: var(--ok); }
.kind.value { background: var(--surface-2); color: var(--text-2); }
.kind.time { background: var(--warn-soft); color: var(--warn); }
.kind.question { background: var(--surface-2); color: var(--muted); }
.hint-text { flex: 1; min-width: 0; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.hint-sub { font-size: 11.5px; color: var(--muted); }
.dict { max-height: 52vh; overflow-y: auto; padding: 6px 10px 12px; }
.x { border: 0; background: none; font-size: 18px; color: var(--muted); cursor: pointer; }
.dict-sec { font-size: 12px; color: var(--muted); margin: 10px 0 6px; }
.dict-chips { display: flex; flex-wrap: wrap; gap: 6px; }
.dchip { border: 1px solid var(--border); background: none; border-radius: 999px; padding: 4px 11px; font-size: 12.5px; cursor: pointer; color: var(--text-2); }
.dchip:hover { border-color: var(--accent); color: var(--text); }
.dchip.metric { background: var(--accent-soft); color: var(--accent-text); border-color: transparent; }
.dchip.time { color: var(--warn); }
@media (max-width: 520px) { .hint:not(.live) { visibility: hidden; } }
</style>
