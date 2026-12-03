# 智能问数 AskData

> 口径说得清，数字才可信。Every number, explained.

智能问数是一个中英双语、多领域（电商 / 医疗 / 金融）的可信问数智能体：业务人员用自然语言提问，系统基于**语义层**确定性地生成 SQL，给出图表、口径说明和解读；没有把握时直接说“无法确定”并转给数据分析师，而不是编一个数字。

AskData is a bilingual (Chinese / English), multi-domain data agent. Questions are compiled into SQL through a governed **semantic layer**, every answer shows its interpretation and confidence, and low-confidence questions go to a human analyst instead of producing a guessed number.

| 文档 Docs | 内容 |
|---|---|
| [产品需求文档 PRD](docs/PRD.md) | 目标用户、场景、功能需求、置信度与人工干预策略、指标与验收标准、路线图 |
| [技术文档 Technical design](docs/TECHNICAL_DESIGN.md) | 架构、智能体流程、语义层、纠偏与置信度、安全、接口、前端、评测、部署与运维 |
| [后端 README](data-agent/README.md) | 快速开始、测试与评测、新增领域 |
| [前端 README](data-agent-fronted/README.md) | 前端功能与启动 |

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

## 目录 / Layout

```
data-agent/          后端：FastAPI + LangGraph 智能体、语义层、SQL 网关、评测、审核闭环
data-agent-fronted/  前端：Vue 3 + Vite + ECharts
docs/                产品需求文档与技术文档
```

示例数据均为合成数据，不含真实个人信息。The bundled datasets are synthetic.
