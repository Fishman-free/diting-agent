"""局域网同步服务（独立 FastAPI 应用）：PWA 手机端 + 配对 + 操作日志同步。

路由：
  GET  /、/m/…              PWA 手机应用（静态文件）
  GET  /sw.js               Service Worker（根作用域，才能接住 share_target 的 POST）
  POST /api/pair            {code, device_name} → {token, device_id, device_name}
  GET  /api/snapshot        Bearer；If-None-Match 命中返回 304
  POST /api/ops             Bearer；{ops:[{op_id, kind, payload, ts}]} → {revision, etag, results}
  POST /api/share           title/text/url（JSON 或表单）。带 Bearer → 结果页（HTML）或 JSON；
                            不带（share_target 的浏览器导航）→ 303 转交 PWA，由 PWA 带 token 提交
  POST /api/unpair          Bearer；吊销当前设备

线程模型：谛听内核各组件持有 SQLite 连接（线程亲和），所以 DitingState 在一个
专用单线程执行器里懒加载，全部 apply/snapshot 都派发到该线程串行执行——同时也让
同一批 op 的应用天然串行（幂等检查与落库之间无竞态）。
"""

from __future__ import annotations

import asyncio
import html
import logging
import socket
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional
from urllib.parse import urlencode

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from .apply import Applier, Op
from .snapshot import build_snapshot
from .store import Device, PairError, PairRateLimited, SyncStore

logger = logging.getLogger(__name__)

STATIC_DIR = Path(__file__).resolve().parent / "static"
MAX_OPS_PER_BATCH = 200
_NO_CACHE = {"Cache-Control": "no-cache"}


class PairBody(BaseModel):
    code: str
    device_name: str = ""


class OpBody(BaseModel):
    op_id: str = Field(min_length=1, max_length=80)
    kind: str = Field(min_length=1, max_length=40)
    payload: dict[str, Any] = Field(default_factory=dict)
    ts: Optional[float] = None


class OpsBody(BaseModel):
    ops: list[OpBody] = Field(default_factory=list, max_length=MAX_OPS_PER_BATCH)


def _default_state_factory() -> Any:
    from plugins.diting_guard.state import DitingState
    return DitingState()


class _Kernel:
    """单线程执行器 + 懒加载的谛听内核。"""

    def __init__(self, store: SyncStore, state_factory: Callable[[], Any]):
        self.store = store
        self._factory = state_factory
        self._state: Any = None
        self._pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="diting-sync")
        self.applier = Applier(store, self.state)

    def state(self) -> Any:  # 只在工作线程里调用
        if self._state is None:
            self._state = self._factory()
        return self._state

    async def run(self, fn: Callable[[], Any]) -> Any:
        return await asyncio.get_running_loop().run_in_executor(self._pool, fn)

    def snapshot(self) -> dict[str, Any]:
        return build_snapshot(self.state, self.store.revision())

    def close(self) -> None:
        def _close():
            if self._state is not None and hasattr(self._state, "close"):
                self._state.close()
        self._pool.submit(_close).result(timeout=10)
        self._pool.shutdown(wait=True)


def _bearer(request: Request) -> str:
    auth = request.headers.get("authorization", "")
    scheme, _, token = auth.partition(" ")
    return token.strip() if scheme.lower() == "bearer" else ""


def _client_ip(request: Request) -> str:
    return request.client.host if request.client else "unknown"


async def _share_fields(request: Request) -> dict[str, str]:
    ctype = request.headers.get("content-type", "")
    try:
        if ctype.startswith("application/json"):
            raw = await request.json()
            data = raw if isinstance(raw, dict) else {}
        else:
            form = await request.form()
            data = {k: v for k, v in form.items() if isinstance(v, str)}
    except ValueError:  # 非 UTF-8 / 非法 JSON（UnicodeDecodeError、JSONDecodeError 都是 ValueError）
        raise HTTPException(status_code=400, detail="请求体不是合法的 UTF-8 JSON 或表单") from None
    return {k: str(data.get(k) or "") for k in ("title", "text", "url")}


_LEVEL_LABEL = {"high": "高风险", "medium": "中风险", "low": "低风险"}


def _page(title: str, body: str, status: int = 200) -> HTMLResponse:
    doc = (
        "<!doctype html><html lang='zh-CN'><head><meta charset='utf-8'>"
        "<meta name='viewport' content='width=device-width,initial-scale=1'>"
        f"<title>{html.escape(title)}</title><link rel='stylesheet' href='/m/styles.css'></head>"
        f"<body><main class='page result-page'>{body}"
        "<p><a class='btn' href='/m/'>返回谛听</a></p></main></body></html>")
    return HTMLResponse(doc, status_code=status, headers=_NO_CACHE)


def _share_page(env: dict[str, Any]) -> HTMLResponse:
    if not env.get("ok"):
        msg = (env.get("error") or {}).get("message", "甄别失败")
        return _page("甄别失败", f"<h1>甄别失败</h1><p>{html.escape(msg)}</p>", status=400)
    r = env["result"]
    level = r["level"]
    reasons = "".join(f"<li>{html.escape(x)}</li>" for x in r.get("reasons", []))
    body = (f"<h1>甄别结果</h1><p class='level level-{html.escape(level)}'>"
            f"{_LEVEL_LABEL.get(level, level)}（风险分 {r['score']:.2f}）</p>"
            f"<h2>主要理由</h2><ul>{reasons or '<li>未发现明显风险信号</li>'}</ul>"
            f"<pre class='rendered'>{html.escape(r.get('rendered', ''))}</pre>")
    return _page("甄别结果", body)


