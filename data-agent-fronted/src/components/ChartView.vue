<template>
  <div class="chart">
    <!-- KPI 卡片 / KPI cards -->
    <div v-if="spec.type === 'kpi'" class="kpis">
      <div v-for="col in spec.y" :key="col" class="kpi">
        <div class="kpi-label">{{ col }}</div>
        <div class="kpi-value">{{ formatValue(rows[0][columns.indexOf(col)], fmt(col)) }}</div>
      </div>
    </div>
    <div v-else ref="el" class="canvas" :style="{ height: height + 'px' }"></div>
  </div>
</template>

<script setup>
import { BarChart, LineChart } from "echarts/charts";
import { DataZoomComponent, GridComponent, LegendComponent, MarkPointComponent, ToolboxComponent, TooltipComponent } from "echarts/components";
import * as echarts from "echarts/core";
import { CanvasRenderer } from "echarts/renderers";
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from "vue";
import { compactValue, formatValue, uiLang } from "../i18n.js";
import { state } from "../store.js";

echarts.use([BarChart, LineChart, GridComponent, TooltipComponent, LegendComponent, MarkPointComponent,
  DataZoomComponent, ToolboxComponent, CanvasRenderer]);

const props = defineProps({ spec: Object, columns: Array, rows: Array, marks: { type: Array, default: () => [] } });
const el = ref(null);
let chart = null;
let observer = null;

const PALETTE = ["#7c8cff", "#34c3a8", "#f0a35c", "#e26fa8", "#a98bf0", "#d9b64a", "#4fb3e8", "#8f9bab"];
const fmt = (col) => props.spec.formats?.[col];
const yFormat = computed(() => fmt(props.spec.y?.[0]));

// Pivot rows into categories × series. 行数据转成 类目 × 系列。
const pivot = computed(() => {
  const { x, y, series: sCol } = props.spec;
  const xi = props.columns.indexOf(x);
  const cats = [];
  const seen = new Map();
  for (const r of props.rows) {
    const c = String(r[xi]);
    if (!seen.has(c)) { seen.set(c, cats.length); cats.push(c); }
  }
  const series = [];
  if (sCol) {
    const si = props.columns.indexOf(sCol), yi = props.columns.indexOf(y[0]);
    const groups = new Map();
    for (const r of props.rows) {
      const name = String(r[si]);
      if (!groups.has(name)) groups.set(name, Array(cats.length).fill(null));
      groups.get(name)[seen.get(String(r[xi]))] = r[yi];
    }
    for (const [name, values] of groups) series.push({ name, values });
  } else {
    for (const col of y) {
      const yi = props.columns.indexOf(col);
      const values = Array(cats.length).fill(null);
      for (const r of props.rows) values[seen.get(String(r[xi]))] = r[yi];
      series.push({ name: col, values });
    }
  }
  return { cats, series };
});

const horizontal = computed(() => props.spec.type === "bar" && props.spec.horizontal && pivot.value.series.length === 1);
const height = computed(() => (horizontal.value ? Math.max(180, pivot.value.cats.length * 28 + 40) : 320));

function css(name) {
  return getComputedStyle(document.documentElement).getPropertyValue(name).trim();
}

