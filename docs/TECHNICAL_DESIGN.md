# 智能问数 AskData 技术文档 / Technical Design

| 项 | 内容 |
|---|---|
| 产品 | 智能问数 AskData · 多领域可信问数智能体 |
| 版本 | v1.0（2026-12） |
| 范围 | 后端 `data-agent/`、前端 `data-agent-fronted/` |
| 相关文档 | [产品需求文档](PRD.md) · [后端 README](../data-agent/README.md) |

---

## 1. 概述 / Overview

智能问数把自然语言问题转换为可执行、可审计的 SQL，并把结果、口径和置信度一起返回给用户。核心设计原则：

1. **大模型只负责理解意图，不负责写口径。** 指标公式、关联路径、时间逻辑都在语义层里定义，由编译器确定性生成 SQL。
2. **安全在执行之前。** 无论 SQL 来自编译器还是大模型，都要经过同一个 AST 级网关，行级权限在这里注入，大模型无法绕过。
3. **用规则纠正可预期的错误，用置信度兜住不可预期的错误。** 计划先按问题原文纠偏；纠偏幅度、执行路径、多次规划是否一致、结果是否正常，共同决定置信度。
4. **没把握就不给数字。** 低置信直接回复“无法确定”，给出可选理解并转人工；人工结论沉淀为示例和评测用例。
5. **全链路中英双语。** 语言识别、双语关键词、双语同义词与取值、按提问语言输出列名与解读、界面切换。

## 2. 系统架构 / Architecture

```mermaid
flowchart LR
  subgraph Client[前端 Vue 3]
    UI[对话 · 口径编辑 · 图表 · 审核台]
  end
  subgraph API[FastAPI]
    Q[/api/query SSE/]
    D[/api/domains · catalog/]
    A[/api/auth/*/]
    R[/api/review/* · feedback/]
    M[/api/metrics · health/]
  end
  subgraph Agent[LangGraph 智能体]
    N[节点：理解 → 召回 → 上下文 → 规划 → 编译/归因/兜底 → 网关 → 执行 → 评估 → 解读]
  end
  subgraph Core[领域运行时 DomainRuntime]
    SM[语义模型 YAML]
    RP[计划纠偏 Repairer]
    G[SQL 网关 + RLS]
  end
  subgraph Data[数据与检索]
    W[(数仓 MySQL / DuckDB)]
    V[(Qdrant 向量)]
    E[(Elasticsearch BM25)]
    L[内存词法索引]
  end
  subgraph Ops[运维]
    AU[审计 JSONL]
    RV[(审核库 SQLite)]
    C[TTL 结果缓存]
  end
  LLM[[OpenAI 兼容大模型<br/>主模型 + 快模型]]
  UI -->|HTTP / SSE| API
  Q --> Agent
  Agent --> Core
  Agent --> LLM
  Agent --> V & E & L
  G --> W
  Agent --> AU & RV & C
  R --> RV
```

### 2.1 技术栈 / Stack

| 层 | 选型 | 说明 |
|---|---|---|
| 智能体编排 | LangGraph `StateGraph` + Runtime context | 节点通过 `get_stream_writer` 推送自定义事件 |
| Web 服务 | FastAPI + SSE (`StreamingResponse`) | 单接口流式返回全过程 |
| 大模型 | LangChain `init_chat_model`（OpenAI 兼容） | 主模型规划/写 SQL，快模型理解/解读；客户端限速 + 429 重试 |
| SQL 解析 | sqlglot | AST 级校验与改写 |
| 数仓 | MySQL（asyncmy，只读账号）/ DuckDB（离线） | 两种后端同一套语义层 |
| 检索 | Qdrant + Elasticsearch + 内存词法，RRF 融合 | 离线模式只用内存词法 |
| 存储 | SQLite（审核工单、反馈）、JSONL（审计） | 生产可换元数据库 |
| 前端 | Vue 3 + Vite + vue-router + ECharts + markdown-it | 无 UI 组件库 |

