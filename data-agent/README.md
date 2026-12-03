# 智能问数 AskData · 多领域可信问数智能体

> 口径说得清，数字才可信。Every number, explained.

技术文档见 [docs/TECHNICAL_DESIGN.md](../docs/TECHNICAL_DESIGN.md)，产品需求文档见 [docs/PRD.md](../docs/PRD.md)。

用中文或英文提问，基于**语义层**生成可信 SQL 的多领域问数智能体（电商 / 医疗 / 金融）。
A bilingual (Chinese / English), multi-domain text-to-SQL agent built on a governed **semantic layer** — e-commerce, healthcare and banking out of the box.

> 定位 / Positioning：它不是数据中台本身，而是数据中台之上的“智能问数层”（ChatBI / Data Agent）：消费中台的元数据与指标口径，向业务提供自然语言取数。
> It is the natural-language access layer on top of a data platform, not the platform itself.

---

## 1. 与原版相比改了什么 / What changed vs. the original

| 方面 Area | 原版 Original | 现在 Now |
|---|---|---|
| 指标口径 Metrics | 文字描述，LLM 自由发挥；AOV 关联错字段 | **语义层**：YAML 定义可执行公式，LLM 只选“指标+维度+过滤+时间”，由编译器确定性生成 SQL；AOV 已修正 |
| 语言 Language | 仅中文 | 全链路中英双语：语言识别、双语关键词、双语同义词与取值同义词、按提问语言输出列名与解读、界面中英切换 |
| 领域 Domains | 1 个电商小样例 | 3 个领域包：电商、医疗（医院运营）、金融（银行信贷），含合成数据生成器 |
| 安全 Safety | 仅靠提示词“只读” | AST 级 SQL 网关：只读单语句、表白名单、危险函数/敏感字段拦截、**行级权限注入**、强制 LIMIT、只读账号 + 服务端超时 |
| 召回 Retrieval | 每个关键词串行调用向量；3 次 LLM 扩词 | 1 次 LLM 产出中英关键词；向量批量计算；Qdrant + ES(BM25, ik/english) + 内存词法，RRF 融合 |
| 流程 Flow | 6 次 LLM 调用，SQL 修正 1 次且不复检 | 指标类问题 3 次 LLM（理解/规划/解读）；兜底生成 SQL；校验⇄修正循环（可配置次数），每次修正都重新过网关 |
| 交互 Interaction | 单轮，表格 | 多轮追问改写、澄清/闲聊识别、自动图表（KPI/折线/柱状/横向条形）、SQL 来源标识、步骤可追溯 |
| 可信 Trust | — | **口径说明 + 可编辑口径**：规则生成中英文口径说明；用户可直接改指标/维度/时间/筛选/对比后重算（不经大模型） |
| 分析 Analysis | 只能取数 | **派生分析**：同比、环比、占比、跨事实表合并；**异动归因**：比率指标 shift-share（费率+结构效应）拆解驱动因素；时间序列稳健异常检测 |
| 质量 Quality | 无测试与评测 | 204 项离线测试（DuckDB + 假 LLM）；69 道黄金题 × 中英 = 138 次评测（含多轮、拒答、派生分析难例），失败自动归因 |
| 生产 Production | 密钥写在配置里 | 环境变量；JWT 身份与数据权限（角色/行级属性来自令牌）；审计日志；LLM 调用与 token 统计、分步耗时、`/api/metrics`；按安全 SQL 缓存；快慢模型路由（可私有化）；医疗小样本抑制；DuckDB 离线模式 |

## 2. 架构 / Architecture

