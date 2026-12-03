// UI 文案（中英双语）/ UI strings (Chinese & English)
import { ref } from "vue";

const saved = typeof localStorage !== "undefined" ? localStorage.getItem("ui-lang") : null;
export const uiLang = ref(saved || (navigator.language?.startsWith("zh") ? "zh" : "en"));

export function setLang(lang) {
  uiLang.value = lang;
  localStorage.setItem("ui-lang", lang);
  document.documentElement.lang = lang === "zh" ? "zh-CN" : "en";
}

const STRINGS = {
  title: { zh: "智能问数", en: "AskData" },
  subtitle: { zh: "用中文或英文提问，基于语义层生成可信 SQL", en: "Ask in Chinese or English — governed SQL from a semantic layer" },
  domain: { zh: "数据域", en: "Domain" },
  role: { zh: "角色", en: "Role" },
  newChat: { zh: "新对话", en: "New chat" },
  placeholder: { zh: "输入问题，中英文均可…", en: "Ask a question in English or Chinese…" },
  send: { zh: "发送", en: "Send" },
  running: { zh: "分析中…", en: "Working…" },
  tryAsking: { zh: "试试这样问", en: "Try asking" },
  metrics: { zh: "已治理指标", en: "Governed metrics" },
  showSql: { zh: "查看 SQL", en: "Show SQL" },
  hideSql: { zh: "收起 SQL", en: "Hide SQL" },
  steps: { zh: "执行过程", en: "Steps" },
  rows: { zh: "行", en: "rows" },
  semantic: { zh: "语义层编译", en: "Semantic layer" },
  llm: { zh: "大模型生成", en: "LLM-generated" },
  chart: { zh: "图表", en: "Chart" },
  table: { zh: "表格", en: "Table" },
  copy: { zh: "复制", en: "Copy" },
  copied: { zh: "已复制", en: "Copied" },
  notReady: { zh: "该数据域的数仓暂不可用", en: "Warehouse for this domain is unavailable" },
  requestFailed: { zh: "请求失败", en: "Request failed" },
  noStream: { zh: "服务器未返回数据流", en: "The server did not return a stream" },
  attrHint: { zh: "行级权限属性", en: "Row-level security attribute" },
  elapsed: { zh: "耗时", en: "Time" },
  pii: { zh: "可见敏感字段", en: "can see PII" },
  interpretation: { zh: "口径", en: "Interpretation" },
  editPlan: { zh: "编辑口径", en: "Edit" },
  edited: { zh: "已编辑口径", en: "edited" },
  metricsLabel: { zh: "指标", en: "Metrics" },
  dimensionsLabel: { zh: "按维度", en: "Group by" },
  timeLabel: { zh: "时间", en: "Time" },
  filtersLabel: { zh: "筛选", en: "Filters" },
  orderLabel: { zh: "排序", en: "Sort" },
  add: { zh: "添加", en: "add" },
  addFilter: { zh: "添加筛选", en: "add filter" },
  clear: { zh: "清空", en: "clear" },
  noGrain: { zh: "不按时间拆分", en: "no time breakdown" },
  defaultOrder: { zh: "默认", en: "default" },
  desc: { zh: "降序", en: "desc" },
  asc: { zh: "升序", en: "asc" },
  limitLabel: { zh: "前N条", en: "limit" },
  apply: { zh: "重新查询", en: "Run" },
  user: { zh: "身份", en: "User" },
  privacyNote: { zh: "隐私保护：{n} 行分组样本少于 {k}，相关数值已隐藏。", en: "Privacy: {n} rows with fewer than {k} cases were masked." },
  conf_high: { zh: "高置信", en: "High confidence" },
  conf_medium: { zh: "待确认", en: "Please confirm" },
  conf_low: { zh: "低置信", en: "Low confidence" },
  confidence: { zh: "置信度", en: "confidence" },
  cannotDetermine: { zh: "无法确定", en: "Cannot determine" },
  asUnderstood: { zh: "当前理解", en: "as understood" },
  alternative: { zh: "另一种理解", en: "alternative" },
  pleaseConfirm: { zh: "置信度中等，请核对上方口径；不对可以修改或转人工。", en: "Medium confidence: please check the interpretation; edit it or ask an analyst if it is wrong." },
  helpful: { zh: "有帮助", en: "Helpful" },
  wrong: { zh: "答错了", en: "Wrong" },
  whatsWrong: { zh: "哪里不对？（可选）", en: "What is wrong? (optional)" },
  submit: { zh: "提交", en: "Submit" },
  askAnalyst: { zh: "转人工", en: "Ask an analyst" },
  thanks: { zh: "感谢反馈", en: "Thanks for the feedback" },
  sentToAnalyst: { zh: "已转交数据分析师，工单", en: "Sent to a data analyst, ticket" },
  reviewQueue: { zh: "人工审核", en: "Review queue" },
  myTickets: { zh: "我的工单", en: "My tickets" },
  backToChat: { zh: "返回问答", en: "Back to chat" },
  refresh: { zh: "刷新", en: "Refresh" },
  noTickets: { zh: "暂无工单", en: "No tickets" },
  status_open: { zh: "待处理", en: "Open" },
  status_resolved: { zh: "已处理", en: "Resolved" },
  status_dismissed: { zh: "已关闭", en: "Dismissed" },
  status_all: { zh: "全部", en: "All" },
  src_auto_low_confidence: { zh: "低置信自动转人工", en: "Auto: low confidence" },
  src_user_feedback: { zh: "用户点踩", en: "User: thumbs down" },
  src_user_escalation: { zh: "用户转人工", en: "User escalation" },
  aiSql: { zh: "AI 生成的 SQL", en: "AI SQL" },
  resolve: { zh: "处理", en: "Resolve" },
  dismiss: { zh: "关闭", en: "Dismiss" },
  replyNote: { zh: "回复提问人（可选）", en: "Reply to the asker (optional)" },
  toExamples: { zh: "加入示例（下次自动参考）", en: "Add as example" },
  toEval: { zh: "加入评测集", en: "Add to eval set" },
  promotedTo: { zh: "已沉淀到", en: "Promoted to" },
  resolveHint: { zh: "设置正确口径后点“重新查询”提交：会先校验能否执行，再回复提问人并按勾选沉淀。", en: "Set the correct interpretation and press Run: it is validated by running it, then sent to the asker and promoted as ticked." },
  anomaly: { zh: "异动", en: "Anomaly" },
  thinking: { zh: "正在思考…", en: "Thinking…" },
  interpreting: { zh: "正在解读结果…", en: "Interpreting the result…" },
  deriveLabel: { zh: "对比", en: "Compare" },
  noComparison: { zh: "不对比", en: "none" },
  yoy: { zh: "同比（去年同期）", en: "Year over year" },
  pop: { zh: "环比（上一期）", en: "Period over period" },
  shareOfTotal: { zh: "显示占比", en: "Share of total" },
  cancel: { zh: "取消", en: "Cancel" },
  collapse: { zh: "收起侧栏", en: "Collapse sidebar" },
  expand: { zh: "展开侧栏", en: "Expand sidebar" },
  untitled: { zh: "未命名对话", en: "Untitled" },
  delete: { zh: "删除", en: "Delete" },
  noHistory: { zh: "还没有对话记录", en: "No conversations yet" },
  today: { zh: "今天", en: "Today" },
  last7: { zh: "最近 7 天", en: "Previous 7 days" },
  earlier: { zh: "更早", en: "Earlier" },
  guest: { zh: "未登录", en: "Not signed in" },
  dark: { zh: "深色", en: "Dark" },
  light: { zh: "浅色", en: "Light" },
  connecting: { zh: "正在连接后端服务…", en: "Connecting to the backend…" },
  enterHint: { zh: "Enter 发送 · Shift+Enter 换行", en: "Enter to send · Shift+Enter for a new line" },
  stop: { zh: "停止", en: "Stop" },
  stopped: { zh: "已停止生成。", en: "Stopped." },
  brandSub: { zh: "AskData", en: "Trusted data agent" },
  online: { zh: "已连接", en: "Connected" },
  auto: { zh: "自动", en: "Auto" },
  appearanceAuto: { zh: "自动：白天（7:00–19:00）墨蓝 + 青灰浅色，晚上石墨 + 暗金深色", en: "Auto: ink + teal light by day (7:00–19:00), graphite + gold dark at night" },
  palette: { zh: "配色", en: "Palette" },
  palette_ink: { zh: "墨蓝 + 青灰", en: "Ink + slate teal" },
  palette_gold: { zh: "石墨 + 暗金", en: "Graphite + muted gold" },
  language: { zh: "界面语言", en: "Language" },
  heroEyebrow: { zh: "可信问数智能体 · 语义层驱动", en: "Trusted data agent · semantic layer" },
  statMetrics: { zh: "治理指标", en: "Governed metrics" },
  statDims: { zh: "可分析维度", en: "Dimensions" },
  statTables: { zh: "数据表", en: "Tables" },
  statDomains: { zh: "数据域", en: "Domains" },
  statSecure: { zh: "行级权限", en: "Row-level security" },
  on: { zh: "已启用", en: "On" },
  tryThese: { zh: "从这里开始", en: "Start here" },
  heroSub: { zh: "今天想问点什么数据？", en: "What would you like to know from your data?" },
  morning: { zh: "早上好。", en: "Good morning." },
  noon: { zh: "中午好。", en: "Good afternoon." },
  afternoon: { zh: "下午好。", en: "Good afternoon." },
  evening: { zh: "晚上好。", en: "Good evening." },
  card_trend: { zh: "看趋势", en: "See a trend" },
  card_rank: { zh: "看排行", en: "Rank" },
  card_compare: { zh: "做对比", en: "Compare" },
  card_share: { zh: "看占比", en: "Share" },
  card_why: { zh: "找原因", en: "Find the cause" },
  card_ask: { zh: "问个数", en: "Ask a number" },
  moreExamples: { zh: "更多示例", en: "More examples" },
  less: { zh: "收起", en: "Less" },
  governedCount: { zh: "{n} 个已治理指标", en: "{n} governed metrics" },
  disclaimer: { zh: "数字来自语义层编译的 SQL；口径可在每条回答下查看和修改。", en: "Numbers come from SQL compiled by the semantic layer; check or edit the interpretation under each answer." },
  followUps: { zh: "接着问", en: "Follow up" },
  switchPersona: { zh: "切换身份", en: "Switch persona" },
  reviewerTag: { zh: "审核员", en: "Reviewer" },
  personaHint: { zh: "演示身份：不同身份能看的数据域、角色和数据范围不同（行级权限）。", en: "Demo personas: each sees different domains, roles and rows (row-level security)." },
  hintsTitle: { zh: "输入提示", en: "Suggestions" },
  hintsKeys: { zh: "↑↓ 选择 · Tab 补全 · Esc 关闭", en: "↑↓ select · Tab complete · Esc close" },
  kind_metric: { zh: "指标", en: "Metric" },
  kind_dimension: { zh: "维度", en: "Dim" },
  kind_value: { zh: "取值", en: "Value" },
  kind_time: { zh: "时间", en: "Time" },
  kind_question: { zh: "问题", en: "Ask" },
  dictTitle: { zh: "可以问的指标与维度", en: "Metrics and dimensions you can ask about" },
  dictButton: { zh: "指标字典", en: "Dictionary" },
  timeAndAnalysis: { zh: "时间与分析", en: "Time and analysis" },
  byPrefix: { zh: "按", en: "by " },
  noAccess: { zh: "当前身份没有可访问的数据域，请在右上角切换身份。", en: "This persona has no domains; switch persona at the top right." },
  dataScope: { zh: "数据范围", en: "Data scope" },
  downloadCsv: { zh: "下载 CSV", en: "Download CSV" },
};

