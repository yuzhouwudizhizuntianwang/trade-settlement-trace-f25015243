# -*- coding: utf-8 -*-
"""线上自测：对已部署的公网地址跑一遍完整业务闭环，并生成测试报告。

    python scripts/self_test_live.py                # 用默认线上地址
    python scripts/self_test_live.py <BASE_URL>     # 指定地址

覆盖 12 组、30 项断言：健康、登录、四键查询、差异、追溯、知识库、图谱、
权限（越权/脱敏/未登录）、复核闸门（含自审拦截）、导出留痕、指标、响应时间。
退出码：0 全部通过；1 有失败。
"""

import http.cookiejar
import json
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

BASE = "https://settlement-copilot.app.workbuddy.host"
SHARE = "PFO3BIQLO2"
PWD = "Demo#2026"

jar = http.cookiejar.CookieJar()
OPENER = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar))

PASS = 0
FAIL = 0
RECORDS = []


def check(name: str, actual, expected) -> None:
    """记录一条断言。

    入参：name —— 描述；actual —— 实际值；expected —— 期望值
    出参：无
    失败行为：不抛异常，累计计数。
    """
    global PASS, FAIL
    ok = actual == expected
    if ok:
        PASS += 1
    else:
        FAIL += 1
    RECORDS.append({"name": name, "expected": expected, "actual": actual, "ok": ok})
    print(f"  {'✅' if ok else '❌'} {name}" + ("" if ok else f"（期望 {expected!r}，实际 {actual!r}）"))


def req(path: str, method: str = "GET", body: dict | None = None,
        token: str = "") -> tuple[int, dict, float]:
    """发一次请求。

    入参：path —— 相对路径；method；body；token —— 放到 X-Copilot-Token 头
    出参：(状态码, JSON, 耗时秒)
    失败行为：网络层异常转成 (0, {"error": str}, 耗时)，不抛异常。
    """
    url = BASE + path
    data = json.dumps(body).encode() if body is not None else None
    headers = {"Content-Type": "application/json"}
    if token:
        headers["X-Copilot-Token"] = token      # 托管网关会覆盖 Authorization，故用自定义头
    request = urllib.request.Request(url, data=data, headers=headers, method=method)
    started = time.time()
    try:
        with OPENER.open(request, timeout=30) as resp:
            raw = resp.read().decode("utf-8")
            cost = time.time() - started
            try:
                return resp.status, json.loads(raw), cost
            except json.JSONDecodeError:
                return resp.status, {"_raw": raw[:200]}, cost
    except urllib.error.HTTPError as exc:
        raw = exc.read().decode("utf-8", "replace")
        try:
            payload = json.loads(raw)
        except json.JSONDecodeError:
            payload = {"_raw": raw[:200]}
        return exc.code, payload, time.time() - started
    except Exception as exc:                     # noqa: BLE001 网络异常也要计入报告
        return 0, {"error": str(exc)}, time.time() - started


def login(user: str) -> str:
    """登录并返回令牌。

    入参：user —— 演示账号
    出参：token 字符串；失败返回空串
    失败行为：不抛异常。
    """
    status, payload, _ = req("/auth/login", "POST", {"username": user, "password": PWD})
    return payload.get("data", {}).get("token", "") if payload.get("ok") else ""