```mermaid
flowchart LR
  E[已编辑口径<br/>edited plan] --> CO
  Q[问题 Question<br/>zh / en] --> U[understand<br/>意图·改写·中英关键词]
  U -->|chitchat / clarify / out_of_scope| R[respond]
  U -->|data_query| RT[retrieve<br/>Qdrant + ES + lexical · RRF]
  RT --> C[build_context<br/>schema · metrics · values · few-shot]
  C --> P[plan<br/>semantic query JSON]
  P -->|semantic| CO[compile<br/>确定性编译 · 同比/环比/占比/跨表]
  P -->|why? 归因| AT[attribute<br/>驱动因素拆解] --> A
  P -->|not expressible| G[generate_sql<br/>LLM 兜底]
  CO -->|compile error| G
  CO --> GD[guard<br/>AST 安全网关 + RLS + EXPLAIN]
  G --> GD
  GD -->|error| FX[correct_sql] --> GD
  GD --> EX[execute<br/>只读 + 超时]
  EX -->|error| FX
  EX --> A[answer<br/>小样本抑制 · 图表 · 异常 · 解读]
```

关键设计 / Key design decisions:

- **语义层优先 Semantic layer first**（参考 Snowflake Cortex Analyst、dbt MetricFlow、Cube）：指标公式、关联路径、时间逻辑都由编译器保证；LLM 只做“翻译意图”。表达不了的问题（明细列表、同比等）才让 LLM 写 SQL，且必须使用治理过的指标公式。
- **只沿外键方向关联 Many-to-one joins only**：避免一对多“扇出”导致金额重复累加。
- **半可加指标 Semi-additive metrics**：余额类快照指标按期末时点取值（季度/年粒度自动取各期最后一个快照），不会把 12 个月余额加在一起。
- **小 schema 全量给模型 Full schema when small**：列数 ≤ 阈值时把整个（脱敏后）schema 交给模型，召回只负责取值与示例，准确率更高；大 schema 才裁剪。
- **安全在执行前 Safety before execution**：无论 SQL 来自编译器还是 LLM，都经过同一个网关；行级权限通过改写表引用为过滤子查询注入，LLM 无法绕过。

## 3. 目录 / Layout

```
data-agent/
├── app/
│   ├── semantic/      model.py（语义模型）, compiler.py（语义查询 → SQL）, advanced.py（同比/环比/占比/跨表）, explain.py（口径说明）
│   ├── analysis/      attribution.py（异动归因）, anomaly.py（异常检测）
│   ├── safety/        sql_guard.py（AST 网关、RLS、LIMIT）, privacy.py（小样本抑制）
│   ├── agent/         graph.py, nodes.py, charts.py, llm.py
│   ├── retrieval/     documents.py, lexical.py, hybrid.py（Qdrant + ES + RRF）
│   ├── warehouse/     executor.py（MySQL 只读 / DuckDB 离线）
│   ├── core/          registry.py, auth.py（JWT/数据权限）, observability.py（用量/耗时/审计/指标）, cache.py, i18n.py
│   ├── datagen/       medical.py, finance.py（合成数据生成器）
│   ├── eval/          runner.py（在线评测）, analysis.py（失败归因）, compare.py, datasets.py
│   └── scripts/       build_meta_knowledge.py
├── domains/<name>/    semantic_model.yaml · examples.yaml · eval.yaml
├── prompts/           understand · plan_query · generate_sql · correct_sql · answer
├── deploy/            docker-compose.yaml, mysql/（账号、元数据库、三个数仓初始化脚本）
└── tests/             离线测试 offline tests
```

## 4. 快速开始 / Quick start

### A. 离线模式（无需 Docker）/ Offline mode, no Docker

只需要一个 OpenAI 兼容的大模型接口。数据用内置的合成数据集在进程内（DuckDB）运行。
Only an OpenAI-compatible LLM endpoint is needed; the bundled datasets run in-process on DuckDB.

```bash
cp .env.example .env   # 填写 LLM_API_KEY / LLM_MODEL / LLM_BASE_URL
```

```bash
WAREHOUSE_BACKEND=duckdb RETRIEVAL_BACKEND=lexical uv run python main.py
```

```bash
cd ../data-agent-fronted && npm install && npm run dev
```

### B. 完整模式 / Full stack (MySQL + Qdrant + Elasticsearch + TEI)

```bash
cd deploy && docker compose up -d
```

```bash
uv run python -m app.scripts.build_meta_knowledge --domain all
```

```bash
uv run python main.py
```

