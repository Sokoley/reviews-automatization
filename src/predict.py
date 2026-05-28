"""Генерация ответа на негативный отзыв через DeepSeek API + RAG."""

from __future__ import annotations

import argparse
from dataclasses import dataclass
from pathlib import Path

from src.config import DeepSeekConfig, INDEX_PATH
from src.deepseek_client import chat_completion
from src.knowledge_base import KnowledgeBase, KnowledgeEntry, SearchResult
from src.prompts import (
    build_damage_redirect_answer,
    build_general_purpose_misapplication_answer,
    build_messages,
    build_wrong_product_answer,
    ensure_signature,
)
from src.review_policy import (
    answer_is_inconsistent_with_review,
    is_general_purpose_product,
    requires_chat_redirect,
    review_about_wrong_application,
    review_about_wrong_product,
    review_indicates_product_used,
)

KNOWN_TEMPERATURE = 0.1
NEW_QUESTION_TEMPERATURE = 0.25


@dataclass
class GenerationResult:
    answer: str
    examples: list[KnowledgeEntry]
    is_new_question: bool
    best_match_score: float
    reused_from_base: bool


def _search(
    review: str,
    product_name: str | None,
    sku: str | None,
    rating: int | None,
    index_path: Path,
    top_k: int,
) -> SearchResult:
    kb = KnowledgeBase.load(index_path)
    return kb.search_with_scores(
        review=review,
        product_name=product_name,
        sku=sku,
        rating=rating,
        top_k=top_k,
    )


def generate_answer_with_context(
    review: str,
    product_name: str | None = None,
    sku: str | None = None,
    rating: int | None = None,
    index_path: Path = INDEX_PATH,
    cfg: DeepSeekConfig | None = None,
) -> GenerationResult:
    cfg = cfg or DeepSeekConfig.from_env()
    kb = KnowledgeBase.load(index_path)
    resolved_product = kb.resolve_product_name(product_name, sku)
    if not sku and not resolved_product:
        raise ValueError(
            "Укажите SKU или название товара, по которому можно определить позицию в базе знаний."
        )

    search_result = kb.search_with_scores(
        review=review,
        product_name=resolved_product,
        sku=sku,
        rating=rating,
        top_k=cfg.top_k_examples,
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
        )

    if wrong_product_flag:
        return GenerationResult(
            answer=build_wrong_product_answer(),
            examples=search_result.entries,
            is_new_question=search_result.is_new_question,
            best_match_score=search_result.best_score,
            reused_from_base=False,
        )

    if wrong_application_flag and is_general_purpose_product(resolved_product):
        return GenerationResult(
            answer=build_general_purpose_misapplication_answer(resolved_product),
            examples=search_result.entries,
            is_new_question=search_result.is_new_question,
            best_match_score=search_result.best_score,
            reused_from_base=False,
        )

    if (
        search_result.can_reuse_directly
        and search_result.best_example
        and not requires_chat_redirect_flag
        and not wrong_product_flag
        and not wrong_application_flag
        and not product_used_flag
        and not answer_is_inconsistent_with_review(
            review, search_result.best_example.entry.answer
        )
    ):
        answer = ensure_signature(search_result.best_example.entry.answer)
        return GenerationResult(
            answer=answer,
            examples=search_result.entries,
            is_new_question=False,
            best_match_score=search_result.best_score,
            reused_from_base=True,
        )

    reference_answer = (
        search_result.best_example.entry.answer if search_result.best_example else None
    )
    messages = build_messages(
        review=review,
        examples=search_result.examples,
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
    temperature = (
        NEW_QUESTION_TEMPERATURE
        if search_result.is_new_question
        or requires_chat_redirect_flag
        or wrong_product_flag
        or wrong_application_flag
        or product_used_flag
        else KNOWN_TEMPERATURE
    )
    answer = ensure_signature(chat_completion(messages, cfg, temperature=temperature))
    return GenerationResult(
        answer=answer,
        examples=search_result.entries,
        is_new_question=search_result.is_new_question,
        best_match_score=search_result.best_score,
        reused_from_base=False,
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
    parser = argparse.ArgumentParser(description="Сгенерировать ответ через DeepSeek API")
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
    if result.is_new_question:
        print("[Ответ на новый вопрос]")
    elif result.reused_from_base:
        print("[Ответ из базы знаний]")
    print(result.answer)


if __name__ == "__main__":
    main()
