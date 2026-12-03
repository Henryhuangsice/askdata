"""Bilingual helpers (中英双语工具): language detection, tokenisation, UI/progress messages."""
from __future__ import annotations

import re
from typing import Literal

import jieba
import jieba.posseg as pseg

jieba.setLogLevel(60)

Lang = Literal["zh", "en"]

_CJK = re.compile(r"[一-鿿㐀-䶿]")
_LATIN_WORD = re.compile(r"[A-Za-z][A-Za-z'\-]*")

EN_STOPWORDS = {
    "a", "an", "the", "of", "in", "on", "for", "by", "to", "and", "or", "with", "what", "which", "who", "how",
    "is", "are", "was", "were", "be", "show", "me", "give", "list", "please", "tell", "about", "from", "at", "as",
    "per", "each", "every", "this", "that", "these", "those", "do", "does", "did", "can", "could", "would",
    "much", "many", "top", "my", "our", "all", "vs", "versus", "than", "between", "it", "its", "i", "we", "you",
}
ZH_KEEP_POS = ("n", "nr", "ns", "nt", "nz", "vn", "an", "eng", "l", "i", "j")


def detect_language(text: str) -> Lang:
    """Chinese if CJK characters make up a meaningful share of the content, else English.

    混合输入（如 “GMV按地区”）按中文处理；纯英文按英文处理。
    """
    cjk = len(_CJK.findall(text))
    latin_words = len(_LATIN_WORD.findall(text))
    if cjk == 0:
        return "en"
    return "zh" if cjk >= latin_words else "en"


def tokenize(text: str) -> list[str]:
    """Cheap local keywords in both languages (no LLM). 本地分词：中文用 jieba 词性过滤，英文去停用词。"""
    out: list[str] = []
    for w, flag in pseg.cut(text):
        w = w.strip()
        if not w:
            continue
        if _CJK.search(w):
            if len(w) >= 2 and flag.startswith(ZH_KEEP_POS):
                out.append(w)
        elif _LATIN_WORD.fullmatch(w) and w.lower() not in EN_STOPWORDS and len(w) > 1:
            out.append(w.lower())
    # English bigrams help phrases like "order value", "length of stay"
    words = [w.lower() for w in _LATIN_WORD.findall(text) if w.lower() not in EN_STOPWORDS]
    out += [f"{a} {b}" for a, b in zip(words, words[1:])]
    seen, uniq = set(), []
    for w in out:
        if w not in seen:
            seen.add(w)
            uniq.append(w)
    return uniq


STEPS: dict[str, dict[str, str]] = {
    "understand": {"zh": "理解问题", "en": "Understanding the question"},
    "retrieve": {"zh": "检索表、指标与取值", "en": "Retrieving tables, metrics and values"},
    "build_context": {"zh": "组装语义上下文", "en": "Assembling semantic context"},
    "plan": {"zh": "规划语义查询", "en": "Planning the semantic query"},
    "compile": {"zh": "语义层编译SQL", "en": "Compiling SQL from the semantic layer"},
    "attribute": {"zh": "异动归因分析", "en": "Attributing the change to drivers"},
    "generate_sql": {"zh": "生成SQL", "en": "Generating SQL"},
    "guard": {"zh": "安全校验与验证SQL", "en": "Checking and validating SQL"},
    "correct_sql": {"zh": "校正SQL", "en": "Correcting SQL"},
    "execute": {"zh": "执行查询", "en": "Running the query"},
    "answer": {"zh": "解读结果", "en": "Interpreting the result"},
}

MESSAGES: dict[str, dict[str, str]] = {
    "no_result": {"zh": "查询成功，但没有符合条件的数据。", "en": "The query ran successfully but returned no rows."},
    "failed": {"zh": "抱歉，这个问题没能生成可执行的查询。", "en": "Sorry, I could not produce a runnable query for this question."},
    "unknown_domain": {"zh": "未找到该数据域。", "en": "Unknown data domain."},
    "internal_error": {"zh": "服务内部错误，请稍后再试。", "en": "Internal error, please try again later."},
}


def step_label(step: str) -> dict[str, str]:
    return STEPS.get(step, {"zh": step, "en": step})


def message(key: str) -> dict[str, str]:
    return MESSAGES[key]