### 2.2 代码结构 / Layout

```
data-agent/
├── main.py                    FastAPI 入口
├── conf/                      app_config.yaml（支持环境变量插值）、demo_users.yaml
├── domains/<name>/            semantic_model.yaml · examples.yaml · eval.yaml（+ *_learned.yaml）
├── prompts/                   understand · plan_query · generate_sql · correct_sql · answer
├── app/
│   ├── agent/                 graph.py · nodes.py · state.py · context.py · llm.py · charts.py · confidence.py
│   ├── semantic/              model.py · compiler.py · advanced.py · explain.py · timeparse.py · repair.py
│   ├── safety/                sql_guard.py · privacy.py
│   ├── analysis/              attribution.py · anomaly.py
│   ├── retrieval/             documents.py · lexical.py · hybrid.py
│   ├── warehouse/             executor.py
│   ├── review/                store.py · learning.py
│   ├── core/                  registry.py · auth.py · cache.py · observability.py · lifespan.py · i18n.py
│   ├── api/routers/           query_router.py · review_router.py
│   ├── eval/                  runner.py · analysis.py · compare.py · datasets.py · duckdb_loader.py
│   └── datagen/               medical.py · finance.py（合成数据）
├── deploy/                    docker-compose.yaml · mysql/ 初始化脚本
└── tests/                     离线测试（381 项）
data-agent-fronted/src/
├── App.vue                    外壳：侧边栏、会话历史、主题与语言
├── store.js                   全局状态：登录、数据域、角色、会话持久化
├── views/                     ChatView.vue（对话）· ReviewView.vue（审核）
└── components/                Composer · TurnView · ChartView · PlanEditor · PersonaMenu · ReviewConsole
```

## 3. 智能体流程 / Agent pipeline

```mermaid
flowchart TD
  Q[问题 + 历史] --> U[understand<br/>意图 · 独立问题改写 · 中英关键词]
  U -->|chitchat / clarify / out_of_scope| RS[respond]
  U -->|data_query| RT[retrieve<br/>指标 · 字段 · 取值 · 示例]
  PL0[用户给定口径 plan] --> UP[use_plan]
  RT --> BC[build_context]
  BC --> P[plan<br/>语义查询 JSON<br/>+ 可选一致性采样]
  P -->|semantic| CS[compile_sql<br/>纠偏 → 编译]
  UP --> CS
  P -->|why 类问题| AT[attribute<br/>驱动因素拆解]
  P -->|语义层表达不了| GS[generate_sql<br/>大模型兜底]
  CS -->|编译失败| GS
  CS --> GD[guard<br/>AST 网关 + RLS + LIMIT]
  GS --> GD
  GD -->|不通过| CR[correct_sql] --> GD
  GD --> EX[execute<br/>只读 · 超时 · 缓存 · 小样本抑制]
  EX -->|执行错误| CR
  EX --> AS[assess<br/>置信度]
  AT --> AS
  AS -->|low| AB[abstain<br/>候选理解 + 工单]
  AS -->|high / medium| AN[answer<br/>图表 · 异常 · 流式解读]
```

| 节点 | 作用 | 大模型调用 |
|---|---|---|
| understand | 识别意图（取数 / 闲聊 / 需澄清 / 超范围），结合历史改写为独立问题，产出中英关键词 | 快模型 1 次 |
| retrieve | 混合召回指标、字段、取值、few-shot 示例 | 无（向量模型除外） |
| build_context | 组装 schema（列数 ≤ 90 时全量）、指标、取值、示例 | 无 |
| plan | 产出语义查询 JSON；领域开启一致性校验时额外独立采样 N 次 | 主模型 1 + N 次 |
| compile_sql | 计划纠偏 → 编译为 SQL；无可用指标时拒答 | 无 |
| attribute | “为什么涨/跌”类问题：shift-share 拆解驱动因素 | 无 |
| generate_sql / correct_sql | 语义层表达不了时由大模型写 SQL；网关或执行报错时修正（默认最多 2 次） | 主模型 |
| guard | AST 校验与改写 | 无 |
| execute | 只读执行、结果缓存、医疗小样本打码 | 无 |
| assess | 计算置信度与档位；低置信生成候选理解与工单 | 无 |
| answer | 图表规则、异常检测、逐字流式解读 | 快模型 1 次 |

