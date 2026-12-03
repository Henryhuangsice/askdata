<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/brand/logo-dark.svg">
    <img src="docs/brand/logo.svg" alt="智能问数 AskData" width="360">
  </picture>
</p>

# 智能问数 AskData

> 口径说得清，数字才可信。Every number, explained.

智能问数是一个中英双语、多领域（电商 / 医疗 / 金融）的可信问数智能体：业务人员用自然语言提问，系统基于**语义层**确定性地生成 SQL，给出图表、口径说明和解读；没有把握时直接说“无法确定”并转给数据分析师，而不是编一个数字。

AskData is a bilingual (Chinese / English), multi-domain data agent. Questions are compiled into SQL through a governed **semantic layer**, every answer shows its interpretation and confidence, and low-confidence questions go to a human analyst instead of producing a guessed number.

![智能问数演示：提问、流式回答与图表、切换数据域、切换中英文](docs/images/demo.gif)

<sub>演示：电商问数 → 金融趋势与异动标注 → 切换英文界面（等待大模型的部分已加速约 3 倍）。Demo: retail question → finance trend with anomalies → English UI (model wait sped up ~3×).</sub>

| 文档 Docs | 内容 |
|---|---|
| [产品需求文档 PRD](docs/PRD.md) | 目标用户、场景、功能需求、置信度与人工干预策略、指标与验收标准、路线图 |
| [技术文档 Technical design](docs/TECHNICAL_DESIGN.md) | 架构、智能体流程、语义层、纠偏与置信度、安全、接口、前端、评测、部署与运维 |
| [后端 README](data-agent/README.md) | 快速开始、测试与评测、新增领域 |
| [前端 README](data-agent-fronted/README.md) | 前端功能与启动 |

## 系统架构 / Architecture

![系统架构](docs/images/architecture.svg)

<details>
<summary>English version</summary>

![System architecture](docs/images/architecture_en.svg)

</details>

一次提问的路径：前端通过 SSE 调用 `/api/query` → 智能体按 LangGraph 流程理解问题、召回元数据、规划语义查询 → **语义层**把查询确定性地编译成 SQL → **SQL 网关**校验并注入行级权限 → 以只读账号在数仓执行 → 评估置信度后流式输出解读、图表和口径。没把握时不给数字，自动生成工单交给分析师。

| 层 | 作用 | 代码 |
|---|---|---|
| 前端 | 会话、流式回答、图表、口径编辑、数据域与身份切换、审核台 | `data-agent-fronted/` |
| 接口层 | 问数接口（SSE）、数据域与指标目录、认证、审核工单 | `app/api/` |
| 智能体 | LangGraph 流程编排：理解、召回、规划、编译、校验、执行、评估、解读 | `app/agent/` |
| 语义层 | 指标 / 维度 / 角色定义 → SQL；计划纠偏；口径说明 | `app/semantic/` |
| 安全网关 | 只读单语句、表白名单、危险函数拦截、行级权限、敏感字段与小样本打码 | `app/safety/` |
| 检索 | ES 关键词 + Qdrant 向量 + 内存词法，RRF 融合 | `app/retrieval/` |
| 数据 | 三个领域数仓、元数据知识库、审核库与审计日志 | `deploy/`、`domains/` |

### 元数据知识库 / Metadata knowledge base

![元数据知识库](docs/images/knowledge_base.svg)

<details>
<summary>English version</summary>

![Metadata knowledge base](docs/images/knowledge_base_en.svg)

</details>

领域包（`domains/<领域>/semantic_model.yaml`）声明要同步的表、字段、指标和角色，并给出中英文说明与同义词。同步脚本 `build_meta_knowledge` 校验领域包、探查数仓（字段类型、示例值、可枚举取值），把完整定义写入元数据库 `meta.semantic_object`，再重建两个索引：

- **全文索引（Elasticsearch + IK 分词）**：表、字段、指标、字段取值、示例问答，负责按关键词精确召回，尤其是“华东”“心内科”这类取值。
- **向量索引（Qdrant + bge-large-zh-v1.5）**：表、字段、指标、示例问答（取值数量大、字面匹配即可，不做向量），负责语义相近和跨语言召回。

修改领域包或数仓数据后重新执行 `uv run python -m app.scripts.build_meta_knowledge --domain all`。

### 智能体流程 / Agent graph

![智能体流程](docs/images/agent_flow.svg)

<details>
<summary>English version</summary>

![Agent graph](docs/images/agent_flow_en.svg)

</details>