`deploy/mysql` 会创建：`meta`（元数据目录，账号 `askdata`）、`dw`（电商）、`dw_medical`、`dw_finance`，以及只读账号 `agent_ro`。Apple Silicon 启动前设置 `EMBEDDING_IMAGE=ghcr.io/huggingface/text-embeddings-inference:cpu-arm64-latest`；两种模式的区别见[根目录 README](../README.md#两种运行模式--two-run-modes)。
Re-generate the synthetic datasets with `uv run python -m app.datagen.medical` / `app.datagen.finance`.

> 跨语言召回建议把向量模型换成 **BAAI/bge-m3**（同为 1024 维）：下载后设置 `EMBEDDING_MODEL_DIR`。默认 bge-large-zh-v1.5 也可用，跨语言主要靠双语同义词 + 中英关键词 + ES 英文分词兜底。

## 5. 测试与评测 / Tests & evaluation

```bash
uv run pytest -q
```

离线测试（无网络、无 Docker，约 7 秒）覆盖：每个黄金用例的语义计划在中英两种语言下编译后，与**手写 gold SQL 结果一致**；SQL 网关拦截写操作/跨库/危险函数/敏感字段，RLS 注入与转义；中英跨语言取值与指标召回；图表规则；整条智能体流程（语义路径、兜底 SQL + 自我修正、PII 拦截、闲聊/澄清、LLM 故障降级）。

在线评测（真实大模型）/ Online evaluation with a real LLM:

```bash
uv run python -m app.eval.runner --domain all --langs zh,en
```

输出 `reports/eval_<时间>.md`：按“领域 × 语言”统计执行准确率、走语义层的比例、修正率、平均耗时；按难度和能力标签（多轮、相对时间、否定、跨语言、快照陷阱、派生分析、拒答……）分别统计；失败用例自动归因为“指标错 / 维度错 / 过滤或取值错 / 时间错 / 排序错 / 误拒答 / 应拒答 / 无谓兜底 / 网关拦截 / SQL 或 LLM 错误”，直接告诉你下一步该改哪里。比对规则参考 Spider/BIRD 的 execution accuracy，忽略列顺序/列名/多余列，排名题要求顺序一致。

## 6. 生产部署要点 / Production notes

| 能力 | 说明 |
|---|---|
| 身份与数据权限 | `AUTH_MODE=jwt`：令牌声明 `data_access = {domain: {role, attributes}}` 决定可用数据域、角色和行级权限属性，请求体里的 role/attributes 被忽略（防越权）。`AUTH_MODE=demo` 用 `conf/demo_users.yaml` 的预置身份免密登录，**仅限演示**；`none` 仅限本地开发。 |
| 审计 | 每次提问写一行 JSONL 到 `logs/audit.jsonl`：用户、数据域、角色与属性、问题、执行的 SQL、行数、状态、耗时、LLM 调用与 token。 |
| 可观测 | SSE `done` 事件带分步耗时与 token；`GET /api/metrics` 给出 p50/p95 延迟、路径占比（语义层/LLM/归因）、平均 LLM 调用、缓存命中率。接 Langfuse/Prometheus 只需在 `app/core/observability.py` 增加回调或导出。 |
| 缓存 | 以“过网关后的 SQL”为键缓存结果（已含行级权限条件，不同权限不会串数据），TTL 与容量见 `ops.*`。 |
| 模型路由与私有化 | `LLM_FAST_MODEL` / `LLM_FAST_BASE_URL`：理解与解读用快模型，规划与 SQL 用主模型；任何 OpenAI 兼容接口均可（vLLM/Ollama 部署的 Qwen 等），满足医疗、金融数据不出域。 |
| 小样本抑制 | 领域包 `privacy.min_group_size` + `size_metrics`：分组结果中人次少于阈值的行被打码（医疗默认 10），编译时自动带上隐藏的人次列用于判断。 |

## 7. 置信度与人工干预 / Confidence and human-in-the-loop

没把握就不答：每次回答都由可观测信号算出置信度（不靠大模型自评），分三档处理。
Never guess a number: every answer gets a confidence score from observable signals, handled in three tiers.

| 信号 Signal | 说明 |
|---|---|
| 问题对齐 | 计划被规则纠偏的程度：指标被替换、维度/筛选被去掉、取值近似匹配、疑似漏掉拆分维度 |
| 路径 | 语义层编译 vs. 大模型自写 SQL；SQL 自动修正次数 |
| 一致性 | 每题额外独立规划 N 次，理解不一致则降分。按领域配置 `confidence.consistency_samples`：医疗、金融默认 2，电商跟随全局 `CONSISTENCY_SAMPLES`（默认 0） |
| 结果 | 空结果、指标全为空值 |

| 档位 | 阈值（默认 / 医疗金融） | 处理 |
|---|---|---|
| 高 | ≥ 0.75 / 0.80 | 直接回答 |
| 中 | ≥ 0.50 / 0.60 | 给出结果但标“待确认”，提示核对口径，可一键修改或转人工 |
| 低 | 其余 | **不给数字**，回复“无法确定”，列出可选理解（点击即按该口径查询），并自动生成工单 |

实测（glm-4-flash，144 次中英评测）：开启一致性校验后，“高置信”回答 108 个全部正确（未开启时 127 个中有 7 个错答），原有错答全部降为待确认或转人工；代价是每题多 2 次模型调用、平均耗时约 13s → 21s，少量正确答案被降为待确认。因此只在答错代价高的医疗、金融默认开启。

人工闭环：低置信自动转人工、用户 👎 或“转人工”都会进入审核队列（`/api/review/*`，前端“人工审核”）。分析师用口径编辑器给出正确口径（系统先实际执行校验），回复提问人，并可一键沉淀为 few-shot 示例（`examples_learned.yaml`，立即生效）和评测用例（`eval_learned.yaml`，下次评测自动纳入）。审核权限来自令牌声明 `reviewer: true`（演示身份 `data_steward`）。

## 8. 新增一个领域 / Adding a domain

1. 在数仓建表（或用 `app/datagen` 写一个生成器）。
2. 新建 `domains/<name>/semantic_model.yaml`：表、字段（中英 label / synonyms / value_synonyms、`references` 外键、`sensitive`）、指标（`expression` 只引用本表字段，余额类设 `additivity: semi_additive_last`）、角色与行级权限。
3. 写 `examples.yaml`（few-shot）和 `eval.yaml`（黄金用例，带 `gold_sql` 与 `gold_plan`）。
4. `uv run pytest -q`：模型加载时会校验标识符、外键、指标公式、RLS 条件，评测用例会校验口径。
5. `uv run python -m app.scripts.build_meta_knowledge --domain <name>`。

## 9. 领域说明 / Domain notes

- **电商 E-commerce**：GMV、订单数、销量、客单价（= GMV / 去重订单数，修正原版错误）、购买人数、人均消费、件均价。
- **医疗 Healthcare**：出院口径统计；平均住院日、次均费用、药占比、耗占比、30 天再入院率（分母剔除死亡）、住院死亡率、手术率、门急诊量等；ICD-10 诊断与中英俗称（心梗/AMI/heart attack）；患者、医生姓名为敏感字段；科室主任只能看本科室。参考：三级公立医院绩效考核指标、ICD-10；真实项目可对接 OMOP CDM / FHIR。
- **金融 Banking**：五级分类（正常/关注/次级/可疑/损失）；贷款余额、不良率、拨备覆盖率、拨贷比、逾期率为**期末时点**指标；放款金额、加权平均利率为期间流量指标；客户名称为敏感字段；分行行长只能看本分行。

## 10. 局限与下一步 / Limitations & next steps

- 在线评测需要配置真实大模型后运行，当前仓库只验证了评测链路本身（oracle 模型 100%）。
- 同比/环比暂不支持日、周粒度；小样本抑制只作用于语义层路径（LLM 兜底 SQL 与归因明细尚未覆盖）。
- 召回可加 bge-reranker 重排；会话目前由前端回传历史，可改为服务端会话存储。
- 合成数据仅用于演示，不含真实个人信息。
