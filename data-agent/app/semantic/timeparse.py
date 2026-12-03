"""Deterministic bilingual parsing of time, grain, comparison, share and ranking intent (规则解析问题意图).

Small/free LLMs often invent or mis-resolve time ranges ("今年" → 2023–2026, "上个季度" → a year too early).
Relative dates are a solved problem for rules, so the question is parsed here and the result overrides the
model where they disagree. Only expressions recognised with confidence are used; anything else leaves the
model's choice untouched.

问题中的时间、粒度、同比/环比、占比、TopN 用规则解析；能确定的结果覆盖大模型，识别不了的保留大模型的判断。
"""
from __future__ import annotations

import calendar
import datetime as dt
import re
from dataclasses import dataclass

ZH_NUM = {"一": 1, "二": 2, "两": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7, "八": 8, "九": 9, "十": 10,
          "十一": 11, "十二": 12}
EN_MONTHS = {m.lower(): i for i, m in enumerate(calendar.month_name) if m}
EN_MONTHS.update({m.lower(): i for i, m in enumerate(calendar.month_abbr) if m})
MONTH_RE = "|".join(sorted(EN_MONTHS, key=len, reverse=True))


@dataclass
class Intent:
    start: dt.date | None = None
    end: dt.date | None = None  # exclusive
    latest: bool = False
    has_time_words: bool = False
    grain: str | None = None
    trend: bool = False
    comparison: str | None = None
    share: bool = False
    limit: int | None = None
    ascending: bool = False
    ranking: bool = False

    @property
    def range(self):
        return (self.start, self.end) if self.start and self.end else None


def _num(s: str) -> int | None:
    if s is None:
        return None
    s = s.strip()
    if s.isdigit():
        return int(s)
    return ZH_NUM.get(s)


def _month_range(y: int, m: int) -> tuple[dt.date, dt.date]:
    start = dt.date(y, m, 1)
    end = dt.date(y + (m == 12), m % 12 + 1, 1)
    return start, end


def _quarter_range(y: int, q: int) -> tuple[dt.date, dt.date]:
    start = dt.date(y, 3 * (q - 1) + 1, 1)
    end = dt.date(y + (q == 4), (3 * q) % 12 + 1, 1)
    return start, end


def _shift_months(d: dt.date, n: int) -> dt.date:
    y, m = divmod(d.month - 1 + n, 12)
    return dt.date(d.year + y, m + 1, 1)


def _recent_month(m: int, today: dt.date) -> int:
    return today.year if m <= today.month else today.year - 1


def _recent_quarter(q: int, today: dt.date) -> int:
    return today.year if q <= (today.month - 1) // 3 + 1 else today.year - 1


def _date(text: str, today: dt.date) -> dt.date | None:
    m = re.fullmatch(r"(20\d{2})[-/.](\d{1,2})[-/.](\d{1,2})", text)
    if m:
        return dt.date(int(m[1]), int(m[2]), int(m[3]))
    m = re.fullmatch(r"(?:(20\d{2})年)?(\d{1,2})月(\d{1,2})[日号]?", text)
    if m:
        mo = int(m[2])
        y = int(m[1]) if m[1] else _recent_month(mo, today)
        return dt.date(y, mo, int(m[3]))
    m = re.fullmatch(rf"({MONTH_RE})\.?\s+(\d{{1,2}})(?:st|nd|rd|th)?(?:,?\s*(20\d{{2}}))?", text, re.I)
    if m:
        mo = EN_MONTHS[m[1].lower()]
        y = int(m[3]) if m[3] else _recent_month(mo, today)
        return dt.date(y, mo, int(m[2]))
    return None


# Phrases that describe a comparison baseline, not the period asked about (removed before range parsing).
COMPARE_PATTERNS = [
    (r"去年同期|上年同期|同比|year[- ]over[- ]year|\byoy\b|same (?:period|quarter|month) (?:of )?last year|"
     r"(?:versus|vs\.?|compared (?:with|to)) (?:the )?same (?:period|quarter|month)(?: last year)?", "yoy"),
    (r"环比|上一期|month[- ]over[- ]month|quarter[- ]over[- ]quarter|period[- ]over[- ]period|\bmom\b|\bqoq\b|"
     r"(?:versus|vs\.?|compared (?:with|to)) (?:the )?previous (?:month|quarter|period)", "pop"),
]