def main() -> int:
    """执行全部自测。

    入参：无
    出参：退出码
    失败行为：任何异常都会体现在断言结果里。
    """
    global BASE
    if len(sys.argv) > 1:
        BASE = sys.argv[1].rstrip("/")

    print("=" * 60)
    print(f"线上自测：{BASE}")
    print(f"时间：{time.strftime('%Y-%m-%d %H:%M:%S')}")
    print("=" * 60)

    # 0. 建立分享会话
    try:
        OPENER.open(f"{BASE}/?sharecode={SHARE}", timeout=30).read()
    except Exception:                             # noqa: BLE001 无 sharecode 时也能跑
        pass

    print("\n[1] 健康检查")
    status, payload, cost = req("/health")
    check("首页/健康接口 200", status, 200)
    check("服务名正确", payload.get("data", {}).get("service"), "settlement-copilot")

    print("\n[2] 登录与身份")
    tok_settler = login("chenlili")
    tok_reviewer = login("zhouhui")
    tok_operator = login("zhangwei")
    tok_auditor = login("xuan")
    check("结算专员登录成功", bool(tok_settler), True)
    check("复核人登录成功", bool(tok_reviewer), True)
    status, payload, _ = req("/auth/me", token=tok_settler)
    check("身份与令牌一致", payload.get("data", {}).get("username"), "chenlili")
    check("结算专员可看价格", payload.get("data", {}).get("abilities", {}).get("view_price"), True)

    print("\n[3] 四键查询同一票")
    for kt, kv in (("booking_no", "BK2610-0187"), ("bl_no", "HLCUNB26100457"),
                   ("order_no", "SO2610-0187"), ("container_no", "MSKU1234567")):
        status, payload, _ = req(f"/api/shipments/{urllib.parse.quote(kv)}?key_type={kt}", token=tok_settler)
        check(f"{kt} 查到同一票", payload.get("data", {}).get("shipment_id"), "SO2610-0187")
    check("命中费率卡 V4", payload.get("data", {}).get("rate_card"), "V4")

    print("\n[4] 差异清单")
    status, diff, _ = req("/api/diff/SO2610-0187", token=tok_settler)
    check("差异接口 200", status, 200)
    check("缺口合计 ¥2,610", diff.get("data", {}).get("totals", {}).get("CNY"), "2,610.00 CNY")
    kinds = [d["kind"] for d in diff.get("data", {}).get("differences", [])]
    check("缺项 3 条", kinds.count("缺项"), 3)
    check("未匹配 1 条", kinds.count("未匹配"), 1)

    print("\n[5] 追溯链")
    status, trace, _ = req("/api/trace/SO2610-0187/LSS", token=tok_settler)
    check("追溯链 4 级", len(trace.get("data", {}).get("levels", [])), 4)
    check("仅第 4 级断链", trace.get("data", {}).get("breaks"), [4])
    check("第 2 级含条款号",
          "§5.2" in str(trace.get("data", {}).get("levels", [{}] * 2)[1].get("value", "")), True)

    print("\n[6] 知识库（必须带出处）")
    status, kb, _ = req("/api/kb/search?q=LSS%20%E8%B4%B9%E7%8E%87&top_k=3", token=tok_settler)
    hits = kb.get("data", {}).get("hits", [])
    check("知识库有命中", len(hits) > 0, True)
    check("命中均带文号与条款号",
          all(h.get("doc_no") and h.get("clause_no") for h in hits), True)

    print("\n[7] 知识图谱")
    status, why, _ = req("/api/graph/why?customer_id=C-0731&fee_code=LSS&version=V4", token=tok_settler)
    check("图谱 3 跳到 LSS", why.get("data", {}).get("hops"), 3)
    check("终点是 FeeItem:LSS",
          why.get("data", {}).get("path", [{}] * 3)[-1].get("to"), "FeeItem:LSS")

    print("\n[8] 权限矩阵")
    status, _, _ = req("/api/diff/SO2610-0187", token=tok_auditor)
    check("审计员查差异 403", status, 403)
    status, payload, _ = req("/api/shipments/BK2610-0187?key_type=booking_no", token=tok_operator)
    check("单证看金额被打码", payload.get("data", {}).get("receivable", [{}])[0].get("amount"), "***")
    status, _, _ = req("/api/shipments/BK2610-0187?key_type=booking_no")
    check("未登录 401/403", status in (401, 403), True)

    print("\n[9] 复核闸门")
    status, case, _ = req("/api/review/draft/SO2610-0187", "POST", token=tok_settler)
    check("生成草稿", case.get("data", {}).get("status"), "draft")
    cid = case.get("data", {}).get("case_id", "")
    status, sub, _ = req(f"/api/review/submit/{cid}", "POST", token=tok_settler)
    check("提交复核", sub.get("data", {}).get("status"), "submitted")
    status, self_ap, _ = req(f"/api/review/approve/{cid}", "POST",
                             {"decision": "approve", "comment": ""}, token=tok_settler)
    check("提交人自审被拒 403", status, 403)
    status, ap, _ = req(f"/api/review/approve/{cid}", "POST",
                        {"decision": "approve", "comment": "同意补收"}, token=tok_reviewer)
    check("复核人审批通过", ap.get("data", {}).get("status"), "approved")

    print("\n[10] 导出留痕")
    status, exp, _ = req("/api/export/pack", "POST",
                         {"shipment_id": "SO2610-0187", "receiver": "宁波恒晟机电 王会计"},
                         token=tok_reviewer)
    check("导出成功", exp.get("ok"), True)
    check("返回审计号", bool(exp.get("data", {}).get("audit_id")), True)
    pack_text = str(exp.get("data", {}).get("pack", {})).lower()
    check("包内无单价/毛利", not any(k in pack_text for k in ("unit_price", "margin", "毛利")), True)
    status, _, _ = req("/api/export/pack", "POST", {"shipment_id": "SO2610-0187", "receiver": ""},
                       token=tok_reviewer)
    check("缺接收方 400", status, 400)
    status, aud, _ = req("/api/audit/tail?n=20", token=tok_reviewer)
    check("审计日志含导出记录",
          any(r.get("action") == "export" and r.get("receiver") for r in aud.get("data", {}).get("records", [])),
          True)

    print("\n[11] Agent 编排（6 个工具链）")
    status, ag, _ = req("/api/agent/run", "POST",
                        {"key_value": "BK2610-0187", "question": "这票为什么漏收"}, token=tok_settler)
    check("Agent 接口 200", status, 200)
    steps = ag.get("data", {}).get("trace", [])
    check("执行 6+ 步工具链", len(steps) >= 6, True)
    tool_steps = [x for x in steps if x["tool"] != "compose_answer"]
    check("6 个工具步骤全部成功", all(x.get("status") == "ok" for x in tool_steps), True)
    compose = [x for x in steps if x["tool"] == "compose_answer"]
    check("生成步骤已执行（模型或模板）", len(compose) == 1, True)
    check("答案含缺口金额", "2,610" in ag.get("data", {}).get("answer", ""), True)
    check("答复模式可识别", ag.get("data", {}).get("answer_mode") in ("llm", "template"), True)

    print("\n[12] 指标")
    status, met, _ = req("/api/metrics", token=tok_settler)
    check("缺口金额", met.get("data", {}).get("cny", {}).get("missing"), "2,610.00")
    check("演示漏收率", met.get("data", {}).get("leak_rate_demo"), "40.9%")

    print("\n[13] 响应时间")
    times = []
    for _ in range(3):
        _, _, c = req("/api/diff/SO2610-0187", token=tok_settler)
        times.append(c)
    avg = sum(times) / len(times)
    check(f"差异接口均值 {avg*1000:.0f}ms < 2000ms", avg < 2.0, True)

    print("\n" + "=" * 60)
    print(f"结果：{PASS} 通过 / {FAIL} 失败")
    print("=" * 60)

    report = {
        "base": BASE, "time": time.strftime("%Y-%m-%d %H:%M:%S"),
        "pass": PASS, "fail": FAIL, "avg_diff_ms": round(avg * 1000),
        "records": RECORDS,
    }
    with open("docs/商务/线上自测结果.json", "w", encoding="utf-8") as fp:
        json.dump(report, fp, ensure_ascii=False, indent=2)
    print("结果已写入 docs/商务/线上自测结果.json")
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