| 节点 | 作用 | 位置 |
|---|---|---|
| `understand` | 判断意图（取数 / 闲聊 / 澄清 / 超范围），结合多轮上下文改写成独立问题，抽取中英关键词 | `app/agent/nodes.py` |
| `respond` | 非取数问题直接回复，给出示例问法 | 同上 |
| `retrieve` | 按关键词召回表与字段、指标、字段取值、示例问答，三路结果 RRF 融合 | `app/retrieval/hybrid.py` |
| `build_context` | 筛选相关的表、指标、取值和示例，组装提示词上下文 | `app/agent/nodes.py` |
| `plan` | 大模型输出语义查询（指标、维度、时间、筛选、排序、对比）；医疗金融额外多次采样做一致性校验 | `prompts/plan_query.prompt` |
| `compile` | 规则纠偏（时间、粒度、取值、遗漏的分组等）后，由语义层确定性编译 SQL | `app/semantic/` |
| `generate_sql` | 语义层表达不了的问题，由大模型直接写 SQL（降低置信度并标明来源） | `prompts/generate_sql.prompt` |
| `attribute` | “为什么涨 / 跌”：按维度拆解费率效应与结构效应 | `app/analysis/attribution.py` |
| `guard` | SQL 网关：只读单语句、白名单、危险函数、强制 LIMIT，注入行级权限 | `app/safety/sql_guard.py` |
| `correct_sql` | 校验或执行出错时让大模型修正，最多 2 次 | `prompts/correct_sql.prompt` |
| `execute` | 只读账号执行，服务器端超时，结果缓存 | `app/warehouse/executor.py` |
| `assess` | 根据纠偏程度、SQL 来源、修正次数、采样一致性等打分；低置信不给数字、给候选理解并生成工单 | `app/agent/confidence.py` |
| `answer` | 流式输出解读，推荐图表，标出异常点 | `prompts/answer.prompt` |
| `use_plan` | 用户编辑过口径或点击追问建议时，跳过理解与规划，直接按口径编译执行 | `app/agent/nodes.py` |

## 两种运行模式 / Two run modes

| 组件 | 作用 | 完整模式（Docker） | 离线模式（无需 Docker） |
|---|---|---|---|
| 数仓 | 存放电商 / 医疗 / 金融业务数据，智能体用只读账号查询 | MySQL：`dw`、`dw_medical`、`dw_finance` | DuckDB（进程内），启动时载入同一份初始化脚本 |
| 元数据库 | 存放领域包同步来的表、字段、指标目录 | MySQL：`meta` | 不需要，直接读领域包 YAML |
| 关键词检索 | BM25 召回指标、字段、取值、示例（IK 中文分词） | Elasticsearch | 内存词法索引 |
| 向量检索 | 语义相似召回，跨语言提问更稳 | Qdrant + 向量模型服务（TEI，bge-large-zh-v1.5） | 不使用 |
| 审核工单 / 审计 | 人工审核队列、反馈、每次提问的审计记录 | SQLite + JSONL | 同左 |

- **离线模式**：适合本机演示和开发，只需要一个大模型接口，几秒启动；数据量小、问题不多时召回效果与完整模式接近。
- **完整模式**：适合接真实数仓或部署到服务器。数据在 MySQL 中持久化，检索用 ES + Qdrant 三路融合，指标、字段和取值多的时候召回更准。
- 两种模式用同一套语义层、SQL 网关和数据，问同一个问题得到同一条 SQL。

### 离线模式 / Offline mode

需要一个 OpenAI 兼容的大模型接口（例如智谱 glm-4-flash）。

```bash
cd data-agent && cp .env.example .env   # 填写 LLM_API_KEY / LLM_MODEL / LLM_BASE_URL
```

```bash
cd data-agent && WAREHOUSE_BACKEND=duckdb RETRIEVAL_BACKEND=lexical AUTH_MODE=demo JWT_SECRET=change-me-to-a-long-random-string uv run python main.py
```

```bash
cd data-agent-fronted && npm install && npm run dev
```

打开 http://localhost:5173，在右上角切换演示身份，在顶栏切换数据域。

### 完整模式 / Full stack with Docker

1. 启动 MySQL、Elasticsearch、Qdrant 和向量模型服务（首次会构建带 IK 分词的 ES 镜像、下载向量模型，MySQL 首次启动自动建库、建账号、灌入三个领域的数据）：

```bash
cd data-agent/deploy && docker compose up -d --build
```

Apple Silicon（M 系列芯片）需要改用 arm64 的向量服务镜像：

