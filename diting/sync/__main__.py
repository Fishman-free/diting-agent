"""python -m diting.sync <子命令>：手机同步服务的命令行入口。

  serve  [--host 0.0.0.0] [--port 8765]   前台运行同步服务
  start  [--port 8765]                    后台（分离进程）启动
  stop                                    停止后台服务
  pair   [--port N]                       生成一次性配对码并打印手机访问地址
  devices                                 已配对设备
  revoke <device_id>                      吊销设备
  status                                  服务与设备状态

`hermes diting mobile …` 复用同一批 handler（plugins/diting_guard/cli_mobile.py）。
"""

from __future__ import annotations

import argparse
import sys
import time
from datetime import datetime
from typing import Any, Callable, Dict, List, Optional

from . import runtime
from .store import SyncStore

DEFAULT_PORT = runtime.DEFAULT_PORT


def _home():
    from hermes_constants import get_hermes_home
    return get_hermes_home()


def _fmt_ts(ts: Optional[float]) -> str:
    return datetime.fromtimestamp(ts).strftime("%Y-%m-%d %H:%M") if ts else "—"


def cmd_serve(args: argparse.Namespace) -> int:
    import logging
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    from .server import serve
    port = args.port
    print(f"谛听手机同步服务：{', '.join(runtime.mobile_urls(port, args.host))}（Ctrl+C 停止）", flush=True)
    return serve(args.host, port, home=_home())


def cmd_start(args: argparse.Namespace) -> int:
    st = runtime.start(_home(), port=args.port)
    _print_status(st)
    return 0 if st["running"] else 1


def cmd_stop(_args: argparse.Namespace) -> int:
    _print_status(runtime.stop(_home()))
    return 0


def cmd_pair(args: argparse.Namespace) -> int:
    home = _home()
    info = runtime.live_runtime(home)
    port = info.port if info else args.port
    pc = SyncStore.open(home).create_pair_code()
    mins = max(1, round((pc.expires_at - time.time()) / 60))
    print(f"配对码：{pc.code}（{mins} 分钟内有效，仅可使用一次）")
    print(f"手机浏览器打开：{runtime.pair_url(port, pc.code, info.host if info else '0.0.0.0')}")
    if info is None:
        print(f"提示：同步服务尚未运行，先执行 python -m diting.sync start --port {port}")
    return 0


def cmd_devices(_args: argparse.Namespace) -> int:
    devices = SyncStore.open(_home()).list_devices()
    if not devices:
        print("尚无已配对设备")
        return 0
    for d in devices:
        print(f"{d.device_id}  {d.name}  配对于 {_fmt_ts(d.paired_at)}  最近同步 {_fmt_ts(d.last_seen)}")
    return 0


def cmd_revoke(args: argparse.Namespace) -> int:
    ok = SyncStore.open(_home()).revoke(args.device_id)
    print(f"已吊销 {args.device_id}" if ok else f"未找到在用设备 {args.device_id}")
    return 0 if ok else 1


def _print_status(st: dict[str, Any]) -> None:
    if st["running"]:
        print(f"同步服务运行中：pid {st['pid']}，端口 {st['port']}")
        for u in st["urls"]:
            print(f"  手机访问：{u}")
    else:
        print("同步服务未运行")
    if st.get("error"):
        print(st["error"])
    print(f"已配对设备：{len(st['devices'])} 台")
    for d in st["devices"]:
        print(f"  {d['device_id']}  {d['name']}  最近同步 {_fmt_ts(d['last_seen'])}")


def cmd_status(_args: argparse.Namespace) -> int:
    _print_status(runtime.status(_home()))
    return 0


COMMANDS: dict[str, Callable[[argparse.Namespace], int]] = {
    "serve": cmd_serve, "start": cmd_start, "stop": cmd_stop, "pair": cmd_pair,
    "devices": cmd_devices, "revoke": cmd_revoke, "status": cmd_status,
}

_HELP = {"serve": "前台运行同步服务", "start": "后台启动同步服务", "stop": "停止后台服务",
         "pair": "生成一次性配对码", "devices": "已配对设备", "revoke": "吊销设备",
         "status": "服务与设备状态"}


def add_subcommands(parser: argparse.ArgumentParser, dest: str) -> None:
    subs = parser.add_subparsers(dest=dest)
    p = {name: subs.add_parser(name, help=h) for name, h in _HELP.items()}
    p["serve"].add_argument("--host", default="0.0.0.0", help="监听地址（默认 0.0.0.0，局域网可达）")
    for name in ("serve", "start", "pair"):
        p[name].add_argument("--port", type=int, default=DEFAULT_PORT, help=f"端口（默认 {DEFAULT_PORT}）")
    p["revoke"].add_argument("device_id")


def dispatch(sub: Optional[str], args: argparse.Namespace, parser: argparse.ArgumentParser) -> int:
    handler = COMMANDS.get(sub or "")
    if handler is None:
        parser.print_help()
        return 2
    return handler(args)


def main(argv: Optional[list[str]] = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass
    parser = argparse.ArgumentParser(prog="python -m diting.sync", description="谛听手机端与画像同步")
    add_subcommands(parser, "cmd")
    args = parser.parse_args(argv)
    return dispatch(args.cmd, args, parser)


if __name__ == "__main__":
    sys.exit(main())
