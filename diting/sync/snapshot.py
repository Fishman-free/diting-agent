"""手机拉取的快照：画像 + 长程记忆 + 谛听扩展画像，etag 由内容算出。

etag 只取内容（不含 revision/时间戳）：桌面端直接改 USER.md、对话里 Agent 写记忆、
浏览扫描更新兴趣——任何绕过同步服务的改动同样会让 etag 变化，手机据此刷新。
"""

from __future__ import annotations

import hashlib
import json
from typing import Any, Callable, Dict

from .follows import list_follows

PROFILE_LABELS = {"risk_aversion": "风险规避", "price_sensitivity": "价格敏感",
                  "brand_orientation": "品牌导向", "evidence_appetite": "证据偏好"}


def content_etag(content: dict[str, Any]) -> str:
    blob = json.dumps(content, ensure_ascii=False, sort_keys=True, separators=(",", ":"), default=str)
    return 'W/"' + hashlib.sha256(blob.encode("utf-8")).hexdigest()[:32] + '"'


def _diting_part(state) -> dict[str, Any]:
    snap = state.memory.get_profile()
    active = state.longtask.list_tasks("active", limit=20)
    return {
        "profile": {"state": {k: round(v, 4) for k, v in snap.state.items()},
                    "confidence": {k: round(v, 4) for k, v in snap.confidence.items()},
                    "labels": PROFILE_LABELS},
        "interests": {k: round(v, 4) for k, v in (state.watcher_state.interests() or {}).items()},
        "consent": {s: bool(r.granted) for s, r in state.consent.all_status().items()},
        "longtask": {"active": [{"task_id": t.task_id, "title": t.title,
                                 "open_steps": list(t.open_steps)} for t in active],
                     "active_count": len(active)},
    }


def build_snapshot(state_provider: Callable[[], Any], revision: int) -> dict[str, Any]:
    from plugins.diting_guard.profile_memory import memory_data

    content: dict[str, Any] = {"user": memory_data("user"), "memory": memory_data("memory")}
    try:
        content.update(_diting_part(state_provider()))
    except Exception as exc:
        content["diting_error"] = str(exc)[:300]
    follows = list_follows()
    content["follows"] = follows
    content["features"] = {"ip_follow": follows is not None}
    return {"revision": revision, "etag": content_etag(content), **content}
