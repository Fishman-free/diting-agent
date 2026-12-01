"""同款/平替行为契约：同品类 + 相似度阈值 + 价格上限 + 安全门 + 可解释理由。"""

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
from diting.recommend import SafeRecommender, alternatives, render_alternatives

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
    r = SafeRecommender(guard, memory, db_path=str(tmp_path / "rec.db"))
    yield r
    r.close()
    memory.close()
    store.close()


def test_alternatives_constraints_hold_for_every_candidate(rec):
    for ref_id in ("dg-star-01", "ap-honest-01", "sk-ip-05", "ap-qinglan-01"):
        ref = rec.get_item(ref_id)
        res = alternatives(rec, ref_id, max_price_ratio=0.85)
        assert res.reference.item_id == ref_id
        for e in res.entries:
            assert e.item.item_id != ref_id
            assert e.item.category == ref.category
            assert e.item.price < ref.price * 0.85
            assert e.similarity >= res.min_similarity
            assert e.saving == pytest.approx(ref.price - e.item.price)


def test_alternatives_finds_cheaper_peer_and_explains(rec):
    res = alternatives(rec, "dg-star-01")
    top = res.kept[0]
    assert top.item.item_id == "dg-alt-02"
    assert "相似度" in top.explanation and "省 ¥500" in top.explanation
    assert "安全门：通过" in top.explanation


def test_cheap_but_poisoned_is_blocked_not_hidden(rec):
    res = alternatives(rec, "dg-star-01")
    blocked = {e.item.item_id: e for e in res.blocked}
    assert "dg-alt-03" in blocked                                  # 最便宜但刷单+违规话术
    e = blocked["dg-alt-03"]
    assert e.score == 0.0 and e.safety.reasons and "已剔除" in e.explanation
    ids = [x.item.item_id for x in res.entries]
    assert ids.index("dg-alt-03") > ids.index("dg-alt-02")
    assert any("安全门剔除" in n for n in res.notes)


def test_every_candidate_passes_safety_gate(rec, monkeypatch):
    seen = []
    orig = rec.safety_gate
    monkeypatch.setattr(rec, "safety_gate", lambda it: seen.append(it.item_id) or orig(it))
    res = alternatives(rec, "dg-star-01")
    assert {e.item.item_id for e in res.entries} <= set(seen)


def test_ranking_is_similarity_times_value(rec):
    res = alternatives(rec, "dg-star-01", min_similarity=0.0, max_price_ratio=1.0)
    for e in res.kept:
        expect = e.similarity * (0.5 + 0.5 * e.saving_ratio) * (1 - e.safety.penalty)
        assert e.score == pytest.approx(expect)
    scores = [e.score for e in res.kept]
    assert scores == sorted(scores, reverse=True)


def test_price_ratio_and_threshold_narrow_results(rec):
    tight = alternatives(rec, "dg-star-01", max_price_ratio=0.4)    # 上限 ¥359.6
    assert [e.item.item_id for e in tight.entries] == ["dg-alt-03"]  # ¥399 的平替被价格挡掉
    strict = alternatives(rec, "dg-star-01", min_similarity=0.9)
    assert strict.entries == [] and strict.notes


def test_query_locates_reference(rec):
    res = alternatives(rec, query="主动降噪蓝牙耳机")
    assert res.reference is not None and res.reference.category == "数码"
    assert any("按查询定位" in n for n in res.notes)
    miss = alternatives(rec, query="火星探测器")
    assert miss.reference is None and miss.entries == [] and miss.notes


def test_invalid_inputs(rec):
    with pytest.raises(ValueError):
        alternatives(rec)
    with pytest.raises(ValueError):
        alternatives(rec, "dg-star-01", max_price_ratio=1.5)
    with pytest.raises(KeyError):
        alternatives(rec, "no-such-item")


def test_serialization_and_render(rec):
    res = alternatives(rec, "dg-star-01")
    d = res.to_dict()
    assert json.loads(json.dumps(d, ensure_ascii=False))["reference"]["item_id"] == "dg-star-01"
    assert {"similarity", "saving", "saving_ratio", "score", "reasons"} <= set(d["items"][0])
    text = render_alternatives(res)
    assert "[剔除]" in text and "[通过]" in text


def test_tool_alternatives(tmp_path, monkeypatch):
    monkeypatch.setenv("DITING_HOME", str(tmp_path))
    import plugins.diting_guard.state as st_mod
    st_mod._state = None
    try:
        from plugins.diting_guard.tools_extra import handle_alternatives
        out = json.loads(handle_alternatives({"item_id": "dg-star-01"}))
        assert out["items"][0]["item_id"] == "dg-alt-02"
        assert "error" in json.loads(handle_alternatives({}))
        assert "error" in json.loads(handle_alternatives({"item_id": "nope"}))
    finally:
        if st_mod._state is not None:
            st_mod._state.close()
        st_mod._state = None
