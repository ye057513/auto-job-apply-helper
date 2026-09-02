# -*- coding: utf-8 -*-
"""
ledger.py - 投递台账读写（Excel）
维护投递总台账，支持新增投递记录、回填结果、查看台账。
"""
import argparse
import os
import sys
from datetime import datetime

try:
    import openpyxl
except ImportError:
    print("缺少 openpyxl，正在安装...")
    import shlex
    os.system(shlex.join([sys.executable, "-m", "pip", "install", "openpyxl", "-q"]))
    import openpyxl

SKILL_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA_DIR = os.path.join(SKILL_ROOT, "data")
LEDGER_PATH = os.path.join(DATA_DIR, "投递台账.xlsx")

HEADERS = [
    "公司名", "岗位", "投递日期", "简历版本", "硬性风险",
    "软性口碑", "综合分", "投递建议", "打招呼语", "后续结果",
]


def ensure_ledger():
    """确保台账文件存在，不存在则创建。"""
    os.makedirs(DATA_DIR, exist_ok=True)
    if not os.path.exists(LEDGER_PATH):
        wb = openpyxl.Workbook()
        ws = wb.active
        ws.title = "投递记录"
        ws.append(HEADERS)
        # 设置列宽
        widths = [20, 20, 12, 24, 30, 30, 8, 12, 50, 12]
        for i, w in enumerate(widths, start=1):
            ws.column_dimensions[openpyxl.utils.get_column_letter(i)].width = w
        wb.save(LEDGER_PATH)
        return True
    return False


def add_record(company, position, score, advice, greeting, resume="",
               risk="", reputation="", result=""):
    """新增或更新一条投递记录（幂等：同公司+岗位只保留一条，更新最新数据）。"""
    ensure_ledger()
    wb = openpyxl.load_workbook(LEDGER_PATH)
    ws = wb.active
    today = datetime.now().strftime("%Y-%m-%d")
    # 检查是否已存在同公司+岗位的记录，存在则更新而非追加
    for row in ws.iter_rows(min_row=2):
        if row[0].value == company and row[1].value == position:
            row[2].value = today
            row[3].value = resume
            row[4].value = risk
            row[5].value = reputation
            row[6].value = score
            row[7].value = advice
            row[8].value = greeting
            wb.save(LEDGER_PATH)
            return today
    ws.append([company, position, today, resume, risk, reputation,
               score, advice, greeting, result])
    wb.save(LEDGER_PATH)
    return today


def update_result(company, position, result):
    """按公司+岗位回填后续结果。"""
    ensure_ledger()
    wb = openpyxl.load_workbook(LEDGER_PATH)
    ws = wb.active
    updated = 0
    for row in ws.iter_rows(min_row=2):
        if row[0].value == company and row[1].value == position:
            row[9].value = result
            updated += 1
    wb.save(LEDGER_PATH)
    return updated


def list_records(limit=20):
    """查看最近投递记录。"""
    ensure_ledger()
    wb = openpyxl.load_workbook(LEDGER_PATH)
    ws = wb.active
    rows = list(ws.iter_rows(min_row=2, values_only=True))
    rows = [r for r in rows if r[0]]
    if not rows:
        print("台账暂无记录。")
        return
    print(f"投递台账共 {len(rows)} 条记录，最近 {min(limit, len(rows))} 条：")
    for r in rows[-limit:]:
        print(f"  {r[2]} | {r[0]} | {r[1]} | 综合分{r[6]} | {r[7]} | 结果:{r[9] or '待回填'}")


def main():
    parser = argparse.ArgumentParser(description="投递台账读写")
    sub = parser.add_subparsers(dest="cmd")

    add = sub.add_parser("add", help="新增投递记录")
    add.add_argument("--company", required=True)
    add.add_argument("--position", required=True)
    add.add_argument("--score", type=int, required=True)
    add.add_argument("--advice", required=True)
    add.add_argument("--greeting", default="")
    add.add_argument("--resume", default="")
    add.add_argument("--risk", default="")
    add.add_argument("--reputation", default="")

    upd = sub.add_parser("update", help="回填投递结果")
    upd.add_argument("--company", required=True)
    upd.add_argument("--position", required=True)
    upd.add_argument("--result", required=True)

    lst = sub.add_parser("list", help="查看台账")
    lst.add_argument("--limit", type=int, default=20)

    args = parser.parse_args()

    if args.cmd == "add":
        today = add_record(args.company, args.position, args.score,
                           args.advice, args.greeting, args.resume,
                           args.risk, args.reputation)
        print(f"已写入台账：{args.company} | {args.position} | {today} | 综合分{args.score} | {args.advice}")
        print(f"台账路径：{LEDGER_PATH}")
    elif args.cmd == "update":
        n = update_result(args.company, args.position, args.result)
        if n:
            print(f"已更新 {n} 条记录：{args.company} | {args.position} → {args.result}")
        else:
            print(f"未找到 {args.company} | {args.position} 的记录")
    elif args.cmd == "list":
        list_records(args.limit)
    else:
        parser.print_help()


if __name__ == "__main__":
    main()
