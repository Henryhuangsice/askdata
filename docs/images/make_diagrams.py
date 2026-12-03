"""Generate the README architecture diagrams (SVG). 生成 README 中的架构图。

    python3 docs/images/make_diagrams.py      # writes <name>.svg (中文) and <name>_en.svg (English)

Style: white canvas, outlined rounded boxes, grey inner panels, small white chips, black arrows;
the agent flowchart uses grey filled steps, like a classic process chart.
"""
from pathlib import Path

OUT = Path(__file__).parent
FONT = "'PingFang SC','Noto Sans SC','Source Han Sans SC','Microsoft YaHei','Helvetica Neue',Arial,sans-serif"
MONO = "'SF Mono',Menlo,Consolas,'Courier New',monospace"
INK, PANEL, CHIP_BORDER, ACCENT, HILITE = "#1f2328", "#ebedf0", "#8c959f", "#237a91", "#cfe8b4"
LANG = "zh"  # set by main(); every label goes through EN when LANG == "en"

# English labels, keyed by the Chinese text. Chosen to fit the same boxes. 英文标签（按中文原文查表）。
EN = {
    # system architecture
    "前端 · Vue 3 + ECharts": "Web UI · Vue 3 + ECharts", "会话与流式回答": "Chat & streaming",
    "图表 / 口径编辑": "Charts · editor", "数据域与身份": "Domains & roles", "审核台": "Review",
    "HTTP + SSE 流式事件": "HTTP + SSE event stream", "接口层 · FastAPI": "API · FastAPI",
    "认证 · 审计 · 结果缓存": "auth · audit · result cache", "智能体 · LangGraph": "Agent · LangGraph",
    "问答流程": "Question flow", "理解问题": "Understand", "混合召回": "Retrieve", "组装上下文": "Build context",
    "规划查询": "Plan", "编译 / 生成 SQL": "Compile / SQL", "执行": "Execute", "置信度": "Score", "解读": "Answer",
    "语义层": "Semantic layer", "编译器 compiler": "Compiler", "计划纠偏 repair": "Plan repair",
    "口径说明 explain": "Explanations", "安全网关": "SQL gateway", "只读单语句 · 白名单": "Read-only · allow-list",
    "行级权限注入": "Row-level security", "敏感字段 · 小样本打码": "PII · small-cell masking", "可信度": "Trust",
    "置信度分级": "Confidence tiers", "一致性采样": "Self-consistency", "低置信转人工": "Escalate to analyst",
    "领域包 · YAML": "Domain packs · YAML", "表 · 字段 · 指标 · 角色": "tables · metrics · roles",
    "示例问答": "examples", "评测题与标准答案": "eval cases + gold SQL", "电商 · 医疗 · 金融": "Retail · Health · Finance",
    "大模型": "LLMs", "快模型": "Fast model", "理解问题 · 结果解读": "understand · answer", "主模型": "Main model",
    "规划查询 · 写 / 修 SQL": "plan · write / fix SQL", "OpenAI 兼容接口": "OpenAI-compatible",
    "智谱 GLM / 私有化 Qwen": "GLM / self-hosted Qwen", "数据仓库": "Warehouses", "dw（电商）": "dw (retail)",
    "dw_medical（医疗）": "dw_medical (health)", "dw_finance（金融）": "dw_finance (finance)",
    "元数据知识库": "Metadata knowledge base", "MySQL meta 元数据库": "MySQL meta catalog",
    "Elasticsearch 全文索引": "Elasticsearch (BM25)", "Qdrant 向量索引 + TEI": "Qdrant vectors + TEI",
    "审核与审计": "Review & audit", "review.db 工单": "review.db tickets", "audit.jsonl 审计": "audit.jsonl log",
    "评测报告 reports/": "eval reports/", "只读执行": "read-only", "召回": "retrieve", "工单 · 审计": "tickets · audit",
    "build_meta_knowledge：领域包 → 元数据库 + 索引": "build_meta_knowledge: packs → catalog + indexes",
    "离线模式：数仓换成 DuckDB，元数据直接读 YAML，检索只用内存词法索引，无需 Docker":
        "Offline mode: DuckDB instead of MySQL, catalog read from YAML, in-memory lexical retrieval only — no Docker",
    # knowledge base
    "另有 dw_medical、dw_finance 两个数仓": "plus the dw_medical and dw_finance warehouses",
    "领域包 YAML": "Domain pack (YAML)", "声明要同步的表、字段、": "Declares the tables,",
    "指标与角色，并给出中英": "columns, metrics and roles", "文说明、同义词和示例": "with zh/en labels & examples",
    "同步脚本": "Sync script", "① 校验领域包": "① validate the pack", "② 探查数仓：字段类型、": "② introspect warehouse:",
    "    示例值、可枚举取值": "    types, samples, values", "③ 写入元数据库": "③ write the catalog",
    "④ 重建全文与向量索引": "④ rebuild both indexes", "元数据库 · MySQL meta": "Catalog · MySQL meta",
    "按数据域保存完整定义（JSON）": "full definitions per domain (JSON)", "全文索引": "Keyword index",
    "向量索引": "Vector index", "表 · 字段": "schema", "指标": "metrics", "字段取值": "column values", "智能体": "Agent",
    "从三路召回相关": "Recalls columns,", "字段、取值、指标": "values, metrics and", "与示例（ES +": "examples three ways",
    "Qdrant + 内存词": "(ES + Qdrant +", "法，RRF 融合），": "lexical, RRF), then", "再由大模型规划": "the LLM plans a",
    "语义查询，语义层": "semantic query that", "编译成 SQL。": "compiles to SQL.",
    # agent flow
    "用户提问": "Question", "理解问题（意图 · 改写 · 关键词）": "Understand: intent · rewrite · keywords",
    "闲聊 / 澄清 / 超范围": "chitchat / clarify / off-topic", "直接回复": "Direct reply",
    "已编辑口径 / 追问建议": "edited plan / follow-up chip", "使用已有口径": "Use given plan", "跳过规划": "skips planning",
    "召回表与字段": "Retrieve schema", "召回指标": "Retrieve metrics", "召回字段取值": "Retrieve values",
    "召回示例问答": "Retrieve examples", "合并召回信息（RRF 融合）": "Merge (RRF fusion)",
    "ES + Qdrant + 内存词法": "ES + Qdrant + lexical",
    "组装上下文（筛选表 · 指标 · 取值 · 示例）": "Build context: tables · metrics · values · examples",
    "规划语义查询（高风险领域多次采样）": "Plan semantic query (extra samples in high-risk domains)",
    "语义查询": "semantic query", "无法用指标表达": "not expressible as metrics", "归因": "attribution",
    "语义层编译 + 计划纠偏": "Repair + compile", "大模型生成 SQL": "LLM writes SQL", "归因分析": "Attribution",
    "编译失败": "compile error", "SQL 网关校验（只读 · 白名单 · 行级权限）": "SQL gateway: read-only · allow-list · RLS",
    "修正 SQL": "Fix SQL", "有误": "error", "重新校验": "re-check", "最多 2 次，仍失败则提示": "at most 2 tries, then report",
    "无误": "ok", "执行 SQL（只读账号 · 超时 · LIMIT）": "Execute (read-only · timeout · LIMIT)",
    "置信度评估": "Confidence check", "低置信": "low", "高 / 待确认": "high / medium",
    "不给数字：候选理解 + 转人工工单": "No numbers: options + analyst ticket",
    "结果解读（流式输出 · 图表 · 口径）": "Answer: streamed text · chart · plan",
}


