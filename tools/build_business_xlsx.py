# -*- coding: utf-8 -*-
"""按老师模板生成报价包工作簿（xlsx）。

    python tools/build_business_xlsx.py

结构：
  首页「企业报价包清单」—— 件号 / 文件 / 来自 / 咬合校验点 / 完成(自填) / 本包对应工作表
  其后每个练习一页，数据直接读 docs/商务/*.csv，保证与 CSV、Word 三处一致。
"""

import csv
import os
from copy import copy

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CSV_DIR = os.path.join(BASE, "docs", "商务")
OUT = os.path.join(CSV_DIR, "商务报价包_结算复核助手.xlsx")

# (件号, 文件, 来自, 咬合校验点, 对应 CSV, 对应工作表名)
CHECKLIST = [
    ("0", "项目一页纸", "课前", "五项齐全，第 5 项「能不能上云」决定技术路线",
     "项目一页纸.csv", "0-项目一页纸"),
    ("0.5", "90 天交付排期", "时间要求", "13 周 5 阶段，106 人天 / 128 容量 = 83%",
     "练0-90天交付排期.csv", "0.5-90天排期"),
    ("1", "成本拆解表", "练1", "五块合计 = 练2 人力 + 练3/练4 模型与算力口径之和",
     "练1-成本拆解表.csv", "1-成本拆解表"),
    ("2", "人天估算与单价表", "练2", "人天合计与加权单价 = 报价拼装器的人力两项",
     "练2-人天估算与单价表.csv", "2-人天与单价"),
    ("3", "Token 月成本测算表", "练3", "基准档月成本 × 12 = 报价单年服务费里的模型费",
     "练3-Token月成本测算表.csv", "3-Token成本"),
    ("4", "部署方案对比表 + 推荐配置单", "练4", "推荐方案算力年成本 = 成本拆解表服务器块数字",
     "练4-部署方案对比与推荐配置单.csv", "4-部署方案"),
    ("5", "客户 ROI 一页纸", "练5", "回本月数用练6 报价单总价重算",
     "练5-客户ROI一页纸.csv", "5-ROI"),
    ("6", "正式报价单", "练6", "首年合计 = 实施费 + 年服务费；续年 = 年服务费（含超量条款）",
     "练6-正式报价单.csv", "6-正式报价单"),
]

HEAD_FILL = PatternFill("solid", fgColor="E9F2FB")
FIRST_FILL = PatternFill("solid", fgColor="F4F8FD")
THIN = Side(style="thin", color="C5D6E6")
BORDER = Border(left=THIN, right=THIN, top=THIN, bottom=THIN)


def read_csv(name: str) -> list[list[str]]:
    """读一份 CSV。

    入参：name —— 文件名（位于 docs/商务）
    出参：二维字符串列表
    失败行为：文件缺失抛 FileNotFoundError，由 main 捕获并报错退出。
    """
    with open(os.path.join(CSV_DIR, name), encoding="utf-8-sig", newline="") as fp:
        return [r for r in csv.reader(fp) if any(c.strip() for c in r)]


def write_block(ws, rows: list[list[str]], start_row: int = 1, bold_first_col: bool = True) -> int:
    """把二维数据写进工作表，套用统一表头样式。

    入参：
        ws —— 工作表；rows —— 数据；start_row —— 起始行；bold_first_col —— 首列加粗
    出参：写完后的下一行行号
    失败行为：不抛异常（数据为空则直接返回 start_row）。
    """
    if not rows:
        return start_row
    width = max(len(r) for r in rows)
    for ri, row in enumerate(rows):
        for ci in range(width):
            val = row[ci] if ci < len(row) else ""
            cell = ws.cell(row=start_row + ri, column=ci + 1, value=val)
            cell.border = BORDER
            cell.alignment = Alignment(vertical="top", wrap_text=True)
            if ri == 0:                                  # 表头
                cell.font = Font(bold=True, color="0B2A4A")
                cell.fill = HEAD_FILL
            elif ci == 0 and bold_first_col:
                cell.font = Font(bold=True, color="12467D")
                cell.fill = FIRST_FILL
    return start_row + len(rows)


