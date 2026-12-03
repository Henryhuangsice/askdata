"""In-memory lexical retriever (内存词法召回).

Needs no vector DB or search engine. Matches bilingual search terms against the semantic-model
documents by exact match, substring containment (good for Chinese, e.g. 华东地区 ⊃ 华东) and English
word overlap. Used on its own (retrieval_backend=lexical) and fused into hybrid retrieval as a
high-precision signal.
"""
from __future__ import annotations

import re
from collections import defaultdict

from app.retrieval.documents import Doc, Hit, RetrievalResult

_WORD = re.compile(r"[a-z0-9]+")


def _words(s: str) -> set[str]:
    return set(_WORD.findall(s.lower()))


def match_score(term: str, text: str) -> float:
    t, d = term.strip().lower(), text.strip().lower()
    if not t or not d:
        return 0.0
    if t == d:
        return 1.0
    short, long_ = (t, d) if len(t) <= len(d) else (d, t)
    score = 0.0
    if len(short) >= 2 and short in long_:
        score = 0.35 + 0.55 * (len(short) / len(long_))
    tw, dw = _words(t), _words(d)
    if tw and dw:
        inter = len(tw & dw)
        if inter:
            score = max(score, 0.8 * inter / len(tw | dw))
    return score


class LexicalRetriever:
    def __init__(self, docs: list[Doc]):
        self.docs = docs

    def search(self, terms: list[str], top_k: dict[str, int], min_score: float = 0.3) -> RetrievalResult:
        best: dict[tuple, Hit] = {}
        for doc in self.docs:
            for term in terms:
                s = match_score(term, doc.text)
                if s < min_score:
                    continue
                key = (doc.kind, doc.ref, str(doc.value))
                if key not in best or best[key].score < s:
                    best[key] = Hit(doc.kind, doc.ref, s, matched=term, value=doc.value)
        by_kind: dict[str, list[Hit]] = defaultdict(list)
        for h in best.values():
            by_kind[h.kind].append(h)
        result = RetrievalResult()
        for kind, hits in by_kind.items():
            hits.sort(key=lambda h: -h.score)
            setattr(result, kind + "s", hits[: top_k.get(kind, 10)])
        return result
