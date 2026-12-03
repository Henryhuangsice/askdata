# 智能问数 AskData · 前端 / Web UI

Vue 3 + Vite + vue-router + ECharts + markdown-it。中英双语，深色/浅色主题。

- 侧边栏会话历史（保存在浏览器本地），顶栏数据域切换与演示身份切换（显示角色与行级数据范围）
- 顶栏右侧“中 / EN”切换界面语言；演示模式首次打开默认使用第一个演示身份
- 外观：两套配色“墨蓝 + 青灰”与“石墨 + 暗金”，各有深浅色（`style.css` 主题变量）。默认“自动”：白天（7:00–19:00）墨蓝浅色，晚上暗金深色；顶栏可手动选配色和深浅色，点“自动”恢复
- 品牌：坐标轴 + 上升折线图标（`components/BrandMark.vue`）；完整 logo 见 `docs/brand/`（`logo.svg` 浅色背景、`logo-dark.svg` 深色背景、`mark.svg` 单独图标）
- 输入提示（指标、维度、取值、时间词补全）与指标字典；回答后给出带确定口径的追问建议
- 流式输出：步骤实时状态、解读逐字输出、回答期间输入框边框流光；可随时停止
- 结果卡片：口径说明与编辑、图表/表格切换、CSV 下载、SQL 查看、置信度与人工审核入口

```bash
npm install && npm run dev
```

开发服务器把 `/api` 代理到 `http://localhost:8000`（见 `vite.config.js`）。
The dev server proxies `/api` to `http://localhost:8000`.
