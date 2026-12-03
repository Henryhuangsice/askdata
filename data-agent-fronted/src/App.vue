<template>
  <div class="shell" :class="{ collapsed }">
    <!-- 侧边栏 / Sidebar -->
    <aside class="sidebar">
      <div class="side-top">
        <div class="brand">
          <span class="logo" aria-hidden="true">
            <svg viewBox="0 0 24 24"><rect x="3" y="12" width="4" height="8" rx="1.2" /><rect x="10" y="7" width="4" height="13" rx="1.2" /><rect x="17" y="3" width="4" height="17" rx="1.2" /></svg>
          </span>
          <span class="brand-name">{{ t("title") }}</span>
        </div>
        <button class="icon-btn" :title="t('collapse')" @click="toggleSidebar">
          <svg viewBox="0 0 24 24"><rect x="3.5" y="4.5" width="17" height="15" rx="3" /><path d="M9.5 4.5v15" /></svg>
        </button>
      </div>

      <button class="new-chat" @click="startNew">
        <svg viewBox="0 0 24 24"><path d="M12 20h8M16.5 3.5a2.1 2.1 0 0 1 3 3L7 19l-4 1 1-4Z" /></svg>
        {{ t("newChat") }}
      </button>

      <nav class="history">
        <template v-for="g in groups" :key="g.key">
          <div class="group-title">{{ t(g.key) }}</div>
          <div v-for="c in g.items" :key="c.id" class="conv" :class="{ active: c.id === route.params.id }"
               @click="openConv(c.id)">
            <span class="conv-title">{{ c.title || t("untitled") }}</span>
            <span class="conv-domain">{{ domainLabel(c) }}</span>
            <button class="conv-del" :title="t('delete')" @click.stop="remove(c.id)">×</button>
          </div>
        </template>
        <p v-if="!groups.length" class="empty-hint">{{ t("noHistory") }}</p>
      </nav>

      <div class="side-bottom">
        <router-link to="/review" class="side-link" :class="{ active: route.name === 'review' }" @click="afterNav">
          <svg viewBox="0 0 24 24"><path d="M9 11l2 2 4-4" /><rect x="4" y="3.5" width="16" height="17" rx="3" /></svg>
          {{ state.me.is_reviewer ? t("reviewQueue") : t("myTickets") }}
        </router-link>

        <div class="identity" :class="{ open: idOpen }">
          <button class="id-head" @click="idOpen = !idOpen">
            <span class="avatar">{{ (currentUserName || "?").slice(0, 1).toUpperCase() }}</span>
            <span class="id-text">
              <span class="id-name">{{ currentUserName || t("guest") }}</span>
              <span class="id-role">{{ role ? pick(role.label) : "" }}</span>
            </span>
            <svg class="chev" viewBox="0 0 24 24"><path d="m7 14 5-5 5 5" /></svg>
          </button>
          <div v-if="idOpen" class="id-panel">
            <div class="seg-row">
              <div class="seg">
                <button :class="{ on: uiLang === 'zh' }" @click="setLang('zh')">中文</button>
                <button :class="{ on: uiLang === 'en' }" @click="setLang('en')">EN</button>
              </div>
              <div class="seg">
                <button :class="{ on: state.theme === 'dark' }" @click="applyTheme('dark')">{{ t("dark") }}</button>
                <button :class="{ on: state.theme === 'light' }" @click="applyTheme('light')">{{ t("light") }}</button>
              </div>
            </div>
          </div>
        </div>
      </div>
    </aside>

    <button v-if="collapsed" class="icon-btn float-toggle" :title="t('expand')" @click="toggleSidebar">
      <svg viewBox="0 0 24 24"><rect x="3.5" y="4.5" width="17" height="15" rx="3" /><path d="M9.5 4.5v15" /></svg>
    </button>
    <div v-if="!collapsed" class="scrim" @click="toggleSidebar"></div>

    <main class="main">
      <div v-if="!state.ready" class="booting">
        <span class="spinner"></span>
        <span>{{ t("connecting") }}</span>
        <span v-if="state.bootError" class="muted small">{{ state.bootError }}</span>
      </div>
      <router-view v-else />
    </main>
  </div>
</template>

<script setup>
import { computed, onMounted, ref } from "vue";
import { useRoute, useRouter } from "vue-router";
import { pick, setLang, t, uiLang } from "./i18n.js";
import { applyTheme, boot, conversations, removeConversation, role, state } from "./store.js";

const route = useRoute();
const router = useRouter();
const idOpen = ref(false);
const narrow = () => window.matchMedia("(max-width: 860px)").matches;
const collapsed = ref(narrow() || localStorage.getItem("sidebar") === "collapsed");

function toggleSidebar() {
  collapsed.value = !collapsed.value;
  if (!narrow()) localStorage.setItem("sidebar", collapsed.value ? "collapsed" : "open");
}

const currentUserName = computed(() => {
  const u = state.auth.demoUsers.find((x) => x.username === state.auth.user);
  return u ? pick(u.name) || u.username : state.auth.user;
});

function domainLabel(c) {
  const d = state.domains.find((x) => x.name === c.domain);
  return d ? pick(d.label) : c.domainLabel ? pick(c.domainLabel) : c.domain;
}

const groups = computed(() => {
  const startOfDay = new Date().setHours(0, 0, 0, 0);
  const week = startOfDay - 6 * 864e5;
  const buckets = { today: [], last7: [], earlier: [] };
  for (const c of conversations.value) {
    if (!c.turns.length) continue;
    const k = c.updatedAt >= startOfDay ? "today" : c.updatedAt >= week ? "last7" : "earlier";
    buckets[k].push(c);
  }
  return Object.entries(buckets).filter(([, v]) => v.length).map(([key, items]) => ({ key, items }));
});

