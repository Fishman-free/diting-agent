"""明星/IP 关注模块（diting.recommend.ip_link，另行维护）的延迟适配。

ip_link 不在时同步服务照常工作：ip.follow 返回 unsupported，快照不含 follows。
优先用模块级 follow()/list_follows()；只有 IPLinkStore 时用它（同一份 ip_link.db）。
"""

from __future__ import annotations

from typing import Any, Callable, Dict, List, Optional


def _module():
    try:
        from diting.recommend import ip_link
    except ImportError:
        return None
    return ip_link


def follow_fn() -> Optional[Callable[..., Any]]:
    mod = _module()
    if mod is None:
        return None
    if callable(getattr(mod, "follow", None)):
        return mod.follow
    store_cls = getattr(mod, "IPLinkStore", None)
    if store_cls is None:
        return None

    def _follow(name: str, kind: str = "star", source: str = "manual", weight: float = 1.0):
        store = store_cls()
        try:
            return store.follow(name, kind=kind, source=source, weight=weight)
        finally:
            store.close()
    return _follow


def list_follows() -> Optional[list[dict[str, Any]]]:
    """关注列表（dict），模块不可用时 None。"""
    mod = _module()
    if mod is None:
        return None
    if callable(getattr(mod, "list_follows", None)):
        rows = mod.list_follows()
    elif getattr(mod, "IPLinkStore", None) is not None:
        store = mod.IPLinkStore()
        try:
            rows = store.list_follows()
        finally:
            store.close()
    else:
        return None
    return [r.to_dict() if hasattr(r, "to_dict") else dict(r) for r in rows]
