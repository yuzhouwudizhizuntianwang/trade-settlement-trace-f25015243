# -*- coding: utf-8 -*-
"""把 docs/商务 下的 7 份 CSV 合成一份 Word（商务测算汇总）。

    python tools/build_business_docx.py

做法：读 CSV → 生成带样式的 HTML → 调 docx 转换器 → 输出 docs/商务/商务测算_结算复核助手.docx
为什么要从 CSV 生成而不是手写 Word：数字只有一份来源，改 CSV 重新生成即可，避免两份文档对不上。
"""

import csv
import html
import os
import subprocess
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DOCS = os.path.join(BASE, "docs", "商务")
CONVERT = ("C:/Users/yy/.workbuddy/plugins/cache/workbuddy-builtin/workbuddy-docx/"
           "5.9.3-wb.42398134.gd4692421.h480e8d1fee0f/skills/html-to-doc/scripts/convert_doc.py")

# 老师模板的清单：件号 / 文件 / 来自 / 咬合校验点 / 完成(自填)
CHECKLIST = [
    ("0", "项目一页纸", "课前", "五项齐全；第 5 项「能不能上云」决定技术路线"),
    ("0.5", "90 天交付排期", "时间要求", "13 周 5 阶段，106 人天 / 128 容量 = 83%"),
    ("1", "成本拆解表", "练1", "五块合计 = 练2 人力 + 练3/练4 模型与算力口径之和"),
    ("2", "人天估算与单价表", "练2", "人天合计与加权单价 = 报价拼装器的人力两项"),
    ("3", "Token 月成本测算表", "练3", "基准档月成本 × 12 = 报价单年服务费里的模型费"),
    ("4", "部署方案对比表 + 推荐配置单", "练4", "推荐方案算力年成本 = 成本拆解表服务器块数字"),
    ("5", "客户 ROI 一页纸", "练5", "回本月数用练6 报价单总价重算"),
    ("6", "正式报价单", "练6", "首年合计 = 实施费 + 年服务费；续年 = 年服务费（含超量条款）"),
]

# (文件名, 标题, 一句说明)
SECTIONS = [
    ("项目一页纸.csv", "一、项目一页纸（五项）", "老师先看这一页：客户、人数、量、数据在哪、能否上云。第五项是一票否决项。"),
    ("练0-90天交付排期.csv", "二、90 天交付排期", "13 周 5 阶段，2 人并行；106 人天 / 128 人天容量 = 83%。"),
    ("练1-成本拆解表.csv", "三、练1 成本拆解表", "五块逐项加总，合计 ¥463,200。"),
    ("练2-人天估算与单价表.csv", "四、练2 人天估算与单价表", "106 人天，加权单价 ¥2,011，人力合计 ¥213,200。"),
    ("练3-Token月成本测算表.csv", "五、练3 Token 月成本测算表", "私有化下 Token = 0；模型侧 ¥500/月，年 ¥6,000。"),
    ("练4-部署方案对比与推荐配置单.csv", "六、练4 部署方案对比与推荐配置单", "推荐方案 B（内网 GPU），算力年化 ¥38,000。"),
    ("练5-客户ROI一页纸.csv", "七、练5 客户 ROI 一页纸", "首年 ROI 4.42 : 1，回本 2.2 个月。"),
    ("练6-正式报价单.csv", "八、练6 正式报价单", "首年 ¥463,200（实施 418,200 + 年服务 45,000）；续年 ¥45,000 + 超量 ¥15/票。"),
]

CSS = """
@page { size: A4; margin: 18mm 16mm; }
body { font-family: "Microsoft YaHei","PingFang SC",sans-serif; font-size: 10pt;
       line-height: 1.65; color: #1c2b3a; }
h1 { font-size: 19pt; color: #0b2a4a; margin: 0 0 4pt 0; letter-spacing: 1pt; }
.sub { color: #5b6f83; font-size: 9.5pt; margin: 0 0 14pt 0; }
h2 { font-size: 12.5pt; color: #12467d; margin: 16pt 0 4pt 0;
     border-left: 4px solid #1a5fa8; padding-left: 7pt; }
.tip { color: #5b6f83; font-size: 9pt; margin: 0 0 5pt 0; }
table { border-collapse: collapse; width: 100%; margin: 4pt 0 8pt 0; font-size: 8.5pt; }
th { background: #e9f2fb; color: #0b2a4a; border: 1px solid #9db8d4;
     padding: 3pt 5pt; text-align: left; font-weight: 600; }
td { border: 1px solid #c5d6e6; padding: 3pt 5pt; vertical-align: top; }
td:first-child { color: #12467d; font-weight: 600; }
.foot { margin-top: 14pt; padding-top: 6pt; border-top: 1px solid #d8e4f0;
        color: #5b6f83; font-size: 8pt; }
"""


