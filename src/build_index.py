"""Подготовка базы знаний и построение индекса для RAG."""

from __future__ import annotations

import argparse
from pathlib import Path

from src.config import DATA_DIR, INDEX_PATH, KNOWLEDGE_BASE_PATH
from src.knowledge_base import KnowledgeBase
from src.parse_docx import load_json_knowledge, parse_docx, save_dataset


def build_index(
    source: Path,
    data_dir: Path,
    index_path: Path,
    from_docx: bool = False,
) -> None:
    if from_docx:
        entries = parse_docx(source)
        if not entries:
            raise SystemExit("Не удалось извлечь ни одной записи из .docx.")
        save_dataset(entries, data_dir)
        json_path = data_dir / "knowledge_base.json"
    else:
        entries = load_json_knowledge(source)
        save_dataset(entries, data_dir)
        json_path = source if source.suffix == ".json" else KNOWLEDGE_BASE_PATH

    kb = KnowledgeBase.from_json(json_path)
    kb.save(index_path)

    print(f"Записей в базе: {len(entries)}")
    print(f"JSON: {json_path.resolve()}")
    print(f"Индекс RAG: {index_path.resolve()}")


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Подготовка базы знаний (JSON) и индекса для DeepSeek RAG"
    )
    parser.add_argument(
        "--docx",
        type=Path,
        default=None,
        help="Путь к .docx для конвертации в JSON",
    )
    parser.add_argument(
        "--json",
        type=Path,
        default=None,
        help="Путь к готовому knowledge_base.json",
    )
    parser.add_argument("--data-dir", type=Path, default=DATA_DIR)
    parser.add_argument("--index", type=Path, default=INDEX_PATH)
    args = parser.parse_args()

    if args.docx:
        build_index(args.docx, args.data_dir, args.index, from_docx=True)
    elif args.json:
        build_index(args.json, args.data_dir, args.index, from_docx=False)
    elif KNOWLEDGE_BASE_PATH.exists():
        build_index(KNOWLEDGE_BASE_PATH, args.data_dir, args.index, from_docx=False)
    else:
        default_docx = Path("База_знаний_ВМПАВТО_негативные_отзывы.docx")
        if default_docx.exists():
            build_index(default_docx, args.data_dir, args.index, from_docx=True)
        else:
            raise SystemExit("Укажите --docx или --json, либо положите knowledge_base.json в data/")


if __name__ == "__main__":
    main()
