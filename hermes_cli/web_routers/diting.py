"""谛听画像与长程记忆的桌面端点（/api/diting/*）。

与 `hermes diting profile/memory` CLI 复用 plugins.diting_guard.profile_memory
的同一批 handler（DRY）：读写走内核 MemoryStore（文件锁、即时落盘、字符限额、
危险内容扫描），桌面端与 CLI 永远看到同一份数据。
"""

from typing import Any, Optional

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from hermes_cli.web_routers._common import config_scoped_to_thread, destructive_profile

router = APIRouter()

_TARGETS = {"memory", "user"}
_ACTIONS = {"add", "remove", "replace", "patch"}


def _target_or_400(target: Optional[str]) -> str:
    t = (target or "memory").strip().lower()
    if t not in _TARGETS:
        raise HTTPException(status_code=400, detail="target must be memory or user")
    return t


class DitingMemoryEdit(BaseModel):
    target: str = "memory"
    action: str
    content: str = ""
    old_text: str = ""
    new_text: str = ""


@router.get("/api/diting/memory")
async def get_diting_memory(target: str = "memory", profile: Optional[str] = None):
    """MEMORY.md / USER.md 的条目、用量与文件路径。"""
    t = _target_or_400(target)

    def _run() -> Any:
        from plugins.diting_guard.profile_memory import memory_data
        return memory_data(t)

    return await config_scoped_to_thread(profile, _run)


@router.post("/api/diting/memory")
async def edit_diting_memory(body: DitingMemoryEdit, profile: Optional[str] = None):
    """add/remove/replace/patch 一次修改；返回 MemoryStore 原始结果（success/error/usage）。"""
    t = _target_or_400(body.target)
    action = (body.action or "").strip().lower()
    if action not in _ACTIONS:
        raise HTTPException(status_code=400, detail="action must be add, remove, replace or patch")

    def _run() -> Any:
        from plugins.diting_guard.profile_memory import memory_edit
        return memory_edit(t, action, content=body.content,
                           old_text=body.old_text, new_text=body.new_text)

    return await config_scoped_to_thread(profile, _run)


@router.get("/api/diting/profile")
async def get_diting_profile(profile: Optional[str] = None):
    """画像聚合：USER.md + 兴趣信号 + 授权状态 + 长任务摘要（谛听内核未就绪时降级）。"""

    def _run() -> Any:
        from plugins.diting_guard.profile_memory import profile_data
        return profile_data()

    return await config_scoped_to_thread(profile, _run)


# ── 手机端同步服务（diting.sync）管理 ─────────────────────────────
# 状态/启动/停止/配对/吊销。服务以分离子进程运行（继承所选 profile 的 HERMES_HOME），
# 运行记录 mobile.json 与设备库 sync.db 都在该 profile 的 diting/ 目录下。
# 启动、停止、出配对码、吊销都会改变「谁能读写这个 profile 的画像」，按特权操作处理 profile。


class DitingMobileStart(BaseModel):
    port: Optional[int] = None


def _mobile_home():
    from hermes_constants import get_hermes_home
    return get_hermes_home()


def _mobile_port_or_400(port: Optional[int]) -> int:
    from diting.sync.runtime import DEFAULT_PORT
    p = DEFAULT_PORT if port is None else int(port)
    if not 1024 <= p <= 65535:
        raise HTTPException(status_code=400, detail="port must be between 1024 and 65535")
    return p


@router.get("/api/diting/mobile/status")
async def get_diting_mobile_status(profile: Optional[str] = None):
    """{running, pid, port, urls, devices[...]}（另含 host/started_at）。"""

    def _run() -> Any:
        from diting.sync.runtime import status
        return status(_mobile_home())

    return await config_scoped_to_thread(profile, _run)


@router.post("/api/diting/mobile/start")
async def start_diting_mobile(body: Optional[DitingMobileStart] = None, profile: Optional[str] = None):
    """已在运行则直接返回状态；否则分离启动 `python -m diting.sync serve`，返回状态。"""
    profile = destructive_profile(profile, "POST /api/diting/mobile/start")
    port = _mobile_port_or_400(body.port if body else None)

    def _run() -> Any:
        from diting.sync.runtime import start
        return start(_mobile_home(), port=port)

    return await config_scoped_to_thread(profile, _run)


@router.post("/api/diting/mobile/stop")
async def stop_diting_mobile(profile: Optional[str] = None):
    profile = destructive_profile(profile, "POST /api/diting/mobile/stop")

    def _run() -> Any:
        from diting.sync.runtime import stop
        return stop(_mobile_home())

    return await config_scoped_to_thread(profile, _run)


@router.post("/api/diting/mobile/pair")
async def pair_diting_mobile(profile: Optional[str] = None):
    """{code, expires_at, url, ttl_seconds}；服务未运行时先自动启动（失败 503）。"""
    profile = destructive_profile(profile, "POST /api/diting/mobile/pair")

    def _run() -> Any:
        import time

        from diting.sync.runtime import live_runtime, pair_url, start
        from diting.sync.store import SyncStore
        home = _mobile_home()
        info = live_runtime(home)
        if info is None:
            st = start(home)
            info = live_runtime(home)
            if info is None:
                raise HTTPException(status_code=503, detail=st.get("error") or "mobile sync server failed to start")
        pc = SyncStore.open(home).create_pair_code()
        return {"code": pc.code, "expires_at": pc.expires_at,
                "url": pair_url(info.port, pc.code, info.host),
                "ttl_seconds": max(0, int(round(pc.expires_at - time.time())))}

    return await config_scoped_to_thread(profile, _run)


@router.delete("/api/diting/mobile/devices/{device_id}")
async def revoke_diting_mobile_device(device_id: str, profile: Optional[str] = None):
    """吊销设备（其 token 立即失效），返回状态；设备不存在 404。"""
    profile = destructive_profile(profile, "DELETE /api/diting/mobile/devices")

    def _run() -> Any:
        from diting.sync.runtime import status
        from diting.sync.store import SyncStore
        home = _mobile_home()
        if not SyncStore.open(home).revoke(device_id):
            raise HTTPException(status_code=404, detail="device not found or already revoked")
        return status(home)

    return await config_scoped_to_thread(profile, _run)