def tr(s: str) -> str:
    return EN.get(s, s) if LANG == "en" else s


def esc(s: str) -> str:
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


class Svg:
    def __init__(self, w: int, h: int):
        self.w, self.h, self.parts = w, h, []

    def add(self, s: str):
        self.parts.append(s)

    def text(self, x, y, s, size=13, weight=400, fill=INK, anchor="middle", mono=False):
        fam = MONO if mono else FONT
        s = tr(s)
        self.add(f'<text x="{x}" y="{y}" font-family="{fam}" font-size="{size}" font-weight="{weight}" '
                 f'fill="{fill}" text-anchor="{anchor}" dominant-baseline="central">{esc(s)}</text>')

    def box(self, x, y, w, h, title=None, r=12, stroke=INK, fill="#fff", sw=1.6, title_size=16):
        self.add(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="{r}" fill="{fill}" stroke="{stroke}" stroke-width="{sw}"/>')
        if title:
            self.text(x + w / 2, y + 22, title, size=title_size, weight=700)

    def panel(self, x, y, w, h, title=None):
        self.add(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="8" fill="{PANEL}"/>')
        if title:
            self.text(x + w / 2, y + 18, title, size=14, weight=700)

    def chip(self, cx, cy, s, w=None, mono=True, fill="#fff", size=12):
        w = w or max(64, int(len(s) * (7.4 if mono else 13)) + 18)
        self.add(f'<rect x="{cx - w / 2}" y="{cy - 12}" width="{w}" height="24" rx="3" fill="{fill}" '
                 f'stroke="{CHIP_BORDER}" stroke-width="1"/>')
        self.text(cx, cy, s, size=size, mono=mono)
        return w

    def step(self, cx, cy, s, w=None, fill="#9ea3a8"):
        """Grey filled process step (flowchart style)."""
        w = w or int(len(s) * 14) + 28
        if LANG == "en":  # English runs longer than Chinese at the same width: grow the box, never shrink it
            w = max(w, int(len(tr(s)) * 7.2) + 24)
        self.add(f'<rect x="{cx - w / 2}" y="{cy - 14}" width="{w}" height="28" rx="3" fill="{fill}"/>')
        self.text(cx, cy, s, size=14, fill="#fff", weight=500)
        return w

    def line(self, pts, arrow=True, dash=False, color=INK, sw=1.4):
        d = " ".join(f"{'M' if i == 0 else 'L'}{x},{y}" for i, (x, y) in enumerate(pts))
        extra = ' stroke-dasharray="5 4"' if dash else ""
        marker = ' marker-end="url(#arrow)"' if arrow else ""
        self.add(f'<path d="{d}" fill="none" stroke="{color}" stroke-width="{sw}"{extra}{marker}/>')

    def save(self, name: str):
        name = name if LANG == "zh" else name.replace(".svg", "_en.svg")
        head = (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {self.w} {self.h}" width="{self.w}" height="{self.h}">'
                '<defs><marker id="arrow" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" '
                f'orient="auto-start-reverse"><path d="M0,0 L10,5 L0,10 z" fill="{INK}"/></marker></defs>'
                f'<rect width="{self.w}" height="{self.h}" fill="#fff"/>')
        (OUT / name).write_text(head + "\n".join(self.parts) + "</svg>\n", encoding="utf-8")


# ---------------------------------------------------------------------------- 1. 系统架构 / system
def system():
    s = Svg(1160, 820)
    cx = 580
    # front end
    s.box(330, 20, 500, 92, "前端 · Vue 3 + ECharts")
    for x, t in [(415, "会话与流式回答"), (540, "图表 / 口径编辑"), (665, "数据域与身份"), (780, "审核台")]:
        s.chip(x, 76, t, mono=False, w=110 if t != "审核台" else 70)
    s.line([(cx, 112), (cx, 150)])
    s.text(cx + 12, 131, "HTTP + SSE 流式事件", size=12, anchor="start", fill="#57606a")
    # api
    s.box(330, 150, 500, 92, "接口层 · FastAPI")
    for x, t in [(410, "/api/query"), (530, "/api/domains"), (645, "/api/auth"), (760, "/api/review")]:
        s.chip(x, 206, t, w=104)
    s.line([(cx, 242), (cx, 280)])
    s.text(cx + 12, 261, "认证 · 审计 · 结果缓存", size=12, anchor="start", fill="#57606a")

    # agent
    s.box(250, 280, 660, 270, "智能体 · LangGraph")
    s.panel(270, 318, 620, 92, "问答流程")
    flow = ["理解问题", "混合召回", "组装上下文", "规划查询", "编译 / 生成 SQL", "执行", "置信度", "解读"]
    xs = [318, 398, 486, 576, 680, 770, 828, 878]
    ws = [76, 76, 88, 76, 118, 48, 58, 48]
    x0 = 282
    pos = []
    for t, w in zip(flow, ws):
        pos.append((x0 + w / 2, w))
        x0 += w + 6
    for (x, w), t in zip(pos, flow):
        s.chip(x, 374, t, w=w, mono=False, size=11.5)
    s.panel(270, 422, 196, 112, "语义层")
    for i, t in enumerate(["编译器 compiler", "计划纠偏 repair", "口径说明 explain"]):
        s.chip(368, 462 + i * 26, t, w=168, mono=False, size=11.5)
    s.panel(482, 422, 196, 112, "安全网关")
    for i, t in enumerate(["只读单语句 · 白名单", "行级权限注入", "敏感字段 · 小样本打码"]):
        s.chip(580, 462 + i * 26, t, w=172, mono=False, size=11.5)
    s.panel(694, 422, 196, 112, "可信度")
    for i, t in enumerate(["置信度分级", "一致性采样", "低置信转人工"]):
        s.chip(792, 462 + i * 26, t, w=150, mono=False, size=11.5)

    # domain packs (left)
    s.box(20, 280, 200, 270, "领域包 · YAML")
    for i, (t, sub) in enumerate([("semantic_model.yaml", "表 · 字段 · 指标 · 角色"), ("examples.yaml", "示例问答"),
                                  ("eval.yaml", "评测题与标准答案")]):
        y = 330 + i * 70
        s.chip(120, y, t, w=170)
        s.text(120, y + 24, sub, size=12, fill="#57606a")
    s.text(120, 530, "电商 · 医疗 · 金融", size=12, weight=600, fill=ACCENT)
    s.line([(220, 415), (250, 415)])

    # LLM (right)
    s.box(940, 280, 200, 270, "大模型")
    for i, (t, sub) in enumerate([("快模型", "理解问题 · 结果解读"), ("主模型", "规划查询 · 写 / 修 SQL"),
                                  ("OpenAI 兼容接口", "智谱 GLM / 私有化 Qwen")]):
        y = 330 + i * 70
        s.chip(1040, y, t, mono=False, w=150)
        s.text(1040, y + 24, sub, size=12, fill="#57606a")
    s.line([(910, 400), (940, 400)])
    s.line([(940, 430), (910, 430)])

    # data layer
    s.box(250, 600, 200, 140, "数据仓库")
    for i, t in enumerate(["dw（电商）", "dw_medical（医疗）", "dw_finance（金融）"]):
        s.chip(350, 646 + i * 28, t, w=170, mono=False, size=11.5)
    s.box(480, 600, 220, 140, "元数据知识库")
    for i, t in enumerate(["MySQL meta 元数据库", "Elasticsearch 全文索引", "Qdrant 向量索引 + TEI"]):
        s.chip(590, 646 + i * 28, t, w=190, mono=False, size=11.5)
    s.box(730, 600, 180, 140, "审核与审计")
    for i, t in enumerate(["review.db 工单", "audit.jsonl 审计", "评测报告 reports/"]):
        s.chip(820, 646 + i * 28, t, w=150, mono=False, size=11.5)
    s.line([(350, 550), (350, 600)])
    s.text(358, 575, "只读执行", size=12, anchor="start", fill="#57606a")
    s.line([(590, 600), (590, 550)])
    s.text(598, 575, "召回", size=12, anchor="start", fill="#57606a")
    s.line([(820, 550), (820, 600)])
    s.text(828, 575, "工单 · 审计", size=12, anchor="start", fill="#57606a")
    # build script: packs → knowledge base
    s.line([(120, 550), (120, 770), (590, 770), (590, 742)], dash=True)
    s.text(130, 756, "build_meta_knowledge：领域包 → 元数据库 + 索引", size=12, anchor="start", fill="#57606a")
    s.text(cx, 800, "离线模式：数仓换成 DuckDB，元数据直接读 YAML，检索只用内存词法索引，无需 Docker", size=12, fill="#57606a")
    s.save("architecture.svg")


# ---------------------------------------------------------------------------- 2. 元数据知识库 / knowledge base
def knowledge():
    s = Svg(1160, 470)
    # warehouse
    s.box(20, 150, 340, 230, "数据仓库")
    s.chip(190, 268, "fact_order", w=104, fill=HILITE)
    s.chip(190, 210, "dim_customer", w=112)
    s.chip(190, 326, "dim_region", w=104)
    s.chip(80, 268, "dim_product", w=104)
    s.chip(298, 268, "dim_date", w=84)
    for a, b in [((190, 222), (190, 256)), ((190, 280), (190, 314)), ((132, 268), (138, 268)), ((242, 268), (256, 268))]:
        s.line([a, b], arrow=False)
    s.text(190, 360, "另有 dw_medical、dw_finance 两个数仓", size=12, fill="#57606a")

    # domain pack (config)
    s.box(400, 20, 200, 110, "领域包 YAML")
    s.text(500, 60, "声明要同步的表、字段、", size=12.5)
    s.text(500, 80, "指标与角色，并给出中英", size=12.5)
    s.text(500, 100, "文说明、同义词和示例", size=12.5)
    s.line([(500, 130), (500, 170)])

    # sync script
    s.box(400, 170, 200, 180, "同步脚本")
    s.text(500, 216, "build_meta_knowledge", size=11.5, mono=True, fill=ACCENT)
    for i, t in enumerate(["① 校验领域包", "② 探查数仓：字段类型、", "    示例值、可枚举取值", "③ 写入元数据库", "④ 重建全文与向量索引"]):
        s.text(418, 244 + i * 20, t, size=12.5, anchor="start")
    s.line([(350, 265), (400, 265)])

    # knowledge base
    s.box(650, 20, 300, 430, "元数据知识库")
    s.panel(668, 52, 264, 150, "元数据库 · MySQL meta")
    s.chip(800, 94, "semantic_object", w=150)
    for x, t in [(708, "table"), (762, "column"), (822, "metric"), (880, "role")]:
        s.chip(x, 132, t, w=54 if t != "column" else 60)
    s.text(800, 172, "按数据域保存完整定义（JSON）", size=12, fill="#57606a")
    s.line([(800, 202), (800, 230)])
    s.panel(668, 230, 126, 202, None)
    s.text(731, 252, "全文索引", size=14, weight=700)
    s.text(731, 272, "Elasticsearch + IK", size=11, fill="#57606a", mono=True)
    for i, t in enumerate(["表 · 字段", "指标", "字段取值", "示例问答"]):
        s.chip(731, 304 + i * 30, t, w=96, mono=False, size=11.5)
    s.panel(806, 230, 126, 202, None)
    s.text(869, 252, "向量索引", size=14, weight=700)
    s.text(869, 272, "Qdrant + bge-large", size=11, fill="#57606a", mono=True)
    for i, t in enumerate(["表 · 字段", "指标", "示例问答"]):
        s.chip(869, 304 + i * 30, t, w=96, mono=False, size=11.5)
    s.line([(600, 250), (650, 250)])

    # agent
    s.box(990, 120, 150, 230, "智能体")
    for i, t in enumerate(["从三路召回相关", "字段、取值、指标", "与示例（ES +", "Qdrant + 内存词", "法，RRF 融合），", "再由大模型规划", "语义查询，语义层", "编译成 SQL。"]):
        s.text(1065, 160 + i * 21, t, size=12)
    s.line([(950, 235), (990, 235)])
    s.save("knowledge_base.svg")


# ---------------------------------------------------------------------------- 3. 智能体流程 / agent flow
def agent_flow():
    s = Svg(1040, 760)
    C = 470
    s.step(C, 30, "用户提问", w=120)
    s.line([(C, 44), (C, 74)])
    s.step(C, 88, "理解问题（意图 · 改写 · 关键词）", w=290)
    # chitchat branch
    s.line([(C + 152 if LANG == "en" else C + 145, 88), (818, 88)])
    s.text(632, 74, "闲聊 / 澄清 / 超范围", size=12, anchor="start")
    s.step(880, 88, "直接回复", w=110)
    # edited plan rail
    s.line([(C - 60, 30), (110, 30), (110, 186)], arrow=True)
    s.text(250, 18, "已编辑口径 / 追问建议", size=12)
    s.step(110, 200, "使用已有口径", w=130)
    s.line([(110, 214), (110, 452), (C - 105, 452)])
    s.text(118, 330, "跳过规划", size=12, anchor="start")

    # retrieval fan-out
    s.line([(C, 102), (C, 120)], arrow=False)
    fan = [(250, "召回表与字段"), (400, "召回指标"), (550, "召回字段取值"), (700, "召回示例问答")]
    s.line([(250, 120), (700, 120)], arrow=False)
    for x, t in fan:
        s.line([(x, 120), (x, 142)])
        s.step(x, 156, t, w=130)
        s.line([(x, 170), (x, 190)], arrow=False)
    s.line([(250, 190), (700, 190)], arrow=False)
    s.line([(C, 190), (C, 210)])
    s.step(C, 224, "合并召回信息（RRF 融合）", w=230)
    s.text(C + 128, 224, "ES + Qdrant + 内存词法", size=12, anchor="start", fill="#57606a")
    s.line([(C, 238), (C, 262)])
    s.step(C, 276, "组装上下文（筛选表 · 指标 · 取值 · 示例）", w=360)
    s.line([(C, 290), (C, 314)])
    s.step(C, 328, "规划语义查询（高风险领域多次采样）", w=330)

    # three-way branch
    s.line([(C, 342), (C, 372)], arrow=False)
    s.line([(C, 372), (930, 372)], arrow=False)
    s.line([(C, 372), (C, 438)])
    s.text(C - 8, 404, "语义查询", size=12, anchor="end")
    s.line([(720, 372), (720, 438)])
    s.text(728, 404, "无法用指标表达", size=12, anchor="start")
    s.line([(930, 372), (930, 438)])
    s.text(938, 404, "归因", size=12, anchor="start")
    s.step(C, 452, "语义层编译 + 计划纠偏", w=210)
    s.step(720, 452, "大模型生成 SQL", w=150)
    s.step(930, 452, "归因分析", w=100)
    s.line([(C + 105, 446), (645, 446)])
    s.text(610, 434, "编译失败", size=12)

    # guard
    s.line([(C, 466), (C, 500)])
    s.line([(720, 466), (720, 482), (C + 120, 482), (C + 120, 500)])
    s.step(C, 514, "SQL 网关校验（只读 · 白名单 · 行级权限）", w=360)
    s.step(810, 514, "修正 SQL", w=110)
    s.line([(C + 180, 508), (755, 508)])
    s.text(700, 496, "有误", size=12)
    s.line([(755, 520), (C + 180, 520)])
    s.text(700, 534, "重新校验", size=12)
    s.text(810, 486, "最多 2 次，仍失败则提示", size=11.5, fill="#57606a")
    s.line([(C, 528), (C, 562)])
    s.text(C - 8, 545, "无误", size=12, anchor="end")
    s.step(C, 576, "执行 SQL（只读账号 · 超时 · LIMIT）", w=320)
    s.line([(C + 160, 576), (810, 576), (810, 528)])
    s.text(720, 564, "有误", size=12)
    s.line([(C, 590), (C, 622)])
    s.step(C, 636, "置信度评估", w=130)

    # outcome
    s.line([(C, 650), (C, 666)], arrow=False)
    s.line([(200, 666), (580, 666)], arrow=False)
    s.line([(200, 666), (200, 704)])
    s.line([(580, 666), (580, 704)])
    s.text(208, 686, "低置信", size=12, anchor="start")
    s.text(588, 686, "高 / 待确认", size=12, anchor="start")
    s.step(200, 718, "不给数字：候选理解 + 转人工工单", w=280)
    s.step(580, 718, "结果解读（流式输出 · 图表 · 口径）", w=300)
    s.line([(930, 466), (930, 718), (730, 718)])
    s.save("agent_flow.svg")


if __name__ == "__main__":
    for LANG in ("zh", "en"):
        system()
        knowledge()
        agent_flow()
    print("written:", ", ".join(p.name for p in sorted(OUT.glob("*.svg"))))
