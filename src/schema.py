"""Схема базы знаний для ответов на негативные отзывы."""

from __future__ import annotations

from typing import Any

FIELD_PRODUCT = "Название товара"
FIELD_SKU = "SKU"
FIELD_RATING = "оценка"
FIELD_REVIEW = "отзыв"
FIELD_ANSWER = "ответ"

KNOWLEDGE_FIELDS = (
    FIELD_PRODUCT,
    FIELD_SKU,
    FIELD_RATING,
    FIELD_REVIEW,
    FIELD_ANSWER,
)


def normalize_entry(raw: dict[str, Any]) -> dict[str, Any]:
    """Приводит запись к единому формату, поддерживает старые и внешние поля."""
    review = raw.get(FIELD_REVIEW) or raw.get("Отзыв") or raw.get("review", "")
    answer = raw.get(FIELD_ANSWER) or raw.get("Ответ") or raw.get("answer", "")

    entry = {
        FIELD_PRODUCT: raw.get(FIELD_PRODUCT) or raw.get("product"),
        FIELD_SKU: raw.get(FIELD_SKU) or raw.get("sku"),
        FIELD_RATING: raw.get(FIELD_RATING) or raw.get("Оценка") or raw.get("rating"),
        FIELD_REVIEW: review,
        FIELD_ANSWER: answer,
    }

    product = entry[FIELD_PRODUCT]
    entry[FIELD_PRODUCT] = product.strip() if isinstance(product, str) and product.strip() else None

    sku = entry[FIELD_SKU]
    if isinstance(sku, (int, float)):
        entry[FIELD_SKU] = str(int(sku))
    elif isinstance(sku, str) and sku.strip():
        entry[FIELD_SKU] = sku.strip()
    else:
        entry[FIELD_SKU] = None

    rating = entry[FIELD_RATING]
    if rating is not None and rating != "":
        try:
            rating_value = int(rating)
            if 1 <= rating_value <= 5:
                entry[FIELD_RATING] = rating_value
            else:
                entry[FIELD_RATING] = None
        except (TypeError, ValueError):
            entry[FIELD_RATING] = None
    else:
        entry[FIELD_RATING] = None

    entry[FIELD_REVIEW] = str(entry[FIELD_REVIEW]).strip()
    entry[FIELD_ANSWER] = str(entry[FIELD_ANSWER]).strip()
    return entry


def build_input_text(entry: dict[str, Any]) -> str:
    parts = [f"отзыв: {entry[FIELD_REVIEW]}"]
    if entry.get(FIELD_PRODUCT):
        parts.append(f"товар: {entry[FIELD_PRODUCT]}")
    if entry.get(FIELD_SKU):
        parts.append(f"sku: {entry[FIELD_SKU]}")
    if entry.get(FIELD_RATING) is not None:
        parts.append(f"оценка: {entry[FIELD_RATING]}")
    return "\n".join(parts)
