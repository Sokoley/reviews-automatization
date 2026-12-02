"""База знаний и семантический поиск похожих примеров для RAG."""

from __future__ import annotations

import json
import pickle
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from src.embeddings import cosine_scores, encode_query, encode_reviews
from src.match_policy import assess_match
from src.product_match import are_compatible_products, is_same_product, is_similar_product
from src.review_policy import answer_mentions_loyalty, normalize_review_for_search
from src.similarity import hybrid_similarity, lexical_overlap
from src.schema import (
    FIELD_ANSWER,
    FIELD_PRODUCT,
    FIELD_RATING,
    FIELD_REVIEW,
    FIELD_SKU,
    normalize_entry,
)

INDEX_VERSION = 2
MAX_CANDIDATES_PER_GROUP = 400
_LOAD_CACHE: dict[str, tuple[int, int, "KnowledgeBase"]] = {}


@dataclass
class KnowledgeEntry:
    product_name: str | None
    sku: str | None
    rating: int | None
    review: str
    answer: str


@dataclass
class ScoredEntry:
    entry: KnowledgeEntry
    review_score: float
    hybrid_score: float
    lexical_score: float
    sku_match: bool
    product_match: bool
    similar_product_match: bool


@dataclass
class SearchResult:
    examples: list[ScoredEntry]
    is_new_question: bool
    best_score: float
    can_reuse_directly: bool

    @property
    def entries(self) -> list[KnowledgeEntry]:
        return [item.entry for item in self.examples]

    @property
    def best_example(self) -> ScoredEntry | None:
        return self.examples[0] if self.examples else None


