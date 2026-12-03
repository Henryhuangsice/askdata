"""Synthetic hospital dataset (合成医院运营数据集).

Star schema modelled on hospital performance reporting (国家三级公立医院绩效考核 style indicators):
inpatient discharges and outpatient visits with department, doctor, patient and ICD-10 diagnosis
dimensions. Values are bilingual (`*_en` columns). All people are fictitious.

Built-in patterns for analysis: winter peak of respiratory admissions, falling drug-cost ratio
(药占比) after 2025, a slight rise in heart-failure readmissions, annual volume growth.

python -m app.datagen.medical  -> deploy/mysql/20_dw_medical.sql
"""
from __future__ import annotations

import datetime as dt
import random
from pathlib import Path

from app.datagen.base import Dataset, TableData, money

DATABASE = "dw_medical"
START = dt.date(2024, 1, 1)
END = dt.date(2026, 11, 30)

DEPARTMENTS = [
    # id, zh, en, category zh, category en, beds
    ("D01", "心血管内科", "Cardiology", "内科", "Internal Medicine", 60),
    ("D02", "呼吸内科", "Respiratory Medicine", "内科", "Internal Medicine", 50),
    ("D03", "消化内科", "Gastroenterology", "内科", "Internal Medicine", 45),
    ("D04", "神经内科", "Neurology", "内科", "Internal Medicine", 45),
    ("D05", "内分泌科", "Endocrinology", "内科", "Internal Medicine", 30),
    ("D06", "普通外科", "General Surgery", "外科", "Surgery", 55),
    ("D07", "骨科", "Orthopedics", "外科", "Surgery", 50),
    ("D08", "神经外科", "Neurosurgery", "外科", "Surgery", 35),
    ("D09", "妇产科", "Obstetrics & Gynecology", "妇产科", "Obstetrics & Gynecology", 40),
    ("D10", "儿科", "Pediatrics", "儿科", "Pediatrics", 40),
    ("D11", "肿瘤科", "Oncology", "内科", "Internal Medicine", 45),
    ("D12", "急诊科", "Emergency Medicine", "急诊", "Emergency", 20),
]

CHAPTERS = {
    "I": ("循环系统疾病", "Diseases of the circulatory system"),
    "J": ("呼吸系统疾病", "Diseases of the respiratory system"),
    "K": ("消化系统疾病", "Diseases of the digestive system"),
    "E": ("内分泌、营养和代谢疾病", "Endocrine, nutritional and metabolic diseases"),
    "S": ("损伤", "Injury"),
    "M": ("肌肉骨骼系统和结缔组织疾病", "Diseases of the musculoskeletal system"),
    "O": ("妊娠、分娩和产褥期", "Pregnancy, childbirth and the puerperium"),
    "C": ("肿瘤", "Neoplasms"),
    "A": ("某些传染病和寄生虫病", "Certain infectious and parasitic diseases"),
}

