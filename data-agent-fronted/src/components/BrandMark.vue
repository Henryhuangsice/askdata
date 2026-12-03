<template>
  <!-- 品牌标识：坐标轴 + 上升折线，终点实心点；单色，跟随配色 / Brand mark: axis + rising line, single colour -->
  <span class="mark" :class="`bm-${variant}`" :style="{ '--size': size + 'px' }" aria-hidden="true">
    <span v-if="variant === 'hero'" class="ring"></span>
    <span class="tile">
      <svg viewBox="0 0 48 48">
        <path class="axis" d="M12 9.5V36.5H39" fill="none" stroke-width="2.6" stroke-linecap="round" stroke-linejoin="round" />
        <polyline class="line" points="17,30 23,23.5 28,27 36.5,15.5" fill="none" stroke-width="3"
                  stroke-linecap="round" stroke-linejoin="round" />
        <circle class="node" cx="36.5" cy="15.5" r="3.2" />
      </svg>
    </span>
  </span>
</template>

<script setup>
// size: tile edge in px. variant: "tile" (sidebar) or "hero" (empty state: ring, glow, slow pulse).
defineProps({ size: { type: Number, default: 28 }, variant: { type: String, default: "tile" } });
</script>

<style scoped>
.mark { position: relative; display: inline-grid; place-items: center; width: var(--size); height: var(--size); flex: none; }
.tile { position: relative; z-index: 1; width: 100%; height: 100%; display: grid; place-items: center;
  border-radius: calc(var(--size) * .26); background: var(--surface-solid);
  border: 1px solid var(--border-strong); box-shadow: inset 0 1px 0 rgba(255, 255, 255, .05); }
.tile svg { width: 74%; height: 74%; }
.axis { stroke: var(--text-2); }
.line { stroke: var(--accent); }
.node { fill: var(--accent); }

/* hero: a thin concentric ring and a soft accent glow; the only motion is a slow pulse on the end node */
.bm-hero .tile { box-shadow: inset 0 1px 0 rgba(255, 255, 255, .06), 0 16px 44px var(--accent-glow); }
.ring { position: absolute; inset: calc(var(--size) * -.26); border-radius: calc(var(--size) * .4);
  border: 1px solid color-mix(in srgb, var(--accent) 22%, transparent); }
.ring::after { content: ""; position: absolute; inset: calc(var(--size) * -.2); border-radius: calc(var(--size) * .52);
  border: 1px solid color-mix(in srgb, var(--accent) 9%, transparent); }
.bm-hero .node { transform-origin: 36.5px 15.5px; animation: pulse 3.2s ease-in-out infinite; }
@keyframes pulse { 50% { transform: scale(1.25); opacity: .7; } }
@media (prefers-reduced-motion: reduce) {
  .bm-hero .node { animation: none; }
}
</style>
