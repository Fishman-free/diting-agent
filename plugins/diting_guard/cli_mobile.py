"""`hermes diting mobile …`：手机端同步服务的 CLI 接线。

子命令与 `python -m diting.sync` 完全一致（serve/start/stop/pair/devices/revoke/status），
handler 复用 diting.sync.__main__，这里只负责挂到 `hermes diting` 子命令树上。
"""

from __future__ import annotations

import argparse


def register_mobile_cli(subs) -> argparse.ArgumentParser:
    """在 `hermes diting` 的 subparsers 上挂 `mobile` 子树。"""
    from diting.sync.__main__ import add_subcommands

    p = subs.add_parser("mobile", help="手机端与画像同步（局域网 PWA）")
    p.description = ("手机端与画像同步：在局域网启动同步服务，手机浏览器打开后可安装到主屏；"
                     "配对码一次性、10 分钟过期，设备凭证可随时吊销。")
    p.epilog = ("示例：\n"
                "  hermes diting mobile start            后台启动同步服务（默认端口 8765）\n"
                "  hermes diting mobile pair             生成配对码与手机访问地址\n"
                "  hermes diting mobile devices          查看已配对设备\n"
                "  hermes diting mobile revoke dev-xxxx  吊销设备\n"
                "  hermes diting mobile stop             停止服务")
    p.formatter_class = argparse.RawDescriptionHelpFormatter
    add_subcommands(p, "mobile_action")
    p.set_defaults(_mobile_parser=p)
    return p


def mobile_command(args: argparse.Namespace) -> int:
    from diting.sync.__main__ import dispatch

    return dispatch(getattr(args, "mobile_action", None), args, args._mobile_parser)