# code, zh, en, dept, weight(inpatient), los_mean, daily_cost, drug_ratio, material_ratio,
# mortality, readmit, surgery_prob, surgery_cost, age range, sex ('F' or None), winter factor
DIAGNOSES = [
    ("I21", "急性心肌梗死", "Acute myocardial infarction", "D01", 5, 8, 4200, 0.30, 0.35, 0.050, 0.08, 0.70, 35000, (45, 90), None, 1.2),
    ("I50", "心力衰竭", "Heart failure", "D01", 6, 9, 2600, 0.42, 0.06, 0.035, 0.16, 0.02, 0, (55, 95), None, 1.3),
    ("I10", "原发性高血压", "Essential hypertension", "D01", 2, 5, 1500, 0.45, 0.04, 0.002, 0.04, 0.0, 0, (40, 90), None, 1.0),
    ("J18", "肺炎", "Pneumonia", "D02", 10, 8, 1900, 0.40, 0.05, 0.020, 0.06, 0.0, 0, (1, 95), None, 1.9),
    ("J44", "慢性阻塞性肺疾病", "Chronic obstructive pulmonary disease", "D02", 6, 10, 1800, 0.44, 0.05, 0.020, 0.14, 0.0, 0, (50, 95), None, 1.6),
    ("K29", "胃炎", "Gastritis", "D03", 4, 5, 1400, 0.38, 0.08, 0.000, 0.03, 0.0, 0, (18, 85), None, 1.0),
    ("K80", "胆石症", "Cholelithiasis", "D06", 5, 7, 2600, 0.22, 0.30, 0.002, 0.03, 0.80, 15000, (25, 85), None, 1.0),
    ("K35", "急性阑尾炎", "Acute appendicitis", "D06", 5, 5, 2800, 0.20, 0.28, 0.001, 0.02, 0.95, 9000, (8, 70), None, 1.0),
    ("I63", "脑梗死", "Cerebral infarction", "D04", 7, 12, 2300, 0.36, 0.10, 0.030, 0.07, 0.05, 20000, (50, 95), None, 1.2),
    ("E11", "2型糖尿病", "Type 2 diabetes mellitus", "D05", 5, 8, 1500, 0.40, 0.05, 0.003, 0.05, 0.0, 0, (35, 90), None, 1.0),
    ("S72", "股骨骨折", "Fracture of femur", "D07", 4, 13, 3000, 0.18, 0.42, 0.010, 0.04, 0.90, 42000, (55, 98), None, 1.1),
    ("M17", "膝关节骨关节炎", "Osteoarthritis of knee", "D07", 3, 10, 2600, 0.15, 0.48, 0.001, 0.02, 0.85, 50000, (50, 85), None, 1.0),
    ("S06", "颅内损伤", "Intracranial injury", "D08", 3, 15, 4600, 0.28, 0.25, 0.060, 0.06, 0.50, 60000, (10, 90), None, 1.0),
    ("O80", "单胎顺产", "Single spontaneous delivery", "D09", 7, 3, 2100, 0.15, 0.15, 0.000, 0.01, 0.0, 0, (20, 42), "F", 1.0),
    ("C34", "支气管和肺恶性肿瘤", "Malignant neoplasm of bronchus and lung", "D11", 5, 11, 4200, 0.52, 0.12, 0.040, 0.20, 0.25, 50000, (45, 88), None, 1.0),
    ("C16", "胃恶性肿瘤", "Malignant neoplasm of stomach", "D11", 3, 12, 4000, 0.48, 0.15, 0.035, 0.18, 0.35, 45000, (45, 88), None, 1.0),
    ("A09", "感染性胃肠炎", "Infectious gastroenteritis", "D10", 5, 4, 1200, 0.42, 0.05, 0.000, 0.02, 0.0, 0, (0, 12), None, 1.3),
    ("J06", "急性上呼吸道感染", "Acute upper respiratory infection", "D10", 5, 4, 1100, 0.45, 0.04, 0.000, 0.02, 0.0, 0, (0, 12), None, 2.0),
    ("T14", "多发性损伤", "Multiple injuries", "D12", 2, 4, 3500, 0.25, 0.25, 0.030, 0.03, 0.30, 15000, (10, 85), None, 1.0),
]
CHAPTER_OF = {"T": "S"}

INSURANCE = [("城镇职工医保", "Employee Basic Medical Insurance", 0.45), ("城乡居民医保", "Resident Basic Medical Insurance", 0.40),
             ("自费", "Self-pay", 0.10), ("商业保险", "Commercial Insurance", 0.05)]
CITIES = [("杭州", "Hangzhou", 0.4), ("宁波", "Ningbo", 0.2), ("绍兴", "Shaoxing", 0.15), ("嘉兴", "Jiaxing", 0.15),
          ("温州", "Wenzhou", 0.10)]
TITLES = [("主任医师", "Chief Physician"), ("副主任医师", "Associate Chief Physician"), ("主治医师", "Attending Physician"),
          ("住院医师", "Resident Physician"), ("住院医师", "Resident Physician")]
STATUS = {"治愈": "Cured", "好转": "Improved", "未愈": "Not cured", "死亡": "Death"}
SURNAMES = "王李张刘陈杨黄赵吴周徐孙马朱胡郭何高林罗郑梁谢宋唐许韩冯邓曹彭曾肖田董袁潘于蒋蔡余杜叶程苏魏吕丁任沈"
GIVEN = "伟芳娜敏静丽强磊军洋勇艳杰娟涛明超秀霞平刚桂英华建国志红玲文斌宁浩宇欣怡梓涵子轩佳琪晨阳思远"


def _pick(rng: random.Random, items, weight_index=-1):
    return rng.choices(items, weights=[i[weight_index] for i in items], k=1)[0]


def _name(rng: random.Random) -> str:
    return rng.choice(SURNAMES) + "".join(rng.choice(GIVEN) for _ in range(rng.choice([1, 2])))


