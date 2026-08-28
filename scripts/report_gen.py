# -*- coding: utf-8 -*-
"""
report_gen.py - 投递报告生成（Markdown）
每次投递生成一份独立报告，保存到 data/reports/ 目录。
"""
import argparse
import os
from datetime import datetime

SKILL_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REPORTS_DIR = os.path.join(SKILL_ROOT, "data", "reports")


def sanitize(name):
    """清理文件名中的非法字符。"""
    for ch in ['\\', '/', ':', '*', '?', '"', '<', '>', '|']:
        name = name.replace(ch, '_')
    return name.strip()


def generate_report(company, position, score, advice, greeting,
                    risk="", reputation="", resume="", risk_detail="",
                    reputation_detail=""):
    """生成投递报告 Markdown 文件，返回文件路径。"""
    os.makedirs(REPORTS_DIR, exist_ok=True)
    today = datetime.now().strftime("%Y-%m-%d")
    now = datetime.now().strftime("%Y-%m-%d %H:%M")

    # 建议标签
    if score >= 75:
        tag = "建议投递"
    elif score >= 60:
        tag = "谨慎投递"
    else:
        tag = "不建议投递"

    filename = f"{today}_{sanitize(company)}_{sanitize(position)}.md"
    filepath = os.path.join(REPORTS_DIR, filename)
    # 幂等：同名报告已存在则加序号后缀，不覆盖历史报告
    if os.path.exists(filepath):
        n = 2
        while os.path.exists(filepath):
            filename = f"{today}_{sanitize(company)}_{sanitize(position)}_{n}.md"
            filepath = os.path.join(REPORTS_DIR, filename)
            n += 1

    content = f"""# 投递评估报告

- **公司**：{company}
- **岗位**：{position}
- **日期**：{now}
- **简历版本**：{resume or '未指定'}

## 综合评估

| 项目 | 结果 |
|------|------|
| 综合分 | **{score} / 100** |
| 投递建议 | **{advice or tag}** |

## 硬性风险（权重 60%）

{risk or '未检索到公开风险信息'}

{risk_detail or ''}

## 软性口碑（权重 40%）

{reputation or '未检索到员工口碑信息'}

{reputation_detail or ''}

## 定制打招呼语

> {greeting or '（未生成）'}

---
*由求职投递助手自动生成*
"""
    with open(filepath, "w", encoding="utf-8") as f:
        f.write(content)
    return filepath


def main():
    parser = argparse.ArgumentParser(description="投递报告生成")
    parser.add_argument("--company", required=True, help="公司名")
    parser.add_argument("--position", required=True, help="岗位名")
    parser.add_argument("--score", type=int, required=True, help="综合分")
    parser.add_argument("--advice", default="", help="投递建议")
    parser.add_argument("--greeting", default="", help="打招呼语")
    parser.add_argument("--risk", default="", help="硬性风险摘要")
    parser.add_argument("--reputation", default="", help="软性口碑摘要")
    parser.add_argument("--resume", default="", help="简历版本")
    parser.add_argument("--risk-detail", default="", help="硬性风险详情")
    parser.add_argument("--reputation-detail", default="", help="软性口碑详情")
    args = parser.parse_args()

    path = generate_report(args.company, args.position, args.score,
                           args.advice, args.greeting, args.risk,
                           args.reputation, args.resume,
                           args.risk_detail, args.reputation_detail)
    print(f"报告已生成：{path}")


if __name__ == "__main__":
    main()
