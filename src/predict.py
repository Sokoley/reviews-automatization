"""Генерация ответа на негативный отзыв через DeepSeek и базу знаний."""

from __future__ import annotations

import argparse
from dataclasses import dataclass
from pathlib import Path

from src.config import INDEX_PATH, OZON_INDEX_PATH, DeepSeekConfig
from src.deepseek_client import chat_completion
from src.knowledge_base import KnowledgeBase, KnowledgeEntry, SearchResult
from src.prompts import (
    build_damage_redirect_answer,
    build_general_purpose_misapplication_answer,
    build_messages,
    build_no_claim_answer,
    build_wrong_product_answer,
    ensure_signature,
)
from src.review_policy import (
    answer_is_inconsistent_with_review,
    answer_is_praise_template,
    is_general_purpose_product,
    requires_chat_redirect,
    review_about_wrong_application,
    review_about_wrong_product,
    review_has_no_concrete_complaint,
    review_indicates_product_used,
)
from src.similarity import same_claim

SOURCE_OZON = "ozon"
SOURCE_LEGACY = "legacy"


@dataclass
class GenerationResult:
    answer: str
    examples: list[KnowledgeEntry]
    is_new_question: bool
    best_match_score: float
    reused_from_base: bool
    knowledge_source: str = SOURCE_LEGACY


def _load_index(path: Path | None) -> KnowledgeBase | None:
    if path is None or not path.exists():
        return None
    return KnowledgeBase.load(path)


def _resolve_product_name(
    primary: KnowledgeBase | None,
    legacy: KnowledgeBase | None,
    product_name: str | None,
    sku: str | None,
) -> str | None:
    resolved = primary.resolve_product_name(product_name, sku) if primary else None
    if not resolved and legacy is not None:
        resolved = legacy.resolve_product_name(product_name, sku)
    if not resolved and product_name and product_name.strip():
        resolved = product_name.strip()
    return resolved


def _example_fits_review(review: str, rating: int | None, entry: KnowledgeEntry) -> bool:
    if not same_claim(review, entry.review):
        return False
    if rating is not None and rating <= 3:
        if entry.rating is not None and entry.rating >= 4:
            return False
        if answer_is_praise_template(entry.answer):
            return False
    return not answer_is_inconsistent_with_review(
        review, entry.answer, rating, entry.product_name
    )


def _examples_for_prompt(examples: list, rating: int | None) -> list:
    if rating is None or rating > 3:
        return examples
    low_rating = [
        item
        for item in examples
        if item.entry.rating is not None
        and item.entry.rating <= 3
        and not answer_is_praise_template(item.entry.answer)
    ]
    if low_rating:
        return low_rating
    without_praise = [
        item for item in examples if not answer_is_praise_template(item.entry.answer)
    ]
    return without_praise or examples


def select_search_result(
    review: str,
    product_name: str | None,
    sku: str | None,
    rating: int | None,
    top_k: int,
    *,
    ozon_index_path: Path | None = OZON_INDEX_PATH,
    legacy_index_path: Path | None = INDEX_PATH,
) -> tuple[SearchResult, str, str | None]:
    """Поиск по объединённой базе. Старый индекс — только если нового файла ещё нет."""
    primary = _load_index(ozon_index_path)
    source = SOURCE_OZON
    if primary is None:
        primary = _load_index(legacy_index_path)
        source = SOURCE_LEGACY
    if primary is None:
        raise FileNotFoundError(
            "Индекс базы знаний не найден. Соберите data/ozon_knowledge_index.pkl."
        )

    resolved = _resolve_product_name(primary, None, product_name, sku)
    if not sku and not resolved:
        raise ValueError(
            "Укажите SKU или название товара, по которому можно определить позицию в базе знаний."
        )

    result = primary.search_with_scores(
        review=review,
        product_name=resolved,
        sku=sku,
        rating=rating,
        top_k=top_k,
    )
    return result, source, resolved


def _search(
    review: str,
    product_name: str | None,
    sku: str | None,
    rating: int | None,
    index_path: Path,
    top_k: int,
) -> SearchResult:
    result, _source, _resolved = select_search_result(
        review,
        product_name,
        sku,
        rating,
        top_k,
        ozon_index_path=OZON_INDEX_PATH if index_path == INDEX_PATH else None,
        legacy_index_path=index_path,
    )
    return result


