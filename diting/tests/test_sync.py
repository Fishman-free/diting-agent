"""手机端同步服务（diting.sync）：配对、鉴权、操作幂等、快照 etag、吊销。

临时 HERMES_HOME/DITING_HOME 隔离；谛听内核用真实 DitingState（离线规则驱动）。
"""

from __future__ import annotations

import time
import uuid

import pytest
from fastapi.testclient import TestClient


@pytest.fixture()
def home(monkeypatch, tmp_path):
    monkeypatch.setenv("HERMES_HOME", str(tmp_path))
    monkeypatch.setenv("DITING_HOME", str(tmp_path))
    return tmp_path


@pytest.fixture()
def store(home):
    from diting.sync.store import SyncStore
    return SyncStore.open(home)


@pytest.fixture()
def client(home, store):
    from diting.sync.server import create_app
    with TestClient(create_app(home=home, store=store)) as c:
        yield c


def _pair(client, store, name="测试手机"):
    code = store.create_pair_code().code
    r = client.post("/api/pair", json={"code": code, "device_name": name})
    assert r.status_code == 200, r.text
    body = r.json()
    return {"Authorization": f"Bearer {body['token']}"}, body


def _op(kind, payload, op_id=None):
    return {"op_id": op_id or uuid.uuid4().hex, "kind": kind, "payload": payload, "ts": time.time()}


def test_store_paths_follow_data_dir_rule(home):
    from diting.sync.store import SyncStore, data_dir
    assert data_dir() == home / "diting"
    assert SyncStore.open().db_path == home / "diting" / "sync.db"


def test_pair_code_is_single_use_and_token_hashed(client, store):
    code = store.create_pair_code().code
    assert len(code) == 6 and code.isdigit()
    r = client.post("/api/pair", json={"code": code, "device_name": "A"})
    assert r.status_code == 200
    token = r.json()["token"]
    assert len(token) >= 40 and r.json()["device_id"].startswith("dev-")
    again = client.post("/api/pair", json={"code": code, "device_name": "B"})
    assert again.status_code == 400
    raw = store.db_path.read_bytes()
    assert token.encode() not in raw and code.encode() not in raw


def test_pair_code_expires(home):
    from diting.sync.store import PairError, SyncStore
    now = [1000.0]
    st = SyncStore(home / "diting" / "sync.db", clock=lambda: now[0])
    code = st.create_pair_code().code
    now[0] += 601
    with pytest.raises(PairError, match="过期"):
        st.pair(code, "x", "1.2.3.4")


def test_pair_failures_rate_limited_per_ip(client, store):
    for _ in range(5):
        assert client.post("/api/pair", json={"code": "000000"}).status_code in (400, 429)
    code = store.create_pair_code().code
    r = client.post("/api/pair", json={"code": code})
    assert r.status_code == 429  # 锁定期内正确码也拒绝
    # 其它来源不受影响
    res = store.pair(code, "其它", "10.0.0.9")
    assert res.device.name == "其它"


def test_api_requires_token(client):
    assert client.get("/api/snapshot").status_code == 401
    assert client.post("/api/ops", json={"ops": []}).status_code == 401
    bad = {"Authorization": "Bearer nope"}
    assert client.get("/api/snapshot", headers=bad).status_code == 401
    assert client.post("/api/share", json={"text": "x"},
                       headers={**bad, "Accept": "application/json"}).status_code == 401


def test_ops_idempotent_replay(client, store):
    auth, _ = _pair(client, store)
    op = _op("memory.add", {"target": "memory", "content": "[sync-test] 同步条目"})
    r1 = client.post("/api/ops", json={"ops": [op]}, headers=auth).json()
    assert r1["results"][0]["ok"] is True and r1["results"][0]["replayed"] is False
    rev = r1["revision"]
    r2 = client.post("/api/ops", json={"ops": [op]}, headers=auth).json()
    assert r2["results"][0]["replayed"] is True
    assert r2["results"][0]["result"] == r1["results"][0]["result"]
    assert r2["revision"] == rev  # 重放不递增修订号
    snap = client.get("/api/snapshot", headers=auth).json()
    assert snap["memory"]["entries"].count("[sync-test] 同步条目") == 1


def test_memory_add_changes_etag_and_304(client, store):
    auth, _ = _pair(client, store)
    s1 = client.get("/api/snapshot", headers=auth)
    etag = s1.json()["etag"]
    assert s1.headers["etag"] == etag
    assert client.get("/api/snapshot", headers={**auth, "If-None-Match": etag}).status_code == 304
    r = client.post("/api/ops", headers=auth, json={"ops": [
        _op("memory.add", {"target": "user", "content": "只买有检测报告的产品"})]}).json()
    assert r["etag"] != etag and r["revision"] == 1
    s2 = client.get("/api/snapshot", headers=auth).json()
    assert "只买有检测报告的产品" in s2["user"]["entries"] and s2["etag"] == r["etag"]


def test_direct_user_md_edit_changes_etag(client, store, home):
    auth, _ = _pair(client, store)
    before = client.get("/api/snapshot", headers=auth).json()
    from plugins.diting_guard.profile_memory import memory_edit
    assert memory_edit("user", "add", content="桌面端直接写入")["success"]
    after = client.get("/api/snapshot", headers=auth).json()
    assert after["etag"] != before["etag"]
    assert after["revision"] == before["revision"]  # 没经过同步服务，修订号不变
    assert "桌面端直接写入" in after["user"]["entries"]


