"""Оценка качества ответов DeepSeek на валидационной выборке."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from src.config import DATA_DIR, INDEX_PATH
from src.predict import generate_answer
from src.schema import FIELD_ANSWER, FIELD_PRODUCT, FIELD_RATING, FIELD_REVIEW, FIELD_SKU


def main() -> None:
    parser = argparse.ArgumentParser(description="Оценка DeepSeek на val.jsonl")
    parser.add_argument("--data", type=Path, default=DATA_DIR / "val.jsonl")
    parser.add_argument("--index", type=Path, default=INDEX_PATH)
    parser.add_argument("--limit", type=int, default=5, help="Сколько примеров сохранить в отчёт")
    parser.add_argument("--run-all", action="store_true", help="Прогнать все примеры val (платно по API)")
    args = parser.parse_args()

    rows = []
    with args.data.open("r", encoding="utf-8") as f:
        for line in f:
            rows.append(json.loads(line))

    subset = rows if args.run_all else rows[: args.limit]
    samples = []

    for row in subset:
        pred = generate_answer(
            review=row[FIELD_REVIEW],
            product_name=row.get(FIELD_PRODUCT),
            sku=row.get(FIELD_SKU),
            rating=row.get(FIELD_RATING),
            index_path=args.index,
        )
        target = row[FIELD_ANSWER].strip()
        pred_clean = pred.replace("\n\nС уважением, команда ВМПАВТО.", "").strip()
        samples.append(
            {
                "review": row[FIELD_REVIEW],
                "expected": target,
                "predicted": pred_clean,
            }
        )

    report = {
        "evaluated": len(subset),
        "samples": samples,
    }

    out = DATA_DIR / "eval_report.json"
    with out.open("w", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=2)

    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
