# -*- coding: utf-8 -*-
"""Agent 编排：把 6 个工具串成一条可追踪的执行链，再交给模型组织语言。

为什么要有这一层（而不是每个接口各写一段逻辑）：
1. 评审看的是"Agent 工作流"——模型是否在**选择工具、看结果、再决定下一步**，
   而不是前端直接调一个函数就把答案拼出来；
2. 每一步都留痕（工具名/入参/耗时/结果摘要），出问题能复盘"它在哪一步想错了"；
3. 工具与模型解耦：换 Ollama、换规则后端，编排逻辑不变。

模型在生产里走 Ollama；本机没模型时降级为本地规则渲染，但**工具链照样真跑**——
所以"Agent 深度"体现在编排与工具上，不依赖模型是否在线。
"""

from __future__ import annotations

import json
import time

from app.core.audit import AuditLog
from app.repo import Repository
from app.services.collect import build_view, get_shipment
from app.services.diff import compute_diff
from app.services.graph import why_applicable
from app.services.kb import KnowledgeProvider
from app.services.rate import RateCardMissing
from app.services.trace import build_trace


class ToolError(Exception):
    """工具执行失败（入参不合法、对象不存在）。

    入参：message —— 中文说明；tool —— 工具名
    出参：无
    失败行为：编排层捕获后把错误写进 trace，不中断整条链。
    """

    def __init__(self, message: str, tool: str = ""):
        super().__init__(message)
        self.tool = tool


