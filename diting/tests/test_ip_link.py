"""明星/IP 联动推荐行为契约：关注列表、代言/联名关联、安全门不静默过滤、D-08 隔离。"""

import json
import os
import sys
from pathlib import Path

import pytest

os.environ["GEO_GUARD_LLM"] = "off"
sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent))

from diting.geo_guard.config import Config
from diting.geo_guard.ingest import IngestPipeline
from diting.geo_guard.kb.store import KnowledgeStore
from diting.geo_guard.memory import MemoryStore
from diting.geo_guard.screening import GeoGuard
from diting.recommend import (Follow, IPLinkStore, SafeRecommender, find_links,
                              linked_interest_keys, linked_recommendations, load_catalog)
from diting.recommend import ip_link

SEED_DIR = Path(__file__).resolve().parent.parent / "knowledge" / "seed"


@pytest.fixture()
def rec(tmp_path, monkeypatch):
    monkeypatch.setenv("DITING_HOME", str(tmp_path / "home"))
    cfg = Config(db_path=str(tmp_path / "kb.db"), cache_dir=str(tmp_path / "cache"),
                 adversarial_dir=str(tmp_path / "adv"))
    store = KnowledgeStore(cfg)
    IngestPipeline(store, cfg).seed_from_dir(SEED_DIR)
    guard = GeoGuard(store=store, config=cfg)
    memory = MemoryStore(cfg, db_path=str(tmp_path / "mem.db"))
    r = SafeRecommender(guard, memory, db_path=str(tmp_path / "rec" / "recommend.db"))
    yield r
    r.close()
    memory.close()
    store.close()


def test_seed_catalog_linked_items_are_synthetic():
    linked = [it for it in load_catalog()
              if it.meta.get("endorsements") or it.meta.get("collabs")]
    assert len(linked) >= 3
    assert all(it.synthetic and "合成示例" in it.title for it in linked)


def test_follow_list_unfollow_roundtrip(tmp_path):
    st = IPLinkStore(str(tmp_path / "ip.db"))
    st.follow("星野澄", "star", "bilibili")
    st.follow("山海绘卷", "ip", "xiaohongshu", weight=0.5)
    st.follow("星野澄", "star", "douyin", weight=0.9)          # 幂等覆盖来源与权重
    follows = {(f.name, f.kind): f for f in st.list_follows()}
    assert set(follows) == {("星野澄", "star"), ("山海绘卷", "ip")}
    assert follows[("星野澄", "star")].source == "douyin"
    assert follows[("星野澄", "star")].weight == pytest.approx(0.9)
    assert [f.name for f in st.list_follows("ip")] == ["山海绘卷"]
    assert st.unfollow("星野澄") == 1
    assert [f.name for f in st.list_follows()] == ["山海绘卷"]
    st.close()


def test_follow_validates_input(tmp_path):
    st = IPLinkStore(str(tmp_path / "ip.db"))
    with pytest.raises(ValueError):
        st.follow("", "star")
    with pytest.raises(ValueError):
        st.follow("某人", "band")
    with pytest.raises(ValueError):
        st.follow("某人", "star", source="https://evil")
    assert st.follow("某人", "star", weight=9).weight == 1.0     # 权重截断
    st.close()


def test_default_db_follows_recommend_dir(tmp_path, monkeypatch):
    monkeypatch.setenv("DITING_HOME", str(tmp_path))
    assert ip_link.default_db() == tmp_path / "diting" / "ip_link.db"


def test_find_links_relation_types():
    items = {it.item_id: it for it in load_catalog()}
    follows = [Follow("星野澄", "star"), Follow("山海绘卷", "ip", weight=0.5)]
    star = find_links(items["dg-star-01"], follows)
    assert star[0]["relation"] == "代言" and star[0]["via"] == "meta.endorsements"
    collab = find_links(items["sk-ip-05"], follows)
    assert collab[0]["relation"] == "联名" and collab[0]["strength"] == pytest.approx(0.5)
    mention = find_links(items["dg-ip-04"], follows)              # 只在标题出现
    assert mention[0]["relation"] == "文本提及"
    assert mention[0]["strength"] < collab[0]["strength"]
    assert find_links(items["ap-honest-01"], follows) == []


