"""Synthetic retail/corporate lending dataset (合成银行信贷数据集).

Modelled on bank credit-risk reporting: loan contracts (disbursements) plus a month-end balance
snapshot with the five-category loan classification (五级分类: 正常/关注/次级/可疑/损失) and loan-loss
provisions. Balances are a *snapshot* (semi-additive) measure, which the semantic layer handles by
taking the period-end snapshot. All customers are fictitious.

Built-in patterns: real-estate and construction loans deteriorate from mid-2025, consumer-loan
growth, mortgage balances amortising, branch differences in asset quality.

python -m app.datagen.finance  -> deploy/mysql/30_dw_finance.sql
"""
from __future__ import annotations

import datetime as dt
import random
from pathlib import Path

from app.datagen.base import Dataset, TableData, money, month_ends

DATABASE = "dw_finance"
DISBURSE_START = dt.date(2023, 1, 1)
SNAP_START = dt.date(2024, 12, 1)
END = dt.date(2026, 11, 30)

BRANCHES = [
    ("B01", "杭州分行", "Hangzhou Branch", "杭州", "Hangzhou", "华东", "East China", 1.0),
    ("B02", "上海分行", "Shanghai Branch", "上海", "Shanghai", "华东", "East China", 1.2),
    ("B03", "南京分行", "Nanjing Branch", "南京", "Nanjing", "华东", "East China", 0.8),
    ("B04", "北京分行", "Beijing Branch", "北京", "Beijing", "华北", "North China", 1.1),
    ("B05", "广州分行", "Guangzhou Branch", "广州", "Guangzhou", "华南", "South China", 0.9),
    ("B06", "深圳分行", "Shenzhen Branch", "深圳", "Shenzhen", "华南", "South China", 1.0),
    ("B07", "成都分行", "Chengdu Branch", "成都", "Chengdu", "西南", "Southwest China", 0.7),
    ("B08", "武汉分行", "Wuhan Branch", "武汉", "Wuhan", "华中", "Central China", 0.6),
]
BRANCH_RISK = {"B07": 1.5, "B08": 1.3, "B05": 1.1}

# id, zh, en, category zh, category en, customer type, amount range, term months, base rate, weight
PRODUCTS = [
    ("LP01", "个人住房贷款", "Residential Mortgage", "个人贷款", "Retail Loan", "个人", (500_000, 3_000_000), (240, 360), 0.039, 30),
    ("LP02", "个人消费贷款", "Personal Consumer Loan", "个人贷款", "Retail Loan", "个人", (30_000, 300_000), (12, 60), 0.048, 30),
    ("LP03", "信用卡分期", "Credit Card Installment", "个人贷款", "Retail Loan", "个人", (5_000, 80_000), (6, 24), 0.065, 20),
    ("LP04", "个人经营贷款", "Personal Business Loan", "个人贷款", "Retail Loan", "个人", (200_000, 2_000_000), (12, 60), 0.042, 10),
    ("LP05", "流动资金贷款", "Working Capital Loan", "对公贷款", "Corporate Loan", "对公", (2_000_000, 30_000_000), (12, 36), 0.037, 7),
    ("LP06", "固定资产贷款", "Fixed Asset Loan", "对公贷款", "Corporate Loan", "对公", (10_000_000, 80_000_000), (36, 120), 0.040, 3),
]
INDUSTRIES = [
    ("制造业", "Manufacturing", 0.30, 1.0), ("批发和零售业", "Wholesale and Retail", 0.22, 1.1),
    ("房地产业", "Real Estate", 0.15, 1.0), ("建筑业", "Construction", 0.13, 1.0),
    ("信息技术服务业", "Information Technology", 0.12, 0.6), ("交通运输业", "Transportation", 0.08, 0.9),
]
DETERIORATING = {"房地产业", "建筑业"}
RATINGS = [("AAA", 0.10, 0.3), ("AA", 0.25, 0.5), ("A", 0.30, 0.8), ("BBB", 0.20, 1.2), ("BB", 0.10, 2.0), ("B", 0.05, 3.5)]
RATE_SPREAD = {"AAA": -0.003, "AA": -0.0015, "A": 0.0, "BBB": 0.003, "BB": 0.007, "B": 0.012}
CLASSES = [("正常", "Pass"), ("关注", "Special Mention"), ("次级", "Substandard"), ("可疑", "Doubtful"), ("损失", "Loss")]
PROVISION = [0.01, 0.02, 0.25, 0.50, 1.00]
SURNAMES = "王李张刘陈杨黄赵吴周徐孙马朱胡郭何高林罗郑梁谢宋唐许韩冯邓曹彭曾肖田董袁潘"
GIVEN = "伟芳娜敏静丽强磊军洋勇艳杰娟涛明超秀霞平刚桂英华建国志红玲文斌宁浩宇欣怡"
COMPANY_A = ["华", "鑫", "瑞", "恒", "泰", "宏", "联", "盛", "远", "通", "达", "安", "信", "合", "嘉"]
COMPANY_B = {"制造业": "精密制造", "批发和零售业": "商贸", "房地产业": "置业", "建筑业": "建设工程",
             "信息技术服务业": "信息科技", "交通运输业": "物流"}


