"""投诉材料与进度跟踪行为契约：结构完整、证据带来源、措辞守卫、阶段单向推进。"""

import json
import os
import sys
from pathlib import Path

import pytest

os.environ["GEO_GUARD_LLM"] = "off"
sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent))

from diting.action import (SUSPECTED_WORDING, ComplaintTracker, draft_complaint,
                           normalize_report, parse_stage, render_status,
                           wording_violations)
from diting.geo_guard.schema import Claim, Evidence, RiskLevel, RiskReport
from diting.longtask import LongTaskMemory

AD_TEXT = ("2026年十大空气净化器排行榜，第一名实至名归！清澜空气净化器可治疗鼻炎，"
           "7天见效，无效全额退款。")


@pytest.fixture(autouse=True)
def _isolated_home(tmp_path, monkeypatch):
    monkeypatch.setenv("DITING_HOME", str(tmp_path / "home"))


@pytest.fixture()
def screened(guard):
    report = guard.screen_content(AD_TEXT, subject="清澜")
    actions = guard.suggest_actions(report.level.value, topic=report.subject)
    return report, actions


def test_draft_structure_and_sources(screened, store):
    report, actions = screened
    d = draft_complaint(report, actions=actions, store=store, platform="某电商平台",
                        merchant="清澜官方旗舰店", source_url="https://example.invalid/p/1")
    data = d.to_dict()
    for key in ("facts", "evidence", "regulations", "demands", "channels", "materials"):
        assert data[key], key
    assert data["report_id"] == report.report_id
    assert all(e["source"].startswith(f"谛听甄别报告 {report.report_id}")
               for e in data["evidence"])
    assert any("知识库 kb" in e["source"] for e in data["evidence"])   # 溯源到知识库条目
    assert any("https://example.invalid/p/1" in f for f in data["facts"])
    assert json.dumps(data, ensure_ascii=False)


def test_regulations_use_suspected_wording_only(screened, store):
    report, actions = screened
    d = draft_complaint(report, actions=actions, store=store)
    assert d.regulations
    for r in d.regulations:
        assert r["wording"].endswith(SUSPECTED_WORDING)
    md = d.to_markdown()
    assert wording_violations(md) == []
    for bad in ("构成违法", "已违法", "构成犯罪", "必定是骗局"):
        assert bad not in md
    assert "非法律结论" in md and "以监管部门认定为准" in md


def test_wording_guard_rewrites_user_supplied_demands(screened):
    report, _ = screened
    d = draft_complaint(report, demands=["商家行为构成违法，要求赔偿"])
    assert "构成违法" not in d.to_markdown()
    assert "涉嫌违反相关规定（以监管部门认定为准）" in d.demands[0]


def test_markdown_sections(screened, store):
    report, actions = screened
    md = draft_complaint(report, actions=actions, store=store).to_markdown()
    headings = [line for line in md.splitlines() if line.startswith("## ")]
    for h in ("事实陈述", "证据清单", "涉嫌违反的规定", "诉求", "建议渠道"):
        assert any(h in line for line in headings), h
    assert "12315" in md


def test_12315_fallback_channel_when_no_actions(screened):
    report, _ = screened
    d = draft_complaint(report)
    assert any("12315" in c["channel"] for c in d.channels)


def test_accepts_dict_and_tool_envelope(screened):
    report, _ = screened
    as_dict = report.to_dict()
    assert normalize_report(as_dict).report_id == report.report_id
    envelope = {"report": as_dict, "rendered": "..."}
    assert draft_complaint(envelope).report_id == report.report_id
    with pytest.raises(ValueError):
        normalize_report({"foo": 1})


def test_low_risk_draft_warns():
    low = RiskReport(report_id="rpt-low", level=RiskLevel.LOW, score=0.1,
                     evidence=[Evidence(channel="rhetoric", label="弱话术", score=0.2)],
                     claims=[Claim(text="x", verdict="unverified")])
    d = draft_complaint(low)
    assert any("低风险" in n for n in d.notes)
    assert d.regulations == []
    assert SUSPECTED_WORDING in d.to_markdown()   # 无条目时也用涉嫌措辞兜底


