#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Validate the survey draft, Tencent Survey text, codebook, and blank template.

Run from the repository root:
    python analysis/validate_instrument.py
Only the Python standard library is required.
"""
from __future__ import annotations

import csv
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SURVEY_DIR = ROOT / "survey"
DATA_DIR = ROOT / "data"
DOCS_DIR = ROOT / "docs"

MPAI_LABELS = ["几乎没有", "偶尔", "有时", "经常", "总是"]
PSQI_FREQ_LABELS = ["无", "少于1次/周", "1–2次/周", "3次及以上/周"]
EXPECTED_COUNTS = {"A": 5, "B": 2, "C": 17, "D": 19, "E": 1}
EXPECTED_IDS = (
    [f"A{i}" for i in range(1, 6)]
    + [f"B{i}" for i in range(1, 3)]
    + [f"C{i}" for i in range(1, 18)]
    + [f"D{i}" for i in range(1, 20)]
    + ["E1"]
)
MPAI_DIMENSION_COUNTS = {"失控性": 7, "戒断性": 4, "逃避性": 3, "低效性": 3}

errors: list[str] = []
checks = 0


def check(condition: bool, message: str) -> None:
    global checks
    checks += 1
    if not condition:
        errors.append(message)


def load_json() -> dict:
    with (SURVEY_DIR / "questionnaire.json").open(encoding="utf-8") as f:
        return json.load(f)


def parse_dsl(text: str) -> tuple[str, list[dict]]:
    blocks = [b.strip() for b in re.split(r"\n\s*\n", text.strip()) if b.strip()]
    title = blocks[0]
    parsed: list[dict] = []
    for block in blocks[1:]:
        if block == "=== 分页 ===" or "[段落说明]" in block:
            continue
        lines = block.splitlines()
        head = lines[0]
        m = re.match(
            r"^(?P<title>.+?)\[(?P<type>单选题|单行文本题)\](?:\[(?P<req>必答|选答)\])?(?:\((?P<desc>.*)\))?$",
            head,
        )
        if not m:
            errors.append(f"DSL 题目头无法解析: {head!r}")
            continue
        parsed.append(
            {
                "title": m.group("title"),
                "type": m.group("type"),
                "required": m.group("req") == "必答",
                "description": m.group("desc") or "",
                "options": [line.strip() for line in lines[1:] if line.strip()],
            }
        )
    return title, parsed


def validate_survey(survey: dict) -> None:
    questions = survey["questions"]
    check(survey["title"] == "大学生睡前手机使用与睡眠质量调查", "问卷标题不符")
    check(survey["language"] == "zh-CN", "语言应为 zh-CN")
    check(len(questions) == 44, f"题目总数应为 44，实际 {len(questions)}")
    check([q["id"] for q in questions] == EXPECTED_IDS, "题目 ID 或顺序不符合预期")
    check([q["platform_order"] for q in questions] == list(range(1, 45)), "platform_order 应为 1–44 连续")
    check(len({q["id"] for q in questions}) == 44, "题目 ID 存在重复")
    check(len({q["variable"] for q in questions}) == 44, "变量名存在重复")
    check(all(q["variable"] and q["title"] for q in questions), "存在空变量名或空题干")
    check(not any(q["id"] in q["title"][:4] for q in questions), "题干开头不应手写题号")

    for sec, expected in EXPECTED_COUNTS.items():
        actual = sum(1 for q in questions if q["section"] == sec)
        check(actual == expected, f"{sec} 部分题数应为 {expected}，实际 {actual}")

    by_id = {q["id"]: q for q in questions}

    # Background: age must be required quantitative, others single choice.
    check(by_id["A3"]["type"] == "single_line" and by_id["A3"]["required"], "A3 应为必答填空题")
    for qid in ["A1", "A2", "A4", "A5"]:
        check(by_id[qid]["type"] == "single_choice" and len(by_id[qid]["options"]) >= 4, f"{qid} 选项不足")

    # B: ordinal 0-5
    for qid in ["B1", "B2"]:
        q = by_id[qid]
        check(q["type"] == "single_choice", f"{qid} 应为单选")
        check([o["value"] for o in q["options"]] == list(range(6)), f"{qid} 应编码为 0–5")
        check(q["scoring"]["role"] == "exposure", f"{qid} 应为暴露变量")

    # MPAI
    dims = [by_id[f"C{i}"]["scoring"]["dimension"] for i in range(1, 18)]
    for i, dimension in enumerate(
        ["失控性"] * 7 + ["戒断性"] * 4 + ["逃避性"] * 3 + ["低效性"] * 3, start=1
    ):
        q = by_id[f"C{i}"]
        check(q["scoring"]["dimension"] == dimension, f"C{i} 维度应为 {dimension}")
        check(q["type"] == "single_choice" and q["required"], f"C{i} 应为必答单选")
        check([o["label"] for o in q["options"]] == MPAI_LABELS, f"C{i} 选项标签不符")
        check([o["value"] for o in q["options"]] == [1, 2, 3, 4, 5], f"C{i} 计分应为 1–5")
        check(q["variable"] == f"mpai_{i:02d}", f"C{i} 变量名应为 mpai_{i:02d}")
    for dimension, expected in MPAI_DIMENSION_COUNTS.items():
        check(dims.count(dimension) == expected, f"MPAI 维度 {dimension} 条目数应为 {expected}")

    # PSQI
    scored_ids = []
    for i in range(1, 20):
        q = by_id[f"D{i}"]
        check(q["variable"] == f"psqi_{i:02d}", f"D{i} 变量名应为 psqi_{i:02d}")
        if i == 19:
            check(q["type"] == "single_line" and not q["required"], "D19 应为选答填空")
            check(q["scoring"]["role"] == "unscored", "D19 应不计分")
        else:
            check(q["required"], f"D{i} 应为必答")
            check(q["scoring"]["role"] != "unscored", f"D{i} 应参与计分")
            scored_ids.append(q["id"])
    check(len(scored_ids) == 18, f"PSQI 计分条目应为 18，实际 {len(scored_ids)}")

    for i in range(1, 5):
        check(by_id[f"D{i}"]["type"] == "single_line", f"D{i} 应为时间/数值填空")
    for i in range(5, 15):
        q = by_id[f"D{i}"]
        check(q["type"] == "single_choice", f"D{i} 应为单选")
        check([o["label"] for o in q["options"]] == PSQI_FREQ_LABELS, f"D{i} 频率选项不符")
        check([o["value"] for o in q["options"]] == [0, 1, 2, 3], f"D{i} 计分应为 0–3")
    check(by_id["D5"]["scoring"]["component"] == ["E", "B"], "D5 应同时用于成分 B 与 E")
    for i in range(6, 15):
        check(by_id[f"D{i}"]["scoring"]["component"] == ["E"], f"D{i} 应仅用于成分 E")
    check(by_id["D15"]["scoring"]["component"] == ["A"], "D15 应仅用于成分 A")
    check(by_id["D16"]["scoring"]["component"] == ["F"], "D16 应仅用于成分 F")
    check(by_id["D17"]["scoring"]["component"] == ["G"], "D17 应仅用于成分 G")
    check(by_id["D18"]["scoring"]["component"] == ["G"], "D18 应仅用于成分 G")
    check([o["value"] for o in by_id["D15"]["options"]] == [0, 1, 2, 3], "D15 计分应为 0–3")
    check([o["value"] for o in by_id["D18"]["options"]] == [0, 1, 2, 3], "D18 计分应为 0–3")

    # Attention check
    q = by_id["E1"]
    check(q["type"] == "single_choice" and q["required"], "E1 应为必答单选")
    check(q["scoring"]["correct_value"] == 4, "E1 正确答案编码应为 4")
    labels = {o["value"]: o["label"] for o in q["options"]}
    check(labels.get(4) == "同意", "E1 编码 4 对应的选项应为“同意”")
    check("同意" in q["title"], "E1 题干应明确要求选择“同意”")


def validate_dsl(survey: dict) -> None:
    text = (SURVEY_DIR / "tencent_survey_import.txt").read_text(encoding="utf-8")
    title, parsed = parse_dsl(text)
    check(title == survey["title"], "建卷文本首行标题与 JSON 不一致")
    check(len(parsed) == 44, f"建卷文本应含 44 题，实际解析 {len(parsed)}")
    if len(parsed) != 44:
        return
    for q, p in zip(survey["questions"], parsed):
        expected_type = "单选题" if q["type"] == "single_choice" else "单行文本题"
        check(p["type"] == expected_type, f"{q['id']} 建卷题型不符")
        check(p["title"] == q["title"], f"{q['id']} 建卷题干不符: {p['title']!r}")
        check(p["required"] == q["required"], f"{q['id']} 必答设置不符")
        check(p["description"] == q.get("description", ""), f"{q['id']} 题目描述不符")
        check(p["options"] == [o["label"] for o in q["options"]], f"{q['id']} 选项不符")
    check(text.count("=== 分页 ===") == 5, "建卷文本应包含 5 个分页符")
    check("[段落说明]" in text, "建卷文本缺少段落说明")


def validate_tables(survey: dict) -> None:
    questions = survey["questions"]
    dict_path = DOCS_DIR / "data_dictionary.csv"
    with dict_path.open(encoding="utf-8-sig", newline="") as f:
        rows = list(csv.DictReader(f))
    check(len(rows) == 44, f"数据字典应有 44 行，实际 {len(rows)}")
    if rows:
        check([r["题目ID"] for r in rows] == [q["id"] for q in questions], "数据字典题目顺序不符")
        check([r["变量名"] for r in rows] == [q["variable"] for q in questions], "数据字典变量顺序不符")
        check([int(r["平台顺序"]) for r in rows] == list(range(1, 45)), "数据字典平台顺序不符")
        check(all(r["取值编码"] for r in rows), "数据字典存在空取值编码")

    template_path = DATA_DIR / "response_template.csv"
    with template_path.open(encoding="utf-8-sig", newline="") as f:
        template_rows = list(csv.reader(f))
    check(len(template_rows) == 1, "空白模板应只有表头一行")
    if template_rows:
        expected_header = ["respondent_id"] + [q["variable"] for q in questions] + ["completion_seconds"]
        check(template_rows[0] == expected_header, "空白模板列顺序不符")
        check(len(template_rows[0]) == 46, "空白模板应有 46 列（respondent_id + 44 题 + completion_seconds）")


def main() -> int:
    survey = load_json()
    validate_survey(survey)
    validate_dsl(survey)
    validate_tables(survey)

    if errors:
        print(f"FAILED: {len(errors)} error(s) across {checks} checks")
        for err in errors:
            print(f"  - {err}")
        return 1

    counts = {sec: sum(1 for q in survey["questions"] if q["section"] == sec) for sec in EXPECTED_COUNTS}
    print(f"OK: {checks} checks passed")
    print(f"Questions: 44 (A={counts['A']}, B={counts['B']}, C={counts['C']}, D={counts['D']}, E={counts['E']})")
    print("DSL questions parsed: 44; codebook rows: 44; template columns: 46")
    return 0


if __name__ == "__main__":
    sys.exit(main())
