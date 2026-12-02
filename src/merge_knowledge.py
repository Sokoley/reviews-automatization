"""Объединение базы знаний из нескольких JSON-источников."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from src.config import (
    DATA_DIR,
    INDEX_PATH,
    KNOWLEDGE_BASE_PATH,
    OZON_INDEX_PATH,
    OZON_KNOWLEDGE_BASE_PATH,
)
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


def include_legacy_in_ozon(
    ozon_path: Path = OZON_KNOWLEDGE_BASE_PATH,
    legacy_path: Path = KNOWLEDGE_BASE_PATH,
    index_path: Path = OZON_INDEX_PATH,
) -> None:
    """Добавляет записи старой базы в новую. При одинаковом отзыве остаётся ответ новой базы."""
    if not ozon_path.exists():
        raise SystemExit(f"Файл не найден: {ozon_path}")
    if not legacy_path.exists():
        raise SystemExit(f"Файл не найден: {legacy_path}")

    ozon_entries = load_source(ozon_path)
    legacy_entries = load_source(legacy_path)
    seen: set[tuple[str, str]] = set()
    for raw in ozon_entries:
        entry = normalize_entry(raw)
        if entry[FIELD_REVIEW] and entry[FIELD_ANSWER]:
            seen.add(entry_key(entry))
    added = 0
    for raw in legacy_entries:
        entry = normalize_entry(raw)
        if not entry[FIELD_REVIEW] or not entry[FIELD_ANSWER]:
            continue
        key = entry_key(entry)
        if key in seen:
            continue
        ozon_entries.append(entry)
        seen.add(key)
        added += 1

    temporary_json = ozon_path.with_suffix(".json.tmp")
    with temporary_json.open("w", encoding="utf-8") as f:
        json.dump(ozon_entries, f, ensure_ascii=False, indent=2)
    temporary_json.replace(ozon_path)

    print(f"В новой базе было записей: {len(ozon_entries) - added}")
    print(f"Добавлено из старой: {added}")
    print(f"Итого: {len(ozon_entries)}")
    print("Сборка индекса...")
    kb = KnowledgeBase.from_json(ozon_path)
    temporary = index_path.with_suffix(".pkl.tmp")
    kb.save(temporary)
    temporary.replace(index_path)
    print(f"Индекс: {index_path.resolve()} ({len(kb.entries)} записей)")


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
    parser.add_argument(
        "--into-ozon",
        action="store_true",
        help="Добавить старую базу в новую и пересобрать её индекс",
    )
    args = parser.parse_args()

    if args.into_ozon:
        include_legacy_in_ozon()
        return

    if not args.extra.exists():
        raise SystemExit(f"Файл не найден: {args.extra}")

    merge_knowledge(args.base, args.extra, args.output, args.index)


if __name__ == "__main__":
    main()