典型指标类问题共 3 次大模型调用（理解、规划、解读），开启一致性校验的领域再加 N 次。

### 3.1 流式事件 / SSE events

`POST /api/query` 返回 `text/event-stream`，每行 `data: {json}`：

| type | 内容 |
|---|---|
| `start` | `request_id` |
| `progress` | `step`、`status`（running / success / error）、双语 `label`、`detail`、`attempt` |
| `plan` | 最终语义查询 `query` 与双语口径说明 `explanation` |
| `sql` | `sql`、`source`（semantic / llm） |
| `result` | `columns`、`rows` |
| `chart` | 图表规格：`type`（kpi / line / bar / table）、`x`、`y`、`series`、`horizontal`、`formats` |
| `insights` | 异常点 `anomalies` |
| `privacy` | 被打码的行数与阈值 |
| `confidence` | `level`、`score`、`reasons`（双语） |
| `abstain` | 无法确定：`message`、`reasons`、`candidates`（可选理解及其计划）、`ticket_id` |
| `message` | 闲聊、澄清、拒答文本 |
| `answer_delta` / `answer` | 解读的增量文本 / 完整文本 |
| `error` | 双语错误信息 |
| `done` | 总耗时、分步耗时、LLM 调用次数与 token |

## 4. 语义层 / Semantic layer

### 4.1 领域包 / Domain pack

每个领域一个目录，`semantic_model.yaml` 定义：

- **tables / fields**：中英 label、synonyms、value_synonyms（取值同义词，如“心梗 / AMI / heart attack”）、`references`（外键）、`sensitive`（敏感字段）、`role`（time / dimension / measure）。
- **metrics**：`expression` 只能引用本表字段；`additivity`：`additive` 或 `semi_additive_last`（余额类快照按期末时点取值）；`format`（currency / count / percent / days）。
- **roles**：角色、行级权限条件（如 `department_id = {department_id}`）、能否看敏感字段。
- **privacy**：`min_group_size`、`size_metrics`（医疗默认 10）。
- **confidence**：`high`、`medium` 阈值与 `consistency_samples`。

加载时校验标识符、外键、指标公式、RLS 条件；评测用例的 `gold_plan` 也会被校验。

| 领域 | 指标 | 说明 |
|---|---|---|
| 电商 ecommerce | 7 | GMV、订单数、销量、客单价、购买人数、人均消费、件均价 |
| 医疗 medical | 13 | 出院人次、平均住院日、次均费用、药占比、耗占比、30 天再入院率、住院死亡率、手术率、门急诊量等 |
| 金融 finance | 12 | 贷款余额、不良贷款余额、不良率、关注类占比、拨备覆盖率、拨贷比、逾期率、90 天以上逾期率、在贷笔数（期末时点）；放款金额、放款笔数、加权平均利率（期间流量） |

### 4.2 语义查询 / Semantic query

```json
{
  "metrics": ["gmv"],
  "dimensions": ["dim_region.region_name"],
  "time_grain": "month",
  "time_range": {"start": "2025-01-01", "end": "2025-04-01"},
  "filters": [{"field": "dim_product.category", "op": "=", "value": "手机"}],
  "having": [], "order_by": [], "limit": null,
  "comparison": "yoy",
  "share": false
}
```

`time_range.end` 为开区间。编译器 `compiler.py` 负责：

