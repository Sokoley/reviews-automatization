"""Пороги смыслового сходства (гибрид semantic + lexical)."""

from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Protocol

# Пороги для гибридной метрики (semantic + lexical overlap)
SKU_KNOWN_THRESHOLD = float(os.getenv("MATCH_SKU_THRESHOLD", "0.68"))
PRODUCT_KNOWN_THRESHOLD = float(os.getenv("MATCH_PRODUCT_THRESHOLD", "0.65"))
SIMILAR_PRODUCT_KNOWN_THRESHOLD = float(os.getenv("MATCH_SIMILAR_PRODUCT_THRESHOLD", "0.70"))
GENERAL_KNOWN_THRESHOLD = float(os.getenv("MATCH_GENERAL_THRESHOLD", "0.62"))
DIRECT_REUSE_THRESHOLD = float(os.getenv("MATCH_DIRECT_REUSE_THRESHOLD", "0.78"))
MIN_LEXICAL_FOR_KNOWN = float(os.getenv("MATCH_MIN_LEXICAL_KNOWN", "0.35"))
MIN_LEXICAL_FOR_DIRECT = float(os.getenv("MATCH_MIN_LEXICAL_DIRECT", "0.50"))


class ScoredExample(Protocol):
    review_score: float
    hybrid_score: float
    lexical_score: float
    sku_match: bool
    product_match: bool
    similar_product_match: bool


@dataclass(frozen=True)
class MatchAssessment:
    is_new_question: bool
    best_score: float
    sku_matched: bool
    product_matched: bool
    can_reuse_directly: bool


def _best_by_hybrid(pool: list[ScoredExample]) -> ScoredExample | None:
    if not pool:
        return None
    return max(pool, key=lambda item: item.hybrid_score)


def _is_known_match(best: ScoredExample, threshold: float) -> bool:
    return (
        best.lexical_score >= MIN_LEXICAL_FOR_KNOWN
        and best.hybrid_score >= threshold
    )


def assess_match(
    scored_examples: list[ScoredExample],
    sku_provided: bool,
    product_provided: bool,
) -> MatchAssessment:
    if not scored_examples:
        return MatchAssessment(
            is_new_question=True,
            best_score=0.0,
            sku_matched=False,
            product_matched=False,
            can_reuse_directly=False,
        )

    sku_pool = [item for item in scored_examples if item.sku_match]
    product_pool = [item for item in scored_examples if item.product_match]
    similar_pool = [item for item in scored_examples if item.similar_product_match]

    best: ScoredExample | None = None
    is_known = False

    if sku_provided and sku_pool:
        best = _best_by_hybrid(sku_pool)
        is_known = _is_known_match(best, SKU_KNOWN_THRESHOLD)
    elif product_provided and product_pool:
        best = _best_by_hybrid(product_pool)
        is_known = _is_known_match(best, PRODUCT_KNOWN_THRESHOLD)
    elif product_provided and similar_pool:
        best = _best_by_hybrid(similar_pool)
        is_known = _is_known_match(best, SIMILAR_PRODUCT_KNOWN_THRESHOLD)
    else:
        best = _best_by_hybrid(scored_examples)
        is_known = _is_known_match(best, GENERAL_KNOWN_THRESHOLD) if best else False

    assert best is not None

    can_reuse_directly = (
        is_known
        and best.hybrid_score >= DIRECT_REUSE_THRESHOLD
        and best.lexical_score >= MIN_LEXICAL_FOR_DIRECT
        and (best.sku_match or best.product_match)
        and best.review_score >= 0.80
    )

    return MatchAssessment(
        is_new_question=not is_known,
        best_score=best.hybrid_score,
        sku_matched=best.sku_match,
        product_matched=best.product_match,
        can_reuse_directly=can_reuse_directly,
    )