class KnowledgeBase:
    def __init__(self, entries: list[KnowledgeEntry], embeddings: np.ndarray):
        self.entries = entries
        self.embeddings = embeddings
        self._by_sku: dict[str, list[int]] = {}
        self._by_product: dict[str, list[int]] = {}
        self._loyalty = [answer_mentions_loyalty(entry.answer) for entry in entries]
        for idx, entry in enumerate(entries):
            sku = self.normalize_sku(entry.sku)
            if sku:
                self._by_sku.setdefault(sku, []).append(idx)
            if entry.product_name:
                self._by_product.setdefault(entry.product_name, []).append(idx)

    @staticmethod
    def normalize_sku(sku: str | None) -> str | None:
        if not sku:
            return None
        normalized = str(sku).strip().lower()
        return normalized or None

    @staticmethod
    def _to_knowledge_entry(entry: dict) -> KnowledgeEntry:
        normalized = normalize_entry(entry)
        return KnowledgeEntry(
            product_name=normalized[FIELD_PRODUCT],
            sku=normalized[FIELD_SKU],
            rating=normalized[FIELD_RATING],
            review=normalized[FIELD_REVIEW],
            answer=normalized[FIELD_ANSWER],
        )

    @classmethod
    def from_json(cls, json_path: Path) -> "KnowledgeBase":
        with json_path.open("r", encoding="utf-8") as f:
            raw_entries = json.load(f)

        entries = [cls._to_knowledge_entry(e) for e in raw_entries]
        embeddings = encode_reviews([entry.review for entry in entries])
        return cls(entries, embeddings)

    def save(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("wb") as f:
            pickle.dump(
                {
                    "version": INDEX_VERSION,
                    "entries": self.entries,
                    "embeddings": self.embeddings,
                },
                f,
            )

    @classmethod
    def load(cls, path: Path) -> "KnowledgeBase":
        resolved = path.resolve()
        stat = resolved.stat()
        cache_key = str(resolved)
        stamp = (stat.st_mtime_ns, stat.st_size)
        cached = _LOAD_CACHE.get(cache_key)
        if cached is not None and cached[0] == stamp[0] and cached[1] == stamp[1]:
            return cached[2]

        with resolved.open("rb") as f:
            payload = pickle.load(f)

        if payload.get("version") != INDEX_VERSION or "embeddings" not in payload:
            raise ValueError(
                "Индекс устарел. Пересоберите его: python -m src.build_index --json data/knowledge_base.json"
            )

        kb = cls(payload["entries"], payload["embeddings"])
        _LOAD_CACHE[cache_key] = (stamp[0], stamp[1], kb)
        return kb

    def resolve_product_name(
        self,
        product_name: str | None,
        sku: str | None,
    ) -> str | None:
        sku_norm = self.normalize_sku(sku)
        if sku_norm:
            for idx in self._by_sku.get(sku_norm, ()):
                name = self.entries[idx].product_name
                if name:
                    return name

        if product_name and product_name.strip():
            return product_name.strip()
        return None

    def contains_product(self, product_name: str | None, sku: str | None) -> bool:
        """Есть ли в базе этот SKU или то же название товара."""
        sku_norm = self.normalize_sku(sku)
        if sku_norm and sku_norm in self._by_sku:
            return True
        if not product_name or not product_name.strip():
            return False
        return any(is_same_product(product_name, name) for name in self._by_product)

    def _without_loyalty(self, indices: list[int]) -> list[int]:
        loyalty = self._loyalty
        return [idx for idx in indices if not loyalty[idx]]

    def _top_indices(self, indices: list[int], scores: np.ndarray, limit: int = MAX_CANDIDATES_PER_GROUP) -> list[int]:
        indices = self._without_loyalty(indices)
        if len(indices) <= limit:
            return indices
        subset = np.asarray(indices, dtype=np.int64)
        order = np.argsort(scores[subset])[::-1][:limit]
        return subset[order].tolist()

    def _top_ranked(self, ranked: list[int], limit: int) -> list[int]:
        picked: list[int] = []
        loyalty = self._loyalty
        for idx in ranked:
            if loyalty[idx]:
                continue
            picked.append(idx)
            if len(picked) >= limit:
                break
        return picked

    def _review_scores(self, review: str) -> np.ndarray:
        query_vector = encode_query(review)
        return cosine_scores(query_vector, self.embeddings)

    def _rag_rank_key(self, item: ScoredEntry) -> float:
        boost = 0.0
        if item.sku_match:
            boost += 0.08
        elif item.product_match:
            boost += 0.04
        elif item.similar_product_match:
            boost += 0.02
        return item.hybrid_score + boost

    def _make_scored_entry(
        self,
        idx: int,
        review: str,
        review_scores: np.ndarray,
        sku_norm: str | None,
        product_name: str | None,
    ) -> ScoredEntry:
        entry = self.entries[idx]
        semantic = float(review_scores[idx])
        return ScoredEntry(
            entry=entry,
            review_score=semantic,
            hybrid_score=hybrid_similarity(semantic, review, entry.review),
            lexical_score=lexical_overlap(review, entry.review),
            sku_match=bool(sku_norm and self.normalize_sku(entry.sku) == sku_norm),
            product_match=bool(
                product_name and is_same_product(product_name, entry.product_name)
            ),
            similar_product_match=bool(
                product_name
                and is_similar_product(product_name, entry.product_name)
            ),
        )

    def search_with_scores(
        self,
        review: str,
        product_name: str | None = None,
        sku: str | None = None,
        rating: int | None = None,
        top_k: int = 5,
    ) -> SearchResult:
        del rating  # оценка не участвует в семантическом поиске
        review = normalize_review_for_search(review)
        sku_norm = self.normalize_sku(sku)
        product_name = self.resolve_product_name(product_name, sku)
        review_scores = self._review_scores(review)
        ranked_by_review = review_scores.argsort()[::-1].tolist()

        candidate_indices: set[int] = set()

        if sku_norm:
            candidate_indices.update(
                self._top_indices(self._by_sku.get(sku_norm, []), review_scores)
            )

        if product_name:
            same_product: list[int] = []
            for name, indices in self._by_product.items():
                if is_same_product(product_name, name):
                    same_product.extend(indices)
            candidate_indices.update(self._top_indices(same_product, review_scores))
            candidate_indices.update(
                idx
                for idx in self._top_ranked(ranked_by_review, max(top_k * 8, top_k * 2))
                if are_compatible_products(
                    product_name, self.entries[idx].product_name
                )
            )

        candidate_indices.update(self._top_ranked(ranked_by_review, max(top_k * 4, top_k)))

        all_scored = [
            self._make_scored_entry(idx, review, review_scores, sku_norm, product_name)
            for idx in candidate_indices
        ]
        scored_examples = sorted(
            all_scored, key=self._rag_rank_key, reverse=True
        )[:top_k]

        assessment = assess_match(
            all_scored,
            sku_provided=bool(sku_norm),
            product_provided=bool(product_name),
        )

        return SearchResult(
            examples=scored_examples,
            is_new_question=assessment.is_new_question,
            best_score=assessment.best_score,
            can_reuse_directly=assessment.can_reuse_directly,
        )

    def search(
        self,
        review: str,
        product_name: str | None = None,
        sku: str | None = None,
        rating: int | None = None,
        top_k: int = 5,
    ) -> list[KnowledgeEntry]:
        return self.search_with_scores(
            review=review,
            product_name=product_name,
            sku=sku,
            rating=rating,
            top_k=top_k,
        ).entries

    def to_json_records(self) -> list[dict]:
        return [
            {
                FIELD_PRODUCT: e.product_name,
                FIELD_SKU: e.sku,
                FIELD_RATING: e.rating,
                FIELD_REVIEW: e.review,
                FIELD_ANSWER: e.answer,
            }
            for e in self.entries
        ]