- **只沿外键方向（多对一）关联**，避免一对多扇出导致金额重复累加；
- **时间粒度**：日 / 周 / 月 / 季 / 年；
- **半可加指标**：季度、年粒度自动取每期最后一个快照；
- **派生分析**（`advanced.py`）：同比 / 环比（用整数期键对齐）、占比（窗口函数）、跨事实表合并（drill-across，各事实表分别聚合后按公共维度 CTE 合并）；
- **输出列**：按提问语言使用中文或英文列名，并记录每列的种类（维度 / 指标），供图表、隐私和置信度使用。

### 4.3 口径说明与编辑 / Explanation and editing

`explain.py` 用规则（不经大模型）把语义查询翻译成中英文口径，例如“指标：成交总额；按 大区；时间：2025-01-01 至 2025-03-31”。前端口径编辑器可修改指标、维度、时间、粒度、筛选、对比、占比，提交后以 `plan` 参数直接执行，跳过理解与规划。`/api/domains/{name}/catalog` 提供编辑器所需的指标、字段、可达关系、取值和粒度。

## 5. 计划纠偏 / Plan repair

`semantic/repair.py` 在编译前修正大模型产出的计划，分两层。

**结构纠偏（PlanRepairer）**：包含区间的结束日期、无人要求的维度、列出全部取值的过滤、互相矛盾的等值过滤、编造的取值、对时间列做过滤、用日历表字段代替时间粒度等。

**问题原文对齐（QuestionGroundedRepairer）**：

| 规则 | 说明 | 记录代码 |
|---|---|---|
| 时间与意图解析 | `timeparse.parse_intent` 按规则解析时间范围、粒度、同比/环比、占比、前 N | — |
| 指标证据 | 问题中最长且不重叠的指标短语匹配；与大模型不一致时替换，未提及的去掉 | `metrics_replaced` / `metrics_dropped` |
| 维度证据 | 去掉问题未提及的分组；问题点名的分组补上 | `dims_dropped` / `dims_added` |
| 漏掉拆分 | 问题有“各 / 每个 / 分别 / by …”等拆分提示但无法确定维度 | `missing_breakdown` |
| 取值证据 | 去掉问题里没有的筛选取值；近似匹配取值；中英孪生取值对齐 | `filter_dropped` / `value_linked` |
| 追问继承 | 追问（“那 / 呢 / 换成 / 只看 / instead …”）沿用上一轮分组 | `followup_inherit` |
| 不支持 | 问题点名了语义层没有的维度：拒答而不是乱答 | `unsupported` |

为避免误判：指标短语中的字不算取值证据（如“死亡率”里的“死亡”），表名不算维度证据，筛选取值会先被遮盖再判断拆分提示。

每条修改都带双语说明返回给用户，并作为置信度的扣分依据。

## 6. 置信度与人工干预 / Confidence and human review

### 6.1 评分 / Scoring

`agent/confidence.py` 只用可观测信号，不让大模型自评：

| 信号 | 扣分 |
|---|---|
| `metrics_replaced` | 0.30 |
| `missing_breakdown` | 0.45 |
| `metrics_dropped` / `value_linked` | 0.10 |
| `dims_dropped`（上限 0.16） | 0.08 |
| `dims_added` / `filter_dropped`（上限 0.15）/ `followup_inherit` | 0.05 |
| SQL 由大模型编写 | 0.25 |
| 每次 SQL 自动修正 | 0.10 |
| 多次独立规划不一致 | 0.30 |
| 结果为空 / 指标全为空值 | 0.30 |

用户或分析师指定口径（`plan_locked`）时置信度为 1。

| 档位 | 默认阈值 | 医疗、金融 | 处理 |
|---|---|---|---|
| high | ≥ 0.75 | ≥ 0.80 | 直接回答 |
| medium | ≥ 0.50 | ≥ 0.60 | 回答并标“待确认”，提示核对口径 |
| low | 其余 | 其余 | 不返回数字；给出候选理解（当前理解与各采样的不同理解）；自动建工单 |

**一致性校验**：`plan` 节点额外独立规划 N 次，用 `plan_signature`（指标、维度、时间、粒度、筛选、对比、占比）比较。医疗、金融默认 N=2。实测高置信回答 108/108 正确，代价是平均耗时约 13s → 21s。

