// 全局状态：登录、数据域、角色、会话历史、主题 / Shared state: auth, domains, role, conversation history, theme
import { computed, reactive, ref, watch } from "vue";
import { setLang, uiLang } from "./i18n.js";

export const state = reactive({
  domains: [],
  domainName: localStorage.getItem("domain") || "",
  roleName: "",
  attributes: {},
  catalogs: {},
  me: { is_reviewer: false },
  auth: { mode: "none", demoUsers: [], user: localStorage.getItem("demo-user") || "", token: localStorage.getItem("token") || "" },
  theme: localStorage.getItem("theme") || "dark",
  ready: false,
  bootError: "",
  busy: false, // a question is being answered / 正在回答
});

export const domain = computed(() => state.domains.find((d) => d.name === state.domainName));
export const role = computed(() => domain.value?.roles.find((r) => r.name === state.roleName));
export const catalog = computed(() => state.catalogs[state.domainName] || null);

export function applyTheme(theme = state.theme) {
  state.theme = theme;
  localStorage.setItem("theme", theme);
  document.documentElement.dataset.theme = theme;
}

export function headers(extra = {}) {
  const { mode, token } = state.auth;
  return mode !== "none" && token ? { ...extra, Authorization: `Bearer ${token}` } : extra;
}

async function loadMe() {
  try {
    const res = await fetch("/api/auth/me", { headers: headers() });
    state.me = res.ok ? await res.json() : { is_reviewer: false };
  } catch { state.me = { is_reviewer: false }; }
}

export async function login() {
  const a = state.auth;
  localStorage.setItem("demo-user", a.user);
  a.token = "";
  if (a.user) {
    const res = await fetch("/api/auth/demo-login", { method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ username: a.user }) });
    if (res.ok) a.token = (await res.json()).token;
  }
  localStorage.setItem("token", a.token);
  await loadDomains();
}

export async function switchPersona(username) {
  state.auth.user = username;
  await login();
}

// 行级权限属性的显示名 / Display names of row-level security attributes
export const ATTR_LABELS = {
  region_name: { zh: "大区", en: "Region" },
  department_id: { zh: "科室", en: "Department" },
  branch_id: { zh: "分行", en: "Branch" },
};

export function saveToken() {
  localStorage.setItem("token", state.auth.token);
  loadDomains();
}

let retried = false;
export async function loadDomains() {
  loadMe();
  const res = await fetch("/api/domains", { headers: headers() });
  if (res.status === 401) {
    // A stale demo token (e.g. the server restarted with a new secret): sign in again once.
    if (state.auth.mode === "demo" && state.auth.user && !retried) { retried = true; return login(); }
    state.domains = [];
    return;
  }
  retried = false;
  if (!res.ok) throw new Error(`HTTP ${res.status}`);
  state.domains = await res.json();
  if (!domain.value) state.domainName = state.domains[0]?.name || "";
  await selectDomain(state.domainName);
}

export async function selectDomain(name) {
  state.domainName = name;
  localStorage.setItem("domain", name);
  if (!role.value) state.roleName = domain.value?.roles[0]?.name || "";
  if (!state.catalogs[name]) {
    try {
      const res = await fetch(`/api/domains/${name}/catalog`, { headers: headers() });
      if (res.ok) state.catalogs[name] = await res.json();
    } catch { /* the plan editor stays hidden */ }
  }
}

export async function boot() {
  setLang(uiLang.value);
  applyTheme();
  // The backend may still be starting (it introspects every domain warehouse): retry for ~60s.
  // 后端启动时需要探查各数据域，这里最多重试约 60 秒。
  for (let i = 0; i < 30; i++) {
    try {
      const cfg = await fetch("/api/auth/config");
      if (!cfg.ok) throw new Error(`HTTP ${cfg.status}`);
      const c = await cfg.json();
      state.auth.mode = c.mode;
      state.auth.demoUsers = c.demo_users;
      if (c.mode === "demo" && state.auth.user && !state.auth.token) await login();
      else await loadDomains();
      state.ready = true;
      state.bootError = "";
      return;
    } catch (e) {
      state.bootError = String(e);
      await new Promise((r) => setTimeout(r, 2000));
    }
  }
}

// ---------------------------------------------------------------- conversations / 会话历史
// Kept in the browser for now; the shape is ready to move to a backend table.
const KEY = "askdata-conversations";
const OLD_KEY = "wenshu-conversations"; // pre-rename key, read once
const TRANSIENT = ["loading", "answering", "editing", "fbOpen", "copied", "showSql"];
const MAX_ROWS = 200;

function loadConversations() {
  try { return JSON.parse(localStorage.getItem(KEY) ?? localStorage.getItem(OLD_KEY)) || []; } catch { return []; }
}
export const conversations = ref(loadConversations());

function serialise(conv) {
  return {
    ...conv,
    turns: conv.turns.filter((t) => !t.loading).map((t) => {
      const out = { ...t };
      for (const k of TRANSIENT) delete out[k];
      if (out.result) out.result = { ...out.result, rows: out.result.rows.slice(0, MAX_ROWS) };
      return out;
    }),
  };
}

let saveTimer = null;
watch(conversations, () => {
  clearTimeout(saveTimer);
  saveTimer = setTimeout(() => {
    const data = conversations.value.filter((c) => c.turns.length).slice(0, 100).map(serialise);
    try { localStorage.setItem(KEY, JSON.stringify(data)); }
    catch { localStorage.setItem(KEY, JSON.stringify(data.slice(0, 20))); } // quota: keep the newest
  }, 400);
}, { deep: true });

export function newConversation(domainName) {
  const label = state.domains.find((d) => d.name === domainName)?.label;
  const conv = { id: Date.now().toString(36) + Math.random().toString(36).slice(2, 6), title: "", domain: domainName, domainLabel: label,
    createdAt: Date.now(), updatedAt: Date.now(), turns: [] };
  conversations.value.unshift(conv);
  return conversations.value[0];
}

export function getConversation(id) {
  return conversations.value.find((c) => c.id === id);
}

export function removeConversation(id) {
  conversations.value = conversations.value.filter((c) => c.id !== id);
}

export function touch(conv) {
  conv.updatedAt = Date.now();
  const i = conversations.value.indexOf(conv);
  if (i > 0) { conversations.value.splice(i, 1); conversations.value.unshift(conv); }
}
