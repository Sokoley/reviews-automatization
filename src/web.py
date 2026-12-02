"""Веб-интерфейс для тестирования генерации ответов."""

from __future__ import annotations

import os
import time
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from src.config import INDEX_PATH, OZON_INDEX_PATH, PROJECT_ROOT, DeepSeekConfig
from src.ozon_client import OzonApiError, OzonClient, OzonConfig
from src.predict import generate_answer_with_context, select_search_result

WEB_DIR = PROJECT_ROOT / "web"
app = FastAPI(title="ВМПАВТО — ответы на отзывы", version="1.3.0")
app.mount("/static", StaticFiles(directory=WEB_DIR), name="static")

OZON_REVIEWS_CACHE_TTL = int(os.getenv("OZON_REVIEWS_CACHE_TTL", "60"))
_ozon_reviews_cache: dict[str, object] = {"expires_at": 0.0, "items": []}


class GenerateRequest(BaseModel):
    review: str = Field(..., min_length=1, max_length=5000)
    product_name: str | None = Field(default=None, max_length=500)
    sku: str | None = Field(default=None, max_length=100)
    rating: int | None = Field(default=None, ge=1, le=5)
    rag_only: bool = False


class ExampleResponse(BaseModel):
    product_name: str | None
    sku: str | None
    rating: int | None
    review: str
    answer: str


class GenerateResponse(BaseModel):
    answer: str | None
    examples: list[ExampleResponse]
    model: str | None
    rag_only: bool
    is_new_question: bool = False
    reused_from_base: bool = False
    best_match_score: float | None = None
    knowledge_source: str | None = None


class StatusResponse(BaseModel):
    index_ready: bool
    api_key_set: bool
    model: str
    entries_hint: str
    ozon_api_set: bool
    ozon_replies_enabled: bool = False


class OzonReviewResponse(BaseModel):
    id: str
    text: str
    rating: int | None
    sku: str | None
    product_name: str | None
    published_at: str | None
    status: str | None


class OzonReviewsResponse(BaseModel):
    reviews: list[OzonReviewResponse]
    total: int
    cached: bool
    read_only: bool = False
    replies_enabled: bool = False


class OzonReplyItem(BaseModel):
    review_id: str = Field(..., min_length=1, max_length=100)
    text: str = Field(..., min_length=1, max_length=5000)


class OzonReplyBatchRequest(BaseModel):
    replies: list[OzonReplyItem] = Field(..., min_length=1, max_length=100)


class OzonReplyResult(BaseModel):
    review_id: str
    ok: bool
    error: str | None = None
    comment_id: str | None = None


class OzonReplyBatchResponse(BaseModel):
    results: list[OzonReplyResult]
    sent: int
    failed: int


def _entry_to_dict(entry) -> ExampleResponse:
    return ExampleResponse(
        product_name=entry.product_name,
        sku=entry.sku,
        rating=entry.rating,
        review=entry.review,
        answer=entry.answer,
    )


def _ozon_review_to_dict(review) -> OzonReviewResponse:
    return OzonReviewResponse(
        id=review.id,
        text=review.text,
        rating=review.rating,
        sku=review.sku,
        product_name=review.product_name,
        published_at=review.published_at,
        status=review.status,
    )


async def _load_ozon_reviews(limit: int, force_refresh: bool) -> tuple[list[OzonReviewResponse], bool]:
    now = time.time()
    cached_items = _ozon_reviews_cache.get("items", [])
    expires_at = float(_ozon_reviews_cache.get("expires_at", 0.0))

    if (
        not force_refresh
        and isinstance(cached_items, list)
        and cached_items
        and now < expires_at
    ):
        return cached_items[:limit], True

    cfg = OzonConfig.from_env()
    client = OzonClient(cfg)
    reviews = await client.fetch_unanswered_reviews(limit=limit)
    items = [_ozon_review_to_dict(review) for review in reviews]

    _ozon_reviews_cache["items"] = items
    _ozon_reviews_cache["expires_at"] = now + OZON_REVIEWS_CACHE_TTL
    return items, False


@app.get("/")
async def index() -> FileResponse:
    return FileResponse(WEB_DIR / "index.html")


@app.get("/api/status", response_model=StatusResponse)
async def status() -> StatusResponse:
    index_ready = INDEX_PATH.exists() or OZON_INDEX_PATH.exists()
    api_key_set = bool(os.getenv("DEEPSEEK_API_KEY", "").strip())
    model = os.getenv("DEEPSEEK_MODEL", "deepseek-chat")

    entries_hint = "не найден"
    if index_ready:
        try:
            from src.knowledge_base import KnowledgeBase

            if OZON_INDEX_PATH.exists():
                ozon_kb = KnowledgeBase.load(OZON_INDEX_PATH)
                entries_hint = f"объединённая {len(ozon_kb.entries)}"
            elif INDEX_PATH.exists():
                legacy_kb = KnowledgeBase.load(INDEX_PATH)
                entries_hint = f"старая {len(legacy_kb.entries)}"
        except Exception:
            entries_hint = "нужна пересборка индекса"

    return StatusResponse(
        index_ready=index_ready,
        api_key_set=api_key_set,
        model=model,
        entries_hint=entries_hint,
        ozon_api_set=OzonConfig.is_configured(),
        ozon_replies_enabled=OzonConfig.is_configured() and OzonConfig.replies_enabled(),
    )


