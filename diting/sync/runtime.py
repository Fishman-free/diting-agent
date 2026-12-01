"""同步服务的进程运行时：mobile.json 运行记录、局域网地址、分离启动/停止、状态汇总。

mobile.json（与 sync.db 同目录）= {pid, host, port, started_at}，服务绑定端口后写入、
退出时删除。存活判定 = pid 存在且进程创建时间不晚于 started_at（防 PID 复用误判），
不靠命令行子串识别进程。CLI（python -m diting.sync / hermes diting mobile）与桌面
后端（/api/diting/mobile/*）共用本模块。
"""

from __future__ import annotations

import json
import os
import socket
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional

from .store import SyncStore, data_dir

DEFAULT_PORT = 8765
RUNTIME_FILE = "mobile.json"
LOG_FILE = "mobile.log"
_REPO_ROOT = Path(__file__).resolve().parents[2]


@dataclass(frozen=True)
class RuntimeInfo:
    pid: int
    host: str
    port: int
    started_at: float

    def to_dict(self) -> dict[str, Any]:
        return {"pid": self.pid, "host": self.host, "port": self.port, "started_at": self.started_at}


def runtime_path(home: Optional[Path] = None) -> Path:
    return data_dir(home) / RUNTIME_FILE


def write_runtime(info: RuntimeInfo, home: Optional[Path] = None) -> Path:
    path = runtime_path(home)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(info.to_dict()), encoding="utf-8")
    os.replace(tmp, path)
    return path


def remove_runtime(pid: int, home: Optional[Path] = None) -> None:
    """只删自己写的记录（另一实例已接管时不误删）。"""
    info = read_runtime(home)
    if info is not None and info.pid == pid:
        runtime_path(home).unlink(missing_ok=True)


def read_runtime(home: Optional[Path] = None) -> Optional[RuntimeInfo]:
    try:
        raw = json.loads(runtime_path(home).read_text(encoding="utf-8"))
        return RuntimeInfo(pid=int(raw["pid"]), host=str(raw.get("host", "")),
                           port=int(raw["port"]), started_at=float(raw["started_at"]))
    except (OSError, ValueError, KeyError, TypeError):
        return None


def is_alive(info: RuntimeInfo) -> bool:
    import psutil
    try:
        proc = psutil.Process(info.pid)
        return proc.is_running() and proc.status() != psutil.STATUS_ZOMBIE \
            and proc.create_time() <= info.started_at + 1.0
    except (psutil.NoSuchProcess, psutil.AccessDenied):
        return False


def live_runtime(home: Optional[Path] = None) -> Optional[RuntimeInfo]:
    """运行中的服务记录；记录过期（进程已死）时顺手清掉。"""
    info = read_runtime(home)
    if info is None:
        return None
    if is_alive(info):
        return info
    runtime_path(home).unlink(missing_ok=True)
    return None


# ── 局域网地址 ────────────────────────────────────────────────────

def primary_lan_ip() -> str:
    """本机出口 IPv4：UDP connect 只选路由、不发包；无网络时回退 127.0.0.1。"""
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("8.8.8.8", 80))
        return s.getsockname()[0]
    except OSError:
        return "127.0.0.1"
    finally:
        s.close()


def lan_ips() -> list[str]:
    ips = [primary_lan_ip()]
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            ip = info[4][0]
            if ip not in ips and not ip.startswith("127.") and not ip.startswith("169.254."):
                ips.append(ip)
    except OSError:
        pass
    return ips


def mobile_urls(port: int, host: str = "0.0.0.0") -> list[str]:
    hosts = lan_ips() if host in ("0.0.0.0", "", "::") else [host]
    return [f"http://{h}:{port}/m/" for h in hosts]


def pair_url(port: int, code: str, host: str = "0.0.0.0") -> str:
    return f"{mobile_urls(port, host)[0]}#pair={code}"


# ── 启动 / 停止 ───────────────────────────────────────────────────

def spawn_detached(argv: list[str], env: dict[str, str], log_path: Path) -> int:
    """分离子进程（Windows 不弹控制台窗口），返回 pid。"""
    kwargs: dict[str, Any] = {}
    if os.name == "nt":
        kwargs["creationflags"] = (subprocess.CREATE_NO_WINDOW | subprocess.DETACHED_PROCESS
                                   | subprocess.CREATE_NEW_PROCESS_GROUP)
    else:
        kwargs["start_new_session"] = True
    with open(log_path, "ab") as log:
        proc = subprocess.Popen(argv, cwd=str(_REPO_ROOT), env=env, stdin=subprocess.DEVNULL,
                                stdout=log, stderr=subprocess.STDOUT, close_fds=True, **kwargs)
    return proc.pid


def start(home: Path, port: int = DEFAULT_PORT, host: str = "0.0.0.0",
          wait_s: float = 15.0) -> dict[str, Any]:
    """已在运行则直接返回；否则分离启动并等待其写出运行记录。返回 status()。"""
    if live_runtime(home) is not None:
        return status(home)
    env = dict(os.environ)
    env["HERMES_HOME"] = str(home)
    env["PYTHONPATH"] = os.pathsep.join(p for p in (str(_REPO_ROOT), env.get("PYTHONPATH", "")) if p)
    env.setdefault("PYTHONIOENCODING", "utf-8")
    argv = [sys.executable, "-m", "diting.sync", "serve", "--host", host, "--port", str(int(port))]
    pid = spawn_detached(argv, env, data_dir(home) / LOG_FILE)
    deadline = time.monotonic() + wait_s
    while time.monotonic() < deadline:
        info = read_runtime(home)
        if info is not None and info.pid == pid:
            return status(home)
        time.sleep(0.2)
    out = status(home)
    out["error"] = f"同步服务未能在 {wait_s:.0f} 秒内就绪（端口 {port} 可能被占用），日志：{data_dir(home) / LOG_FILE}"
    return out


def stop(home: Path, timeout_s: float = 5.0) -> dict[str, Any]:
    info = live_runtime(home)
    if info is not None:
        terminate_process(info.pid, timeout_s)
        remove_runtime(info.pid, home)
    return status(home)


def terminate_process(pid: int, timeout_s: float = 5.0) -> None:
    import psutil
    try:
        proc = psutil.Process(pid)
        proc.terminate()
        proc.wait(timeout=timeout_s)
    except psutil.TimeoutExpired:
        proc.kill()
    except psutil.NoSuchProcess:
        pass


def status(home: Optional[Path] = None) -> dict[str, Any]:
    info = live_runtime(home)
    devices = [d.to_dict() for d in SyncStore.open(home).list_devices()]
    return {
        "running": info is not None,
        "pid": info.pid if info else None,
        "port": info.port if info else None,
        "host": info.host if info else None,
        "started_at": info.started_at if info else None,
        "urls": mobile_urls(info.port, info.host) if info else [],
        "devices": devices,
    }
