"""投诉处理进度跟踪：复用 LongTaskMemory 的任务 + 检查点，形成闭环。

阶段机（单向推进，终态不可再变更）：
  草稿 → 已提交 → 平台受理 → 处理中 → 已解决 / 驳回
  允许跳级前进（如平台直接给出结论），不允许回退；终态写入长任务 status=done。

存储映射（不新建表，DRY）：
- 一次投诉 = 一个长任务（tags 含 "complaint"，plan 为五个阶段步骤）
- 每次阶段变更 = 一个检查点（state 记录 stage/渠道/工单号，artifacts 记录草稿/报告引用）
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

from ..longtask import LongTaskMemory

STAGES = ("draft", "submitted", "accepted", "processing", "resolved", "rejected")
STAGE_LABEL = {"draft": "草稿", "submitted": "已提交", "accepted": "平台受理",
               "processing": "处理中", "resolved": "已解决", "rejected": "驳回"}
TERMINAL = ("resolved", "rejected")
_ORDER = {s: i for i, s in enumerate(STAGES[:5])}
_ORDER["rejected"] = _ORDER["resolved"]
# plan 步骤与阶段对应：草稿/已提交/平台受理/处理中/结案（已解决或驳回）
_PLAN = ["生成投诉材料草稿", "提交投诉", "平台受理", "平台处理中", "结案（已解决/驳回）"]
COMPLAINT_TAG = "complaint"


def parse_stage(stage: str) -> str:
    """接受英文键或中文标签（如「平台受理」），返回英文键。"""
    s = (stage or "").strip()
    if s in STAGES:
        return s
    for k, v in STAGE_LABEL.items():
        if s == v:
            return k
    raise ValueError(f"未知阶段: {stage}（可选 {', '.join(f'{k}/{v}' for k, v in STAGE_LABEL.items())}）")


@dataclass
class ComplaintStatus:
    task_id: str
    title: str
    stage: str
    history: list[dict[str, Any]] = field(default_factory=list)
    closed: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {"task_id": self.task_id, "title": self.title, "stage": self.stage,
                "stage_label": STAGE_LABEL[self.stage], "closed": self.closed,
                "history": self.history}


class ComplaintTracker:
    """投诉进度跟踪器（薄封装 LongTaskMemory；不持有自己的连接）。"""

    def __init__(self, longtask: LongTaskMemory):
        self.lt = longtask

    def create(self, title: str, *, draft: Optional[dict[str, Any]] = None,
               report_id: str = "", note: str = "") -> str:
        """登记一次投诉（阶段=草稿）。draft 为 ComplaintDraft.to_dict()（可选）。"""
        title = (title or "").strip() or "投诉处理"
        tid = self.lt.create_task(f"跟踪投诉处理进度：{title}", title=title,
                                  plan=list(_PLAN), tags=[COMPLAINT_TAG])
        state: dict[str, Any] = {"stage": "draft"}
        if draft:
            state["draft"] = {k: draft.get(k) for k in
                              ("title", "subject", "risk_level", "risk_score", "channels")}
        artifacts = [report_id] if report_id else []
        self.lt.checkpoint(tid, note or "生成投诉材料草稿", state=state,
                           artifacts=artifacts, done_steps=[0])
        return tid

    def advance(self, task_id: str, stage: str, *, note: str = "",
                channel: str = "", ticket_no: str = "") -> ComplaintStatus:
        """推进到新阶段。回退、或终态后再变更，抛 ValueError。"""
        new = parse_stage(stage)
        cur = self.status(task_id)
        if cur.closed:
            raise ValueError(f"投诉已结案（{STAGE_LABEL[cur.stage]}），不能再变更阶段")
        if _ORDER[new] < _ORDER[cur.stage] or new == cur.stage:
            raise ValueError(f"阶段只能前进：当前「{STAGE_LABEL[cur.stage]}」，"
                             f"不能变更为「{STAGE_LABEL[new]}」")
        state: dict[str, Any] = {"stage": new}
        if channel:
            state["channel"] = channel
        if ticket_no:
            state["ticket_no"] = ticket_no
        done = list(range(_ORDER[cur.stage] + 1, _ORDER[new] + 1))
        self.lt.checkpoint(task_id, note or f"阶段变更：{STAGE_LABEL[new]}", state=state,
                           done_steps=done)
        if new in TERMINAL:
            self.lt.set_status(task_id, "done")
        return self.status(task_id)

    def status(self, task_id: str) -> ComplaintStatus:
        snap = self.lt.get_task(task_id)
        if snap is None or COMPLAINT_TAG not in snap.tags:
            raise KeyError(f"投诉跟踪任务不存在: {task_id}")
        history, stage = [], "draft"
        for c in snap.checkpoints:
            st = c.get("state") or {}
            if st.get("stage") in STAGES:
                stage = st["stage"]
                history.append({"seq": c["seq"], "stage": stage,
                                "stage_label": STAGE_LABEL[stage], "note": c["note"],
                                "channel": st.get("channel", ""),
                                "ticket_no": st.get("ticket_no", ""),
                                "artifacts": c.get("artifacts", []),
                                "at": c["created_at"]})
        return ComplaintStatus(task_id=snap.task_id, title=snap.title, stage=stage,
                               history=history, closed=stage in TERMINAL)

    def list_complaints(self, include_closed: bool = False,
                        limit: int = 20) -> list[ComplaintStatus]:
        tasks = self.lt.list_tasks(None if include_closed else "active", limit=limit * 3)
        out = [self.status(t.task_id) for t in tasks if COMPLAINT_TAG in t.tags]
        return out[:limit]


def render_status(st: ComplaintStatus) -> str:
    lines = [f"投诉进度 [{st.task_id}] {st.title}：{STAGE_LABEL[st.stage]}"
             + ("（已结案）" if st.closed else "")]
    for h in st.history:
        extra = "".join(f"｜{k} {h[v]}" for k, v in (("渠道", "channel"), ("工单号", "ticket_no"))
                        if h.get(v))
        lines.append(f"  #{h['seq']} {h['stage_label']}：{h['note']}{extra}")
    return "\n".join(lines)