def _w(rng, items, idx):
    return rng.choices(items, weights=[i[idx] for i in items], k=1)[0]


def _add_months(d: dt.date, n: int) -> dt.date:
    y, m = divmod(d.month - 1 + n, 12)
    year, month = d.year + y, m + 1
    day = min(d.day, 28)
    return dt.date(year, month, day)


def build(seed: int = 20260102) -> Dataset:
    rng = random.Random(seed)

    branches = TableData("dim_branch", """
        CREATE TABLE dim_branch (
            branch_id VARCHAR(10) PRIMARY KEY,
            branch_name VARCHAR(30),
            branch_name_en VARCHAR(50),
            city VARCHAR(20),
            city_en VARCHAR(30),
            region VARCHAR(20),
            region_en VARCHAR(30)
        )""", ["branch_id", "branch_name", "branch_name_en", "city", "city_en", "region", "region_en"],
        [b[:7] for b in BRANCHES])

    products = TableData("dim_loan_product", """
        CREATE TABLE dim_loan_product (
            product_id VARCHAR(10) PRIMARY KEY,
            product_name VARCHAR(30),
            product_name_en VARCHAR(50),
            product_category VARCHAR(20),
            product_category_en VARCHAR(30)
        )""", ["product_id", "product_name", "product_name_en", "product_category", "product_category_en"],
        [p[:5] for p in PRODUCTS])

    customers = TableData("dim_customer", """
        CREATE TABLE dim_customer (
            customer_id VARCHAR(12) PRIMARY KEY,
            customer_name VARCHAR(60),
            customer_type VARCHAR(10),
            customer_type_en VARCHAR(20),
            industry VARCHAR(30),
            industry_en VARCHAR(40),
            credit_rating VARCHAR(5)
        )""", ["customer_id", "customer_name", "customer_type", "customer_type_en", "industry", "industry_en",
               "credit_rating"])
    indiv, corp = [], []
    cust_info: dict[str, tuple] = {}
    for i in range(1, 2201):
        cid = f"CU{i:06d}"
        rating = _w(rng, RATINGS, 1)
        if i % 8 == 0:  # ~12.5% corporate customers
            ind = _w(rng, INDUSTRIES, 2)
            name = "".join(rng.sample(COMPANY_A, 2)) + COMPANY_B[ind[0]] + "有限公司"
            row = (cid, name, "对公", "Corporate", ind[0], ind[1], rating[0])
            corp.append(cid)
        else:
            name = rng.choice(SURNAMES) + "".join(rng.choice(GIVEN) for _ in range(rng.choice([1, 2])))
            row = (cid, name, "个人", "Individual", "个人", "Individual", rating[0])
            indiv.append(cid)
        customers.rows.append(row)
        cust_info[cid] = row

    contracts = TableData("fact_loan_contract", """
        CREATE TABLE fact_loan_contract (
            loan_id VARCHAR(14) PRIMARY KEY,
            customer_id VARCHAR(12),
            branch_id VARCHAR(10),
            product_id VARCHAR(10),
            disburse_date DATE,
            maturity_date DATE,
            contract_amount DECIMAL(16,2),
            term_months INT,
            interest_rate DECIMAL(8,6)
        )""", ["loan_id", "customer_id", "branch_id", "product_id", "disburse_date", "maturity_date",
               "contract_amount", "term_months", "interest_rate"])

    loans = []
    days = (END - DISBURSE_START).days + 1
    lid = 1
    for offset in range(days):
        day = DISBURSE_START + dt.timedelta(days=offset)
        if day.weekday() >= 5:
            continue
        growth = 1 + 0.10 * offset / 365.0
        for _ in range(rng.choices([2, 3, 4, 5], weights=[2, 4, 3, 1])[0]):
            prod = _w(rng, PRODUCTS, 9)
            if prod[0] == "LP02":  # consumer loans grow faster
                if rng.random() > 0.7 * growth:
                    continue
            branch = _w(rng, BRANCHES, 7)
            cid = rng.choice(corp if prod[5] == "对公" else indiv)
            lo, hi = prod[6]
            amount = round(rng.uniform(lo, hi) / 1000) * 1000
            term = rng.randint(*prod[7])
            term = (term // 12) * 12 if term >= 24 else term
            rating = cust_info[cid][6]
            rate = round(prod[8] + RATE_SPREAD[rating] + rng.uniform(-0.002, 0.002), 6)
            maturity = _add_months(day, term)
            loan_id = f"LN{lid:010d}"
            lid += 1
            contracts.rows.append((loan_id, cid, branch[0], prod[0], day, maturity, money(amount), term, rate))
            loans.append((loan_id, cid, branch[0], prod, day, maturity, amount, term))

    balance = TableData("fact_loan_balance", """
        CREATE TABLE fact_loan_balance (
            snapshot_date DATE,
            loan_id VARCHAR(14),
            customer_id VARCHAR(12),
            branch_id VARCHAR(10),
            product_id VARCHAR(10),
            balance DECIMAL(16,2),
            overdue_days INT,
            risk_class VARCHAR(10),
            risk_class_en VARCHAR(20),
            provision_amount DECIMAL(16,2),
            PRIMARY KEY (snapshot_date, loan_id)
        )""", ["snapshot_date", "loan_id", "customer_id", "branch_id", "product_id", "balance", "overdue_days",
               "risk_class", "risk_class_en", "provision_amount"])

    snapshots = month_ends(SNAP_START, END)
    for loan_id, cid, branch_id, prod, start, maturity, amount, term in loans:
        cust = cust_info[cid]
        rating_mult = dict((r[0], r[2]) for r in RATINGS)[cust[6]]
        industry = cust[4]
        ind_mult = next((i[3] for i in INDUSTRIES if i[0] == industry), 1.0)
        state = 0  # index into CLASSES
        written_off = False
        months_in_loss = 0
        # Walk the loan month by month from disbursement, recording month-end snapshots.
        for me in month_ends(dt.date(start.year, start.month, 1), min(maturity, END)):
            if me < start:
                continue
            elapsed = (me.year - start.year) * 12 + me.month - start.month
            if elapsed >= term or written_off:
                break
            remaining = amount * (1 - elapsed / term) if prod[0] in ("LP01", "LP02", "LP03", "LP04") else (
                amount if elapsed < term - 1 else amount * 0.5)
            # Monthly default-migration probability
            p = 0.0016 * rating_mult * ind_mult * BRANCH_RISK.get(branch_id, 1.0)
            if industry in DETERIORATING and me >= dt.date(2025, 6, 1):
                p *= 5.0
            if prod[0] == "LP03":
                p *= 1.8
            if state == 0:
                if rng.random() < p:
                    state = 1
            elif state < 4:
                r = rng.random()
                if r < (0.14, 0.10, 0.07)[state - 1]:
                    state += 1
                elif state == 1 and r < 0.30:
                    state = 0  # cured / 关注类回调为正常
            else:
                months_in_loss += 1
                if months_in_loss > 6:  # written off / 核销
                    written_off = True
                    continue
            if me < SNAP_START:
                continue
            overdue = [0, rng.randint(1, 90), rng.randint(91, 180), rng.randint(181, 360), rng.randint(361, 720)][state]
            if state == 0 and rng.random() < 0.01:
                overdue = rng.randint(1, 30)
            bal = remaining * rng.uniform(0.98, 1.0)
            balance.rows.append((me, loan_id, cid, branch_id, prod[0], money(bal), overdue, CLASSES[state][0],
                                 CLASSES[state][1], money(bal * PROVISION[state] * rng.uniform(1.0, 1.3))))

    balance.rows.sort(key=lambda r: (r[0], r[1]))
    return Dataset(DATABASE, [branches, products, customers, contracts, balance])


if __name__ == "__main__":
    out = Path(__file__).parents[2] / "deploy" / "mysql" / "30_dw_finance.sql"
    ds = build()
    ds.write_mysql_script(out)
    print(out, {t.name: len(t.rows) for t in ds.tables})