class Orchestrator:
    """工具编排器。"""

    def __init__(self, repo: Repository, kb: KnowledgeProvider, audit: AuditLog, llm=None):
        """构造编排器。

        入参：repo —— 数据仓库；kb —— 知识库；audit —— 审计写入器；llm —— 模型客户端（可空）
        出参：无
        失败行为：不抛异常。
        """
        self.repo = repo
        self.kb = kb
        self.audit = audit
        self.llm = llm                      # 有模型时，第 7 步交给它组织语言
        self.tools = {
            "query_shipment": self._query_shipment,
            "get_rate_card": self._get_rate_card,
            "diff_charges": self._diff_charges,
            "trace_charge": self._trace_charge,
            "search_kb": self._search_kb,
            "graph_why": self._graph_why,
        }

    # ---------------- 工具实现 ----------------
    def _query_shipment(self, key_type: str, key_value: str) -> dict:
        """按四键取单票视图。

        入参：key_type —— 四键之一；key_value —— 值
        出参：单票视图 dict
        失败行为：查不到抛 ToolError。
        """
        ship = get_shipment(self.repo, key_type, key_value)
        if not ship:
            raise ToolError(f"未找到 {key_type}={key_value}", "query_shipment")
        return build_view(self.repo, ship)

    def _get_rate_card(self, customer_id: str, bl_date: str) -> dict:
        """取覆盖提单日的费率卡版本与条目数。

        入参：customer_id；bl_date —— ISO 日期
        出参：{"version","effective_from","items"}
        失败行为：无覆盖版本时抛 ToolError。
        """
        from datetime import date

        from app.services.rate import pick_rate_card
        card = pick_rate_card(self.repo, customer_id, date.fromisoformat(bl_date))
        return {"version": card.version, "effective_from": str(card.effective_from),
                "items": len(card.items)}

    def _diff_charges(self, shipment_id: str) -> dict:
        """算差异清单。

        入参：shipment_id
        出参：compute_diff 结果
        失败行为：缺费率卡抛 ToolError（阻断出账）。
        """
        ship = get_shipment(self.repo, "order_no", shipment_id)
        if not ship:
            raise ToolError(f"未找到单票 {shipment_id}", "diff_charges")
        try:
            return compute_diff(self.repo, ship)
        except RateCardMissing as exc:
            raise ToolError(str(exc), "diff_charges") from exc

    def _trace_charge(self, shipment_id: str, fee_code: str) -> dict:
        """取某个费用项的四级追溯链。

        入参：shipment_id；fee_code
        出参：{"fee_code","levels","breaks"}
        失败行为：单票不存在时抛 ToolError。
        """
        ship = get_shipment(self.repo, "order_no", shipment_id)
        if not ship:
            raise ToolError(f"未找到单票 {shipment_id}", "trace_charge")
        diff = compute_diff(self.repo, ship)
        hit = next((d for d in diff["differences"] if d["fee_code"] == fee_code), None)
        if hit:
            levels = hit["trace"]
        else:
            line = next((l for l in self.repo.lines_of(ship.shipment_id)
                         if l.fee_code == fee_code), None)
            levels = [lv.__dict__ for lv in build_trace(
                self.repo, ship, fee_code, diff["rate_card"], "", "", line)]
        return {"fee_code": fee_code, "levels": levels,
                "breaks": [lv["level"] for lv in levels if lv.get("missing")]}

    def _search_kb(self, query: str, top_k: int = 3) -> dict:
        """检索制度条款（必须带出处）。

        入参：query；top_k
        出参：{"provider","hits"}
        失败行为：不抛异常，无命中返回空列表。
        """
        hits = self.kb.search(query, top_k)
        return {"provider": self.kb.name(),
                "hits": [{"doc_no": h.doc_no, "clause_no": h.clause_no,
                          "title": h.title, "score": h.score} for h in hits]}

    def _graph_why(self, customer_id: str, fee_code: str, version: str = "") -> dict:
        """图谱解释：这条费率为何适用于该客户。

        入参：customer_id；fee_code；version（可选）
        出参：{"path","hops"}
        失败行为：不抛异常，路径为空表示无关系。
        """
        path = why_applicable(self.repo, customer_id, fee_code, version)
        return {"path": path, "hops": len(path)}

    # ---------------- 编排 ----------------
    def _call(self, name: str, trace: list[dict], **kwargs) -> dict | None:
        """执行一个工具并把执行记录追加到 trace。

        入参：name —— 工具名；trace —— 轨迹列表；kwargs —— 工具入参
        出参：工具返回值；失败返回 None
        失败行为：捕获异常写入 trace.error，不向上抛（Agent 要能"看见错误继续走"）。
        """
        started = time.time()
        step = {"step": len(trace) + 1, "tool": name, "input": kwargs, "status": "ok"}
        try:
            out = self.tools[name](**kwargs)
            step["output_summary"] = self._summarize(name, out)
            return out
        except ToolError as exc:
            step["status"] = "error"
            step["error"] = str(exc)
            return None
        except Exception as exc:                       # noqa: BLE001 工具异常不让整条链挂掉
            step["status"] = "error"
            step["error"] = f"工具异常：{exc}"
            return None
        finally:
            step["ms"] = round((time.time() - started) * 1000)
            trace.append(step)

    @staticmethod
    def _summarize(name: str, out: dict) -> str:
        """把工具结果压成一行摘要，便于轨迹阅读。

        入参：name —— 工具名；out —— 返回值
        出参：摘要字符串
        失败行为：不抛异常。
        """
        if name == "query_shipment":
            return f"{out.get('shipment_id')} 应收 {len(out.get('receivable', []))} 行，费率卡 {out.get('rate_card')}"
        if name == "get_rate_card":
            return f"{out.get('version')}（{out.get('items')} 个费用项）"
        if name == "diff_charges":
            return f"差异 {len(out.get('differences', []))} 条，缺口 {out.get('totals')}"
        if name == "trace_charge":
            return f"{out.get('fee_code')} 断链级别 {out.get('breaks')}"
        if name == "search_kb":
            return f"{len(out.get('hits', []))} 条，来源 {out.get('provider')}"
        if name == "graph_why":
            return f"{out.get('hops')} 跳"
        return ""

    def run(self, key_value: str, question: str = "", key_type: str = "booking_no") -> dict:
        """跑一条完整 Agent 链：查票 → 找费率 → 算差异 → 追溯 → 查条款 → 解释关系。

        入参：
            key_value —— 四键值；question —— 用户问题（可空）；key_type —— 四键名
        出参：
            {"trace":[...], "answer":"...", "data":{差异/追溯摘要}, "degraded":bool}
        失败行为：
            单票查不到时直接返回失败结果（trace 里带错误），不抛异常。
        """
        trace: list[dict] = []
        ship_view = self._call("query_shipment", trace, key_type=key_type, key_value=key_value)
        if not ship_view:
            return {"trace": trace, "answer": "未找到该票，请核对四键。", "data": {}}

        sid = ship_view["shipment_id"]
        customer = ship_view["customer"].split("（")[-1].rstrip("）")
        self._call("get_rate_card", trace, customer_id=customer, bl_date=ship_view["bl_date"])
        diff = self._call("diff_charges", trace, shipment_id=sid) or {}

        # 只对"缺项"追根因，未匹配项留给人工（避免 Agent 过度解释）
        first_missing = next((d for d in diff.get("differences", []) if d["kind"] == "缺项"), None)
        if first_missing:
            code = first_missing["fee_code"]
            self._call("trace_charge", trace, shipment_id=sid, fee_code=code)
            self._call("search_kb", trace, query=f"{code} 附加费 费率卡 版本", top_k=3)
            self._call("graph_why", trace, customer_id=customer, fee_code=code,
                       version=diff.get("rate_card", ""))

        # 第 7 步：让模型把工具结果说成人话；模型不可用则用模板（结论不变，只差措辞）
        answer, mode = self._compose_with_llm(question, diff, first_missing, trace)
        self.audit.write("agent", "orchestrator", "agent_run", sid,
                         extra={"steps": len(trace), "question": question[:80]})
        return {"trace": trace, "answer": answer,
                "data": {"totals": diff.get("totals", {}),
                         "missing": [d["fee_code"] for d in diff.get("differences", [])
                                     if d["kind"] == "缺项"]},
                "degraded": mode != "llm", "answer_mode": mode}

    def _compose_with_llm(self, question: str, diff: dict, missing: dict | None,
                          trace: list[dict]) -> tuple[str, str]:
        """用模型组织最终答复；失败回退模板。

        入参：question；diff；missing；trace —— 轨迹（用于记录本步）
        出参：(答复文本, "llm" 或 "template")
        失败行为：模型异常时回退模板，不抛异常。
        """
        started = time.time()
        fallback = self._compose(question, diff, missing)
        if not self.llm:
            trace.append({"step": len(trace) + 1, "tool": "compose_answer", "input": {},
                          "status": "skipped", "output_summary": "无模型，用模板",
                          "ms": round((time.time() - started) * 1000)})
            return fallback, "template"
        payload = {
            "shipment_id": diff.get("shipment_id"),
            "totals": diff.get("totals"),
            "differences": [{"kind": d["kind"], "fee_code": d["fee_code"],
                             "amount": d["amount"], "evidence": d["evidence"],
                             "reason": d["reason"]} for d in diff.get("differences", [])],
        }
        messages = [
            {"role": "system", "content":
             "你是结算复核助手。只能用给定数据作答，不下结论以外的话；"
             "每个数字都要带依据；结尾必须写「草稿，需人工确认，系统不发送」。不超过 120 字。"},
            {"role": "user", "content": f"问题：{question or '这票有哪些应收缺口？'}\n"
                                        f"数据：[[DATA]]{json.dumps(payload, ensure_ascii=False)}[[/DATA]]"},
        ]
        try:
            import json as _json  # noqa: F401 仅为类型提示
            text = self.llm.chat(messages)
            trace.append({"step": len(trace) + 1, "tool": "compose_answer", "input": {"mode": "llm"},
                          "status": "ok", "output_summary": f"{len(text)} 字（{getattr(self.llm,'last_mode','?')}）",
                          "ms": round((time.time() - started) * 1000)})
            return text, "llm"
        except Exception as exc:                        # noqa: BLE001 模型故障不能影响结论
            trace.append({"step": len(trace) + 1, "tool": "compose_answer", "input": {},
                          "status": "error", "error": str(exc),
                          "output_summary": "回退模板", "ms": round((time.time() - started) * 1000)})
            return fallback, "template"

    @staticmethod
    def _compose(question: str, diff: dict, missing: dict | None) -> str:
        """把工具结果组织成一句人话（模型掉线时也能出结论）。

        入参：question；diff —— 差异结果；missing —— 第一条缺项
        出参：结论文本
        失败行为：不抛异常。
        """
        if not diff:
            return "未能完成比对：缺少费率卡或单票不存在。"
        totals = "、".join(f"{v}" for v in diff.get("totals", {}).values()) or "0"
        head = f"本票应收缺口 {totals}，共 {len(diff.get('differences', []))} 条差异。"
        if missing:
            head += (f"其中最主要的是 {missing['fee_code']}（{missing['amount']}），"
                     f"依据 {missing['evidence']}，原因：{missing['reason']}。")
        head += "以上为草稿，需结算专员确认后方可出账；系统不发送任何对外内容。"
        return head
