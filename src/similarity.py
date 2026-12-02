"""Гибридная оценка смыслового сходства отзывов."""

from __future__ import annotations

import re

STOPWORDS = {
    "и", "в", "на", "не", "что", "как", "но", "по", "это", "все", "от", "за", "то",
    "же", "из", "у", "для", "при", "ли", "уже", "нет", "бы", "так", "очень", "или",
    "был", "была", "было", "были", "ещё", "еще", "тоже", "только", "очень", "более",
    "the", "a", "is", "of", "to",
}

# Ниже этого порога совпадение чаще всего из-за общих слов («масло», «двигатель»).
LOW_LEXICAL_PENALTY_THRESHOLD = 0.30


def tokenize_meaningful(text: str) -> set[str]:
    tokens = re.findall(r"[a-zа-яё0-9]+", text.lower())
    return {token for token in tokens if len(token) > 2 and token not in STOPWORDS}


def lexical_overlap(query: str, candidate: str) -> float:
    query_tokens = tokenize_meaningful(query)
    if not query_tokens:
        return 0.0
    candidate_tokens = tokenize_meaningful(candidate)
    return len(query_tokens & candidate_tokens) / len(query_tokens)


def same_claim(query: str, candidate: str) -> bool:
    """Короткий отзыв не считается тем же вопросом, что длинный текст с одним общим словом."""
    query_tokens = tokenize_meaningful(query)
    candidate_tokens = tokenize_meaningful(candidate)
    if not query_tokens or not candidate_tokens:
        return False
    if len(query_tokens) <= 4 and len(candidate_tokens) > len(query_tokens) + 3:
        return False
    overlap = len(query_tokens & candidate_tokens)
    jaccard = overlap / len(query_tokens | candidate_tokens)
    return jaccard >= 0.5


def hybrid_similarity(semantic_score: float, query: str, candidate: str) -> float:
    lexical = lexical_overlap(query, candidate)
    if lexical < LOW_LEXICAL_PENALTY_THRESHOLD:
        # Семантика без лексической опоры — типичный ложный матч внутри одного SKU.
        return semantic_score * lexical
    return 0.65 * semantic_score + 0.35 * lexical
