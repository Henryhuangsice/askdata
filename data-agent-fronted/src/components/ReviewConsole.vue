<template>
  <div class="console">
    <div class="head">
      <h2>{{ isReviewer ? t("reviewQueue") : t("myTickets") }}</h2>
      <div class="filters" v-if="isReviewer">
        <button v-for="s in ['open', 'resolved', 'dismissed', '']" :key="s" :class="{ on: status === s }"
                @click="status = s; load()">{{ t("status_" + (s || "all")) }}</button>
      </div>
      <button class="ghost" @click="load">{{ t("refresh") }}</button>
    </div>
    <p v-if="!tickets.length" class="muted">{{ t("noTickets") }}</p>

    <div v-for="tk in tickets" :key="tk.id" class="ticket">
      <div class="row1">
        <span class="id">#{{ tk.id }}</span>
        <span class="badge" :class="tk.source">{{ t("src_" + tk.source) }}</span>
        <span class="badge st" :class="tk.status">{{ t("status_" + tk.status) }}</span>
        <span class="muted">{{ tk.domain }} · {{ tk.user }} · {{ tk.created_at }}</span>
        <span v-if="tk.confidence !== null && tk.confidence !== undefined" class="muted">· {{ t("confidence") }} {{ tk.confidence }}</span>
      </div>
      <div class="q">{{ tk.question }}</div>
      <div v-if="tk.comment" class="muted">💬 {{ tk.comment }}</div>
      <ul v-if="tk.reasons && tk.reasons.length" class="reasons">
        <li v-for="(r, i) in tk.reasons" :key="i">{{ pick(r) }}</li>
      </ul>
      <details v-if="tk.ai_sql" class="sql"><summary>{{ t("aiSql") }}</summary><pre>{{ tk.ai_sql }}</pre></details>

      <div v-if="tk.status !== 'open'" class="resolution">
        <div v-if="tk.resolution_note">✅ {{ tk.resolution_note }}</div>
        <div v-if="tk.promoted && tk.promoted.length" class="muted">{{ t("promotedTo") }}: {{ tk.promoted.join(", ") }}</div>
        <div class="muted">{{ tk.resolved_by }} · {{ tk.resolved_at }}</div>
      </div>

      <template v-if="isReviewer && tk.status === 'open'">
        <div v-if="!tk.editing" class="actions">
          <button class="primary" @click="startEdit(tk)">{{ t("resolve") }}</button>
          <button class="ghost" @click="dismiss(tk)">{{ t("dismiss") }}</button>
        </div>
        <div v-else class="resolve-box">
          <PlanEditor v-if="catalogs[tk.domain]" :plan="tk.draftPlan" :catalog="catalogs[tk.domain]"
                      @cancel="tk.editing = false" @apply="(p) => submit(tk, p)" />
          <div class="opts">
            <input v-model="tk.note" :placeholder="t('replyNote')" class="note" />
            <label><input type="checkbox" v-model="tk.toExamples" /> {{ t("toExamples") }}</label>
            <label><input type="checkbox" v-model="tk.toEval" /> {{ t("toEval") }}</label>
          </div>
          <div v-if="tk.error" class="error">{{ tk.error }}</div>
          <div class="muted small">{{ t("resolveHint") }}</div>
        </div>
      </template>
    </div>
  </div>
</template>

<script setup>
import { onMounted, reactive, ref } from "vue";
import PlanEditor from "./PlanEditor.vue";
import { pick, t } from "../i18n.js";

const props = defineProps({ headers: Function, isReviewer: Boolean });
const tickets = ref([]);
const status = ref("open");
const catalogs = reactive({});

async function load() {
  const qs = props.isReviewer ? `?status=${status.value}` : "";
  const res = await fetch(`/api/review/tickets${qs}`, { headers: props.headers() });
  tickets.value = res.ok ? (await res.json()).map((x) => reactive({ ...x, editing: false })) : [];
}

async function startEdit(tk) {
  if (!catalogs[tk.domain]) {
    const res = await fetch(`/api/domains/${tk.domain}/catalog`, { headers: props.headers() });
    if (res.ok) catalogs[tk.domain] = await res.json();
  }
  tk.draftPlan = tk.ai_plan && tk.ai_plan.metrics ? tk.ai_plan : { metrics: [catalogs[tk.domain]?.metrics[0]?.name] };
  tk.toExamples = true;
  tk.toEval = true;
  tk.note = "";
  tk.error = "";
  tk.editing = true;
}

async function submit(tk, plan) {
  const res = await fetch(`/api/review/tickets/${tk.id}/resolve`, {
    method: "POST", headers: props.headers({ "Content-Type": "application/json" }),
    body: JSON.stringify({ plan, note: tk.note, add_to_examples: tk.toExamples, add_to_eval: tk.toEval }),
  });
  if (!res.ok) {
    tk.error = (await res.json()).detail || `HTTP ${res.status}`;
    return;
  }
  await load();
}

async function dismiss(tk) {
  await fetch(`/api/review/tickets/${tk.id}/dismiss`, { method: "POST", headers: props.headers() });
  await load();
}

onMounted(load);
defineExpose({ load });
</script>

<style scoped>
.console { display: flex; flex-direction: column; gap: 12px; }
.head { display: flex; align-items: center; gap: 12px; flex-wrap: wrap; }
.head h2 { margin: 0; font-size: 22px; }
.filters { display: flex; background: var(--surface-2); border-radius: 8px; padding: 2px; }
.filters button { border: 0; background: none; padding: 4px 12px; font-size: 12.5px; cursor: pointer; border-radius: 6px; color: var(--muted); }
.filters button.on { background: var(--hover); color: var(--text); }
.ticket { background: var(--surface); border: 1px solid var(--border); border-radius: 14px; padding: 14px 16px; display: flex; flex-direction: column; gap: 8px; font-size: 13.5px; }
.row1 { display: flex; gap: 8px; align-items: center; flex-wrap: wrap; font-size: 12px; }
.id { font-weight: 650; }
.badge { font-size: 11px; padding: 2px 8px; border-radius: 999px; background: var(--surface-2); color: var(--text-2); }
.badge.auto_low_confidence { background: var(--bad-soft); color: var(--bad); }
.badge.user_feedback { background: var(--warn-soft); color: var(--warn); }
.badge.user_escalation { background: var(--accent-soft); color: var(--accent-text); }
.badge.st.resolved { background: var(--ok-soft); color: var(--ok); }
.q { font-size: 15px; font-weight: 550; }
.reasons { margin: 0; padding-left: 18px; color: var(--muted); font-size: 12.5px; }
.sql pre { background: var(--code-bg); color: var(--code-text); padding: 10px; border-radius: 8px; overflow: auto; font-size: 12px; }
.sql summary { cursor: pointer; color: var(--text-2); font-size: 12.5px; }
.resolution { background: var(--ok-soft); border-radius: 8px; padding: 8px 10px; }
.actions { display: flex; gap: 8px; }
.resolve-box { display: flex; flex-direction: column; gap: 8px; }
.opts { display: flex; gap: 12px; align-items: center; flex-wrap: wrap; font-size: 12.5px; }
.note { flex: 1; min-width: 220px; }
.primary { background: var(--accent); color: var(--on-accent); border: 0; border-radius: 8px; padding: 6px 14px; cursor: pointer; }
.ghost { border: 1px solid var(--border); background: transparent; border-radius: 8px; padding: 5px 12px; cursor: pointer; }
.ghost:hover { background: var(--hover); }
.error { color: var(--bad); font-size: 12.5px; }
.muted { color: var(--muted); }
.small { font-size: 12px; }
</style>
