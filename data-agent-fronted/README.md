# 智能问数 AskData · 前端 / Web UI

Vue 3 + Vite + vue-router + ECharts + markdown-it。中英双语，深色/浅色主题。

- 侧边栏会话历史（保存在浏览器本地），顶栏数据域切换与演示身份切换（显示角色与行级数据范围）
- 输入提示（指标、维度、取值、时间词补全）与指标字典；回答后给出带确定口径的追问建议
- 流式输出：步骤实时状态、解读逐字输出、回答期间输入框边框流光；可随时停止
- 结果卡片：口径说明与编辑、图表/表格切换、CSV 下载、SQL 查看、置信度与人工审核入口

```bash
npm install && npm run dev
```

开发服务器把 `/api` 代理到 `http://localhost:8000`（见 `vite.config.js`）。
The dev server proxies `/api` to `http://localhost:8000`.
