# -*- coding: utf-8 -*-
"""生成系统架构图（SVG），再由 resvg 渲染成 PNG。

    python tools/make_arch_svg.py

输出：docs/assets/architecture.svg（PNG 由 tmp/render.js 渲染）
"""

import os

W, H = 1240, 1000
INK, SUB = "#1c2b3a", "#5b6f83"
BLUE, DARK = "#1a5fa8", "#0b2a4a"
LINE = "#c7d5e4"

LAYERS = [
    # (y, h, 标题, 副标题, 颜色, 元素列表)
    (70, 92, "① 用户层", "内部工作台，非对外客服", "#eef4fb", [
        ("结算专员 ×3", "查自己客户"), ("单证操作员 ×4", "金额打码"), ("复核人", "审批/导出"), ("合规审计", "只读日志")]),
    (186, 96, "② 接入层 FastAPI", "统一响应 {ok,data,error} ｜ JWT ｜ 能力校验 ｜ 审计", "#e8f1fa", [
        ("/api/shipments", "四键归集"), ("/api/diff", "差异比对"), ("/api/trace", "四级溯源"),
        ("/api/agent/run", "Agent 链"), ("/api/review/*", "复核闸门"), ("/api/export/pack", "留痕导出")]),
    (306, 120, "③ Agent 编排层（orchestrator）", "工具选择 → 执行 → 看结果 → 再决定，每步留痕", "#fdf3e3", [
        ("1 查票", ""), ("2 选费率", "按提单日"), ("3 算差异", "六类归因"), ("4 追溯", "四级链路"),
        ("5 查条款", "带出处"), ("6 图谱", "2 跳"), ("7 生成", "LLM/模板")]),
    (450, 118, "④ 服务层（纯函数，可单测）", "服务不依赖 Web 框架，换库不改业务", "#eaf6ee", [
        ("rate", "版本匹配"), ("diff", "缺项/重复/金额"), ("trace", "断链标注"),
        ("kb", "Harness+镜像"), ("graph", "三元组 BFS"), ("review", "状态机"), ("export", "白名单")]),
    (592, 108, "⑤ 数据层", "开发 SQLite / 生产 MySQL 8；金额 DECIMAL(18,2)", "#f1eefb", [
        ("9 张业务表", "票/费用行/费率卡"), ("kg_triple", "10 实体 10 关系"),
        ("audit.jsonl", "只追加"), ("review.json", "复核单")]),
    (724, 104, "⑥ 模型与知识", "全部本机；出网前做字段白名单过滤", "#fdeeee", [
        ("Ollama qwen3.5:4b", "127.0.0.1:11434"), ("Harness 知识库", "制度/费率/案例"),
        ("本地镜像", "data/kb/*.md"), ("规则渲染", "模型不可用兜底")]),
]

ARROWS = [(162, 186), (282, 306), (426, 450), (568, 592), (700, 724)]


def esc(s):
    """转义 XML 特殊字符。

    入参：s —— 文本
    出参：转义后文本
    失败行为：不抛异常。
    """
    return (str(s).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;"))


def build():
    """拼装 SVG 文本并写盘。

    入参：无
    出参：无（打印输出路径）
    失败行为：写盘失败抛 OSError。
    """
    o = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" '
         f'viewBox="0 0 {W} {H}" font-family="Microsoft YaHei, PingFang SC, sans-serif">',
         f'<rect width="{W}" height="{H}" fill="#f7fafd"/>']

    # 标题
    o.append(f'<text x="40" y="42" font-size="22" font-weight="bold" fill="{DARK}">'
             f'结算复核助手 · 系统架构（分层 + Agent 工具链）</text>')
    o.append(f'<text x="40" y="62" font-size="11.5" fill="{SUB}">'
             f'数据不出内网：模型与知识库全部本地运行；每个红线都有对应代码闸门</text>')

    for y, h, title, sub, fill, items in LAYERS:
        # 层容器
        o.append(f'<rect x="40" y="{y}" width="{W-80}" height="{h}" rx="10" fill="{fill}" '
                 f'stroke="{LINE}" stroke-width="1.2"/>')
        o.append(f'<text x="56" y="{y+24}" font-size="13" font-weight="bold" fill="{DARK}">{esc(title)}</text>')
        o.append(f'<text x="56" y="{y+42}" font-size="10" fill="{SUB}">{esc(sub)}</text>')
        # 元素
        n = len(items)
        left = 56
        avail = W - 80 - 32
        gap = 12
        bw = (avail - gap * (n - 1)) / n
        for i, (name, desc) in enumerate(items):
            bx = left + i * (bw + gap)
            by = y + 54
            bh = h - 68
            o.append(f'<rect x="{bx:.0f}" y="{by}" width="{bw:.0f}" height="{bh}" rx="7" '
                     f'fill="#ffffff" stroke="{BLUE}" stroke-opacity="0.45"/>')
            o.append(f'<text x="{bx+bw/2:.0f}" y="{by+22}" font-size="11" font-weight="bold" '
                     f'fill="{BLUE}" text-anchor="middle">{esc(name)}</text>')
            if desc:
                o.append(f'<text x="{bx+bw/2:.0f}" y="{by+40}" font-size="9.5" fill="{SUB}" '
                         f'text-anchor="middle">{esc(desc)}</text>')

    # 层间箭头
    for y1, y2 in ARROWS:
        cx = W / 2
        o.append(f'<line x1="{cx}" y1="{y1}" x2="{cx}" y2="{y2-6}" stroke="{BLUE}" '
                 f'stroke-width="1.6" marker-end="url(#arrow)"/>')

    # 红线横条（放在最底部，避免压住图层）
    o.append(f'<rect x="40" y="856" width="{W-80}" height="96" rx="10" fill="#fff8ea" stroke="#e8b24a" stroke-dasharray="5 3"/>')
    o.append(f'<text x="56" y="878" font-size="12" font-weight="bold" fill="#8a5a08">'
             f'红线闸门（全部由代码实现，不是文档承诺）</text>')
    redlines = [("出网字段白名单", "命中即拦截并记审计"), ("客户数据隔离", "跨客户 403 + 留痕"),
                ("身份只认 JWT", "不读请求体自称"), ("生成 ≠ 发送", "无发送接口，只有审批")]
    for i, (k, v) in enumerate(redlines):
        bx = 56 + i * 285
        o.append(f'<text x="{bx}" y="{904}" font-size="11" font-weight="bold" fill="#8a5a08">· {esc(k)}</text>')
        o.append(f'<text x="{bx}" y="{922}" font-size="9.5" fill="#8a5a08">{esc(v)}</text>')
    o.append(f'<text x="56" y="{940}" font-size="9" fill="#a6741a">'
             f'对应代码：app/core/redline.py（字段过滤）、security.py（scope/角色）、services/export.py（白名单）、main.py（无 send 路由）</text>')

    # 底部说明
    o.append(f'<text x="40" y="{H-14}" font-size="9" fill="{SUB}">'
             f'③ 第 7 步：有 Ollama 时由模型生成，不可用时回退规则渲染——结论不变，仅措辞不同。'
             f'⑤ 审计与复核单为只追加文件，迁库后保留文件作底账。</text>')

    o.append(f'<defs><marker id="arrow" markerWidth="9" markerHeight="9" refX="6" refY="3" '
             f'orient="auto"><path d="M0,0 L6,3 L0,6 z" fill="{BLUE}"/></marker></defs>')
    o.append("</svg>")

    path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                        "docs", "assets", "architecture.svg")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as fp:
        fp.write("\n".join(o))
    print("written:", path)


if __name__ == "__main__":
    build()