def generate_answer_with_context(
    review: str,
    product_name: str | None = None,
    sku: str | None = None,
    rating: int | None = None,
    index_path: Path = INDEX_PATH,
    cfg: DeepSeekConfig | None = None,
) -> GenerationResult:
    cfg = cfg or DeepSeekConfig.from_env()
    if review_has_no_concrete_complaint(review):
        return GenerationResult(
            answer=build_no_claim_answer(),
            examples=[],
            is_new_question=True,
            best_match_score=0.0,
            reused_from_base=False,
            knowledge_source=SOURCE_OZON,
        )

    use_ozon = index_path == INDEX_PATH
    search_result, knowledge_source, resolved_product = select_search_result(
        review=review,
        product_name=product_name,
        sku=sku,
        rating=rating,
        top_k=cfg.top_k_examples,
        ozon_index_path=OZON_INDEX_PATH if use_ozon else None,
        legacy_index_path=index_path,
    )

    requires_chat_redirect_flag = requires_chat_redirect(review)
    wrong_product_flag = review_about_wrong_product(review)
    wrong_application_flag = review_about_wrong_application(review)
    product_used_flag = review_indicates_product_used(review)

    if requires_chat_redirect_flag:
        return GenerationResult(
            answer=build_damage_redirect_answer(),
            examples=search_result.entries,
            is_new_question=search_result.is_new_question,
            best_match_score=search_result.best_score,
            reused_from_base=False,
            knowledge_source=knowledge_source,
        )

    if wrong_product_flag:
        return GenerationResult(
            answer=build_wrong_product_answer(),
            examples=search_result.entries,
            is_new_question=search_result.is_new_question,
            best_match_score=search_result.best_score,
            reused_from_base=False,
            knowledge_source=knowledge_source,
        )

    if wrong_application_flag and is_general_purpose_product(resolved_product):
        return GenerationResult(
            answer=build_general_purpose_misapplication_answer(resolved_product),
            examples=search_result.entries,
            is_new_question=search_result.is_new_question,
            best_match_score=search_result.best_score,
            reused_from_base=False,
            knowledge_source=knowledge_source,
        )

    if (
        search_result.can_reuse_directly
        and search_result.best_example
        and not requires_chat_redirect_flag
        and not wrong_product_flag
        and not wrong_application_flag
        and not product_used_flag
        and _example_fits_review(review, rating, search_result.best_example.entry)
    ):
        answer = ensure_signature(search_result.best_example.entry.answer)
        return GenerationResult(
            answer=answer,
            examples=search_result.entries,
            is_new_question=False,
            best_match_score=search_result.best_score,
            reused_from_base=True,
            knowledge_source=knowledge_source,
        )

    best_entry = search_result.best_example.entry if search_result.best_example else None
    reference_answer = (
        best_entry.answer
        if best_entry and _example_fits_review(review, rating, best_entry)
        else None
    )
    messages = build_messages(
        review=review,
        examples=_examples_for_prompt(search_result.examples, rating),
        product_name=resolved_product,
        sku=sku,
        rating=rating,
        is_new_question=search_result.is_new_question,
        reference_answer=reference_answer,
        requires_chat_redirect=requires_chat_redirect_flag,
        wrong_product=wrong_product_flag,
        product_used=product_used_flag,
        wrong_application=wrong_application_flag,
    )
    answer = ensure_signature(chat_completion(messages, cfg))
    if answer_is_inconsistent_with_review(review, answer, rating, resolved_product):
        messages = [
            *messages,
            {
                "role": "user",
                "content": (
                    "Предыдущий текст не про тему этого отзыва. Напиши ответ заново "
                    "только по претензии из текста покупателя. Без «жаль», извинений "
                    "и без пересказа отзыва."
                ),
            },
        ]
        answer = ensure_signature(chat_completion(messages, cfg))
    return GenerationResult(
        answer=answer,
        examples=search_result.entries,
        is_new_question=search_result.is_new_question,
        best_match_score=search_result.best_score,
        reused_from_base=False,
        knowledge_source=knowledge_source,
    )


def generate_answer(
    review: str,
    product_name: str | None = None,
    sku: str | None = None,
    rating: int | None = None,
    index_path: Path = INDEX_PATH,
    cfg: DeepSeekConfig | None = None,
) -> str:
    return generate_answer_with_context(
        review=review,
        product_name=product_name,
        sku=sku,
        rating=rating,
        index_path=index_path,
        cfg=cfg,
    ).answer


def search_examples_only(
    review: str,
    product_name: str | None = None,
    sku: str | None = None,
    rating: int | None = None,
    index_path: Path = INDEX_PATH,
    top_k: int = 5,
) -> list[KnowledgeEntry]:
    return _search(review, product_name, sku, rating, index_path, top_k).entries


def main() -> None:
    parser = argparse.ArgumentParser(description="Сгенерировать ответ через DeepSeek")
    parser.add_argument("--review", required=True, help="Текст негативного отзыва")
    parser.add_argument("--product", default=None, help="Название товара")
    parser.add_argument("--sku", default=None, help="SKU товара")
    parser.add_argument("--rating", type=int, default=None, help="Оценка 1-5")
    parser.add_argument("--index", type=Path, default=INDEX_PATH)
    args = parser.parse_args()

    if not args.sku and not args.product:
        raise SystemExit("Укажите --sku или --product (приоритет у SKU).")

    result = generate_answer_with_context(
        review=args.review,
        product_name=args.product,
        sku=args.sku,
        rating=args.rating,
        index_path=args.index,
    )
    print("[База знаний]")
    if result.is_new_question:
        print("[Ответ на новый вопрос]")
    elif result.reused_from_base:
        print("[Ответ из базы знаний]")
    print(result.answer)


if __name__ == "__main__":
    main()