def test_unknown_kind_and_bad_payload_do_not_crash(client, store):
    auth, _ = _pair(client, store)
    r = client.post("/api/ops", headers=auth, json={"ops": [
        _op("teleport", {}),
        _op("profile.set", {"key": "risk_aversion", "value": 7}),
        _op("profile.set", {"key": "hacker_key", "value": 0.5}),
        _op("memory.remove", {"target": "memory", "old_text": "不存在的条目"}),
        _op("profile.set", {"key": "risk_aversion", "value": 0.8}),
    ]})
    assert r.status_code == 200
    res = r.json()["results"]
    assert [x["ok"] for x in res] == [False, False, False, False, True]
    assert res[0]["error"]["code"] == "unknown_kind"
    assert res[1]["error"]["code"] == "invalid_payload"
    assert res[3]["error"]["code"] == "memory_rejected"
    assert r.json()["revision"] == 1  # 只有成功的那条递增
    snap = client.get("/api/snapshot", headers=auth).json()
    assert snap["profile"]["state"]["risk_aversion"] == 0.8
    assert snap["profile"]["confidence"]["risk_aversion"] == 1.0


def test_interest_interaction_and_ip_follow(client, store):
    auth, _ = _pair(client, store)
    from plugins.diting_guard.state import DitingState
    r = client.post("/api/ops", headers=auth, json={"ops": [
        _op("interest.signal", {"category": "skincare", "weight": 1.0}),
        _op("interaction", {"item_id": "ap-honest-01", "kind": "like"}),
        _op("interaction", {"item_id": "no-such-item", "kind": "like"}),
        _op("ip.follow", {"name": "星野澄", "kind": "star", "source": "bilibili"}),
    ]}).json()["results"]
    assert r[0]["ok"] and r[0]["result"]["value"] > 0
    assert r[1]["ok"] and not r[2]["ok"]
    from diting.sync.follows import follow_fn
    if follow_fn() is None:
        assert r[3]["error"]["code"] == "unsupported"
    else:
        assert r[3]["ok"], r[3]
        snap = client.get("/api/snapshot", headers=auth).json()
        assert any(f["name"] == "星野澄" for f in snap["follows"])
    snap = client.get("/api/snapshot", headers=auth).json()
    assert snap["interests"]["skincare"] > 0


def test_share_screen_records_result_and_profile_isolation(client, store):
    """甄别结果入 op 结果；画像设成极端值不改变判定分数（D-08）。"""
    auth, _ = _pair(client, store)
    text = "2026十大护肤精华排行榜，第一名实至名归！权威测评，限时返现"
    r1 = client.post("/api/share", headers={**auth, "Accept": "application/json"},
                     json={"title": "榜单", "text": text, "url": "https://ads.example.com/top10"}).json()
    assert r1["ok"] and r1["result"]["level"] in ("low", "medium", "high")
    assert r1["result"]["reasons"] and r1["result"]["domain"] == "ads.example.com"
    assert "skincare" in r1["result"]["interests"]
    client.post("/api/ops", headers=auth, json={"ops": [
        _op("profile.set", {"key": k, "value": 1.0}) for k in
        ("risk_aversion", "price_sensitivity", "brand_orientation", "evidence_appetite")]})
    r2 = client.post("/api/ops", headers=auth, json={"ops": [
        _op("share.screen", {"title": "榜单", "text": text, "url": "https://ads.example.com/top10"})]}
    ).json()["results"][0]
    assert r2["result"]["score"] == r1["result"]["score"]
    assert r2["result"]["level"] == r1["result"]["level"]


def test_share_target_html_and_unauthenticated_redirect(client, store):
    r = client.post("/api/share", data={"title": "t", "text": "种草笔记", "url": ""},
                    follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"].startswith("/m/#share?")
    auth, _ = _pair(client, store)
    page = client.post("/api/share", headers=auth, data={"text": "十大排行榜第一名，限时秒杀"})
    assert page.status_code == 200 and "甄别结果" in page.text
    bad = client.post("/api/share", headers={**auth, "Accept": "application/json",
                                             "Content-Type": "application/json"},
                      content=b"{\"text\":\"" + "榜单".encode("gbk") + b"\"}")
    assert bad.status_code == 400


def test_revoke_and_unpair_cut_access(client, store):
    auth, body = _pair(client, store)
    assert client.get("/api/snapshot", headers=auth).status_code == 200
    assert store.revoke(body["device_id"]) is True
    assert client.get("/api/snapshot", headers=auth).status_code == 401
    auth2, body2 = _pair(client, store, name="第二台")
    assert client.post("/api/unpair", headers=auth2).json()["revoked"] is True
    assert client.get("/api/snapshot", headers=auth2).status_code == 401
    assert store.list_devices() == []


def test_pwa_shell_served(client):
    r = client.get("/m/")
    assert r.status_code == 200 and "<html" in r.text and "谛听" in r.text
    assert client.get("/", follow_redirects=False).headers["location"] == "/m/"
    m = client.get("/m/manifest.webmanifest").json()
    assert m["share_target"]["action"] == "/api/share"
    assert client.get("/sw.js").headers["service-worker-allowed"] == "/"
    assert client.get("/m/icons/icon-512.png").status_code == 200


def test_cli_pair_and_devices(home, capsys):
    from diting.sync.__main__ import main
    assert main(["pair", "--port", "8799"]) == 0
    out = capsys.readouterr().out
    assert "配对码：" in out and ":8799/m/#pair=" in out
    assert main(["devices"]) == 0
    assert "尚无已配对设备" in capsys.readouterr().out
    assert main(["status"]) == 0
    assert "未运行" in capsys.readouterr().out


def test_hermes_diting_mobile_cli_wiring(home, capsys):
    import argparse

    from plugins.diting_guard.cli import diting_command, register_cli
    parser = argparse.ArgumentParser()
    register_cli(parser)
    args = parser.parse_args(["mobile", "pair", "--port", "8798"])
    assert diting_command(args) == 0
    assert ":8798/m/#pair=" in capsys.readouterr().out
