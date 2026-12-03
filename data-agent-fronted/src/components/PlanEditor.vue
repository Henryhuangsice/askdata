<template>
  <div class="editor">
    <!-- 指标 / Metrics -->
    <div class="row">
      <div class="label">{{ t("metricsLabel") }}</div>
      <div class="chips">
        <span v-for="(m, i) in draft.metrics" :key="m" class="chip">
          {{ metricLabel(m) }}<button @click="draft.metrics.splice(i, 1)" :disabled="draft.metrics.length < 2">×</button>
        </span>
        <select class="add" @change="addTo(draft.metrics, $event)">
          <option value="">+ {{ t("add") }}</option>
          <option v-for="m in catalog.metrics" :key="m.name" :value="m.name" :disabled="draft.metrics.includes(m.name)">
            {{ pick(m.label) }}
          </option>
        </select>
      </div>
    </div>

    <!-- 维度 / Dimensions -->
    <div class="row">
      <div class="label">{{ t("dimensionsLabel") }}</div>
      <div class="chips">
        <span v-for="(d, i) in draft.dimensions" :key="d" class="chip">
          {{ fieldLabel(d) }}<button @click="draft.dimensions.splice(i, 1)">×</button>
        </span>
        <select class="add" @change="addTo(draft.dimensions, $event)">
          <option value="">+ {{ t("add") }}</option>
          <optgroup v-for="g in fieldGroups" :key="g.table" :label="g.label">
            <option v-for="f in g.fields" :key="f.field" :value="f.field" :disabled="draft.dimensions.includes(f.field)">
              {{ pick(f.label) }}
            </option>
          </optgroup>
        </select>
      </div>
    </div>

    <!-- 时间 / Time -->
    <div class="row">
      <div class="label">{{ t("timeLabel") }}</div>
      <div class="chips">
        <input type="date" v-model="start" />
        <span class="muted">—</span>
        <input type="date" v-model="endInclusive" />
        <button class="link" @click="start = ''; endInclusive = ''">{{ t("clear") }}</button>
        <select v-model="draft.time_grain">
          <option :value="null">{{ t("noGrain") }}</option>
          <option v-for="g in catalog.grains" :key="g.name" :value="g.name">{{ pick(g.label) }}</option>
        </select>
      </div>
    </div>

    <!-- 筛选 / Filters -->
    <div class="row">
      <div class="label">{{ t("filtersLabel") }}</div>
      <div class="filters">
        <div v-for="(f, i) in draft.filters" :key="i" class="filter">
          <select v-model="f.field">
            <optgroup v-for="g in fieldGroups" :key="g.table" :label="g.label">
              <option v-for="x in g.fields" :key="x.field" :value="x.field">{{ pick(x.label) }}</option>
            </optgroup>
          </select>
          <select v-model="f.op">
            <option v-for="op in OPS" :key="op" :value="op">{{ op }}</option>
          </select>
          <input v-if="!['is_null', 'not_null'].includes(f.op)" v-model="f.text" :list="'vals-' + uid + '-' + i"
                 :placeholder="['in', 'not_in', 'between'].includes(f.op) ? 'a, b' : ''" />
          <datalist :id="'vals-' + uid + '-' + i">
            <option v-for="v in valuesOf(f.field)" :key="v" :value="v" />
          </datalist>
          <button class="link" @click="draft.filters.splice(i, 1)">×</button>
        </div>
        <button class="link" @click="addFilter">+ {{ t("addFilter") }}</button>
      </div>
    </div>

    <!-- 派生分析 / Derived analytics -->
    <div class="row">
      <div class="label">{{ t("deriveLabel") }}</div>
      <div class="chips">
        <select v-model="draft.comparison">
          <option :value="null">{{ t("noComparison") }}</option>
          <option value="yoy">{{ t("yoy") }}</option>
          <option value="pop">{{ t("pop") }}</option>
        </select>
        <label class="check"><input type="checkbox" v-model="draft.share" /> {{ t("shareOfTotal") }}</label>
      </div>
    </div>

    <!-- 排序 / Order & limit -->
    <div class="row">
      <div class="label">{{ t("orderLabel") }}</div>
      <div class="chips">
        <select v-model="orderField">
          <option value="">{{ t("defaultOrder") }}</option>
          <option v-for="m in draft.metrics" :key="m" :value="m">{{ metricLabel(m) }}</option>
          <option v-if="draft.time_grain" value="time">{{ t("timeLabel") }}</option>
        </select>
        <select v-model="orderDir" :disabled="!orderField">
          <option value="desc">{{ t("desc") }}</option>
          <option value="asc">{{ t("asc") }}</option>
        </select>
        <span class="muted">{{ t("limitLabel") }}</span>
        <input type="number" min="1" max="10000" v-model.number="draft.limit" class="num" />
      </div>
    </div>

    <div class="actions">
      <button class="primary" @click="apply">{{ t("apply") }}</button>
      <button class="ghost" @click="$emit('cancel')">{{ t("cancel") }}</button>
    </div>
  </div>
</template>

<script setup>
import { computed, reactive, ref } from "vue";
import { pick, t } from "../i18n.js";

