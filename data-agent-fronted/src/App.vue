<template>
  <div class="shell" :class="{ collapsed }">
    <!-- 侧边栏 / Sidebar -->
    <aside class="sidebar">
      <div class="side-top">
        <div class="brand">
          <BrandMark :size="32" />
          <span class="brand-text">
            <span class="brand-name">{{ t("title") }}</span>
            <span class="brand-sub">{{ t("brandSub") }}</span>
          </span>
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

        <div class="identity">
          <span class="avatar">{{ (currentUserName || "?").slice(0, 1).toUpperCase() }}</span>
          <span class="id-text">
            <span class="id-name">{{ currentUserName || t("guest") }}</span>
            <span class="id-role">{{ role ? pick(role.label) : "" }}</span>
          </span>
          <span class="online" :title="t('online')"></span>
        </div>
      </div>
    </aside>

    <button v-if="collapsed" class="icon-btn float-toggle" :title="t('expand')" @click="toggleSidebar">
      <svg viewBox="0 0 24 24"><rect x="3.5" y="4.5" width="17" height="15" rx="3" /><path d="M9.5 4.5v15" /></svg>
    </button>
    <div v-if="!collapsed" class="scrim" @click="toggleSidebar"></div>

    <main class="main">
      <div class="backdrop" aria-hidden="true"><span class="aurora a1"></span><span class="aurora a2"></span><span class="aurora a3"></span></div>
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
import BrandMark from "./components/BrandMark.vue";
import { pick, t } from "./i18n.js";
import { boot, conversations, removeConversation, role, state } from "./store.js";

const route = useRoute();
const router = useRouter();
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
  border-right: 1px solid var(--border); transition: margin-left .22s ease; z-index: 20;
  backdrop-filter: blur(20px) saturate(140%); -webkit-backdrop-filter: blur(20px) saturate(140%); }
.collapsed .sidebar { margin-left: -268px; }
.side-top { display: flex; align-items: center; justify-content: space-between; padding: 14px 12px 8px 14px; }
.brand { display: flex; align-items: center; gap: 10px; }
.brand-text { display: flex; flex-direction: column; line-height: 1.15; }
.brand-name { font-weight: 700; font-size: 15px; letter-spacing: .02em; color: var(--text); }
.brand-sub { font-family: var(--mono); font-size: 10.5px; color: var(--muted); letter-spacing: .08em; text-transform: uppercase; margin-top: 2px; }
.icon-btn { border: 0; background: transparent; color: var(--muted); width: 32px; height: 32px; border-radius: 8px;
  display: grid; place-items: center; cursor: pointer; }
.icon-btn:hover { background: var(--hover); color: var(--text); }
.float-toggle { position: fixed; top: 12px; left: 12px; z-index: 15; background: var(--surface); border: 1px solid var(--border);
  backdrop-filter: blur(12px); -webkit-backdrop-filter: blur(12px); }

.new-chat { position: relative; margin: 10px 12px 6px; display: flex; align-items: center; gap: 10px; padding: 10px 12px; border-radius: 11px;
  border: 1px solid transparent; cursor: pointer; font-size: 14px; font-weight: 600; text-align: left; color: var(--text);
  background: linear-gradient(var(--surface-solid), var(--surface-solid)) padding-box, linear-gradient(var(--border-strong), var(--border-strong)) border-box;
  transition: border-color .2s, background .2s; }
.new-chat:hover { background: linear-gradient(var(--surface-2), var(--surface-2)) padding-box, var(--grad) border-box; }
.new-chat svg { color: var(--accent-text); }

.history { flex: 1; overflow-y: auto; padding: 4px 8px 12px; }
.group-title { font-family: var(--mono); font-size: 10.5px; letter-spacing: .1em; text-transform: uppercase; color: var(--muted); padding: 16px 10px 6px; }
.conv { position: relative; display: flex; flex-direction: column; gap: 1px; padding: 8px 30px 8px 12px; border-radius: 9px;
  cursor: pointer; border: 1px solid transparent; }
.conv:hover { background: var(--hover); }
.conv.active { background: var(--accent-soft); border-color: color-mix(in srgb, var(--accent) 30%, transparent); }
.conv.active::before { content: ""; position: absolute; left: 0; top: 9px; bottom: 9px; width: 3px; border-radius: 3px; background: var(--grad); }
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
.identity { display: flex; align-items: center; gap: 10px; padding: 8px 10px; border-radius: 10px; }
.avatar { width: 30px; height: 30px; border-radius: 9px; display: grid; place-items: center; font-size: 13px; font-weight: 700;
  background: var(--accent-soft); color: var(--accent-text); flex: none; border: 1px solid color-mix(in srgb, var(--accent) 30%, transparent); }
.id-text { flex: 1; display: flex; flex-direction: column; min-width: 0; }
.id-name { font-size: 13.5px; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.id-role { font-size: 11.5px; color: var(--muted); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.online { width: 8px; height: 8px; border-radius: 50%; background: var(--ok); box-shadow: 0 0 0 3px var(--ok-soft); flex: none; }

.main { flex: 1; min-width: 0; position: relative; isolation: isolate; }
/* 背景：点阵网格 + 极光 / Backdrop: dot grid fading out, plus slow aurora blobs */
.backdrop { position: absolute; inset: 0; z-index: -1; overflow: hidden; pointer-events: none;
  background-image: radial-gradient(var(--grid-dot) 1px, transparent 1.2px); background-size: 22px 22px;
  -webkit-mask-image: radial-gradient(ellipse 80% 70% at 50% 25%, #000 30%, transparent 85%);
  mask-image: radial-gradient(ellipse 80% 70% at 50% 25%, #000 30%, transparent 85%); }
.aurora { position: absolute; border-radius: 50%; filter: blur(70px); animation: drift 18s ease-in-out infinite alternate; }
.a1 { width: 46vw; height: 36vh; left: 8%; top: -12vh; background: var(--aurora-1); }
.a2 { width: 42vw; height: 40vh; right: 4%; top: -16vh; background: var(--aurora-2); animation-duration: 22s; }
.a3 { display: none; }
@keyframes drift { to { transform: translate3d(4vw, 5vh, 0) scale(1.08); } }
@media (prefers-reduced-motion: reduce) { .aurora { animation: none; } }
.scrim { display: none; }
.booting { height: 100%; display: flex; flex-direction: column; align-items: center; justify-content: center; gap: 10px; color: var(--text-2); }
.spinner { width: 22px; height: 22px; border-radius: 50%; border: 2px solid var(--border-strong); border-top-color: var(--accent); animation: spin 0.9s linear infinite; }
@keyframes spin { to { transform: rotate(360deg); } }

@media (max-width: 860px) {
  .sidebar { position: fixed; top: 0; bottom: 0; left: 0; }
  .scrim { display: block; position: fixed; inset: 0; background: rgba(0, 0, 0, .45); z-index: 19; }
}
</style>
