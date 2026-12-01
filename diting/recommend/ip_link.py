"""明星/IP 联动推荐：关注列表 + 「明星/IP → 商品」关联挖掘 + 安全门。

设计对齐（项目设计文档）：
- 基于关联规则识别用户喜爱的明星、IP 与商品之间的关联；用户关注的明星有代言、
  或关注的 IP 有联名产品时主动推送；
- 关注来源可来自其他平台（B站、小红书、抖音等）——本模块只存「名字 + 来源标记」，
  不抓取任何平台数据，来源由用户手动登记或经授权的上游导入时写入。

关联建立（三条通路，强度递减，全部可解释）：
  ① Item.meta["endorsements"] 精确命中明星名  → 关系「代言」
  ② Item.meta["collabs"]      精确命中 IP 名    → 关系「联名」
  ③ 标题/标签文本提及名字                        → 关系「文本提及」（弱关联）

安全红线：
- 每个联动候选先过 SafeRecommender.safety_gate；被剔除的照样带理由列出，不静默过滤。
  明星代言不是安全背书——代言款同样可能刷单、违规宣传。
- 关注数据只影响推荐排序与呈现，永不进入 screen_content 的风险判定分数（D-08）。
"""

from __future__ import annotations

import re
import sqlite3
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

from .catalog import Item
from .engine import SafetyVerdict, _default_db

_DDL = """
CREATE TABLE IF NOT EXISTS ip_follows (
    user_id    TEXT NOT NULL,
    name       TEXT NOT NULL,
    kind       TEXT NOT NULL,              -- star|ip
    source     TEXT NOT NULL DEFAULT 'manual',
    weight     REAL NOT NULL DEFAULT 1.0,
    created_at REAL,
    updated_at REAL,
    PRIMARY KEY (user_id, name, kind)
);
"""

VALID_KINDS = ("star", "ip")
KIND_LABEL = {"star": "明星", "ip": "IP"}
# 已知来源的中文标签；其它来源标识（小写字母/数字/下划线）同样接受，原样显示
SOURCE_LABEL = {"manual": "手动登记", "bilibili": "B站", "xiaohongshu": "小红书",
                "douyin": "抖音", "weibo": "微博"}
_SOURCE_RE = re.compile(r"^[a-z0-9_]{1,32}$")

# 关联强度：结构化字段（代言/联名）是商家明示关系，文本提及可能只是蹭名字
_RELATION_STRENGTH = {"代言": 1.0, "联名": 1.0, "文本提及": 0.6}


def default_db() -> Path:
    """与 recommend.db 同目录（同款 DITING_HOME > HERMES_HOME > 仓库 knowledge 规则）。"""
    return _default_db().parent / "ip_link.db"


@dataclass(frozen=True)
class Follow:
    name: str
    kind: str
    source: str = "manual"
    weight: float = 1.0
    created_at: float = 0.0
    updated_at: float = 0.0

    def to_dict(self) -> dict[str, Any]:
        return {"name": self.name, "kind": self.kind, "kind_label": KIND_LABEL[self.kind],
                "source": self.source,
                "source_label": SOURCE_LABEL.get(self.source, self.source),
                "weight": round(self.weight, 3),
                "created_at": self.created_at, "updated_at": self.updated_at}


