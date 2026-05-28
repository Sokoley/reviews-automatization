"""Объединение базы знаний из нескольких JSON-источников."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from src.config import DATA_DIR, INDEX_PATH, KNOWLEDGE_BASE_PATH
from src.knowledge_base import KnowledgeBase
from src.parse_docx import compact_entry, load_json_knowledge, save_dataset
from src.product_match import normalize_product_name
from src.schema import FIELD_ANSWER, FIELD_PRODUCT, FIELD_RATING, FIELD_REVIEW, FIELD_SKU, normalize_entry


def entry_key(entry: dict) -> tuple[str, str]:
    product = normalize_product_name(entry.get(FIELD_PRODUCT))
    review = str(entry.get(FIELD_REVIEW, "")).strip().lower()
    return product, review


def entry_completeness(entry: dict) -> int:
    score = 0
    if entry.get(FIELD_PRODUCT):
        score += 1
    if entry.get(FIELD_SKU):
        score += 2
    if entry.get(FIELD_RATING) is not None:
        score += 1
    if entry.get(FIELD_ANSWER):
        score += 1
    return score


def merge_entries(*sources: list[dict]) -> tuple[list[dict], dict[str, int]]:
    merged: dict[tuple[str, str], dict] = {}
    stats = {"added": 0, "replaced": 0, "skipped": 0}

    for source_index, entries in enumerate(sources):
        for raw in entries:
            entry = normalize_entry(raw)
            if not entry[FIELD_REVIEW] or not entry[FIELD_ANSWER]:
                stats["skipped"] += 1
                continue

            key = entry_key(entry)
            if key not in merged:
                merged[key] = entry
                stats["added"] += 1
                continue

            existing = merged[key]
            new_score = entry_completeness(entry)
            old_score = entry_completeness(existing)

            if source_index > 0 and new_score >= old_score:
                merged[key] = entry
                stats["replaced"] += 1
            else:
                stats["skipped"] += 1

    return list(merged.values()), stats


def load_source(path: Path) -> list[dict]:
    with path.open("r", encoding="utf-8") as f:
        data = json.load(f)
    if not isinstance(data, list):
        raise ValueError(f"{path} должен содержать JSON-массив")
    return data


def merge_knowledge(
    base_path: Path,
    extra_path: Path,
    output_dir: Path,
    index_path: Path,
) -> None:
    base_entries = load_json_knowledge(base_path) if base_path.exists() else []
    extra_entries = [normalize_entry(item) for item in load_source(extra_path)]

    merged, stats = merge_entries(base_entries, extra_entries)
    merged.sort(key=lambda item: (item.get(FIELD_PRODUCT) or "", item.get(FIELD_REVIEW) or ""))

    save_dataset(merged, output_dir)
    kb = KnowledgeBase.from_json(output_dir / "knowledge_base.json")
    kb.save(index_path)

    print(f"Было в базе: {len(base_entries)}")
    print(f"Добавлено из {extra_path.name}: {len(extra_entries)}")
    print(f"Итого записей: {len(merged)}")
    print(f"Статистика слияния: {stats}")
    print(f"JSON: {(output_dir / 'knowledge_base.json').resolve()}")
    print(f"Индекс RAG: {index_path.resolve()}")


def main() -> None:
    parser = argparse.ArgumentParser(description="Объединение JSON-источников в базу знаний")
    parser.add_argument(
        "--base",
        type=Path,
        default=KNOWLEDGE_BASE_PATH,
        help="Текущая база знаний",
    )
    parser.add_argument(
        "--extra",
        type=Path,
        default=Path("reviews-and-answers.json"),
        help="Дополнительный JSON с отзывами",
    )
    parser.add_argument("--output", type=Path, default=DATA_DIR)
    parser.add_argument("--index", type=Path, default=INDEX_PATH)
    args = parser.parse_args()

    if not args.extra.exists():
        raise SystemExit(f"Файл не найден: {args.extra}")

    merge_knowledge(args.base, args.extra, args.output, args.index)


if __name__ == "__main__":
    main()
