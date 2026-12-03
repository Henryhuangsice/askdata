<template>
  <!-- 界面语言与主题 / UI language and theme -->
  <div class="controls">
    <div class="lang" role="group" :aria-label="t('language')">
      <span class="thumb" :class="uiLang"></span>
      <button :class="{ on: uiLang === 'zh' }" :aria-pressed="uiLang === 'zh'" @click="setLang('zh')">中</button>
      <button :class="{ on: uiLang === 'en' }" :aria-pressed="uiLang === 'en'" @click="setLang('en')">EN</button>
    </div>
    <div class="palettes" role="group" :aria-label="t('palette')">
      <button class="auto" :class="{ on: state.appearance === 'auto' }" :title="t('appearanceAuto')"
              :aria-pressed="state.appearance === 'auto'" @click="setAutoAppearance">
        <svg viewBox="0 0 24 24"><circle cx="12" cy="12" r="8.5" /><path d="M12 3.5v17" /><path d="M12 3.5a8.5 8.5 0 0 1 0 17Z" class="fill" /></svg>
        <span>{{ t("auto") }}</span>
      </button>
      <span class="sep"></span>
      <button v-for="p in PALETTES" :key="p" class="swatch" :class="[p, { on: state.palette === p, current: state.appearance === 'auto' && state.palette === p }]"
              :title="t('palette_' + p)" :aria-pressed="state.palette === p" @click="applyPalette(p)"></button>
    </div>
    <button class="theme" :title="state.theme === 'dark' ? t('light') : t('dark')"
            @click="applyTheme(state.theme === 'dark' ? 'light' : 'dark')">
      <svg v-if="state.theme === 'dark'" viewBox="0 0 24 24"><circle cx="12" cy="12" r="4.2" /><path d="M12 2.5v2.2M12 19.3v2.2M4.6 4.6l1.6 1.6M17.8 17.8l1.6 1.6M2.5 12h2.2M19.3 12h2.2M4.6 19.4l1.6-1.6M17.8 6.2l1.6-1.6" /></svg>
      <svg v-else viewBox="0 0 24 24"><path d="M20.5 14.2A8.5 8.5 0 1 1 9.8 3.5a6.8 6.8 0 0 0 10.7 10.7Z" /></svg>
    </button>
  </div>
</template>

<script setup>
import { setLang, t, uiLang } from "../i18n.js";
import { PALETTES, applyPalette, applyTheme, setAutoAppearance, state } from "../store.js";
</script>

<style scoped>
.controls { display: flex; align-items: center; gap: 8px; }
.lang { position: relative; display: flex; background: var(--surface); border: 1px solid var(--border); border-radius: 10px;
  padding: 3px; backdrop-filter: blur(12px); -webkit-backdrop-filter: blur(12px); }
.lang button { position: relative; z-index: 1; border: 0; background: none; width: 38px; height: 26px; border-radius: 7px;
  font-size: 12.5px; font-weight: 600; color: var(--muted); cursor: pointer; transition: color .2s; font-family: var(--mono); }
.lang button.on { color: var(--on-accent); }
.lang button:not(.on):hover { color: var(--text); }
.thumb { position: absolute; top: 3px; left: 3px; width: 38px; height: 26px; border-radius: 7px; background: var(--accent);
  transition: transform .25s cubic-bezier(.3, .7, .3, 1); }
.thumb.en { transform: translateX(38px); }
.theme { width: 34px; height: 34px; border-radius: 10px; border: 1px solid var(--border); background: var(--surface);
  color: var(--text-2); display: grid; place-items: center; cursor: pointer; backdrop-filter: blur(12px); -webkit-backdrop-filter: blur(12px); }
.theme:hover { color: var(--text); border-color: var(--border-strong); }
.theme svg { width: 17px; height: 17px; fill: none; stroke: currentColor; stroke-width: 1.8; stroke-linecap: round; stroke-linejoin: round; }
.palettes { display: flex; align-items: center; gap: 4px; height: 34px; padding: 0 6px; border: 1px solid var(--border);
  border-radius: 10px; background: var(--surface); }
.auto { display: inline-flex; align-items: center; gap: 4px; height: 24px; padding: 0 7px 0 5px; border: 0; border-radius: 7px;
  background: none; color: var(--muted); font-size: 11.5px; cursor: pointer; }
.auto svg { width: 15px; height: 15px; fill: none; stroke: currentColor; stroke-width: 1.7; }
.auto .fill { fill: currentColor; stroke: none; }
.auto:hover { color: var(--text); }
.auto.on { color: var(--accent-text); background: var(--accent-soft); }
.sep { width: 1px; height: 16px; background: var(--border); margin: 0 2px; }
.swatch { width: 18px; height: 18px; border-radius: 50%; border: 0; cursor: pointer; padding: 0; position: relative;
  box-shadow: 0 0 0 2px var(--surface-solid), 0 0 0 3px transparent; transition: box-shadow .15s; }
.swatch.ink { background: linear-gradient(135deg, #0d1117 50%, #3b9bb3 50%); }
.swatch.gold { background: linear-gradient(135deg, #111214 50%, #c4a35a 50%); }
.swatch.current { box-shadow: 0 0 0 2px var(--surface-solid), 0 0 0 3.5px color-mix(in srgb, var(--accent) 45%, transparent); }
.swatch.on:not(.current) { box-shadow: 0 0 0 2px var(--surface-solid), 0 0 0 3.5px var(--accent); }
.swatch:not(.on):hover { box-shadow: 0 0 0 2px var(--surface-solid), 0 0 0 3.5px var(--border-strong); }
</style>
