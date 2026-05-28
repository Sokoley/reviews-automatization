"""Извлечение базы знаний ВМПАВТО из .docx в JSON."""

from __future__ import annotations

import argparse
import json
import random
from pathlib import Path

from docx import Document

from src.schema import (
    FIELD_ANSWER,
    FIELD_PRODUCT,
    FIELD_RATING,
    FIELD_REVIEW,
    FIELD_SKU,
    build_input_text,
    normalize_entry,
)

SKIP_HEADERS = {
    "База знаний",
    "ВМПАВТО",
    "Ответы на негативные отзывы",
    "Содержание",
    "Общие правила",
    "Общие правила ответов",
}


def parse_entry(text: str) -> dict[str, str] | None:
    import re

    if not text.startswith("Ключевые слова:"):
        return None

    review_match = re.search(r"Отзыв:\s*(.*?)(?=\nОтвет:|\Z)", text, re.DOTALL)
    answer_match = re.search(r"Ответ:\s*(.*?)(?=\nС уважением|\Z)", text, re.DOTALL)
    if not review_match or not answer_match:
        return None

    return {
        FIELD_REVIEW: review_match.group(1).strip(),
        FIELD_ANSWER: answer_match.group(1).strip(),
    }


def parse_docx(docx_path: Path) -> list[dict]:
    doc = Document(str(docx_path))
    paragraphs = [p.text.strip() for p in doc.paragraphs if p.text.strip()]

    entries: list[dict] = []
    current_product: str | None = None

    for paragraph in paragraphs:
        if paragraph in SKIP_HEADERS or paragraph.startswith("• ") or paragraph.startswith("Разделы базы знаний"):
            continue

        if paragraph.startswith("Ключевые слова:"):
            parsed = parse_entry(paragraph)
            if parsed:
                entries.append(
                    normalize_entry(
                        {
                            FIELD_PRODUCT: current_product,
                            FIELD_SKU: None,
                            FIELD_RATING: None,
                            FIELD_REVIEW: parsed[FIELD_REVIEW],
                            FIELD_ANSWER: parsed[FIELD_ANSWER],
                        }
                    )
                )
            continue

        if paragraph.startswith("ВМПАВТО ") and not paragraph.startswith("Ключевые слова"):
            current_product = paragraph

    return entries


def load_json_knowledge(path: Path) -> list[dict]:
    with path.open("r", encoding="utf-8") as f:
        raw = json.load(f)
    if not isinstance(raw, list):
        raise ValueError("JSON базы знаний должен быть массивом объектов")
    return [normalize_entry(item) for item in raw]


def compact_entry(entry: dict) -> dict:
    """JSON-запись: SKU и оценка включаются только если заданы."""
    normalized = normalize_entry(entry)
    record: dict = {
        FIELD_REVIEW: normalized[FIELD_REVIEW],
        FIELD_ANSWER: normalized[FIELD_ANSWER],
    }
    if normalized[FIELD_PRODUCT]:
        record[FIELD_PRODUCT] = normalized[FIELD_PRODUCT]
    if normalized[FIELD_SKU]:
        record[FIELD_SKU] = normalized[FIELD_SKU]
    if normalized[FIELD_RATING] is not None:
        record[FIELD_RATING] = normalized[FIELD_RATING]
    return record


def save_dataset(entries: list[dict], output_dir: Path, val_ratio: float = 0.1, seed: int = 42) -> None:
    output_dir.mkdir(parents=True, exist_ok=True)

    compact_entries = [compact_entry(e) for e in entries]
    knowledge_path = output_dir / "knowledge_base.json"
    with knowledge_path.open("w", encoding="utf-8") as f:
        json.dump(compact_entries, f, ensure_ascii=False, indent=2)

    indices = list(range(len(entries)))
    random.seed(seed)
    random.shuffle(indices)
    split = int(len(entries) * (1 - val_ratio))

    for name, subset in (("train", indices[:split]), ("val", indices[split:])):
        with (output_dir / f"{name}.jsonl").open("w", encoding="utf-8") as f:
            for idx in subset:
                row = compact_entry(entries[idx])
                row["input_text"] = build_input_text(normalize_entry(entries[idx]))
                f.write(json.dumps(row, ensure_ascii=False) + "\n")


def main() -> None:
    parser = argparse.ArgumentParser(description="Парсинг базы знаний ВМПАВТО из .docx")
    parser.add_argument(
        "--docx",
        type=Path,
        default=Path("База_знаний_ВМПАВТО_негативные_отзывы.docx"),
        help="Путь к файлу базы знаний",
    )
    parser.add_argument("--output", type=Path, default=Path("data"), help="Каталог для JSON/JSONL")
    parser.add_argument("--val-ratio", type=float, default=0.1, help="Доля валидации")
    args = parser.parse_args()

    entries = parse_docx(args.docx)
    if not entries:
        raise SystemExit("Не удалось извлечь ни одной пары отзыв/ответ.")

    save_dataset(entries, args.output, val_ratio=args.val_ratio)
    print(f"Извлечено записей: {len(entries)}")
    print(f"JSON: {(args.output / 'knowledge_base.json').resolve()}")


if __name__ == "__main__":
    main()