def build(seed: int = 20260101) -> Dataset:
    rng = random.Random(seed)

    departments = TableData("dim_department", """
        CREATE TABLE dim_department (
            department_id VARCHAR(10) PRIMARY KEY,
            department_name VARCHAR(50),
            department_name_en VARCHAR(80),
            department_category VARCHAR(20),
            department_category_en VARCHAR(40),
            bed_count INT
        )""", ["department_id", "department_name", "department_name_en", "department_category",
               "department_category_en", "bed_count"], [tuple(d) for d in DEPARTMENTS])

    diagnoses = TableData("dim_diagnosis", """
        CREATE TABLE dim_diagnosis (
            diagnosis_code VARCHAR(10) PRIMARY KEY,
            diagnosis_name VARCHAR(80),
            diagnosis_name_en VARCHAR(120),
            icd_chapter VARCHAR(60),
            icd_chapter_en VARCHAR(100)
        )""", ["diagnosis_code", "diagnosis_name", "diagnosis_name_en", "icd_chapter", "icd_chapter_en"])
    for d in DIAGNOSES:
        ch = CHAPTERS[CHAPTER_OF.get(d[0][0], d[0][0])]
        diagnoses.rows.append((d[0], d[1], d[2], ch[0], ch[1]))

    doctors = TableData("dim_doctor", """
        CREATE TABLE dim_doctor (
            doctor_id VARCHAR(10) PRIMARY KEY,
            doctor_name VARCHAR(20),
            title VARCHAR(20),
            title_en VARCHAR(40),
            department_id VARCHAR(10)
        )""", ["doctor_id", "doctor_name", "title", "title_en", "department_id"])
    doctors_by_dept: dict[str, list[str]] = {}
    n = 1
    for dep in DEPARTMENTS:
        for title in TITLES:
            did = f"DR{n:03d}"
            n += 1
            doctors.rows.append((did, _name(rng), title[0], title[1], dep[0]))
            doctors_by_dept.setdefault(dep[0], []).append(did)

    patients = TableData("dim_patient", """
        CREATE TABLE dim_patient (
            patient_id VARCHAR(12) PRIMARY KEY,
            patient_name VARCHAR(20),
            gender VARCHAR(4),
            gender_en VARCHAR(10),
            birth_year INT,
            insurance_type VARCHAR(20),
            insurance_type_en VARCHAR(60),
            city VARCHAR(20),
            city_en VARCHAR(30)
        )""", ["patient_id", "patient_name", "gender", "gender_en", "birth_year", "insurance_type",
               "insurance_type_en", "city", "city_en"])
    pool: list[tuple[str, str, int]] = []  # id, gender, birth_year
    for i in range(1, 4001):
        pid = f"P{i:06d}"
        g = rng.choice(["男", "女"])
        # Age mix: ~15% children, rest adults skewed older
        by = rng.randint(2012, 2025) if rng.random() < 0.15 else int(2026 - min(98, max(18, rng.gauss(58, 17))))
        ins = _pick(rng, INSURANCE)
        city = _pick(rng, CITIES)
        patients.rows.append((pid, _name(rng), g, "Male" if g == "男" else "Female", by, ins[0], ins[1], city[0], city[1]))
        pool.append((pid, g, by))

    def find_patient(year: int, age_range, sex) -> tuple[str, int]:
        lo, hi = age_range
        for _ in range(200):
            pid, g, by = rng.choice(pool)
            age = year - by
            if lo <= age <= hi and (sex is None or (sex == "F" and g == "女")):
                return pid, age
        pid, g, by = rng.choice(pool)
        return pid, max(0, year - by)

    inpatient = TableData("fact_inpatient_visit", """
        CREATE TABLE fact_inpatient_visit (
            visit_id VARCHAR(16) PRIMARY KEY,
            patient_id VARCHAR(12),
            department_id VARCHAR(10),
            doctor_id VARCHAR(10),
            diagnosis_code VARCHAR(10),
            admission_date DATE,
            discharge_date DATE,
            length_of_stay INT,
            age_at_admission INT,
            surgery_flag TINYINT,
            total_cost DECIMAL(12,2),
            drug_cost DECIMAL(12,2),
            material_cost DECIMAL(12,2),
            discharge_status VARCHAR(10),
            discharge_status_en VARCHAR(20),
            readmitted_30d TINYINT
        )""", ["visit_id", "patient_id", "department_id", "doctor_id", "diagnosis_code", "admission_date",
               "discharge_date", "length_of_stay", "age_at_admission", "surgery_flag", "total_cost", "drug_cost",
               "material_cost", "discharge_status", "discharge_status_en", "readmitted_30d"])

    days = (END - START).days + 1
    vid = 1
    for offset in range(days):
        day = START + dt.timedelta(days=offset)
        years_in = offset / 365.0
        winter = day.month in (12, 1, 2)
        for d in DIAGNOSES:
            (code, _, _, dept, weight, los_mean, daily, drug_r, mat_r, mort, readmit, surg_p, surg_cost,
             age_range, sex, winter_f) = d
            lam = weight * 0.11 * (1 + 0.06 * years_in) * (winter_f if winter else 1.0)
            k = sum(1 for _ in range(6) if rng.random() < lam / 6)
            for _ in range(k):
                los = max(1, round(rng.gauss(los_mean, los_mean * 0.35)))
                # Clinical-pathway management shortens stays slowly over time
                los = max(1, round(los * (1 - 0.03 * years_in)))
                discharge = day + dt.timedelta(days=los)
                if discharge > END:
                    continue
                pid, age = find_patient(day.year, age_range, sex)
                surgery = 1 if rng.random() < surg_p else 0
                total = los * daily * rng.uniform(0.8, 1.25) + surgery * surg_cost * rng.uniform(0.8, 1.2)
                # Policy effect: drug ratio falls from 2025 (药占比控制)
                drug_adj = 1.0 if day.year == 2024 else (0.9 if day.year == 2025 else 0.82)
                drug = total * drug_r * drug_adj * rng.uniform(0.85, 1.15)
                material = total * mat_r * rng.uniform(0.85, 1.15)
                age_mort = mort * (1.6 if age >= 80 else 1.0)
                if rng.random() < age_mort:
                    status = "死亡"
                else:
                    status = rng.choices(["治愈", "好转", "未愈"], weights=[0.5, 0.45, 0.05])[0]
                readmit_p = readmit * (1 + (0.25 * years_in if code == "I50" else 0))
                readm = 0 if status == "死亡" else (1 if rng.random() < readmit_p else 0)
                inpatient.rows.append((
                    f"IP{vid:08d}", pid, dept, rng.choice(doctors_by_dept[dept]), code, day, discharge, los, age,
                    surgery, money(total), money(drug), money(material), status, STATUS[status], readm))
                vid += 1

    outpatient = TableData("fact_outpatient_visit", """
        CREATE TABLE fact_outpatient_visit (
            visit_id VARCHAR(16) PRIMARY KEY,
            patient_id VARCHAR(12),
            department_id VARCHAR(10),
            doctor_id VARCHAR(10),
            diagnosis_code VARCHAR(10),
            visit_date DATE,
            is_emergency TINYINT,
            total_fee DECIMAL(10,2),
            drug_fee DECIMAL(10,2)
        )""", ["visit_id", "patient_id", "department_id", "doctor_id", "diagnosis_code", "visit_date",
               "is_emergency", "total_fee", "drug_fee"])
    op_weights = {"D01": 12, "D02": 12, "D03": 10, "D04": 8, "D05": 9, "D06": 7, "D07": 8, "D08": 2, "D09": 8,
                  "D10": 14, "D11": 5, "D12": 10}
    diag_by_dept: dict[str, list[tuple]] = {}
    for d in DIAGNOSES:
        diag_by_dept.setdefault(d[3], []).append(d)
    diag_by_dept["D09"] = diag_by_dept.get("D09", [])
    ovid = 1
    dept_ids = list(op_weights)
    for offset in range(days):
        day = START + dt.timedelta(days=offset)
        weekend = day.weekday() >= 5
        base = 22 * (1 + 0.05 * offset / 365.0) * (0.55 if weekend else 1.0)
        if day.month in (12, 1, 2):
            base *= 1.15
        count = max(0, round(rng.gauss(base, base * 0.15)))
        for _ in range(count):
            dept = rng.choices(dept_ids, weights=[op_weights[x] for x in dept_ids])[0]
            candidates = diag_by_dept.get(dept) or DIAGNOSES
            d = rng.choice(candidates)
            pid, _age = find_patient(day.year, d[13], d[14])
            fee = rng.lognormvariate(5.6, 0.6)  # ~ 270 CNY median
            emergency = 1 if dept == "D12" else 0
            drug_adj = 1.0 if day.year == 2024 else (0.92 if day.year == 2025 else 0.85)
            outpatient.rows.append((f"OP{ovid:08d}", pid, dept, rng.choice(doctors_by_dept[dept]), d[0], day,
                                    emergency, money(fee), money(fee * 0.45 * drug_adj * rng.uniform(0.7, 1.2))))
            ovid += 1

    return Dataset(DATABASE, [departments, diagnoses, doctors, patients, inpatient, outpatient])


if __name__ == "__main__":
    out = Path(__file__).parents[2] / "deploy" / "mysql" / "20_dw_medical.sql"
    ds = build()
    ds.write_mysql_script(out)
    print(out, {t.name: len(t.rows) for t in ds.tables})