const props = defineProps({ plan: Object, catalog: Object });
const emit = defineEmits(["apply", "cancel"]);
const OPS = ["=", "!=", ">", ">=", "<", "<=", "in", "not_in", "contains", "between", "is_null", "not_null"];
const uid = Math.random().toString(36).slice(2, 7);

const p = JSON.parse(JSON.stringify(props.plan || {}));
const draft = reactive({
  ...p,
  metrics: p.metrics || [],
  dimensions: p.dimensions || [],
  time_grain: p.time_grain || null,
  comparison: p.comparison || null,
  share: !!p.share,
  filters: (p.filters || []).map((f) => ({ ...f, text: Array.isArray(f.value) ? f.value.join(", ") : f.value ?? "" })),
  limit: p.limit || null,
});
const start = ref(p.time_range?.start || "");
const endInclusive = ref(p.time_range?.end ? shiftDay(p.time_range.end, -1) : "");
const orderField = ref(p.order_by?.[0]?.field || "");
const orderDir = ref(p.order_by?.[0]?.direction || "desc");

function shiftDay(iso, days) {
  const d = new Date(iso + "T00:00:00Z");
  d.setUTCDate(d.getUTCDate() + days);
  return d.toISOString().slice(0, 10);
}

const fieldMap = computed(() => Object.fromEntries(props.catalog.fields.map((f) => [f.field, f])));
const metricMap = computed(() => Object.fromEntries(props.catalog.metrics.map((m) => [m.name, m])));
const metricLabel = (m) => pick(metricMap.value[m]?.label) || m;
const fieldLabel = (f) => pick(fieldMap.value[f]?.label) || f;
const valuesOf = (f) => fieldMap.value[f]?.values || [];

// Only offer fields reachable (many-to-one) from the fact tables of the chosen metrics.
const fieldGroups = computed(() => {
  // With metrics from several fact tables (drill-across) only shared dimensions are valid: intersect.
  let tables = null;
  for (const m of draft.metrics) {
    const reach = new Set(props.catalog.reachable[metricMap.value[m]?.table] || []);
    tables = tables === null ? reach : new Set([...tables].filter((x) => reach.has(x)));
  }
  tables = tables || new Set();
  const groups = new Map();
  for (const f of props.catalog.fields) {
    if (tables.size && !tables.has(f.table)) continue;
    if (!groups.has(f.table)) groups.set(f.table, { table: f.table, label: pick(f.table_label), fields: [] });
    groups.get(f.table).fields.push(f);
  }
  return [...groups.values()];
});

function addTo(list, e) {
  if (e.target.value && !list.includes(e.target.value)) list.push(e.target.value);
  e.target.value = "";
}

function addFilter() {
  const first = fieldGroups.value[0]?.fields[0]?.field;
  draft.filters.push({ field: first, op: "=", text: "" });
}

function parseValue(f) {
  const raw = String(f.text ?? "").trim();
  const num = (x) => (x !== "" && !isNaN(Number(x)) && !/^0\d/.test(x) ? Number(x) : x);
  if (["in", "not_in", "between"].includes(f.op)) return raw.split(/[,，]/).map((x) => num(x.trim())).filter((x) => x !== "");
  if (["is_null", "not_null"].includes(f.op)) return null;
  return num(raw);
}

function apply() {
  const out = { ...draft };
  out.filters = draft.filters.filter((f) => f.field).map((f) => ({ field: f.field, op: f.op, value: parseValue(f) }));
  out.time_range = start.value || endInclusive.value
    ? { start: start.value || null, end: endInclusive.value ? shiftDay(endInclusive.value, 1) : null }
    : null;
  out.order_by = orderField.value ? [{ field: orderField.value, direction: orderDir.value }] : [];
  out.limit = draft.limit || null;
  emit("apply", out);
}
</script>

<style scoped>
.editor { background: var(--surface); border: 1px solid var(--border-strong); border-radius: 12px; padding: 12px 14px; display: flex; flex-direction: column; gap: 10px; font-size: 13px; }
.row { display: flex; gap: 10px; align-items: flex-start; }
.label { width: 64px; flex: none; color: var(--muted); padding-top: 4px; }
.chips { display: flex; flex-wrap: wrap; gap: 6px; align-items: center; }
.chip { background: var(--accent-soft); color: var(--accent-text); border-radius: 6px; padding: 3px 4px 3px 8px; display: inline-flex; align-items: center; gap: 2px; }
.chip button { border: 0; background: none; color: var(--accent-text); cursor: pointer; font-size: 14px; line-height: 1; }
.chip button:disabled { opacity: .3; cursor: default; }
select, input { font-size: 12.5px; padding: 4px 6px; }
.add { color: var(--accent-text); }
.num { width: 80px; }
.check { display: inline-flex; align-items: center; gap: 4px; color: var(--text-2); }
.filters { display: flex; flex-direction: column; gap: 6px; }
.filter { display: flex; gap: 6px; align-items: center; flex-wrap: wrap; }
.link { text-align: left; }
.actions { display: flex; gap: 8px; }
.primary { background: var(--accent); color: var(--on-accent); border: 0; border-radius: 8px; padding: 6px 14px; cursor: pointer; }
.ghost { border: 1px solid var(--border); background: transparent; border-radius: 8px; padding: 6px 12px; cursor: pointer; }
.ghost:hover { background: var(--hover); }
</style>