### 6.2 审核闭环 / Review loop

```mermaid
sequenceDiagram
  participant U as 提问人
  participant A as 智能问数
  participant S as 审核库
  participant R as 分析师
  U->>A: 提问
  A-->>U: 低置信：无法确定 + 候选理解
  A->>S: 自动建工单（auto_low_confidence）
  U->>S: 👎 / 转人工（user_feedback / user_escalation）
  R->>S: 查看工单（问题、AI 口径、SQL、扣分原因）
  R->>A: 用口径编辑器给出正确口径
  A->>A: 实际执行校验
  A->>S: 关闭工单，回复提问人
  A->>A: 沉淀 examples_learned.yaml（立即生效）/ eval_learned.yaml
```

审核权限来自令牌声明 `reviewer: true`。沉淀的示例在下次召回中作为 few-shot 使用，沉淀的评测用例在下次评测时自动纳入。

## 7. 检索 / Retrieval

- 理解节点一次产出中英关键词，避免逐词调用模型扩词。
- 三路召回：Qdrant 向量（批量向量化）、Elasticsearch BM25（ik 中文分词 / english 分词）、内存词法（离线模式唯一来源），用 RRF 融合。
- 召回对象：指标、字段、维度取值、few-shot 示例。
- 小 schema（列数 ≤ `full_schema_column_threshold`）时把整个脱敏 schema 交给模型，召回只负责取值和示例。
- 跨语言召回建议使用 bge-m3 向量模型；默认模型下主要依靠双语同义词与中英关键词。

## 8. 安全与合规 / Safety and compliance

`safety/sql_guard.py` 基于 sqlglot AST：

1. **只读单语句**：拒绝 DDL / DML、多语句、`INTO OUTFILE`（解析阶段即拒绝）。
2. **表白名单**：只允许本领域语义模型中的表，禁止跨库。
3. **危险函数**：按函数类名识别（如 `SLEEP`、`LOAD_FILE`、`BENCHMARK`）。
4. **敏感字段**：无权限角色查询敏感列时拦截（只检查投影，`COUNT(*)` 不受影响）。
5. **行级权限**：把表引用改写为带过滤条件的子查询，条件中的属性值来自令牌并经转义。
6. **强制 LIMIT**：默认最多 1000 行。
7. **执行侧**：只读数据库账号、只读会话、服务端超时（默认 15s）。

**小样本抑制**（`safety/privacy.py`）：分组结果中样本量小于 `min_group_size` 的行被打码，编译时自动带上隐藏的计数列用于判断。

**身份与权限**（`core/auth.py`）：

| AUTH_MODE | 用途 |
|---|---|
| `jwt` | 生产：令牌声明 `data_access = {domain: {role, attributes}}` 决定可用数据域、角色和行级属性；请求体中的 role / attributes 被忽略 |
| `demo` | 演示：`conf/demo_users.yaml` 的预置身份免密登录，**禁止用于生产** |
| `none` | 仅本地开发 |

**审计**：每次提问写一行 JSONL（用户、数据域、角色与属性、问题、SQL、行数、状态、耗时、LLM 调用与 token）。

## 9. 接口 / API

| 方法 | 路径 | 说明 |
|---|---|---|
| POST | `/api/query` | 提问（SSE）。body：`query`、`domain`、`role`、`attributes`、`history`、可选 `plan` |
| GET | `/api/domains` | 当前身份可用的数据域：中英名称、说明、示例问题、指标、角色、行级属性、是否锁定 |
| GET | `/api/domains/{name}/catalog` | 口径编辑与输入提示所需的指标、字段、取值、可达关系、粒度 |
| GET | `/api/auth/config` | 认证模式；演示模式下列出各演示身份及其数据域、角色、数据范围 |
| POST | `/api/auth/demo-login` | 演示身份登录，返回令牌 |
| GET | `/api/auth/me` | 当前身份、数据权限、是否审核员 |
| POST | `/api/feedback` | 👍 / 👎 反馈，👎 自动建工单 |
| POST | `/api/review/escalate` | 转人工 |
| GET | `/api/review/tickets` | 工单列表（审核员看全部，普通用户看自己的） |
| GET | `/api/review/stats` | 工单与反馈统计 |
| POST | `/api/review/tickets/{id}/resolve` | 以正确口径（或 SQL）关闭工单，可沉淀为示例 / 评测用例 |
| POST | `/api/review/tickets/{id}/dismiss` | 关闭工单 |
| GET | `/api/metrics` | p50 / p95 延迟、路径占比、平均 LLM 调用、缓存命中率 |
| GET | `/api/health` | 健康检查 |

