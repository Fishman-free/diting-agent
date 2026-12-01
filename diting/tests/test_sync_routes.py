"""桌面后端 /api/diting/mobile/* 端点：状态、启动（注入假进程）、出码、吊销、停止。

不真起子进程：monkeypatch diting.sync.runtime.spawn_detached，假进程直接写运行记录。
"""

from __future__ import annotations

import os
import time

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient


@pytest.fixture()
def home(monkeypatch, tmp_path):
    monkeypatch.setenv("HERMES_HOME", str(tmp_path))
    monkeypatch.delenv("DITING_HOME", raising=False)
    return tmp_path


@pytest.fixture()
def api(home, monkeypatch):
    from diting.sync import runtime
    from hermes_cli.web_routers.diting import router

    spawned = []

    def fake_spawn(argv, env, log_path):
        spawned.append({"argv": argv, "env_home": env["HERMES_HOME"]})
        port = int(argv[argv.index("--port") + 1])
        # 用本测试进程的 pid 充当「服务进程」：存活判定为真，stop 时不真杀
        runtime.write_runtime(runtime.RuntimeInfo(pid=os.getpid(), host="0.0.0.0", port=port,
                                                  started_at=time.time()), home)
        return os.getpid()

    killed = []
    monkeypatch.setattr(runtime, "spawn_detached", fake_spawn)
    monkeypatch.setattr(runtime, "terminate_process", lambda pid, timeout_s=5.0: killed.append(pid))
    app = FastAPI()
    app.include_router(router)
    with TestClient(app) as c:
        c.spawned, c.killed = spawned, killed
        yield c


def test_status_when_stopped(api):
    s = api.get("/api/diting/mobile/status").json()
    assert s["running"] is False and s["pid"] is None and s["port"] is None
    assert s["urls"] == [] and s["devices"] == []


def test_start_pair_revoke_stop_flow(api, home):
    s = api.post("/api/diting/mobile/start", json={"port": 8771}).json()
    assert s["running"] is True and s["port"] == 8771 and s["pid"] == os.getpid()
    assert s["urls"] and all(u.endswith(":8771/m/") for u in s["urls"])
    assert api.spawned[0]["argv"][1:4] == ["-m", "diting.sync", "serve"]
    assert api.spawned[0]["env_home"] == str(home)

    again = api.post("/api/diting/mobile/start", json={"port": 9999}).json()
    assert again["port"] == 8771 and len(api.spawned) == 1  # 已在运行：不重复启动

    p = api.post("/api/diting/mobile/pair").json()
    assert set(p) >= {"code", "expires_at", "url", "ttl_seconds"}
    assert len(p["code"]) == 6 and p["url"].endswith(f":8771/m/#pair={p['code']}")
    assert 590 <= p["ttl_seconds"] <= 600 and p["expires_at"] > time.time()

    from diting.sync.store import SyncStore
    dev = SyncStore.open(home).pair(p["code"], "测试机", "127.0.0.1").device
    s = api.get("/api/diting/mobile/status").json()
    assert [d["device_id"] for d in s["devices"]] == [dev.device_id]
    assert set(s["devices"][0]) >= {"device_id", "name", "paired_at", "last_seen", "revoked"}

    s = api.delete(f"/api/diting/mobile/devices/{dev.device_id}").json()
    assert s["devices"] == []
    assert api.delete(f"/api/diting/mobile/devices/{dev.device_id}").status_code == 404

    s = api.post("/api/diting/mobile/stop").json()
    assert s["running"] is False and api.killed == [os.getpid()]


def test_pair_autostarts_server(api):
    p = api.post("/api/diting/mobile/pair").json()
    assert len(api.spawned) == 1 and ":8765/m/#pair=" in p["url"]


def test_start_rejects_bad_port(api):
    assert api.post("/api/diting/mobile/start", json={"port": 80}).status_code == 400