def parse_intent(text: str, today: dt.date, metric_phrases: list[str] | None = None) -> Intent:
    it = Intent()
    t = text.strip()
    low = t.lower()

    # -------- comparison / share (metric names such as "关注类贷款占比" must not trigger "share")
    for pat, kind in COMPARE_PATTERNS:
        if re.search(pat, low, re.I):
            it.comparison = kind
            low = re.sub(pat, " ", low, flags=re.I)
            break
    share_text = low
    for p in sorted(metric_phrases or [], key=len, reverse=True):
        if p:
            share_text = share_text.replace(p.lower(), " ")
    if re.search(r"占比|比重|份额|构成|share of|share by|\bshare\b|proportion|percentage of total", share_text):
        it.share = True

    # -------- grain / trend
    grains = [(r"每天|每日|按天|按日|逐日|\bdaily\b|by day|per day|each day", "day"),
              (r"每周|按周|\bweekly\b|by week|per week|each week", "week"),
              (r"每个?月|按月|逐月|月度|各月|\bmonthly\b|by month|per month|each month|month[- ]end(?:s)? (?:of|for) each|"
               r"for each month", "month"),
              (r"每个?季度|按季度?|各季度?|季度变化|\bquarterly\b|by quarter|per quarter|each quarter|quarter[- ]end", "quarter"),
              (r"每年|按年|逐年|各年|年度变化|\byearly\b|\bannual(?:ly)?\b|by year|per year|each year", "year")]
    for pat, g in grains:
        if re.search(pat, low):
            it.grain = g
            break
    it.trend = bool(re.search(r"趋势|走势|变化|trend|over time", low)) or it.grain is not None

    # -------- ranking / limit
    m = re.search(r"(?:前|top\s*)(\d+|[一二两三四五六七八九十]+)|(?:最高|最多|最大|最低|最少|最小)的?(\d+|[一二两三四五六七八九十]+)个", low)
    if m:
        it.limit = _num(m.group(1) or m.group(2))
        it.ranking = True
    if re.search(r"最低|最少|最小|\blowest\b|\bleast\b|\bsmallest\b|\bbottom\b", low):
        it.ascending = True
        it.ranking = True
    if re.search(r"最高|最多|最大|\bhighest\b|\bmost\b|\blargest\b|\btop\b|\bbiggest\b", low):
        it.ranking = True
    if it.ranking and it.limit is None and re.search(r"哪个|哪一个|哪家|是哪|^which\b.*\b(?:has|had|is|was)\b", low) \
            and not re.search(r"哪些|which .*\b(?:have|are|were)\b", low):
        it.limit = 1
    if it.ranking and it.limit is None and re.search(r"(?:最高|最多|最大|最低|最少|最小)的(?![\d一二两三四五六七八九十]|几)", low) \
            and not re.search(r"哪些|有哪", low):
        it.limit = 1

    # -------- latest
    if re.search(r"最新|目前|当前|现在|截至目前|\blatest\b|\bcurrent(?:ly)?\b|most recent|\bnow\b|as of today", low):
        it.latest = True
        it.has_time_words = True

    # -------- explicit ranges / periods (first confident match wins)
    def setr(a, b):
        it.start, it.end = a, b
        it.has_time_words = True

    date_pat = rf"(?:20\d{{2}}[-/.]\d{{1,2}}[-/.]\d{{1,2}}|(?:20\d{{2}}年)?\d{{1,2}}月\d{{1,2}}[日号]?|(?:{MONTH_RE})\.?\s+\d{{1,2}}(?:st|nd|rd|th)?(?:,?\s*20\d{{2}})?)"
    m = re.search(rf"(?:from\s+)?({date_pat})\s*(?:到|至|~|-|–|—|\bto\b|\buntil\b|\bthrough\b)\s*({date_pat})", t, re.I)
    if m:
        a, b = _date(m[1], today), _date(m[2], today)
        if a and b and b >= a:
            setr(a, b + dt.timedelta(days=1))
            return it

    rel = [
        (r"今年|本年|this year|year to date|\bytd\b|年初至今", lambda: (dt.date(today.year, 1, 1), dt.date(today.year + 1, 1, 1))),
        (r"去年|上年|上一年|last year|previous year|prior year", lambda: (dt.date(today.year - 1, 1, 1), dt.date(today.year, 1, 1))),
        (r"前年", lambda: (dt.date(today.year - 2, 1, 1), dt.date(today.year - 1, 1, 1))),
        (r"本月|这个月|当月|this month|month to date", lambda: _month_range(today.year, today.month)),
        (r"上个?月|上一个月|last month|previous month|prior month", lambda: _month_range(
            *(lambda d: (d.year, d.month))(_shift_months(today.replace(day=1), -1)))),
        (r"本季度|这个季度|当季|this quarter", lambda: _quarter_range(today.year, (today.month - 1) // 3 + 1)),
        (r"上个?季度|上一季度|上一个季度|last quarter|previous quarter|prior quarter", lambda: (
            lambda s: (s, _shift_months(s, 3)))(_shift_months(dt.date(today.year, 3 * ((today.month - 1) // 3) + 1, 1), -3))),
    ]
    # Absolute expressions first: they are more specific than relative words found elsewhere in the text.
    m = re.search(r"(20\d{2})\s*年?\s*(?:第\s*([一二三四1-4])\s*季度|([一二三四1-4])\s*季度|q([1-4]))", low)
    if not m:
        m2 = re.search(r"\bq([1-4])\s*(?:of\s*)?(20\d{2})\b", low)
        if m2:
            setr(*_quarter_range(int(m2[2]), int(m2[1])))
            return it
    if m:
        q = _num(m[2] or m[3] or m[4])
        setr(*_quarter_range(int(m[1]), q))
        return it
    m = re.search(r"(20\d{2})\s*年\s*(\d{1,2})\s*月", t) or re.search(r"(20\d{2})[-/](\d{1,2})(?![-/\d])", t)
    if m:
        setr(*_month_range(int(m[1]), int(m[2])))
        return it
    m = re.search(rf"\b({MONTH_RE})\.?\s*(20\d{{2}})\b", low)
    if m:
        setr(*_month_range(int(m[2]), EN_MONTHS[m[1]]))
        return it
    for pat, fn in rel:
        if re.search(pat, low):
            setr(*fn())
            return it
    m = re.search(r"(?:近|最近|过去)\s*(\d+|[一二两三四五六七八九十]+)\s*个?\s*(月|年|天|日|周)|"
                  r"(?:last|past|previous)\s+(\d+)\s+(months?|years?|days?|weeks?)", low)
    if m:
        n = _num(m[1] or m[3])
        unit = (m[2] or m[4] or "")[:1]
        if n:
            if unit in ("月", "m"):
                first = today.replace(day=1)
                setr(_shift_months(first, -n), first)
            elif unit in ("年", "y"):
                setr(dt.date(today.year - n, 1, 1), dt.date(today.year, 1, 1))
            elif unit in ("天", "日", "d"):
                setr(today - dt.timedelta(days=n), today + dt.timedelta(days=1))
            elif unit in ("周", "w"):
                setr(today - dt.timedelta(weeks=n), today + dt.timedelta(days=1))
            return it
    m = re.search(r"(?<!\d)(20\d{2})\s*(?:年|full year|fiscal year|\b)", low)
    if m and int(m[1]) <= today.year + 1:
        y = int(m[1])
        setr(dt.date(y, 1, 1), dt.date(y + 1, 1, 1))
        return it
    m = re.search(r"(?:第\s*)?([一二三四1-4])\s*季度|\bq([1-4])\b", low)
    if m:
        q = _num(m[1] or m[2])
        setr(*_quarter_range(_recent_quarter(q, today), q))
        return it
    m = re.search(r"(?<![\d年])(1[0-2]|[1-9]|十[一二]?|[一二三四五六七八九])\s*月(?:份)?(?![\d日号])", t)
    if m:
        mo = _num(m[1])
        if mo:
            setr(*_month_range(_recent_month(mo, today), mo))
            return it
    m = re.search(rf"\b(?:in\s+)?({MONTH_RE})\b", low)
    if m and m[1] not in ("may",):  # "may" is too ambiguous in English
        mo = EN_MONTHS[m[1]]
        setr(*_month_range(_recent_month(mo, today), mo))
        return it
    if re.search(r"期间|以来|之前|之后|since|before|after|between|during|period", low):
        it.has_time_words = True
    return it