## 10. 前端 / Frontend

| 模块 | 说明 |
|---|---|
| `App.vue` | 侧边栏：新对话、按“今天 / 最近 7 天 / 更早”分组的会话历史、审核入口、语言与主题；窄屏自动收起 |
| `store.js` | 登录与演示身份切换、数据域与目录缓存、会话持久化到 localStorage（每轮最多存 200 行结果，配额不足时只保留最新会话） |
| `ChatView.vue` | 顶栏数据域标签与身份菜单；空白页问候语与建议卡片；SSE 解析与事件分发；停止生成（AbortController）；只在用户位于底部时自动滚动 |
| `Composer.vue` | 自适应输入框；回答期间边框流光（`@property` 动画的 conic-gradient + mask 环）；输入提示（指标、维度、取值、时间词、示例问题，键盘可选）；指标字典；中文输入法组字期间不触发发送 |
| `TurnView.vue` | 实时步骤状态、置信度、无法确定卡片、待确认提示、Markdown 流式解读（光标始终在最后一个字后）、口径说明与编辑、图表/表格、CSV 下载、SQL、反馈与转人工、追问建议 |
| `ChartView.vue` | ECharts（按需引入）：KPI 卡片、折线、柱状、横向条形、分组系列；异常点标记、数据多时可缩放、保存图片；随主题与语言重绘 |
| `PersonaMenu.vue` | 显示当前身份、角色和行级数据范围；切换演示身份；无登录模式下直接选择角色和属性 |
| `PlanEditor.vue` / `ReviewConsole.vue` | 口径编辑器、人工审核台 |

**追问建议**由当前回答的口径直接生成（只看某个取值、按另一维度拆分、按月看、换成同表其他指标），点击时连同确定的口径一起提交，不经大模型规划，因此稳定且快。

**主题**：所有颜色走 CSS 变量（`style.css` 中的 `[data-theme]`），默认深色。

## 11. 评测 / Evaluation

- **离线测试**（`uv run pytest -q`，381 项，无网络、无 Docker）：每个黄金用例的计划在中英两种语言下编译后与手写 gold SQL 结果一致；网关拦截；RLS 注入与转义；跨语言召回；图表规则；纠偏规则；置信度；审核闭环；流式输出；生产特性。
- **在线评测**（`uv run python -m app.eval.runner --domain all --langs zh,en`）：69 道黄金题 × 中英，含多轮、相对时间、否定、跨语言、快照陷阱、派生分析、拒答等标签。比对参考 Spider / BIRD 的执行准确率，忽略列顺序、列名和多余列，排名题要求顺序一致。失败自动归因为指标错、维度错、过滤或取值错、时间错、排序错、误拒答、应拒答、无谓兜底、网关拦截、低置信未作答等。

| 阶段 | 执行准确率（glm-4-flash，144 次） |
|---|---|
| 基线（原始流程） | 39% |
| 结构纠偏 | 61% |
| 问题原文对齐 | 88% |
| 置信度分级后 | 95% |
| 最近一次（各领域按需开启一致性校验） | 93%，高置信回答全部正确 |

最近一次的薄弱项：否定（67%）、跨事实表（75%）、多轮追问与取值匹配（83%）。

## 12. 部署与运维 / Deployment and operations