```bash
cd data-agent/deploy && EMBEDDING_IMAGE=ghcr.io/huggingface/text-embeddings-inference:cpu-arm64-latest docker compose up -d --build
```

已有本地模型（如 `bge-large-zh-v1.5` 目录）时，可先拷进 Docker 数据卷，免去下载。不要直接挂载“桌面”“文稿”等 iCloud 同步目录，容器读取时可能卡死：

```bash
tar -C /path/to/models -cf - bge-large-zh-v1.5 | docker run --rm -i --entrypoint sh -v askdata_embedding_cache:/data ghcr.io/huggingface/text-embeddings-inference:cpu-arm64-latest -c 'mkdir -p /data/models && tar -C /data/models -xf -'
```

```bash
cd data-agent/deploy && EMBEDDING_IMAGE=ghcr.io/huggingface/text-embeddings-inference:cpu-arm64-latest EMBEDDING_MODEL_ID=/data/models/bge-large-zh-v1.5 docker compose up -d --build
```

四个服务合计约占 4 GB 内存（ES 1.6 GB、向量服务 1.3 GB），Docker Desktop 建议分配 8 GB 以上。

2. 同步元数据并建立检索索引（写入 `meta` 库、Qdrant 和 ES）：

```bash
cd data-agent && uv run python -m app.scripts.build_meta_knowledge --domain all
```

3. 启动后端（`.env` 中保持 `WAREHOUSE_BACKEND=mysql`、`RETRIEVAL_BACKEND=hybrid`）和前端：

```bash
cd data-agent && AUTH_MODE=demo JWT_SECRET=change-me-to-a-long-random-string uv run python main.py
```

```bash
cd data-agent-fronted && npm run dev
```

默认账号密码只用于本机演示（见 `data-agent/deploy/docker-compose.yaml`），部署到服务器前请用环境变量覆盖。

## 当前效果 / Status

- 144 次中英评测（69 道黄金题 × 中英 + 拒答题，glm-4-flash）：执行准确率从基线 39% 提升到 93%–95%；开启一致性校验后，“高置信”回答全部正确。
- 完整模式已在本机 Docker（Apple Silicon）验证：MySQL 数仓上跑全部黄金题的中文评测 92%；MySQL + ES + Qdrant 混合检索抽样 24 题 92%（电商、金融 100%，医疗 2 题因低置信拒答，未给出错误数字）。
- 381 项离线测试（无网络、无 Docker）。

## 代码结构 / Layout

```
.
├── data-agent/                      # backend
├── data-agent-fronted/              # web UI
└── docs/
    ├── PRD.md                       # product requirements
    ├── TECHNICAL_DESIGN.md          # technical design
    ├── brand/                       # logo (light / dark backgrounds) and mark
    └── images/                      # README diagrams (make_diagrams.py) and demo GIF (record_demo.py)
```

### 后端 / Backend