function option() {
  const { cats, series } = pivot.value;
  const text = css("--text-2"), muted = css("--muted"), grid = css("--border"), surface = css("--surface");
  const valueAxis = {
    type: "value", scale: props.spec.type === "line",
    axisLabel: { color: muted, formatter: (v) => compactValue(v, yFormat.value) },
    splitLine: { lineStyle: { color: grid } },
  };
  const catAxis = {
    type: "category", data: cats, inverse: horizontal.value,
    axisLabel: { color: muted, hideOverlap: true, rotate: !horizontal.value && cats.length > 8 && cats.some((c) => c.length > 4) ? 35 : 0,
      formatter: (s) => (s.length > 16 ? s.slice(0, 15) + "…" : s) },
    axisLine: { lineStyle: { color: grid } }, axisTick: { show: false },
  };
  const many = !horizontal.value && cats.length > 30;
  return {
    color: PALETTE,
    animationDuration: 500,
    textStyle: { fontFamily: "inherit" },
    grid: { left: 8, right: horizontal.value ? 56 : 16, top: series.length > 1 ? 36 : 16, bottom: many ? 40 : 8, containLabel: true },
    legend: series.length > 1 ? { top: 0, textStyle: { color: text }, icon: "roundRect", itemWidth: 10, itemHeight: 10 } : undefined,
    tooltip: {
      trigger: "axis", backgroundColor: surface, borderColor: grid, textStyle: { color: css("--text") },
      axisPointer: { type: props.spec.type === "line" ? "line" : "shadow", shadowStyle: { color: css("--accent-soft") } },
      valueFormatter: (v) => formatValue(v, yFormat.value),
    },
    toolbox: { right: 0, top: 0, iconStyle: { borderColor: muted },
      feature: { saveAsImage: { title: uiLang.value === "zh" ? "保存图片" : "Save image", backgroundColor: surface } } },
    dataZoom: many ? [{ type: "inside" }, { type: "slider", height: 16, bottom: 8, borderColor: grid, textStyle: { color: muted } }] : undefined,
    xAxis: horizontal.value ? valueAxis : catAxis,
    yAxis: horizontal.value ? catAxis : valueAxis,
    series: series.map((s, i) => ({
      name: s.name,
      type: props.spec.type === "line" ? "line" : "bar",
      data: s.values,
      smooth: 0.25,
      symbolSize: 6,
      showSymbol: cats.length <= 40,
      connectNulls: true,
      barMaxWidth: 36,
      itemStyle: { borderRadius: horizontal.value ? [0, 4, 4, 0] : [4, 4, 0, 0] },
      areaStyle: props.spec.type === "line" && series.length === 1
        ? { color: new echarts.graphic.LinearGradient(0, 0, 0, 1, [{ offset: 0, color: PALETTE[0] + "55" }, { offset: 1, color: PALETTE[0] + "00" }]) }
        : undefined,
      label: (horizontal.value || (series.length === 1 && props.spec.type === "bar" && cats.length <= 12))
        ? { show: true, position: horizontal.value ? "right" : "top", color: text, fontSize: 11, formatter: (p) => compactValue(p.value, yFormat.value) }
        : undefined,
      // 异动点 / anomalies
      markPoint: i === 0 && props.marks.length ? {
        symbol: "circle", symbolSize: 14, itemStyle: { color: "transparent", borderColor: css("--bad"), borderWidth: 2 }, label: { show: false },
        data: props.marks.map((m) => cats.indexOf(m)).filter((k) => k >= 0).map((k) => ({ coord: horizontal.value ? [s.values[k], k] : [k, s.values[k]] })),
      } : undefined,
    })),
  };
}

function render() {
  if (!el.value) return;
  if (!chart) chart = echarts.init(el.value, null, { renderer: "canvas" });
  chart.setOption(option(), true);
}

onMounted(() => {
  render();
  if (el.value) {
    observer = new ResizeObserver(() => chart?.resize());
    observer.observe(el.value);
  }
});
watch(() => [props.spec, props.rows, props.marks, state.theme, uiLang.value], () => nextTick(() => { render(); chart?.resize(); }), { deep: false });
onBeforeUnmount(() => { observer?.disconnect(); chart?.dispose(); chart = null; });
</script>

<style scoped>
.chart { width: 100%; }
.canvas { width: 100%; }
.kpis { display: flex; flex-wrap: wrap; gap: 12px; }
.kpi { flex: 1 1 160px; background: var(--surface-2); border-radius: 12px; padding: 14px 16px; }
.kpi-label { font-size: 12px; color: var(--muted); }
.kpi-value { font-size: 26px; font-weight: 650; margin-top: 4px; font-variant-numeric: tabular-nums; }
</style>