### 12.1 两种运行模式 / Run modes

| 组件 | 作用 | 完整模式（Docker） | 离线模式 |
|---|---|---|---|
| 数仓 | 业务数据，智能体以只读账号 `agent_ro` 查询 | MySQL 8.0：`dw`（电商）、`dw_medical`、`dw_finance` | DuckDB 进程内库：启动时用 sqlglot 把同一份 `deploy/mysql/*.sql` 转成 DuckDB 语法载入 |
| 元数据库 | 领域包同步来的表、字段（类型、示例值）、指标、角色目录 | MySQL：`meta.semantic_object`（账号 `askdata`） | 不需要：直接读领域包 YAML 并探查 DuckDB |
| 关键词检索 | BM25 召回指标、字段、取值、示例 | Elasticsearch 8.19 + IK 中文分词 | 内存词法索引 |
| 向量检索 | 语义相似召回 | Qdrant + TEI 向量服务（bge-large-zh-v1.5，1024 维） | 不使用 |
| 融合 | 多路结果合并 | RRF（ES + Qdrant + 内存词法） | 仅内存词法 |
| 审核与审计 | 工单、反馈、审计日志 | SQLite `data/review.db` + `logs/audit.jsonl` | 同左 |

切换方式：`WAREHOUSE_BACKEND=mysql|duckdb`，`RETRIEVAL_BACKEND=hybrid|lexical`，可分别设置（例如 MySQL 数仓 + 内存检索）。语义层、纠偏、网关、置信度在两种模式下完全相同。

### 12.2 完整模式部署 / Full stack

`deploy/docker-compose.yaml`：

| 服务 | 镜像 | 端口 | 说明 |
|---|---|---|---|
| mysql | mysql:8.0 | 3306 | 首次启动执行 `deploy/mysql/` 下脚本：`00_users`（只读账号）、`01_meta`（元数据库）、`10/20/30`（三个数仓建表与合成数据） |
| elasticsearch | 本地构建（`deploy/elasticsearch/Dockerfile`，安装 IK 插件） | 9200 | 单节点、关闭安全认证，仅限内网 |
| qdrant | qdrant/qdrant:v1.16 | 6333 / 6334 | 向量库 |
| embedding | text-embeddings-inference（CPU） | 8081 | `EMBEDDING_MODEL_ID` 默认 `BAAI/bge-large-zh-v1.5`，首次启动下载；可用 `EMBEDDING_MODEL_DIR` 挂载本地模型，或拷进数据卷后设 `EMBEDDING_MODEL_ID=/data/models/...`（见 12.2 末尾表格）；Apple Silicon 用 `EMBEDDING_IMAGE=...:cpu-arm64-latest` |
| kibana | kibana:8.19.10 | 5601 | 仅调试，`--profile debug` 时启动 |

步骤：

1. `cd deploy && docker compose up -d --build`
2. `uv run python -m app.scripts.build_meta_knowledge --domain all`：校验领域包 → 探查数仓（字段类型、示例值、可枚举取值）→ 写入 `meta` → 重建 Qdrant 与 ES 索引。修改领域包或数据后需重新执行。
3. `uv run python main.py`（`WAREHOUSE_BACKEND=mysql`、`RETRIEVAL_BACKEND=hybrid`）。

compose 中的默认密码只用于本机演示；部署到服务器时通过 `MYSQL_ROOT_PASSWORD`、`META_DB_PASSWORD` 覆盖，并同步修改 `deploy/mysql/00_users.sql` 中只读账号的密码与 `.env` 中的 `DW_DB_PASSWORD`。ES 与 Qdrant 未开启认证，不应暴露到公网。

**本机验证（Apple Silicon，Docker Desktop 8 GB）**：四个服务合计约 4 GB 内存；`build_meta_knowledge` 写入 169 个语义对象，ES 1461 条、Qdrant 983 条（取值类只进 ES 与词法索引）；MySQL 数仓上中文黄金题全量 92%，混合检索抽样 24 题 92%。