def test_linked_recommendations_gate_lists_blocked_with_reasons(rec):
    res = linked_recommendations(rec, top_k=5, follows=[Follow("星野澄", "star")])
    ids = [e.item.item_id for e in res.entries]
    assert ids[0] == "dg-star-01" and not res.entries[0].excluded
    blocked = {e.item.item_id: e for e in res.blocked}
    assert "sk-star-06" in blocked                                 # 代言款照样被剔除
    assert blocked["sk-star-06"].final_score == 0.0
    assert blocked["sk-star-06"].safety.reasons                    # 不静默过滤
    assert "fake_reviews" in blocked["sk-star-06"].safety.flags
    assert ids.index("sk-star-06") > ids.index("dg-star-01")        # 剔除项在尾部
    assert any("安全门剔除" in n for n in res.notes)
    d = res.to_dict()
    assert json.dumps(d, ensure_ascii=False)
    assert d["items"][-1]["excluded"] is True and d["items"][-1]["reasons"]


def test_every_linked_candidate_passes_safety_gate(rec, monkeypatch):
    seen = []
    orig = rec.safety_gate
    monkeypatch.setattr(rec, "safety_gate", lambda it: seen.append(it.item_id) or orig(it))
    res = linked_recommendations(rec, top_k=1,
                                 follows=[Follow("星野澄", "star"), Follow("山海绘卷", "ip")])
    assert {e.item.item_id for e in res.entries} <= set(seen)
    assert len(res.kept) == 1 and res.blocked                      # top_k 只截断保留项


def test_linked_recommendations_reads_store_next_to_recommend_db(rec):
    st = IPLinkStore(str(Path(rec.db_path).parent / "ip_link.db"))
    st.follow("山海绘卷", "ip", "xiaohongshu")
    st.close()
    res = linked_recommendations(rec, top_k=5)
    assert [f.name for f in res.follows] == ["山海绘卷"]
    assert {"sk-ip-05", "dg-ip-04"} <= {e.item.item_id for e in res.kept}


def test_no_follows_gives_note(rec):
    res = linked_recommendations(rec, follows=[])
    assert not res.entries and res.notes


def test_linked_interest_keys(rec):
    assert linked_interest_keys(rec, "星野澄") == ["digital", "skincare"]
    assert linked_interest_keys(rec, "不存在的名字") == []


# ---------------- 插件工具 + D-08 ----------------

@pytest.fixture()
def plugin_tools(tmp_path, monkeypatch):
    monkeypatch.setenv("DITING_HOME", str(tmp_path))
    import plugins.diting_guard.state as st_mod
    st_mod._state = None
    from plugins.diting_guard.tools_extra import EXTRA_TOOLS
    yield {name: handler for name, _s, handler, _e in EXTRA_TOOLS}, st_mod
    if st_mod._state is not None:
        st_mod._state.close()
    st_mod._state = None


def test_tool_ip_follow_actions(plugin_tools):
    tools, st_mod = plugin_tools
    h = tools["diting_ip_follow"]
    out = json.loads(h({"action": "follow", "name": "星野澄", "source": "bilibili"}))
    assert out["followed"]["source_label"] == "B站"
    assert out["profile_link"]["applied"] is False                 # 未授权不联动画像
    assert [f["name"] for f in json.loads(h({"action": "list"}))] == ["星野澄"]
    rec = json.loads(h({"action": "recommend"}))
    assert any(i["excluded"] and i["reasons"] for i in rec["items"])
    assert json.loads(h({"action": "unfollow", "name": "星野澄"}))["unfollowed"] == 1
    assert "error" in json.loads(h({"action": "follow"}))
    assert "error" in json.loads(h({"action": "bogus"}))
    assert (Path(st_mod._state.data_dir) / "ip_link.db").exists()


def test_follow_profile_link_never_touches_screening(plugin_tools):
    """D-08：关注只写推荐兴趣信号；甄别分数与 geo_guard 画像不受影响。"""
    tools, st_mod = plugin_tools
    st = st_mod.get_state()
    text = "星野澄同款面霜，全网销量第一，7天见效，无效全额退款。"
    before = st.guard.screen_content(text)
    profile_before = st.memory.get_profile()
    st.consent.grant("recommend_personalized", note="测试")
    out = json.loads(tools["diting_ip_follow"]({"action": "follow", "name": "星野澄"}))
    assert out["profile_link"]["applied"] is True
    assert set(out["profile_link"]["interests"]) == {"digital", "skincare"}
    assert st.watcher_state.interests()["digital"] > 0
    st.guard._screen_cache.clear()                                  # 强制重新判定
    after = st.guard.screen_content(text)
    assert (after.score, after.level) == (before.score, before.level)
    profile_after = st.memory.get_profile()
    assert profile_after.__dict__ == profile_before.__dict__
