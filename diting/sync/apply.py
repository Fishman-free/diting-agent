"""操作日志的应用层：kind → handler 表驱动分发，op_id 幂等，成功即递增修订号。

一条 op = {op_id, kind, payload, ts}。结果统一形状：
  {op_id, kind, ok, result, error, replayed}
  - ok=True：result 为 handler 返回的 dict
  - ok=False：error = {code, message[, retryable]}
确定性结局（成功、参数错误、未知 kind、不支持）落库，同 op_id 重放返回首次结果；
内部异常（retryable=True）不落库，客户端留在队列里下次重放。

红线 D-08：本模块写入的画像/兴趣/关注只喂推荐与呈现，甄别调用不读取任何
画像数据参与打分（share.screen 走 GeoGuardPlugin.screen_content，画像只决定渲染详略）。
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from typing import Any, Callable, Dict, List, Optional, Tuple
from urllib.parse import urlparse

from .follows import follow_fn
from .store import SyncStore

logger = logging.getLogger(__name__)

MEMORY_TARGETS = ("user", "memory")
INTERACTION_KINDS = ("view", "like", "buy", "dismiss")
_INTEREST_KEY_RE = re.compile(r"^[a-z0-9_]{1,32}$")
_MAX_TEXT = 8000


class OpError(Exception):
    """确定性失败（参数错误/不支持），会被记录供幂等重放。"""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


@dataclass(frozen=True)
class Op:
    op_id: str
    kind: str
    payload: dict[str, Any]
    ts: Optional[float] = None


StateProvider = Callable[[], Any]
Handler = Callable[[StateProvider, dict[str, Any]], dict[str, Any]]


# ── payload 取值小工具 ────────────────────────────────────────────

def _text(payload: dict[str, Any], key: str, *, required: bool = True, limit: int = _MAX_TEXT) -> str:
    value = payload.get(key)
    value = "" if value is None else str(value).strip()
    if required and not value:
        raise OpError("invalid_payload", f"缺少字段 {key}")
    if len(value) > limit:
        raise OpError("invalid_payload", f"字段 {key} 超长（上限 {limit} 字符）")
    return value


def _unit(payload: dict[str, Any], key: str) -> float:
    try:
        value = float(payload.get(key))
    except (TypeError, ValueError):
        raise OpError("invalid_payload", f"字段 {key} 必须是 0~1 的数字") from None
    if not 0.0 <= value <= 1.0:
        raise OpError("invalid_payload", f"字段 {key} 必须在 0~1 之间")
    return value


def _choice(payload: dict[str, Any], key: str, choices: tuple[str, ...], default: str = "") -> str:
    value = str(payload.get(key) or default).strip().lower()
    if value not in choices:
        raise OpError("invalid_payload", f"字段 {key} 必须是 {'/'.join(choices)} 之一")
    return value


# ── handlers ─────────────────────────────────────────────────────

def _memory_handler(action: str) -> Handler:
    def handle(_state: StateProvider, payload: dict[str, Any]) -> dict[str, Any]:
        from plugins.diting_guard.profile_memory import memory_edit
        target = _choice(payload, "target", MEMORY_TARGETS, default="user")
        content = _text(payload, "content", required=action in ("add", "replace"))
        old_text = _text(payload, "old_text", required=action in ("remove", "replace", "patch"))
        new_text = _text(payload, "new_text", required=action == "patch")
        res = memory_edit(target, action, content=content, old_text=old_text, new_text=new_text)
        if not res.get("success"):
            raise OpError("memory_rejected", str(res.get("error") or res.get("message") or "修改被拒绝"))
        return {"target": target, "action": action, "message": res.get("message", ""),
                "entry_count": res.get("entry_count"), "usage": res.get("usage")}
    return handle


def _profile_set(state: StateProvider, payload: dict[str, Any]) -> dict[str, Any]:
    from diting.geo_guard.memory import PROFILE_KEYS
    key = _choice(payload, "key", PROFILE_KEYS)
    value = _unit(payload, "value")
    state().memory.set_profile(key, value, confidence=1.0)
    return {"key": key, "value": value, "confidence": 1.0}


def _interest_signal(state: StateProvider, payload: dict[str, Any]) -> dict[str, Any]:
    category = _text(payload, "category", limit=32).lower()
    if not _INTEREST_KEY_RE.match(category):
        raise OpError("invalid_payload", "category 只允许小写字母/数字/下划线（如 skincare、digital）")
    weight = _unit(payload, "weight")
    value = state().watcher_state.bump_interest(category, weight)
    return {"category": category, "value": round(value, 4)}


def _interaction(state: StateProvider, payload: dict[str, Any]) -> dict[str, Any]:
    item_id = _text(payload, "item_id", limit=128)
    kind = _choice(payload, "kind", INTERACTION_KINDS)
    try:
        state().recommender.record_interaction(item_id, kind)
    except (KeyError, ValueError) as exc:
        raise OpError("invalid_payload", str(exc).strip("'\"")) from None
    return {"item_id": item_id, "kind": kind}


def _share_text(payload: dict[str, Any]) -> tuple[str, str, str]:
    title = _text(payload, "title", required=False, limit=500)
    body = _text(payload, "text", required=False)
    url = _text(payload, "url", required=False, limit=2000)
    if not url:  # 安卓分享常把链接塞进 text
        m = re.search(r"https?://\S+", body)
        url = m.group(0) if m else ""
    text = "\n".join(p for p in (title, body if body != url else "", url) if p)
    if not text:
        raise OpError("invalid_payload", "需要 text 或 url（可附 title）")
    return text, url, title


def _share_screen(state: StateProvider, payload: dict[str, Any]) -> dict[str, Any]:
    from diting.watcher.profile_feed import INTEREST_KEYWORDS
    text, url, title = _share_text(payload)
    domain = (urlparse(url).hostname or "") if url else ""
    st = state()
    out = st.core.dispatch("screen_content", {"text": text, "subject": title[:60],
                                              "source_meta": {"url": url, "domain": domain}})
    if "error" in out:
        raise OpError("screen_failed", str(out["error"].get("message", out["error"])))
    report = out["report"]
    level = report["level"]
    result: dict[str, Any] = {
        "report_id": report["report_id"], "level": level, "score": round(report["score"], 4),
        "reasons": [e["label"] for e in report.get("evidence", [])[:5]],
        "notes": list(report.get("notes", []))[:5], "rendered": out.get("rendered", ""),
        "url": url, "domain": domain, "interests": {}, "trust": None,
    }
    # 与 watcher 同口径写画像：品类兴趣 → WatcherState；中/高风险域名 → 降实体信任
    for cat, words in INTEREST_KEYWORDS.items():
        hits = sum(1 for w in words if w in text)
        if hits:
            result["interests"][cat] = round(st.watcher_state.bump_interest(cat, min(1.0, hits / 5.0)), 4)
    if domain and level in ("medium", "high"):
        delta = -0.30 if level == "high" else -0.15
        result["trust"] = {"entity": domain,
                           "trust": round(st.memory.set_entity_trust(domain, "domain", delta), 4)}
    return result


def _ip_follow(_state: StateProvider, payload: dict[str, Any]) -> dict[str, Any]:
    follow = follow_fn()
    if follow is None:
        raise OpError("unsupported", "明星/IP 关注模块尚未安装")
    name = _text(payload, "name", limit=64)
    kind = str(payload.get("kind") or "star").strip().lower()
    source = str(payload.get("source") or "manual").strip().lower()
    try:
        res = follow(name, kind=kind, source=source, weight=float(payload.get("weight", 1.0)))
    except (TypeError, ValueError) as exc:
        raise OpError("invalid_payload", str(exc)) from None
    return res.to_dict() if hasattr(res, "to_dict") else {"name": name, "kind": kind, "source": source}


HANDLERS: dict[str, Handler] = {
    "memory.add": _memory_handler("add"),
    "memory.remove": _memory_handler("remove"),
    "memory.replace": _memory_handler("replace"),
    "memory.patch": _memory_handler("patch"),
    "profile.set": _profile_set,
    "interest.signal": _interest_signal,
    "interaction": _interaction,
    "share.screen": _share_screen,
    "ip.follow": _ip_follow,
}


def _envelope(op: Op, *, ok: bool, result: Optional[dict[str, Any]] = None,
              error: Optional[dict[str, Any]] = None) -> dict[str, Any]:
    return {"op_id": op.op_id, "kind": op.kind, "ok": ok, "result": result, "error": error,
            "replayed": False}


class Applier:
    """把一批 op 应用到本机数据；调用方保证在单一工作线程里执行（SQLite 线程亲和）。"""

    def __init__(self, store: SyncStore, state: StateProvider,
                 handlers: Optional[dict[str, Handler]] = None):
        self.store = store
        self.state = state
        self.handlers = HANDLERS if handlers is None else handlers

    def apply_one(self, device_id: str, op: Op) -> dict[str, Any]:
        prior = self.store.get_op_result(op.op_id)
        if prior is not None:
            return {**prior, "replayed": True}
        handler = self.handlers.get(op.kind)
        if handler is None:
            env = _envelope(op, ok=False, error={"code": "unknown_kind",
                                                 "message": f"未知操作类型 {op.kind}"})
        else:
            try:
                env = _envelope(op, ok=True, result=handler(self.state, op.payload))
            except OpError as exc:
                env = _envelope(op, ok=False, error={"code": exc.code, "message": exc.message})
            except Exception as exc:
                logger.exception("sync op %s (%s) failed", op.op_id, op.kind)
                return _envelope(op, ok=False, error={"code": "internal", "message": str(exc)[:300],
                                                      "retryable": True})
        self.store.record_op(op_id=op.op_id, device_id=device_id, kind=op.kind, payload=op.payload,
                             client_ts=op.ts, result=env, bump=env["ok"])
        return env

    def apply_batch(self, device_id: str, ops: list[Op]) -> list[dict[str, Any]]:
        return [self.apply_one(device_id, op) for op in ops]
