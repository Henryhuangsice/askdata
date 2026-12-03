"""SQL guard (SQL 安全网关).

Every SQL statement, whether compiled from the semantic layer or written by the LLM, passes through
this AST-level check before it reaches the warehouse:

1. exactly one read-only statement (SELECT / set operation / CTE); no DDL/DML, no SELECT INTO;
2. only tables of the current domain (whitelist); no cross-database or system schemas;
3. no dangerous functions (SLEEP, BENCHMARK, LOAD_FILE, ...);
4. sensitive (PII) columns blocked unless the role is allowed to see them;
5. row-level security: role row filters are injected by rewriting table references;
6. a row LIMIT is enforced.

所有 SQL（语义层编译的或大模型写的）执行前都经过语法树级校验：只读单语句、表白名单、
危险函数拦截、敏感字段拦截、行级权限注入、强制 LIMIT。
"""
from __future__ import annotations

import re
from typing import Any

import sqlglot
from sqlglot import exp

from app.semantic.model import Role, SemanticModel

FORBIDDEN_FUNCTIONS = {
    "SLEEP", "BENCHMARK", "LOAD_FILE", "GET_LOCK", "RELEASE_LOCK", "SYS_EXEC", "SYS_EVAL",
    "USER", "CURRENT_USER", "CURRENTUSER", "SYSTEM_USER", "SESSION_USER", "DATABASE", "SCHEMA",
    "VERSION", "CURRENT_VERSION", "CURRENTVERSION", "CURRENT_SCHEMA", "CURRENTSCHEMA",
}


class SQLGuardError(ValueError):
    def __init__(self, code: str, zh: str, en: str):
        super().__init__(en)
        self.code = code
        self.message = {"zh": zh, "en": en}


def strip_sql(text: str) -> str:
    """Remove markdown fences / trailing semicolons that LLMs often add. 去掉代码块标记。"""
    text = text.strip()
    m = re.search(r"```(?:sql|mysql)?\s*(.*?)```", text, flags=re.S | re.I)
    if m:
        text = m.group(1)
    return text.strip().rstrip(";").strip()


def _bind(condition: str, attributes: dict[str, Any]) -> str:
    def repl(m: re.Match) -> str:
        name = m.group(1)
        if name not in attributes or attributes[name] in (None, ""):
            raise SQLGuardError("missing_attribute", f"当前角色缺少权限属性：{name}",
                                f"Missing user attribute for row-level security: {name}")
        v = attributes[name]
        if isinstance(v, (list, tuple)):
            return ", ".join(_literal(x) for x in v)
        return _literal(v)

    return re.sub(r":([A-Za-z_]\w*)", repl, condition)


def _literal(v: Any) -> str:
    if isinstance(v, bool):
        return "1" if v else "0"
    if isinstance(v, (int, float)):
        return exp.Literal.number(v).sql("mysql")
    return exp.Literal.string(str(v)).sql("mysql")


def guard_sql(sql: str, model: SemanticModel, role: Role | None = None,
              attributes: dict[str, Any] | None = None, max_rows: int = 1000) -> str:
    role = role or model.roles[0]
    attributes = attributes or {}
    dialect = model.domain.dialect
    sql = strip_sql(sql)
    if not sql:
        raise SQLGuardError("empty", "SQL 为空", "SQL is empty")

    try:
        statements = [s for s in sqlglot.parse(sql, read=dialect) if s is not None]
    except sqlglot.errors.ParseError as e:
        raise SQLGuardError("parse_error", f"SQL 语法错误：{e}", f"SQL syntax error: {e}") from e
    if len(statements) != 1:
        raise SQLGuardError("multi_statement", "只允许执行一条 SQL 语句", "Only a single SQL statement is allowed")
    tree = statements[0]

    if not isinstance(tree, (exp.Select, exp.SetOperation)):
        raise SQLGuardError("not_select", "只允许查询（SELECT）语句", "Only read-only SELECT statements are allowed")
    for node in tree.walk():
        if isinstance(node, (exp.DML, exp.DDL, exp.Command, exp.Into, exp.Set, exp.Use)) or (
                isinstance(node, exp.Lock)):
            raise SQLGuardError("not_select", "检测到写入或管理类操作", "Write or administrative operation detected")
        if isinstance(node, exp.Func):
            names = {type(node).__name__.upper(), node.sql_name().upper()}
            if isinstance(node, exp.Anonymous):
                names.add(str(node.name).upper())
            hit = names & FORBIDDEN_FUNCTIONS
            if hit:
                name = sorted(hit)[0]
                raise SQLGuardError("forbidden_function", f"禁止使用函数 {name}", f"Function {name} is not allowed")

    cte_names = {cte.alias_or_name for cte in tree.find_all(exp.CTE)}
    allowed = model.all_table_names()
    tables = [t for t in tree.find_all(exp.Table) if t.name not in cte_names or t.db]
    referenced: set[str] = set()
    for t in tables:
        if t.catalog or (t.db and t.db.lower() != model.domain.database.lower()):
            raise SQLGuardError("table_not_allowed", f"不允许跨库访问：{t.sql()}",
                                f"Cross-database access is not allowed: {t.sql()}")
        if t.name not in allowed:
            raise SQLGuardError("table_not_allowed", f"表 {t.name} 不在当前数据域的白名单中",
                                f"Table {t.name} is not in this domain's whitelist")
        referenced.add(t.name)

    if not role.allow_sensitive:
        sensitive = {}
        for name in referenced:
            for c in model.table(name).columns:
                if c.sensitive:
                    sensitive.setdefault(c.name.lower(), set()).add(name)
        if sensitive:
            for col in tree.find_all(exp.Column):
                if col.name.lower() in sensitive and (not col.table or col.table in sensitive[col.name.lower()]
                                                      or col.table not in allowed):
                    raise SQLGuardError("sensitive_column", f"字段 {col.name} 为敏感信息，当前角色无权查询",
                                        f"Column {col.name} is sensitive and not visible to your role")
            for select in tree.find_all(exp.Select):
                if not any(isinstance(e, exp.Star) or (isinstance(e, exp.Column) and isinstance(e.this, exp.Star))
                           for e in select.expressions):
                    continue
                raise SQLGuardError("sensitive_column", "涉及敏感字段的表不允许 SELECT *，请指定字段",
                                    "SELECT * is not allowed on tables with sensitive columns; list the columns")

    # Row-level security: wrap each protected table reference in a filtered subquery.
    filters = {}
    for rf in role.row_filters:
        filters.setdefault(rf.table, []).append(_bind(rf.condition, attributes))
    if filters:
        for t in list(tree.find_all(exp.Table)):
            if t.name in filters and t.name not in cte_names:
                cond = " AND ".join(f"({c})" for c in filters[t.name])
                alias = t.alias or t.name
                sub = sqlglot.parse_one(f"(SELECT * FROM {t.name} WHERE {cond}) AS {alias}", read="mysql")
                t.replace(sub)

    # Enforce LIMIT on the outermost query.
    if isinstance(tree, exp.Select):
        limit = tree.args.get("limit")
        if limit is None:
            tree = tree.limit(max_rows)
        else:
            try:
                n = int(limit.expression.name)
                if n > max_rows:
                    tree = tree.limit(max_rows)
            except (AttributeError, ValueError):
                tree = tree.limit(max_rows)
    else:
        tree = exp.select("*").from_(tree.subquery("_q")).limit(max_rows)

    return tree.sql(dialect=dialect, pretty=True)