function afterNav() { if (narrow()) collapsed.value = true; }
function startNew() { router.push("/"); afterNav(); }
function openConv(id) { router.push(`/c/${id}`); afterNav(); }
function remove(id) {
  removeConversation(id);
  if (route.params.id === id) router.push("/");
}

onMounted(boot);
</script>

<style scoped>
.shell { height: 100vh; display: flex; background: var(--bg); color: var(--text); overflow: hidden; }
svg { width: 18px; height: 18px; fill: none; stroke: currentColor; stroke-width: 1.7; stroke-linecap: round; stroke-linejoin: round; }

.sidebar { width: 268px; flex: none; background: var(--sidebar); display: flex; flex-direction: column;
  border-right: 1px solid var(--border); transition: margin-left .22s ease; z-index: 20; }
.collapsed .sidebar { margin-left: -268px; }
.side-top { display: flex; align-items: center; justify-content: space-between; padding: 14px 12px 6px 16px; }
.brand { display: flex; align-items: center; gap: 9px; font-weight: 650; font-size: 15px; }
.logo { width: 28px; height: 28px; border-radius: 8px; display: grid; place-items: center;
  background: linear-gradient(135deg, var(--accent), var(--accent-2)); color: #fff; }
.logo svg { width: 16px; height: 16px; fill: currentColor; stroke: none; }
.icon-btn { border: 0; background: transparent; color: var(--muted); width: 32px; height: 32px; border-radius: 8px;
  display: grid; place-items: center; cursor: pointer; }
.icon-btn:hover { background: var(--hover); color: var(--text); }
.float-toggle { position: fixed; top: 12px; left: 12px; z-index: 15; background: var(--surface); border: 1px solid var(--border); }

.new-chat { margin: 8px 10px 6px; display: flex; align-items: center; gap: 10px; padding: 10px 12px; border-radius: 10px;
  border: 0; background: var(--surface); cursor: pointer; font-size: 14px; font-weight: 550; text-align: left; }
.new-chat:hover { background: var(--hover); }

.history { flex: 1; overflow-y: auto; padding: 4px 8px 12px; }
.group-title { font-size: 12px; color: var(--muted); padding: 16px 10px 6px; }
.conv { position: relative; display: flex; flex-direction: column; gap: 1px; padding: 8px 30px 8px 10px; border-radius: 8px;
  cursor: pointer; }
.conv:hover { background: var(--hover); }
.conv.active { background: var(--surface-2); }
.conv-title { font-size: 13.5px; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.conv-domain { font-size: 11px; color: var(--muted); }
.conv-del { position: absolute; right: 6px; top: 50%; transform: translateY(-50%); border: 0; background: none;
  color: var(--muted); font-size: 16px; cursor: pointer; opacity: 0; width: 22px; height: 22px; border-radius: 6px; }
.conv:hover .conv-del { opacity: 1; }
.conv-del:hover { background: var(--border); color: var(--text); }
.empty-hint { color: var(--muted); font-size: 12.5px; padding: 12px 10px; }

.side-bottom { border-top: 1px solid var(--border); padding: 8px; display: flex; flex-direction: column; gap: 4px; }
.side-link { display: flex; align-items: center; gap: 10px; padding: 9px 10px; border-radius: 8px; color: var(--text-2);
  text-decoration: none; font-size: 13.5px; }
.side-link:hover, .side-link.active { background: var(--hover); color: var(--text); }
.identity { border-radius: 10px; }
.identity.open { background: var(--surface); }
.id-head { width: 100%; display: flex; align-items: center; gap: 10px; padding: 8px 10px; border: 0; background: none;
  border-radius: 10px; cursor: pointer; text-align: left; }
.id-head:hover { background: var(--hover); }
.avatar { width: 30px; height: 30px; border-radius: 50%; display: grid; place-items: center; font-size: 13px; font-weight: 650;
  background: var(--accent-soft); color: var(--accent-text); flex: none; }
.id-text { flex: 1; display: flex; flex-direction: column; min-width: 0; }
.id-name { font-size: 13.5px; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.id-role { font-size: 11.5px; color: var(--muted); }
.chev { color: var(--muted); transition: transform .2s; }
.identity:not(.open) .chev { transform: rotate(180deg); }
.id-panel { padding: 4px 10px 12px; display: flex; flex-direction: column; gap: 8px; font-size: 12.5px; }
.id-panel label { display: flex; align-items: center; justify-content: space-between; gap: 8px; color: var(--muted); }
.id-panel select, .id-panel input { width: 150px; }
.locked { color: var(--text); background: var(--accent-soft); border-radius: 6px; padding: 3px 8px; }
.seg-row { display: flex; gap: 8px; margin-top: 2px; }
.seg { display: flex; flex: 1; background: var(--surface-2); border-radius: 8px; padding: 2px; }
.seg button { flex: 1; border: 0; background: none; padding: 4px 0; border-radius: 6px; font-size: 12px; cursor: pointer; color: var(--muted); }
.seg button.on { background: var(--hover); color: var(--text); }

.main { flex: 1; min-width: 0; position: relative; }
.scrim { display: none; }
.booting { height: 100%; display: flex; flex-direction: column; align-items: center; justify-content: center; gap: 10px; color: var(--text-2); }
.spinner { width: 22px; height: 22px; border-radius: 50%; border: 2px solid var(--border-strong); border-top-color: var(--accent); animation: spin 0.9s linear infinite; }
@keyframes spin { to { transform: rotate(360deg); } }

@media (max-width: 860px) {
  .sidebar { position: fixed; top: 0; bottom: 0; left: 0; }
  .scrim { display: block; position: fixed; inset: 0; background: rgba(0, 0, 0, .45); z-index: 19; }
}
</style>