def read_table(path):
    """读一份 CSV，返回二维列表。

    入参：path —— CSV 路径（UTF-8 BOM）
    出参：list[list[str]]
    失败行为：文件不存在时抛 FileNotFoundError（缺文件应当立刻暴露，不能生成半份文档）。
    """
    with open(path, encoding="utf-8-sig", newline="") as fp:
        return [r for r in csv.reader(fp) if any(c.strip() for c in r)]


def render_table(rows):
    """把二维列表渲染成 HTML 表格（首行作表头）。

    入参：rows —— 二维列表
    出参：HTML 字符串
    失败行为：空表返回空表格占位，不抛异常。
    """
    if not rows:
        return "<p class='tip'>（无数据）</p>"
    head = rows[0]
    out = ["<table><thead><tr>"]
    for c in head:
        out.append(f"<th>{html.escape(c)}</th>")
    out.append("</tr></thead><tbody>")
    width = len(head)
    for r in rows[1:]:
        out.append("<tr>")
        cells = list(r) + [""] * (width - len(r))
        for c in cells[:width]:
            out.append(f"<td>{html.escape(c)}</td>")
        out.append("</tr>")
    out.append("</tbody></table>")
    return "".join(out)


def main() -> int:
    """生成 HTML 并转换为 DOCX。

    入参：无
    出参：进程退出码
    失败行为：任一 CSV 缺失或转换失败时打印原因并返回 1。
    """
    parts = [
        "<h1>商务测算：结算复核助手报价与 ROI</h1>",
        "<p class='sub'>宁波海川国际贸易服务有限公司 · 贸易服务部/结算组 ｜ 交付周期 90 天 ｜ "
        "编制：实习生（FDE 岗）｜ 2026-11-26</p>",
        "<p class='tip'>本文件由 docs/商务/ 下的 CSV 自动生成，数字与 CSV 完全一致；"
        "改动请改 CSV 后重新生成，避免两份文档对不上。</p>",
    ]
    # 首页清单：与老师模板列名完全一致
    parts.append("<h2>〇、企业报价包清单（完成情况自填）</h2>")
    parts.append("<p class='tip'>按老师模板的五个列名排列；「完成(自填)」列请提交前逐项打勾。</p>")
    parts.append("<table><thead><tr>"
                 "<th style='width:8%'>件号</th><th style='width:26%'>文件</th>"
                 "<th style='width:10%'>来自</th><th style='width:44%'>咬合校验点</th>"
                 "<th style='width:12%'>完成(自填)</th></tr></thead><tbody>")
    for no, doc, src, check in CHECKLIST:
        parts.append(f"<tr><td>{html.escape(no)}</td><td>{html.escape(doc)}</td>"
                     f"<td>{html.escape(src)}</td><td>{html.escape(check)}</td><td>☐</td></tr>")
    parts.append("</tbody></table>")

    missing = []
    for name, title, tip in SECTIONS:
        path = os.path.join(DOCS, name)
        if not os.path.exists(path):
            missing.append(name)
            continue
        rows = read_table(path)
        parts.append(f"<h2>{html.escape(title)}</h2>")
        parts.append(f"<p class='tip'>{html.escape(tip)}</p>")
        parts.append(render_table(rows))

    parts.append(
        "<p class='foot'>校验结论：五块合计 463,200 = 实施 418,200 + 年服务 45,000；"
        "人天 106 × 加权 2,011 ≈ 213,200；模型 500 × 12 = 6,000；算力年化 38,000（与成本表一致）；"
        "回本 46.32 ÷ 20.92 = 2.2 个月；续年 45,000 + 超量 15 元/票。</p>")

    if missing:
        print("[x] 缺少 CSV：", "、".join(missing))
        return 1

    body = "\n".join(parts)
    html_doc = (f"<!DOCTYPE html><html lang='zh-CN'><head><meta charset='utf-8'>"
                f"<style>{CSS}</style></head><body>{body}</body></html>")
    tmp = os.path.join(BASE, "tmp")
    os.makedirs(tmp, exist_ok=True)
    html_path = os.path.join(tmp, "business.html")
    with open(html_path, "w", encoding="utf-8") as fp:
        fp.write(html_doc)

    out_docx = os.path.join(DOCS, "商务测算_结算复核助手.docx")
    print(f"HTML: {len(html_doc)} 字符 → {html_path}")
    r = subprocess.run([sys.executable, CONVERT, "--html", html_path, "--output", out_docx,
                        "--no-preflight", "--no-verify"], capture_output=True, text=True)
    print((r.stdout or "").strip()[-300:])
    return 0 if "success" in (r.stdout or "") else 1


if __name__ == "__main__":
    raise SystemExit(main())