class IPLinkStore:
    """用户关注的明星/IP 列表（SQLite，一个实例一个连接）。"""

    def __init__(self, db_path: Optional[str] = None, user_id: str = "default"):
        self.db_path = Path(db_path) if db_path else default_db()
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.user_id = user_id
        self.conn = sqlite3.connect(str(self.db_path))
        self.conn.row_factory = sqlite3.Row
        self.conn.executescript(_DDL)
        self.conn.commit()

    def follow(self, name: str, kind: str = "star", source: str = "manual",
               weight: float = 1.0) -> Follow:
        """登记/更新关注（同名同类型幂等覆盖来源与权重）。weight 截断到 [0.05, 1]。"""
        name = (name or "").strip()
        if not name:
            raise ValueError("关注对象名称不能为空")
        if kind not in VALID_KINDS:
            raise ValueError(f"未知关注类型: {kind}（可选 {VALID_KINDS}）")
        source = (source or "manual").strip().lower()
        if not _SOURCE_RE.match(source):
            raise ValueError(f"来源标识不合法: {source}（如 manual/bilibili/xiaohongshu/douyin）")
        weight = max(0.05, min(1.0, float(weight)))
        now = time.time()
        self.conn.execute(
            "INSERT INTO ip_follows(user_id,name,kind,source,weight,created_at,updated_at) "
            "VALUES(?,?,?,?,?,?,?) ON CONFLICT(user_id,name,kind) DO UPDATE SET "
            "source=excluded.source, weight=excluded.weight, updated_at=excluded.updated_at",
            (self.user_id, name, kind, source, weight, now, now))
        self.conn.commit()
        return self._get(name, kind)

    def unfollow(self, name: str, kind: Optional[str] = None) -> int:
        """取消关注；kind 为空时同名的明星与 IP 一并取消。返回删除条数。"""
        sql, args = "DELETE FROM ip_follows WHERE user_id=? AND name=?", [self.user_id,
                                                                       (name or "").strip()]
        if kind:
            sql += " AND kind=?"
            args.append(kind)
        cur = self.conn.execute(sql, args)
        self.conn.commit()
        return cur.rowcount

    def list_follows(self, kind: Optional[str] = None) -> list[Follow]:
        sql, args = "SELECT * FROM ip_follows WHERE user_id=?", [self.user_id]
        if kind:
            sql += " AND kind=?"
            args.append(kind)
        sql += " ORDER BY weight DESC, updated_at DESC"
        return [_row_to_follow(r) for r in self.conn.execute(sql, args)]

    def _get(self, name: str, kind: str) -> Follow:
        row = self.conn.execute(
            "SELECT * FROM ip_follows WHERE user_id=? AND name=? AND kind=?",
            (self.user_id, name, kind)).fetchone()
        return _row_to_follow(row)

    def close(self) -> None:
        self.conn.close()


def _row_to_follow(r: sqlite3.Row) -> Follow:
    return Follow(name=r["name"], kind=r["kind"], source=r["source"],
                  weight=float(r["weight"]), created_at=r["created_at"],
                  updated_at=r["updated_at"])


# ---------------- 关联挖掘 ----------------

def _meta_names(item: Item, key: str) -> list[str]:
    raw = item.meta.get(key) or []
    if isinstance(raw, str):
        raw = [raw]
    return [str(x).strip() for x in raw if str(x).strip()]


def find_links(item: Item, follows: Sequence[Follow]) -> list[dict[str, Any]]:
    """单个条目与关注列表的关联：[{name, kind, relation, via, strength}]。

    明星优先查 endorsements、IP 优先查 collabs；结构化字段都未命中才退到文本提及。
    """
    endorse = set(_meta_names(item, "endorsements"))
    collabs = set(_meta_names(item, "collabs"))
    text = f"{item.title} {' '.join(item.tags)}"
    links: list[dict[str, Any]] = []
    for f in follows:
        if f.name in endorse:
            relation, via = "代言", "meta.endorsements"
        elif f.name in collabs:
            relation, via = "联名", "meta.collabs"
        elif f.name in text:
            relation, via = "文本提及", "title/tags"
        else:
            continue
        links.append({"name": f.name, "kind": f.kind, "relation": relation, "via": via,
                      "strength": round(_RELATION_STRENGTH[relation] * f.weight, 3)})
    return links


def linked_interest_keys(recommender, name: str) -> list[str]:
    """与某个名字有关联的目录条目对应的画像兴趣键（follow 时用于画像联动）。"""
    probe = [Follow(name=name, kind="star"), Follow(name=name, kind="ip")]
    keys = {it.interest_key for it in recommender.items
            if it.interest_key and find_links(it, probe)}
    return sorted(keys)


@dataclass
class LinkedEntry:
    item: Item
    links: list[dict[str, Any]]
    link_score: float
    safety: SafetyVerdict
    final_score: float
    excluded: bool
    explanation: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {"item_id": self.item.item_id, "title": self.item.title,
                "category": self.item.category, "merchant": self.item.merchant,
                "price": self.item.price, "links": self.links,
                "link_score": round(self.link_score, 4),
                "penalty": round(self.safety.penalty, 3),
                "final_score": round(self.final_score, 4),
                "excluded": self.excluded, "flags": self.safety.flags,
                "reasons": self.safety.reasons, "explanation": self.explanation}