验证中发现并已修复的问题（只在 MySQL / 混合检索下出现，离线模式测不出）：

| 现象 | 原因 | 处理 |
|---|---|---|
| arm64 上建库报 `the greenlet library is required` | SQLAlchemy 异步引擎依赖 greenlet，arm64 未随依赖安装 | `pyproject.toml` 显式依赖 `greenlet` |
| 金融“期末快照”查询超时（MySQL 3024） | `IN (SELECT MAX(...) GROUP BY 月)` 被 MySQL 改写为逐行相关子查询 | 期末日期先放进派生表，MySQL 只算一次（`compiler.py`、`advanced.py`） |
| 连接池复用时报 `ping() missing ... 'reconnect'` | SQLAlchemy 按已安装的 pymysql 版本决定 `ping()` 参数，与 asyncmy 不兼容 | `mysql_async_engine()` 固定为 `ping(False)` |
| 建索引或并发提问时向量服务返回 429 | TEI 按输入条数计并发上限 | 客户端每批 16 条、最多 4 批并发；compose 中上限调为 64 |
| 向量服务启动卡住、Docker 无响应 | 模型目录挂载自 iCloud 同步的“桌面”目录 | 模型拷入 `askdata_embedding_cache` 数据卷，`EMBEDDING_MODEL_ID=/data/models/...` |

### 12.3 配置 / Configuration

主要配置（`conf/app_config.yaml`，均可用环境变量覆盖）：

| 配置 | 默认 | 说明 |
|---|---|---|
| `LLM_MODEL` / `LLM_BASE_URL` / `LLM_API_KEY` | — | 主模型 |
| `LLM_FAST_MODEL` / `LLM_FAST_BASE_URL` | 同主模型 | 理解与解读用的快模型 |
| `LLM_RPS` | 不限 | 客户端限速，免费模型建议 2 |
| `CONSISTENCY_SAMPLES` | 0 | 全局一致性采样数（领域可覆盖） |
| `agent.max_rows` / `query_timeout_ms` | 1000 / 15000 | 返回行数上限 / 查询超时 |
| `agent.max_correction_attempts` | 2 | SQL 修正次数 |
| `ops.cache_ttl_s` / `cache_max_entries` | 300 / 512 | 结果缓存，键为过网关后的 SQL（已含行级条件，不会串数据） |
| `ops.audit_log` / `ops.review_db` | logs/audit.jsonl / data/review.db | 审计与审核库 |

**私有化**：任何 OpenAI 兼容接口（vLLM、Ollama 部署的 Qwen 等）都可作为主模型或快模型，满足医疗、金融数据不出域。

**可观测**：SSE `done` 事件带分步耗时和 token；`/api/metrics` 汇总延迟分位、路径占比、缓存命中率；接 Langfuse / Prometheus 只需扩展 `core/observability.py`。

## 13. 扩展新领域 / Adding a domain

1. 在数仓建表，或在 `app/datagen` 写合成数据生成器。
2. 编写 `domains/<name>/semantic_model.yaml`（表、字段、外键、指标、角色、隐私、置信度）。
3. 编写 `examples.yaml`（few-shot）和 `eval.yaml`（带 `gold_sql` 与 `gold_plan` 的黄金用例）。
4. 运行 `uv run pytest -q`，加载校验与黄金用例一致性检查会自动覆盖新领域。
5. 运行 `build_meta_knowledge --domain <name>` 构建索引。

## 14. 已知局限 / Known limitations

- 同比 / 环比暂不支持日、周粒度；小样本抑制只覆盖语义层路径，大模型兜底 SQL 与归因明细尚未覆盖。
- 会话历史保存在浏览器本地，换设备不同步；后端仍由前端回传历史。
- 否定、跨事实表、多轮取值匹配仍是主要失败来源。
- 一致性校验会增加约 60% 的延迟和对应的模型调用成本。
- 审核库为 SQLite，生产环境需换成元数据库并做好备份。