@app.get("/api/ozon/reviews", response_model=OzonReviewsResponse)
async def ozon_reviews(refresh: bool = False, limit: int = 300) -> OzonReviewsResponse:
    if not OzonConfig.is_configured():
        raise HTTPException(
            status_code=503,
            detail="Не заданы OZON_CLIENT_ID и OZON_API_KEY. Добавьте их в файл .env",
        )

    safe_limit = max(1, min(limit, 300))
    try:
        reviews, cached = await _load_ozon_reviews(safe_limit, force_refresh=refresh)
    except ValueError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except OzonApiError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(
            status_code=502,
            detail=f"Ошибка Ozon API: {exc}",
        ) from exc

    return OzonReviewsResponse(
        reviews=reviews,
        total=len(reviews),
        cached=cached,
        read_only=not OzonConfig.replies_enabled(),
        replies_enabled=OzonConfig.replies_enabled(),
    )


def _invalidate_ozon_reviews_cache() -> None:
    _ozon_reviews_cache["expires_at"] = 0.0


@app.post("/api/ozon/replies/send", response_model=OzonReplyBatchResponse)
async def send_ozon_replies(payload: OzonReplyBatchRequest) -> OzonReplyBatchResponse:
    if not OzonConfig.is_configured():
        raise HTTPException(
            status_code=503,
            detail="Не заданы OZON_CLIENT_ID и OZON_API_KEY. Добавьте их в файл .env",
        )

    if not OzonConfig.replies_enabled():
        raise HTTPException(
            status_code=403,
            detail="Отправка ответов в Ozon отключена. Установите OZON_SEND_REPLIES=true в .env",
        )

    cfg = OzonConfig.from_env()
    client = OzonClient(cfg)
    results: list[OzonReplyResult] = []

    for item in payload.replies:
        try:
            comment_id = await client.post_review_reply(item.review_id, item.text)
            results.append(
                OzonReplyResult(
                    review_id=item.review_id,
                    ok=True,
                    comment_id=comment_id,
                )
            )
        except ValueError as exc:
            results.append(
                OzonReplyResult(
                    review_id=item.review_id,
                    ok=False,
                    error=str(exc),
                )
            )
        except OzonApiError as exc:
            results.append(
                OzonReplyResult(
                    review_id=item.review_id,
                    ok=False,
                    error=str(exc),
                )
            )
        except Exception as exc:
            results.append(
                OzonReplyResult(
                    review_id=item.review_id,
                    ok=False,
                    error=f"Ошибка Ozon API: {exc}",
                )
            )

    sent = sum(1 for item in results if item.ok)
    if sent:
        _invalidate_ozon_reviews_cache()

    return OzonReplyBatchResponse(
        results=results,
        sent=sent,
        failed=len(results) - sent,
    )


@app.post("/api/generate", response_model=GenerateResponse)
async def generate(payload: GenerateRequest) -> GenerateResponse:
    if not INDEX_PATH.exists() and not OZON_INDEX_PATH.exists():
        raise HTTPException(
            status_code=503,
            detail="Индекс базы знаний не найден. Запустите: python -m src.build_index",
        )

    review = payload.review.strip()
    product_name = payload.product_name.strip() if payload.product_name else None
    sku = payload.sku.strip() if payload.sku else None
    rating = payload.rating

    if not product_name and not sku:
        raise HTTPException(
            status_code=400,
            detail="Укажите SKU или название товара (приоритет у SKU).",
        )

    try:
        cfg = DeepSeekConfig.from_env()
        top_k = cfg.top_k_examples
    except ValueError:
        cfg = None
        top_k = int(os.getenv("TOP_K_EXAMPLES", "5"))

    if payload.rag_only:
        try:
            search_result, knowledge_source, _resolved = select_search_result(
                review=review,
                product_name=product_name,
                sku=sku,
                rating=rating,
                top_k=top_k,
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except FileNotFoundError as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc

        return GenerateResponse(
            answer=None,
            examples=[_entry_to_dict(e) for e in search_result.entries],
            model=None,
            rag_only=True,
            is_new_question=search_result.is_new_question,
            best_match_score=search_result.best_score,
            knowledge_source=knowledge_source,
        )

    if cfg is None:
        raise HTTPException(
            status_code=503,
            detail="Не задан DEEPSEEK_API_KEY. Добавьте ключ в файл .env",
        )

    try:
        result = generate_answer_with_context(
            review=review,
            product_name=product_name,
            sku=sku,
            rating=rating,
            cfg=cfg,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except FileNotFoundError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Ошибка DeepSeek API: {exc}") from exc

    return GenerateResponse(
        answer=result.answer,
        examples=[_entry_to_dict(e) for e in result.examples],
        model=cfg.model,
        rag_only=False,
        is_new_question=result.is_new_question,
        reused_from_base=result.reused_from_base,
        best_match_score=result.best_match_score,
        knowledge_source=result.knowledge_source,
    )


def main() -> None:
    import uvicorn

    host = os.getenv("WEB_HOST", "127.0.0.1")
    port = int(os.getenv("WEB_PORT", "8000"))
    uvicorn.run("src.web:app", host=host, port=port, reload=True)


if __name__ == "__main__":
    main()
