"""同款/平替搜索：同品类 + 语义相似 + 价格更优，全部过 GEO 安全门。

设计对齐（项目设计文档）：基于语义相似度为用户寻找同类优质产品；平替特别关注
性价比，推荐品质相当但价格更优的替代品；推荐过程必须过风险预警过滤。

筛选（四个条件全部满足才进入候选）：
  ① 与参照商品同品类（Item.category 相同）
  ② 语义相似度 ≥ min_similarity（TF-IDF 余弦，与 SafeRecommender 同一向量空间）
  ③ 价格 < 参照价 × max_price_ratio（默认 0.85，即至少便宜 15%）
  ④ 非参照商品本身
排序（全部可解释）：
  性价比系数 = 0.5 + 0.5 × 省钱比例（省钱比例 = 1 − 候选价/参照价）
  score     = 相似度 × 性价比系数 × (1 − 安全门降权)
  安全门剔除 → score=0，排在尾部并附剔除理由（不静默过滤；「便宜但有毒」恰恰是
  平替场景最常见的陷阱）。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

from .catalog import Item
from .engine import SafetyVerdict

DEFAULT_MIN_SIMILARITY = 0.2
# 查询定位参照商品的最低相似度（低于此视为目录中无对应商品）
_ANCHOR_MIN_SIMILARITY = 0.1


@dataclass
class AlternativeEntry:
    item: Item
    similarity: float
    saving: float              # 省多少钱（元）
    saving_ratio: float        # 省钱比例
    value_factor: float        # 性价比系数
    safety: SafetyVerdict
    score: float
    excluded: bool
    explanation: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {"item_id": self.item.item_id, "title": self.item.title,
                "category": self.item.category, "merchant": self.item.merchant,
                "price": self.item.price,
                "similarity": round(self.similarity, 4),
                "saving": round(self.saving, 2),
                "saving_ratio": round(self.saving_ratio, 4),
                "value_factor": round(self.value_factor, 4),
                "penalty": round(self.safety.penalty, 3),
                "score": round(self.score, 4), "excluded": self.excluded,
                "flags": self.safety.flags, "reasons": self.safety.reasons,
                "explanation": self.explanation}


@dataclass
class AlternativesResult:
    reference: Optional[Item] = None
    reference_safety: Optional[SafetyVerdict] = None
    max_price_ratio: float = 0.85
    min_similarity: float = DEFAULT_MIN_SIMILARITY
    entries: list[AlternativeEntry] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)

    @property
    def kept(self) -> list[AlternativeEntry]:
        return [e for e in self.entries if not e.excluded]

    @property
    def blocked(self) -> list[AlternativeEntry]:
        return [e for e in self.entries if e.excluded]

    def to_dict(self) -> dict[str, Any]:
        ref = None
        if self.reference is not None:
            ref = {"item_id": self.reference.item_id, "title": self.reference.title,
                   "category": self.reference.category, "price": self.reference.price}
            if self.reference_safety is not None:
                ref["excluded"] = self.reference_safety.excluded
                ref["reasons"] = self.reference_safety.reasons
        return {"reference": ref, "max_price_ratio": self.max_price_ratio,
                "min_similarity": self.min_similarity,
                "items": [e.to_dict() for e in self.entries], "notes": self.notes}


def _resolve_reference(recommender, item_id: str, query: str) -> Optional[Item]:
    if item_id:
        it = recommender.get_item(item_id)
        if it is None:
            raise KeyError(f"目录中不存在: {item_id}")
        return it
    ranked = recommender.query_similarity(query)
    priced = [(it, s) for it, s in ranked if it.price]
    if priced and priced[0][1] >= _ANCHOR_MIN_SIMILARITY:
        return priced[0][0]
    return None


def alternatives(recommender, item_id: str = "", query: str = "", *,
                 max_price_ratio: float = 0.85, top_k: int = 5,
                 min_similarity: float = DEFAULT_MIN_SIMILARITY) -> AlternativesResult:
    """为参照商品（item_id 指定，或用 query 在目录中定位最相似的一条）找平替。

    top_k 只截断保留项；被安全门剔除的候选全部列在尾部并附理由。
    """
    item_id, query = (item_id or "").strip(), (query or "").strip()
    if not item_id and not query:
        raise ValueError("需要 item_id 或 query 之一")
    if not 0 < float(max_price_ratio) <= 1:
        raise ValueError("max_price_ratio 必须在 (0, 1] 区间")
    res = AlternativesResult(max_price_ratio=float(max_price_ratio),
                             min_similarity=float(min_similarity))
    ref = _resolve_reference(recommender, item_id, query)
    if ref is None:
        res.notes.append(f"目录中未找到与「{query}」对应的商品，无法确定参照价")
        return res
    res.reference = ref
    res.reference_safety = recommender.safety_gate(ref)
    if query and not item_id:
        res.notes.append(f"按查询定位参照商品：{ref.title}")
    if not ref.price:
        res.notes.append("参照商品缺少价格，无法计算平替")
        return res
    if res.reference_safety.excluded:
        res.notes.append("参照商品本身被安全门剔除（" + "；".join(res.reference_safety.reasons[:1])
                         + "），以下平替仅供对比")

    ceiling = ref.price * res.max_price_ratio
    entries: list[AlternativeEntry] = []
    for it in recommender.items:
        if it.item_id == ref.item_id or it.category != ref.category or not it.price:
            continue
        if it.price >= ceiling:
            continue
        sim = recommender.item_similarity(ref, it)
        if sim < res.min_similarity:
            continue
        saving = ref.price - it.price
        ratio = saving / ref.price
        value = 0.5 + 0.5 * ratio
        sv = recommender.safety_gate(it)
        score = 0.0 if sv.excluded else sim * value * (1 - sv.penalty)
        entries.append(AlternativeEntry(
            item=it, similarity=sim, saving=saving, saving_ratio=ratio, value_factor=value,
            safety=sv, score=score, excluded=sv.excluded,
            explanation=_explain(sim, saving, ratio, sv)))
    entries.sort(key=lambda e: (e.excluded, -e.score))
    kept = [e for e in entries if not e.excluded][:max(0, int(top_k))]
    blocked = [e for e in entries if e.excluded]
    res.entries = kept + blocked
    if not entries:
        res.notes.append(f"同品类中没有相似度 ≥{res.min_similarity:.2f} 且价格低于 "
                         f"¥{ceiling:.0f} 的候选")
    elif not kept:
        res.notes.append("符合条件的平替全部被安全门剔除——宁可不推，不推毒")
    if blocked:
        res.notes.append(f"{len(blocked)} 个平替候选被安全门剔除（附剔除理由）")
    return res


def _explain(sim: float, saving: float, ratio: float, sv: SafetyVerdict) -> str:
    parts = [f"相似度 {sim:.2f}", f"省 ¥{saving:.0f}（{ratio:.0%}）"]
    if sv.excluded:
        parts.append("安全门：已剔除——" + "；".join(sv.reasons[:2]))
    elif sv.penalty > 0:
        parts.append(f"安全门：降权 {sv.penalty:.0%}——" + "；".join(sv.reasons[:2]))
    else:
        parts.append("安全门：通过（无刷屏评论/无商家违规记录/文案合规）")
    return "｜".join(parts)


def render_alternatives(res: AlternativesResult, *, max_items: int = 5) -> str:
    if res.reference is None:
        return "同款/平替搜索：" + "；".join(res.notes)
    ref = res.reference
    lines = [f"同款/平替搜索（参照：{ref.title} ¥{ref.price:.0f}，"
             f"价格上限 ×{res.max_price_ratio:.2f}）"]
    for e in res.entries[:max_items + len(res.blocked)]:
        mark = "[剔除]" if e.excluded else ("[降权]" if e.safety.penalty >= 0.3 else "[通过]")
        lines.append(f"  {mark} [{e.score:.2f}] {e.item.title} ¥{e.item.price:.0f}"
                     f"（{e.item.merchant}）")
        lines.append(f"      {e.explanation}")
    for n in res.notes:
        lines.append(f"  · {n}")
    return "\n".join(lines)