export function t(key) {
  const s = STRINGS[key];
  return s ? s[uiLang.value] || s.en : key;
}

// Pick the UI-language variant of a {zh, en} object from the API.
export function pick(obj) {
  if (!obj) return "";
  if (typeof obj === "string") return obj;
  return obj[uiLang.value] || obj.en || obj.zh || "";
}

export function formatValue(v, format) {
  if (v === null || v === undefined || v === "") return "—";
  if (typeof v !== "number") return String(v);
  const locale = uiLang.value === "zh" ? "zh-CN" : "en-US";
  switch (format) {
    case "percent":
    case "rate":
      return (v * 100).toLocaleString(locale, { maximumFractionDigits: 2 }) + "%";
    case "currency":
      return v.toLocaleString(locale, { maximumFractionDigits: 2, minimumFractionDigits: Math.abs(v) < 1000 ? 2 : 0 });
    case "count":
      return Math.round(v).toLocaleString(locale);
    case "days":
      return v.toLocaleString(locale, { maximumFractionDigits: 2 });
    default:
      return Number.isInteger(v) ? v.toLocaleString(locale) : v.toLocaleString(locale, { maximumFractionDigits: 4 });
  }
}

export function compactValue(v, format) {
  if (typeof v !== "number") return String(v ?? "");
  if (format === "percent" || format === "rate") return (v * 100).toFixed(Math.abs(v) < 0.1 ? 2 : 1) + "%";
  const abs = Math.abs(v);
  if (uiLang.value === "zh") {
    if (abs >= 1e8) return (v / 1e8).toFixed(2) + "亿";
    if (abs >= 1e4) return (v / 1e4).toFixed(1) + "万";
  } else {
    if (abs >= 1e9) return (v / 1e9).toFixed(2) + "B";
    if (abs >= 1e6) return (v / 1e6).toFixed(1) + "M";
    if (abs >= 1e3) return (v / 1e3).toFixed(1) + "K";
  }
  return Number.isInteger(v) ? String(v) : v.toFixed(2);
}

// 按问题内容给建议卡片起标题 / Title a suggestion card by what the question asks for
export function cardKind(q) {
  const s = String(q).toLowerCase();
  if (/为什么|原因|归因|驱动|why|driver|cause/.test(s)) return "card_why";
  if (/同比|环比|对比|相比|yoy|year over year|compare|vs\b/.test(s)) return "card_compare";
  if (/前\s*\d|排名|排行|最高|最多|top|highest|rank/.test(s)) return "card_rank";
  if (/趋势|变化|走势|按年|按季度|每月|每个月|月末|按月|每周|按周|每天|按天|trend|monthly|weekly|daily|by month|each month|month-end|over time/.test(s)) return "card_trend";
  if (/占比|份额|share|proportion/.test(s)) return "card_share";
  return "card_ask";
}
