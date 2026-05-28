"""Сопоставление названий товаров для RAG-поиска."""

from __future__ import annotations

import re


def normalize_product_name(name: str | None) -> str:
    if not name:
        return ""
    normalized = name.lower().strip()
    normalized = re.sub(r"\s+", " ", normalized)
    normalized = normalized.replace("вмпавто", "").strip(" ,.-")
    return normalized


def product_match_score(query: str | None, candidate: str | None) -> float:
    query_norm = normalize_product_name(query)
    candidate_norm = normalize_product_name(candidate)
    if not query_norm or not candidate_norm:
        return 0.0
    if query_norm == candidate_norm:
        return 1.0
    if query_norm in candidate_norm or candidate_norm in query_norm:
        return 0.85

    query_tokens = set(re.findall(r"[a-zа-яё0-9]+", query_norm))
    candidate_tokens = set(re.findall(r"[a-zа-яё0-9]+", candidate_norm))
    if not query_tokens or not candidate_tokens:
        return 0.0

    overlap = len(query_tokens & candidate_tokens)
    union = len(query_tokens | candidate_tokens)
    return overlap / union if union else 0.0


def is_same_product(query: str | None, candidate: str | None, threshold: float = 0.55) -> bool:
    return product_match_score(query, candidate) >= threshold


# Более специфичные категории проверяются раньше общих.
PRODUCT_KIND_RULES: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("flush", ("промыв", "промывк")),
    (
        "aerosol",
        ("аэрозол", "флакон-аэроз", "спрей", " wd-", " wd ", "валера", "многоцелев"),
    ),
    (
        "additive",
        (
            "присад",
            "revitaliz",
            "atomic",
            "suprotec",
            "1 stage",
            "resurs at",
            "resurs diesel",
            "resurs turbo",
            "ресурс at",
            "ресурс diesel",
        ),
    ),
    (
        "transmission_oil",
        (
            "масло трансмисс",
            "трансмиссион",
            " atf",
            "акпп",
            " dsg",
            " cvt",
            "мкпп",
            " gl-4",
            " gl-5",
            "75w-90",
            "80w-90",
            "redux",
        ),
    ),
    (
        "motor_oil",
        (
            "масло моторное",
            "моторное масло",
            " 2т ",
            " 4t ",
            "garden",
            "moto ",
            "racing hero",
            "modern sp",
            "motive sn",
            "resurs sl",
            "resurs sa",
        ),
    ),
    ("grease", ("смазка", "карандаш", "литол", " mc ultra", "ultra-1")),
    ("coolant", ("антифриз", "тосол", "охлаждающ")),
    ("sealant", ("гермет", "silicon", "silicone")),
    ("cleaner", ("очист", "очистител", "обезжир", "растворител")),
)

PRODUCT_KIND_LABELS: dict[str, str] = {
    "motor_oil": "моторное масло",
    "transmission_oil": "трансмиссионное масло",
    "grease": "смазка",
    "additive": "присадка / revitalizant",
    "flush": "промывка",
    "aerosol": "аэрозоль / проникающая смазка",
    "coolant": "охлаждающая жидкость",
    "sealant": "герметик",
    "cleaner": "очиститель",
    "general": "общий товар",
    "unknown": "не определена",
}


def detect_product_kind(name: str | None) -> str:
    text = normalize_product_name(name)
    if not text:
        return "unknown"

    padded = f" {text} "
    for kind, markers in PRODUCT_KIND_RULES:
        if any(marker in padded or marker in text for marker in markers):
            return kind
    return "general"


def product_kind_label(name: str | None) -> str:
    return PRODUCT_KIND_LABELS.get(detect_product_kind(name), "не определена")


def are_compatible_products(query: str | None, candidate: str | None) -> bool:
    """Можно ли переносить смысл ответа с candidate на query."""
    if is_same_product(query, candidate):
        return True

    query_kind = detect_product_kind(query)
    candidate_kind = detect_product_kind(candidate)
    if query_kind == "unknown" or candidate_kind == "unknown":
        return product_match_score(query, candidate) >= 0.35
    if query_kind == "general" or candidate_kind == "general":
        return query_kind == candidate_kind

    return query_kind == candidate_kind


def is_similar_product(query: str | None, candidate: str | None) -> bool:
    """Похожий продукт той же категории, но не тот же SKU/название."""
    if is_same_product(query, candidate):
        return False
    return are_compatible_products(query, candidate)
