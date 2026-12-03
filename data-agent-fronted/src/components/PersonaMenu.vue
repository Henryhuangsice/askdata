<template>
  <div class="persona" ref="root">
    <button class="trigger" @click="open = !open" :title="t('switchPersona')">
      <span class="avatar">{{ initial }}</span>
      <span class="who">
        <span class="name">{{ userName || t("guest") }}</span>
        <span class="role">{{ role ? pick(role.label) : "—" }}</span>
      </span>
      <span v-for="(v, k) in scope" :key="k" class="scope">{{ attrLabel(k) }}: {{ v }}</span>
      <svg viewBox="0 0 24 24"><path d="m7 10 5 5 5-5" /></svg>
    </button>

    <div v-if="open" class="menu">
      <!-- 演示身份 / Demo personas -->
      <template v-if="state.auth.mode === 'demo'">
        <div class="menu-title">{{ t("switchPersona") }}</div>
        <button v-for="u in state.auth.demoUsers" :key="u.username" class="item"
                :class="{ on: u.username === state.auth.user }" @click="choose(u.username)">
          <span class="avatar sm">{{ (pick(u.name) || u.username).slice(0, 1) }}</span>
          <span class="item-body">
            <span class="item-name">{{ pick(u.name) || u.username }}
              <span v-if="u.reviewer" class="tag">{{ t("reviewerTag") }}</span></span>
            <span v-for="a in u.access || []" :key="a.domain" class="item-line">
              {{ pick(a.domain_label) }} · {{ pick(a.role_label) || a.role }}<template
                v-for="(v, k) in a.attributes" :key="k"> · {{ attrLabel(k) }}={{ v }}</template>
            </span>
          </span>
          <svg v-if="u.username === state.auth.user" class="check" viewBox="0 0 24 24"><path d="m5 12 5 5 9-10" /></svg>
        </button>
        <p class="foot">{{ t("personaHint") }}</p>
      </template>

      <!-- 无登录 / JWT：直接选角色与属性 / No auth or JWT: pick the role and attributes directly -->
      <template v-else>
        <label v-if="state.auth.mode === 'jwt'" class="field">
          <span>Token</span>
          <input type="password" v-model="state.auth.token" @change="saveToken" placeholder="Bearer token" />
        </label>
        <label v-if="domain" class="field">
          <span>{{ t("role") }}</span>
          <select v-model="state.roleName" :disabled="domain.locked">
            <option v-for="r in domain.roles" :key="r.name" :value="r.name">{{ pick(r.label) }}</option>
          </select>
        </label>
        <label v-for="a in role?.attributes || []" :key="a" class="field" :title="t('attrHint')">
          <span>{{ attrLabel(a) }}</span>
          <input v-if="!domain.locked" v-model="state.attributes[a]" :placeholder="EXAMPLES[a] || ''" />
          <span v-else>{{ domain.granted_attributes?.[a] }}</span>
        </label>
      </template>
    </div>
  </div>
</template>

<script setup>
import { computed, onBeforeUnmount, onMounted, ref } from "vue";
import { pick, t } from "../i18n.js";
import { ATTR_LABELS, domain, role, saveToken, state, switchPersona } from "../store.js";

const emit = defineEmits(["switched"]);
const open = ref(false);
const root = ref(null);
const EXAMPLES = { department_id: "D01", branch_id: "B03", region_name: "华东" };

const userName = computed(() => {
  const u = state.auth.demoUsers.find((x) => x.username === state.auth.user);
  return u ? pick(u.name) || u.username : state.auth.user;
});
const initial = computed(() => (userName.value || "?").slice(0, 1).toUpperCase());
const scope = computed(() => {
  const d = domain.value;
  if (!d) return {};
  if (d.locked) return d.granted_attributes || {};
  const out = {};
  for (const a of role.value?.attributes || []) if (state.attributes[a]) out[a] = state.attributes[a];
  return out;
});
const attrLabel = (k) => (ATTR_LABELS[k] ? pick(ATTR_LABELS[k]) : k);

async function choose(username) {
  open.value = false;
  if (username === state.auth.user) return;
  await switchPersona(username);
  emit("switched");
}

function onDoc(e) { if (open.value && root.value && !root.value.contains(e.target)) open.value = false; }
onMounted(() => document.addEventListener("mousedown", onDoc));
onBeforeUnmount(() => document.removeEventListener("mousedown", onDoc));
</script>

<style scoped>
.persona { position: relative; }
svg { width: 15px; height: 15px; fill: none; stroke: currentColor; stroke-width: 1.8; stroke-linecap: round; stroke-linejoin: round; color: var(--muted); }
.trigger { display: flex; align-items: center; gap: 9px; border: 1px solid var(--border); background: var(--surface);
  border-radius: 999px; padding: 4px 10px 4px 4px; cursor: pointer; max-width: 420px; }
.trigger:hover { background: var(--hover); }
.avatar { width: 28px; height: 28px; border-radius: 50%; display: grid; place-items: center; font-size: 12.5px; font-weight: 650;
  background: var(--accent-soft); color: var(--accent-text); flex: none; border: 1px solid color-mix(in srgb, var(--accent) 30%, transparent); }
.avatar.sm { width: 30px; height: 30px; }
.who { display: flex; flex-direction: column; text-align: left; line-height: 1.2; min-width: 0; }
.name { font-size: 13px; font-weight: 600; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.role { font-size: 11px; color: var(--muted); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; max-width: 180px; }
.scope { font-size: 11px; background: var(--warn-soft); color: var(--warn); border-radius: 999px; padding: 2px 8px; white-space: nowrap; }

.menu { position: absolute; right: 0; top: calc(100% + 8px); width: 360px; max-height: 70vh; overflow-y: auto; z-index: 30;
  background: var(--surface-solid); border: 1px solid var(--border-strong); border-radius: 14px; box-shadow: var(--shadow); padding: 8px; }
.menu-title { font-size: 12px; color: var(--muted); padding: 6px 8px 8px; }
.item { width: 100%; display: flex; align-items: flex-start; gap: 10px; border: 0; background: none; text-align: left;
  padding: 9px 8px; border-radius: 10px; cursor: pointer; }
.item:hover { background: var(--hover); }
.item.on { background: var(--surface-2); }
.item-body { flex: 1; display: flex; flex-direction: column; gap: 2px; min-width: 0; }
.item-name { font-size: 13.5px; font-weight: 600; }
.item-line { font-size: 11.5px; color: var(--muted); }
.tag { font-size: 10.5px; font-weight: 500; background: var(--accent-soft); color: var(--accent-text); border-radius: 4px; padding: 1px 6px; margin-left: 6px; }
.check { color: var(--accent); width: 17px; height: 17px; margin-top: 6px; }
.foot { font-size: 11.5px; color: var(--muted); padding: 6px 8px 2px; margin: 0; border-top: 1px solid var(--border); }
.field { display: flex; align-items: center; justify-content: space-between; gap: 10px; padding: 6px 8px; font-size: 12.5px; color: var(--muted); }
.field select, .field input { width: 190px; }

@media (max-width: 720px) {
  .scope, .who .role { display: none; }
  .menu { width: min(360px, calc(100vw - 24px)); }
}
</style>