def autofit(ws, min_w: int = 10, max_w: int = 46) -> None:
    """按内容长度粗略设置列宽。

    入参：ws —— 工作表；min_w/max_w —— 列宽上下限
    出参：无
    失败行为：不抛异常。
    """
    for col in ws.iter_cols():
        letter = get_column_letter(col[0].column)
        longest = 0
        for cell in col:
            if cell.value is None:
                continue
            # 中文按 2 个字符宽度估算
            text = str(cell.value)
            w = sum(2 if ord(ch) > 127 else 1 for ch in text)
            longest = max(longest, w)
        ws.column_dimensions[letter].width = max(min_w, min(max_w, longest + 2))


def main() -> int:
    """生成工作簿。

    入参：无
    出参：进程退出码（0 成功）
    失败行为：CSV 缺失或写盘失败时打印原因并返回 1。
    """
    wb = Workbook()

    # ---------- 首页：清单 ----------
    ws = wb.active
    ws.title = "企业报价包清单"
    ws["A1"] = "商务测算报价包 · 结算复核助手"
    ws["A1"].font = Font(bold=True, size=14, color="0B2A4A")
    ws["A2"] = ("客户：宁波海川国际贸易服务有限公司 ｜ 交付周期：90 天 ｜ "
                "编制：实习生（FDE 岗）｜ 2026-11-26")
    ws["A2"].font = Font(size=9, color="5B6F83")
    ws.merge_cells("A1:F1")
    ws.merge_cells("A2:F2")

    header = ["件号", "文件", "来自", "咬合校验点", "完成(自填)", "本包对应工作表"]
    for ci, h in enumerate(header, 1):
        cell = ws.cell(row=4, column=ci, value=h)
        cell.font = Font(bold=True, color="0B2A4A")
        cell.fill = HEAD_FILL
        cell.border = BORDER
        cell.alignment = Alignment(vertical="center", wrap_text=True)

    try:
        for ri, (no, doc, src, check, csv_name, sheet) in enumerate(CHECKLIST, start=5):
            values = [no, doc, src, check, "", sheet]
            for ci, v in enumerate(values, 1):
                cell = ws.cell(row=ri, column=ci, value=v)
                cell.border = BORDER
                cell.alignment = Alignment(vertical="top", wrap_text=True)
                # 完成列留空并标黄，提示本人填写
                if ci == 5:
                    cell.fill = PatternFill("solid", fgColor="FFF7E6")

        ws.column_dimensions["A"].width = 8
        ws.column_dimensions["B"].width = 30
        ws.column_dimensions["C"].width = 10
        ws.column_dimensions["D"].width = 52
        ws.column_dimensions["E"].width = 12
        ws.column_dimensions["F"].width = 20
        ws.freeze_panes = "A5"

        # ---------- 各练习页 ----------
        for no, doc, src, check, csv_name, sheet in CHECKLIST:
            rows = read_csv(csv_name)
            ws2 = wb.create_sheet(sheet)
            ws2["A1"] = f"{no} {doc}（来自{src}）"
            ws2["A1"].font = Font(bold=True, size=12, color="0B2A4A")
            ws2.merge_cells(start_row=1, start_column=1, end_row=1, end_column=max(4, len(rows[0])))
            write_block(ws2, rows, start_row=3)
            autofit(ws2)
            ws2.freeze_panes = "A4"
    except FileNotFoundError as exc:
        print(f"[x] 缺少 CSV：{exc.filename}")
        return 1

    wb.save(OUT)
    print("已生成：", OUT, os.path.getsize(OUT), "字节")
    print("工作表：", "、".join(wb.sheetnames))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