```
data-agent/
├── main.py                          # FastAPI entry point
├── app/                             # application code
│   ├── agent/                       # the agent
│   │   ├── graph.py                 # LangGraph graph: nodes and conditional routing
│   │   ├── state.py                 # graph state
│   │   ├── context.py               # run context: domain, role, models, retriever
│   │   ├── nodes.py                 # nodes: understand, retrieve, context, plan, compile, guard, execute, assess, answer
│   │   ├── llm.py                   # LLM clients: main / fast model, rate limiting and retries
│   │   ├── confidence.py            # confidence scoring
│   │   └── charts.py                # rule-based chart recommendation
│   ├── semantic/                    # semantic layer
│   │   ├── model.py                 # semantic model: tables, columns, metrics, dimensions, roles
│   │   ├── compiler.py              # semantic query -> SQL (deterministic)
│   │   ├── advanced.py              # drill-across, period comparisons, share of total
│   │   ├── repair.py                # plan repair: align the LLM's plan with the question
│   │   ├── timeparse.py             # rule-based parsing of time, grain, comparison and ranking (zh / en)
│   │   └── explain.py               # bilingual plan explanations
│   ├── retrieval/                   # retrieval
│   │   ├── documents.py             # turn a domain pack into searchable documents
│   │   ├── hybrid.py                # Qdrant vectors + ES keywords + lexical, fused with RRF
│   │   └── lexical.py               # in-memory lexical index (the only one in offline mode)
│   ├── safety/                      # safety
│   │   ├── sql_guard.py             # SQL gateway: read-only, allow-list, row-level security (sqlglot)
│   │   └── privacy.py               # sensitive columns and small-cell masking
│   ├── analysis/                    # analysis
│   │   ├── attribution.py           # attribution: rate effect vs. mix effect
│   │   └── anomaly.py               # anomaly detection on time series
│   ├── warehouse/executor.py        # query execution: MySQL (read-only session + timeout) / DuckDB
│   ├── review/                      # human review loop
│   │   ├── store.py                 # tickets and feedback (SQLite)
│   │   └── learning.py              # turn resolved tickets into examples and eval cases
│   ├── api/                         # HTTP API
│   │   ├── routers/query_router.py  # ask (SSE), domains, metric catalog, auth
│   │   ├── routers/review_router.py # tickets, feedback, review
│   │   └── schemas/query_schema.py  # request bodies
│   ├── services/query_service.py    # run the graph, stream SSE events, record audit and metrics
│   ├── clients/                     # MySQL / ES / Qdrant / embedding clients
│   ├── core/                        # shared infrastructure
│   │   ├── lifespan.py              # startup and shutdown: load domains, open connections
│   │   ├── registry.py              # domain registry and warehouse introspection
│   │   ├── auth.py                  # JWT and demo personas
│   │   ├── cache.py                 # result cache
│   │   ├── observability.py         # step timings, tokens, service metrics, audit log
│   │   ├── context.py               # request context (request_id)
│   │   ├── i18n.py                  # language detection and bilingual messages
│   │   └── log.py                   # log format
│   ├── conf/app_config.py           # configuration classes
│   ├── eval/                        # evaluation
│   │   ├── runner.py                # online evaluation entry point
│   │   ├── compare.py               # execution-result comparison
│   │   ├── analysis.py              # failure categorisation
│   │   ├── datasets.py              # offline warehouse copies per domain
│   │   └── duckdb_loader.py         # load the MySQL init scripts into DuckDB
│   ├── datagen/                     # synthetic data generators (healthcare, finance)
│   └── scripts/build_meta_knowledge.py  # sync domain packs -> metadata catalog + indexes
├── domains/                         # domain packs (a new domain only touches this folder)
│   ├── ecommerce/                   # retail
│   ├── medical/                     # healthcare
│   └── finance/                     # banking
│       ├── semantic_model.yaml      # tables, columns, metrics, roles, row-level security
│       ├── examples.yaml            # few-shot examples
│       └── eval.yaml                # eval questions and gold SQL
├── prompts/                         # prompts
│   ├── understand.prompt            # classify, rewrite and extract keywords
│   ├── plan_query.prompt            # plan the semantic query
│   ├── generate_sql.prompt          # write SQL directly (fallback)
│   ├── correct_sql.prompt           # fix SQL
│   └── answer.prompt                # explain the result
├── conf/
│   ├── app_config.yaml              # main config (overridable by environment variables)
│   └── demo_users.yaml              # demo personas and their data access
├── deploy/                          # full-stack deployment
│   ├── docker-compose.yaml          # MySQL, Elasticsearch, Qdrant, embedding service
│   ├── elasticsearch/Dockerfile     # adds the IK Chinese analyzer
│   ├── mysql/                       # init scripts: accounts, metadata DB, three warehouses
│   └── models/                      # optional local embedding models
└── tests/                           # offline tests (no network, no Docker)
```

### 前端 / Frontend

```
data-agent-fronted/
├── index.html                       # entry; picks the palette by time of day before first paint
├── vite.config.js                   # proxies /api to the backend; ECharts in its own chunk
├── public/favicon.svg               # tab icon
└── src/
    ├── main.js                      # routes: /, /c/:id (conversation), /review
    ├── App.vue                      # shell: sidebar with history, tickets link, current persona
    ├── store.js                     # shared state: auth, domains, conversations, appearance (auto / manual)
    ├── i18n.js                      # zh / en strings and number formatting
    ├── style.css                    # theme tokens: two palettes x light / dark
    ├── views/
    │   ├── ChatView.vue             # chat page: top bar, home, thread, SSE handling
    │   └── ReviewView.vue           # review page
    └── components/
        ├── Composer.vue             # input: type-ahead hints, metric dictionary, running light
        ├── TurnView.vue             # one turn: steps, answer, chart / table, SQL, confidence, follow-ups
        ├── ChartView.vue            # ECharts charts and KPI cards
        ├── PlanEditor.vue           # plan editor
        ├── ReviewConsole.vue        # ticket list and review
        ├── PersonaMenu.vue          # demo persona switcher and data scope
        ├── TopControls.vue          # language, palette and light / dark controls
        └── BrandMark.vue            # brand mark
```

示例数据均为合成数据，不含真实个人信息。The bundled datasets are synthetic.