@dataclass
class LinkedResult:
    follows: list[Follow] = field(default_factory=list)
    entries: list[LinkedEntry] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)

    @property
    def kept(self) -> list[LinkedEntry]:
        return [e for e in self.entries if not e.excluded]

    @property
    def blocked(self) -> list[LinkedEntry]:
        return [e for e in self.entries if e.excluded]

    def to_dict(self) -> dict[str, Any]:
        return {"follows": [f.to_dict() for f in self.follows],
                "items": [e.to_dict() for e in self.entries], "notes": self.notes}


def linked_recommendations(recommender, top_k: int = 5, *,
                           follows: Optional[Sequence[Follow]] = None,
                           store: Optional[IPLinkStore] = None) -> LinkedResult:
    """联动候选：关注的明星代言 / IP 联名商品，全部先过安全门。

    follows 显式给出时直接使用；否则读 store（缺省打开与 recommend.db 同目录的 ip_link.db）。
    排序 = 关联强度（取最强一条关联，多条关联小幅加成）× (1 − 安全门降权)；
    剔除项 final=0，排在尾部并附剔除理由。top_k 只截断保留项，剔除项全部列出。
    """
    if follows is None:
        own = store is None
        st = store or IPLinkStore(str(Path(recommender.db_path).parent / "ip_link.db"),
                                  user_id=recommender.user_id)
        follows = st.list_follows()
        if own:
            st.close()
    result = LinkedResult(follows=list(follows))
    if not follows:
        result.notes.append("尚未登记关注的明星/IP（diting_ip_follow action=follow 可登记）")
        return result

    entries: list[LinkedEntry] = []
    for it in recommender.items:
        links = find_links(it, follows)
        if not links:
            continue
        strengths = sorted((l["strength"] for l in links), reverse=True)
        link_score = min(1.0, strengths[0] + 0.1 * sum(strengths[1:]))
        sv = recommender.safety_gate(it)
        final = 0.0 if sv.excluded else link_score * (1 - sv.penalty)
        entries.append(LinkedEntry(item=it, links=links, link_score=link_score, safety=sv,
                                   final_score=final, excluded=sv.excluded,
                                   explanation=_explain(links, sv)))
    entries.sort(key=lambda e: (e.excluded, -e.final_score))
    kept = [e for e in entries if not e.excluded][:max(0, int(top_k))]
    blocked = [e for e in entries if e.excluded]
    result.entries = kept + blocked
    if not entries:
        result.notes.append("目录中暂无与关注对象相关的代言/联名商品")
    if blocked:
        result.notes.append(f"{len(blocked)} 个联动候选被安全门剔除（代言/联名不构成安全背书，"
                            "剔除理由见各条 reasons）")
    return result


def _explain(links: list[dict[str, Any]], sv: SafetyVerdict) -> str:
    rel = "；".join(f"{KIND_LABEL[l['kind']]}「{l['name']}」{l['relation']}"
                   f"（{l['via']}，强度 {l['strength']:.2f}）" for l in links)
    if sv.excluded:
        gate = "已剔除：" + "；".join(sv.reasons[:2])
    elif sv.penalty > 0:
        gate = f"降权 {sv.penalty:.0%}：" + "；".join(sv.reasons[:2])
    else:
        gate = "安全检查通过（无刷屏评论/无商家违规记录/文案合规）"
    return f"{rel}｜{gate}"


def render_linked(res: LinkedResult, *, max_items: int = 5) -> str:
    names = "、".join(f"{f.name}（{KIND_LABEL[f.kind]}）" for f in res.follows) or "（无）"
    lines = [f"明星/IP 联动推荐（关注：{names}）"]
    for e in res.entries[:max_items + len(res.blocked)]:
        mark = "[剔除]" if e.excluded else ("[降权]" if e.safety.penalty >= 0.3 else "[通过]")
        price = f" ¥{e.item.price:.0f}" if e.item.price else ""
        lines.append(f"  {mark} [{e.final_score:.2f}] {e.item.title}{price}（{e.item.merchant}）")
        lines.append(f"      {e.explanation}")
    for n in res.notes:
        lines.append(f"  · {n}")
    return "\n".join(lines)
