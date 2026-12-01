"""投诉材料草稿生成：甄别报告 → 事实陈述 + 证据清单 + 规定条目 + 诉求 + 渠道。

输入是一次甄别报告（GeoGuard.screen_content 返回的 RiskReport，或其 to_dict()，
或 geo_screen 工具返回的 {"report": ..., "rendered": ...}），输出 ComplaintDraft：
结构化 dict + Markdown 两种形态，供用户核对、补充后自行提交。

措辞纪律（与 explain.py 的风险提示框架一致）：
- 规定条目一律写「涉嫌违反相关规定（以监管部门认定为准）」，不下法律结论；
- 全文过 _wording_guard，法律结论式断言替换为风险提示表述；
- 草稿只陈述可核验的事实与证据来源，结论交由平台/监管部门认定。
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any, Dict, List, Mapping, Optional, Sequence, Union

from ..geo_guard.explain import _FORBIDDEN_PHRASES, _wording_guard
from ..geo_guard.schema import RiskLevel, RiskReport

SUSPECTED_WORDING = "涉嫌违反相关规定（以监管部门认定为准）"
DISCLAIMER = ("本材料由谛听根据多信号融合的风险提示自动整理，仅为投诉材料草稿，"
              "不构成法律意见；所列规定条目为可能涉及的条款，是否违规以平台及监管部门认定为准。"
              "提交前请核对事实、补充订单与沟通记录等材料。")

_LEVEL_LABEL = {"high": "高风险", "medium": "中风险", "low": "低风险"}
_CHANNEL_LABEL = {"rhetoric": "话术模式", "structural": "结构特征", "injection": "提示注入",
                  "source": "来源信誉", "factual": "事实核验", "case": "相似判例",
                  "network": "协同网络", "comment": "评论区分析"}

# 诉求默认值：只提请求，不替平台/监管下结论
_DEFAULT_DEMANDS = {
    "high": ["请平台核查上述宣传内容，对涉嫌违规的内容依规处理（删除/整改/下架）",
             "请对相关经营者/账号的宣传行为进行核查",
             "如已购买，请依规支持退货退款等售后诉求"],
    "medium": ["请平台核查上述宣传内容的真实性，并要求经营者提供宣传依据",
               "如已购买，请依规支持退货退款等售后诉求"],
    "low": ["请平台核查上述内容（谛听判定为低风险，建议补充更多证据后再提交）"],
}

_FALLBACK_12315 = {
    "title": "12315 平台投诉举报渠道", "channel": "全国12315平台（12315.cn / APP / 小程序）",
    "materials": ["商品页面快照", "订单记录", "沟通记录"], "deadline_hint": "",
    "kb_ref": "", "checked_at": "", "stale": False,
}

ReportLike = Union[RiskReport, Mapping[str, Any]]


@dataclass
class ComplaintDraft:
    title: str
    subject: str
    report_id: str
    risk_level: str
    risk_score: float
    facts: list[str] = field(default_factory=list)
    evidence: list[dict[str, Any]] = field(default_factory=list)
    regulations: list[dict[str, Any]] = field(default_factory=list)
    demands: list[str] = field(default_factory=list)
    channels: list[dict[str, Any]] = field(default_factory=list)
    materials: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    disclaimer: str = DISCLAIMER
    created_at: float = 0.0

    def to_dict(self) -> dict[str, Any]:
        return {"title": self.title, "subject": self.subject, "report_id": self.report_id,
                "risk_level": self.risk_level, "risk_score": round(self.risk_score, 4),
                "facts": self.facts, "evidence": self.evidence,
                "regulations": self.regulations, "demands": self.demands,
                "channels": self.channels, "materials": self.materials,
                "notes": self.notes, "disclaimer": self.disclaimer,
                "created_at": self.created_at}

    def to_markdown(self) -> str:
        lines = [f"# {self.title}", "",
                 f"> 草稿编号：{self.report_id}｜谛听风险等级："
                 f"{_LEVEL_LABEL.get(self.risk_level, self.risk_level)}"
                 f"（风险分 {self.risk_score:.2f}，风险提示，非法律结论）", "",
                 "## 一、事实陈述", ""]
        lines += [f"{i}. {f}" for i, f in enumerate(self.facts, 1)]
        lines += ["", "## 二、证据清单", ""]
        if self.evidence:
            lines += ["| 序号 | 证据 | 原文摘录 | 来源 |", "|---|---|---|---|"]
            for e in self.evidence:
                lines.append(f"| {e['no']} | {_cell(e['label'])} | {_cell(e['excerpt']) or '—'} "
                             f"| {_cell(e['source'])} |")
        else:
            lines.append("（甄别报告未提取到可列举的证据，请自行补充页面快照等材料）")
        lines += ["", "## 三、涉嫌违反的规定", ""]
        if self.regulations:
            lines += [f"- {r['wording']}" for r in self.regulations]
        else:
            lines.append(f"- 宣传内容{SUSPECTED_WORDING}；具体条款请平台/监管部门核定。")
        lines += ["", "## 四、诉求", ""]
        lines += [f"{i}. {d}" for i, d in enumerate(self.demands, 1)]
        lines += ["", "## 五、建议渠道", ""]
        for c in self.channels:
            stale = "（条目超过核查周期，请自行核实最新流程）" if c.get("stale") else ""
            lines.append(f"- **{c['title']}**{stale}：{c.get('channel') or '见平台说明'}")
            if c.get("materials"):
                lines.append(f"  - 所需材料：{'、'.join(c['materials'])}")
            if c.get("deadline_hint"):
                lines.append(f"  - 时限提示：{c['deadline_hint']}")
        lines += ["", "## 六、待补充材料", ""]
        lines += [f"- [ ] {m}" for m in self.materials]
        if self.notes:
            lines += ["", "## 说明", ""]
            lines += [f"- {n}" for n in self.notes]
        lines += ["", "---", "", self.disclaimer]
        return _wording_guard("\n".join(lines))


def _cell(text: str) -> str:
    return str(text or "").replace("|", "／").replace("\n", " ")


def normalize_report(report: ReportLike) -> RiskReport:
    """接受 RiskReport / to_dict() / geo_screen 工具返回包，统一成 RiskReport。"""
    if isinstance(report, RiskReport):
        return report
    if not isinstance(report, Mapping):
        raise TypeError("report 需为 RiskReport 或其 dict 形态")
    inner = report.get("report")
    d = dict(inner) if isinstance(inner, Mapping) else dict(report)
    if "level" not in d or "report_id" not in d:
        raise ValueError("report 缺少 level/report_id 字段，不是甄别报告")
    return RiskReport.from_dict(d)


def _evidence_source(e, report_id: str, store) -> str:
    parts = [f"谛听甄别报告 {report_id}"]
    if tuple(e.span) != (0, 0):
        parts.append(f"原文第 {e.span[0]}–{e.span[1]} 字")
    for ref in e.kb_refs[:2]:
        entry = store.get(ref) if store is not None else None
        parts.append(f"知识库 {ref}" + (f"（{entry.source}）" if entry is not None else ""))
    return "；".join(parts)


_VERDICT_LABEL = {"contradicted": "与权威事实不一致", "unverified": "无法确证",
                  "supported": "与权威事实一致"}


def _readable_label(label: str) -> str:
    """内核证据标签里的英文核验态（如「事实核验：contradicted」）转成中文。"""
    for k, v in _VERDICT_LABEL.items():
        label = label.replace(k, v)
    return label


def _collect_evidence(report: RiskReport, store) -> list[dict[str, Any]]:
    ordered = sorted(report.evidence, key=lambda e: e.score * (0.5 + e.severity), reverse=True)
    out = []
    for i, e in enumerate(ordered, 1):
        out.append({"no": i, "channel": e.channel,
                    "channel_label": _CHANNEL_LABEL.get(e.channel, e.channel),
                    "label": _readable_label(e.label), "score": round(e.score, 3),
                    "excerpt": (e.excerpt or "").replace("\n", " ")[:120],
                    "kb_refs": list(e.kb_refs),
                    "source": _evidence_source(e, report.report_id, store)})
    represented = {(e.excerpt or "").strip() for e in report.evidence if e.channel == "factual"}
    for c in report.claims:
        if c.verdict != "contradicted" or c.text.strip()[:120] in represented:
            continue
        out.append({"no": len(out) + 1, "channel": "factual", "channel_label": "事实核验",
                    "label": f"宣传声明与权威事实不一致：{c.text[:60]}", "score": 1.0,
                    "excerpt": c.text[:120], "kb_refs": [c.ref] if c.ref else [],
                    "source": f"谛听甄别报告 {report.report_id}；权威依据：{c.authority or c.ref}"})
    return out


def _collect_regulations(report: RiskReport, store) -> list[dict[str, Any]]:
    """规定条目来源：KB1 话术条目的 legal_refs + 矛盾声明的权威出处（KB3 authority）。"""
    seen, out = set(), []

    def add(law: str, article: str, note: str, kb_ref: str) -> None:
        key = (law, article)
        if not law or key in seen:
            return
        seen.add(key)
        name = law if law.startswith("《") or "；" in law else f"《{law}》"
        cite = f"{name}{article}" + (f"（{note}）" if note else "")
        out.append({"law": law, "article": article, "note": note, "kb_ref": kb_ref,
                    "wording": f"可能涉及{cite}——宣传内容{SUSPECTED_WORDING}"})

    if store is not None:
        for e in report.evidence:
            for ref in e.kb_refs:
                entry = store.get(ref)
                for lr in ((entry.metadata or {}).get("legal_refs") or []) if entry else []:
                    add(str(lr.get("law", "")), str(lr.get("article", "")),
                        str(lr.get("note", "")), ref)
    for c in report.claims:
        if c.verdict == "contradicted" and c.authority:
            add(c.authority, "", "", c.ref)
    return out


def _collect_channels(actions: Optional[Sequence[Mapping[str, Any]]]) -> list[dict[str, Any]]:
    channels = [dict(a) for a in (actions or [])]
    if not any("12315" in f"{c.get('title', '')}{c.get('channel', '')}" for c in channels):
        channels.append(dict(_FALLBACK_12315))
    return channels


def _collect_materials(channels: Sequence[Mapping[str, Any]], order_info: str) -> list[str]:
    mats: list[str] = ["商品/内容页面完整截图或录屏（含宣传话术、发布时间、链接）"]
    for c in channels:
        for m in c.get("materials") or []:
            if m not in mats:
                mats.append(str(m))
    if not order_info:
        mats.append("订单号与支付凭证（如已购买）")
    return mats


def draft_complaint(report: ReportLike, *, actions: Optional[Sequence[Mapping[str, Any]]] = None,
                    store=None, platform: str = "", merchant: str = "",
                    order_info: str = "", source_url: str = "",
                    demands: Optional[Sequence[str]] = None) -> ComplaintDraft:
    """由甄别报告生成投诉材料草稿。

    actions：geo_guard.suggest_actions 的维权路径（缺省只给 12315 兜底渠道）；
    store：KnowledgeStore，用于把证据溯源到知识库条目并取出 legal_refs（可选）。
    """
    rpt = normalize_report(report)
    level = rpt.level.value
    subject = rpt.subject or merchant or "（未识别主体）"
    target = merchant or rpt.subject
    title = f"关于「{target}」宣传内容的投诉材料（草稿）" if target else "关于涉嫌违规宣传内容的投诉材料（草稿）"

    facts: list[str] = []
    where = f"在{platform}" if platform else ""
    facts.append(f"本人{where}浏览到" + (f"「{target}」的" if target else "")
                 + "宣传内容" + (f"（链接：{source_url}）" if source_url else "") + "。")
    top = [_readable_label(e.label)
           for e in sorted(rpt.evidence, key=lambda e: e.score, reverse=True)[:3]]
    if top:
        facts.append("经谛听多信号甄别，该内容命中以下风险信号：" + "、".join(top) + "。")
    contradicted = [c.text[:60].rstrip("。") for c in rpt.claims if c.verdict == "contradicted"]
    if contradicted:
        facts.append("其中以下宣传声明与权威事实不一致：" + "；".join(contradicted[:3]) + "。")
    if order_info:
        facts.append(f"购买信息：{order_info}。")
    facts.append(f"谛听综合判定为{_LEVEL_LABEL.get(level, level)}（风险分 {rpt.score:.2f}），"
                 "该结论为风险提示，最终以平台及监管部门认定为准。")

    channels = _collect_channels(actions)
    draft = ComplaintDraft(
        title=title, subject=subject, report_id=rpt.report_id, risk_level=level,
        risk_score=float(rpt.score), facts=[_wording_guard(f) for f in facts],
        evidence=_collect_evidence(rpt, store),
        regulations=_collect_regulations(rpt, store),
        demands=[_wording_guard(str(d)) for d in (demands or _DEFAULT_DEMANDS[level])],
        channels=channels, materials=_collect_materials(channels, order_info),
        created_at=time.time())
    if rpt.level == RiskLevel.LOW:
        draft.notes.append("谛听判定为低风险：证据不足时贸然投诉可能被驳回，建议补充证据后再提交")
    if rpt.missing_channels:
        draft.notes.append("甄别缺失通道（按未知处理）：" + "、".join(rpt.missing_channels))
    if rpt.degraded:
        draft.notes.append("降级说明：" + "；".join(rpt.degraded))
    return draft


def wording_violations(text: str) -> list[str]:
    """返回文本中残留的法律结论式断言（应为空；供测试与提交前自检）。"""
    return [p for p in _FORBIDDEN_PHRASES if p in text]