def create_app(*, home: Optional[Path] = None, store: Optional[SyncStore] = None,
               state_factory: Callable[[], Any] = _default_state_factory) -> FastAPI:
    store = store or SyncStore.open(home)
    kernel = _Kernel(store, state_factory)
    app = FastAPI(title="谛听手机同步", docs_url=None, redoc_url=None, openapi_url=None)
    app.state.kernel = kernel
    app.router.add_event_handler("shutdown", kernel.close)

    def require_device(request: Request) -> Device:
        device = store.authenticate(_bearer(request))
        if device is None:
            raise HTTPException(status_code=401, detail="未配对或设备已被吊销",
                                headers={"WWW-Authenticate": "Bearer"})
        return device

    # ── PWA 静态资源 ─────────────────────────────────────────────

    @app.get("/", include_in_schema=False)
    async def root() -> RedirectResponse:
        return RedirectResponse("/m/", status_code=307)

    @app.get("/sw.js", include_in_schema=False)
    async def service_worker() -> FileResponse:
        return FileResponse(STATIC_DIR / "sw.js", media_type="text/javascript",
                            headers={"Service-Worker-Allowed": "/", **_NO_CACHE})

    @app.middleware("http")
    async def _no_cache_shell(request: Request, call_next):
        response = await call_next(request)
        if request.url.path.startswith("/m/"):
            response.headers.setdefault("Cache-Control", "no-cache")
        return response

    app.mount("/m", StaticFiles(directory=str(STATIC_DIR), html=True), name="pwa")

    # ── API ─────────────────────────────────────────────────────

    @app.post("/api/pair")
    async def pair(body: PairBody, request: Request) -> dict[str, Any]:
        try:
            res = store.pair(body.code, body.device_name, _client_ip(request))
        except PairRateLimited as exc:
            raise HTTPException(status_code=429, detail=str(exc)) from None
        except PairError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from None
        logger.info("diting sync: 设备 %s（%s）已配对", res.device.device_id, res.device.name)
        return {"token": res.token, "device_id": res.device.device_id,
                "device_name": res.device.name}

    @app.get("/api/snapshot")
    async def snapshot(request: Request, _device: Device = Depends(require_device)) -> Response:
        snap = await kernel.run(kernel.snapshot)
        if request.headers.get("if-none-match") == snap["etag"]:
            return Response(status_code=304, headers={"ETag": snap["etag"]})
        return JSONResponse(snap, headers={"ETag": snap["etag"], **_NO_CACHE})

    @app.post("/api/ops")
    async def ops(body: OpsBody, device: Device = Depends(require_device)) -> dict[str, Any]:
        batch = [Op(op_id=o.op_id, kind=o.kind, payload=o.payload, ts=o.ts) for o in body.ops]

        def _run() -> dict[str, Any]:
            results = kernel.applier.apply_batch(device.device_id, batch)
            snap = kernel.snapshot()
            return {"revision": snap["revision"], "etag": snap["etag"], "results": results}

        return await kernel.run(_run)

    @app.post("/api/share")
    async def share(request: Request) -> Response:
        wants_html = "application/json" not in request.headers.get("accept", "")
        fields = await _share_fields(request)
        device = store.authenticate(_bearer(request))
        if device is None:
            if wants_html:
                # share_target 是浏览器导航，带不上 Bearer：转交 PWA，由它带 token 提交（离线时入队）
                return RedirectResponse("/m/#share?" + urlencode(fields), status_code=303)
            raise HTTPException(status_code=401, detail="未配对或设备已被吊销",
                                headers={"WWW-Authenticate": "Bearer"})
        op = Op(op_id=f"share-{uuid.uuid4().hex}", kind="share.screen", payload=fields, ts=time.time())
        env = await kernel.run(lambda: kernel.applier.apply_one(device.device_id, op))
        return _share_page(env) if wants_html else JSONResponse(env)

    @app.post("/api/unpair")
    async def unpair(device: Device = Depends(require_device)) -> dict[str, Any]:
        return {"revoked": store.revoke(device.device_id), "device_id": device.device_id}

    return app


def serve(host: str = "0.0.0.0", port: int = 8765, *, home: Optional[Path] = None) -> int:
    """先绑定端口再写 mobile.json（端口被占时不留假记录），退出时删除。"""
    import os

    import uvicorn

    from .runtime import RuntimeInfo, remove_runtime, write_runtime

    family = socket.AF_INET6 if ":" in host else socket.AF_INET
    sock = socket.socket(family, socket.SOCK_STREAM)
    if os.name != "nt":
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    try:
        sock.bind((host, port))
    except OSError as exc:
        sock.close()
        logger.error("diting sync: 无法绑定 %s:%s（%s）", host, port, exc)
        print(f"无法绑定 {host}:{port}：{exc}")
        return 1
    sock.listen(128)
    app = create_app(home=home)
    config = uvicorn.Config(app, log_level="warning", access_log=False)
    pid = os.getpid()
    write_runtime(RuntimeInfo(pid=pid, host=host, port=port, started_at=time.time()), home)
    try:
        uvicorn.Server(config).run(sockets=[sock])
    finally:
        remove_runtime(pid, home)
        sock.close()
    return 0