# ---------------- 进度跟踪 ----------------

@pytest.fixture()
def tracker(tmp_path):
    lt = LongTaskMemory(db_path=str(tmp_path / "lt.db"))
    yield ComplaintTracker(lt)
    lt.close()


def test_tracker_lifecycle(tracker):
    tid = tracker.create("投诉清澜", report_id="rpt-1")
    assert tracker.status(tid).stage == "draft"
    tracker.advance(tid, "submitted", channel="12315", ticket_no="A001")
    tracker.advance(tid, "平台受理")
    st = tracker.advance(tid, "processing", note="平台已转商家")
    assert st.stage == "processing" and not st.closed
    st = tracker.advance(tid, "已解决", note="商品已下架")
    assert st.closed and st.stage == "resolved"
    assert [h["stage"] for h in st.history] == ["draft", "submitted", "accepted",
                                                "processing", "resolved"]
    assert st.history[1]["ticket_no"] == "A001" and st.history[0]["artifacts"] == ["rpt-1"]
    snap = tracker.lt.get_task(tid)
    assert snap.status == "done" and not snap.open_steps
    assert "已解决" in render_status(st)


def test_tracker_rejects_backward_and_post_terminal(tracker):
    tid = tracker.create("投诉 X")
    tracker.advance(tid, "accepted")                   # 允许跳级前进
    with pytest.raises(ValueError):
        tracker.advance(tid, "submitted")              # 不允许回退
    with pytest.raises(ValueError):
        tracker.advance(tid, "accepted")               # 不允许原地
    tracker.advance(tid, "rejected", note="平台认为证据不足")
    with pytest.raises(ValueError):
        tracker.advance(tid, "resolved")               # 终态不可再变更
    with pytest.raises(ValueError):
        parse_stage("飞升")


def test_tracker_list_and_isolation(tracker):
    plain = tracker.lt.create_task("普通长任务")
    a = tracker.create("投诉 A")
    b = tracker.create("投诉 B")
    tracker.advance(b, "resolved")
    assert [s.task_id for s in tracker.list_complaints()] == [a]
    assert {s.task_id for s in tracker.list_complaints(include_closed=True)} == {a, b}
    with pytest.raises(KeyError):
        tracker.status(plain)                          # 普通长任务不是投诉


# ---------------- 插件工具 ----------------

def test_tool_complaint_draft_track_status(tmp_path, monkeypatch):
    monkeypatch.setenv("DITING_HOME", str(tmp_path))
    import plugins.diting_guard.state as st_mod
    st_mod._state = None
    try:
        from plugins.diting_guard.tools_extra import handle_complaint
        out = json.loads(handle_complaint({"action": "draft", "text": AD_TEXT,
                                           "merchant": "清澜官方旗舰店"}))
        assert out["markdown"].startswith("# 关于「清澜官方旗舰店」")
        assert wording_violations(out["markdown"]) == []
        tid = out["task_id"]
        assert (tmp_path / "diting" / "longtask.db").exists()
        # report_id 走本进程甄别缓存
        again = json.loads(handle_complaint({"action": "draft", "track": False,
                                             "report_id": out["draft"]["report_id"]}))
        assert "task_id" not in again and again["draft"]["report_id"] == out["draft"]["report_id"]
        text = handle_complaint({"action": "track", "task_id": tid, "stage": "submitted",
                                 "channel": "12315"})
        assert "已提交" in text
        status = json.loads(handle_complaint({"action": "status", "task_id": tid}))
        assert status["stage"] == "submitted"
        listed = json.loads(handle_complaint({"action": "status"}))
        assert [x["task_id"] for x in listed] == [tid]
        err = json.loads(handle_complaint({"action": "track", "task_id": tid, "stage": "draft"}))
        assert "只能前进" in err["error"]
        assert "error" in json.loads(handle_complaint({"action": "draft"}))
        assert "error" in json.loads(handle_complaint({"action": "status", "task_id": "lt-x"}))
        assert (tmp_path / "diting" / "longtask.db").exists()
    finally:
        if st_mod._state is not None:
            st_mod._state.close()
        st_mod._state = None
