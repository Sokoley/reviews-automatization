"""Клиент Ozon Seller API для загрузки и отправки ответов на отзывы."""

from __future__ import annotations

import asyncio
import os
from dataclasses import dataclass
from typing import Any

import httpx

BASE_URL = "https://api-seller.ozon.ru"
DEFAULT_LIST_PATH = os.getenv("OZON_REVIEW_LIST_PATH", "/v2/review/list")
DEFAULT_REPLY_PATH = os.getenv("OZON_REVIEW_REPLY_PATH", "/v1/review/comment/create")
FALLBACK_LIST_PATH = "/v1/review/list"
MAX_SCAN_PAGES = int(os.getenv("OZON_MAX_SCAN_PAGES", "280"))
MIN_RATING = 1
MAX_RATING = 3


@dataclass(frozen=True)
class OzonConfig:
    client_id: str
    api_key: str
    review_list_path: str = DEFAULT_LIST_PATH
    review_reply_path: str = DEFAULT_REPLY_PATH

    @classmethod
    def from_env(cls) -> "OzonConfig":
        client_id = os.getenv("OZON_CLIENT_ID", "").strip()
        api_key = os.getenv("OZON_API_KEY", "").strip()
        if not client_id or not api_key:
            raise ValueError(
                "Не заданы OZON_CLIENT_ID и OZON_API_KEY. Добавьте их в файл .env"
            )
        return cls(
            client_id=client_id,
            api_key=api_key,
            review_list_path=os.getenv("OZON_REVIEW_LIST_PATH", DEFAULT_LIST_PATH).strip()
            or DEFAULT_LIST_PATH,
            review_reply_path=os.getenv("OZON_REVIEW_REPLY_PATH", DEFAULT_REPLY_PATH).strip()
            or DEFAULT_REPLY_PATH,
        )

    @classmethod
    def is_configured(cls) -> bool:
        return bool(os.getenv("OZON_CLIENT_ID", "").strip()) and bool(
            os.getenv("OZON_API_KEY", "").strip()
        )

    @classmethod
    def replies_enabled(cls) -> bool:
        value = os.getenv("OZON_SEND_REPLIES", "true").strip().lower()
        return value not in {"0", "false", "no", "off"}


@dataclass
class OzonReview:
    id: str
    text: str
    rating: int | None
    sku: str | None
    product_name: str | None
    published_at: str | None
    status: str | None


class OzonApiError(Exception):
    def __init__(self, message: str, status_code: int | None = None):
        super().__init__(message)
        self.status_code = status_code


class OzonClient:
    def __init__(self, cfg: OzonConfig):
        self.cfg = cfg
        self._product_names: dict[str, str | None] = {}

    def _headers(self) -> dict[str, str]:
        return {
            "Client-Id": self.cfg.client_id,
            "Api-Key": self.cfg.api_key,
            "Content-Type": "application/json",
        }

    async def _post(self, path: str, body: dict[str, Any]) -> dict[str, Any]:
        delay = 0.6
        response = None
        for attempt in range(6):
            async with httpx.AsyncClient(base_url=BASE_URL, timeout=30.0) as client:
                response = await client.post(path, json=body, headers=self._headers())
            if response.status_code != 429 or attempt == 5:
                break
            await asyncio.sleep(delay)
            delay = min(delay * 2, 8)

        if response.status_code >= 400:
            detail = response.text.strip() or response.reason_phrase
            raise OzonApiError(
                f"Ozon API {path}: HTTP {response.status_code} — {detail}",
                status_code=response.status_code,
            )

        payload = response.json()
        if not isinstance(payload, dict):
            raise OzonApiError(f"Ozon API {path}: неожиданный формат ответа")
        return payload

    async def _post_review_list(self, body: dict[str, Any]) -> dict[str, Any]:
        try:
            return await self._post(self.cfg.review_list_path, body)
        except OzonApiError as exc:
            if (
                exc.status_code == 404
                and self.cfg.review_list_path != FALLBACK_LIST_PATH
            ):
                fallback_body = {
                    key: value
                    for key, value in body.items()
                    if key != "filter"
                }
                fallback_body["status"] = "UNPROCESSED"
                return await self._post(FALLBACK_LIST_PATH, fallback_body)
            raise

    @staticmethod
    def _build_list_body(
        *,
        limit: int,
        last_id: str | None,
        list_path: str,
    ) -> dict[str, Any]:
        page_size = max(20, min(limit, 100))
        body: dict[str, Any] = {
            "limit": page_size,
            "sort_dir": "DESC",
        }
        if last_id:
            body["last_id"] = last_id

        if list_path.endswith("/v2/review/list"):
            body["filter"] = {"is_answered": False}
        else:
            body["status"] = "UNPROCESSED"
        return body

    @staticmethod
    def _extract_reviews(payload: dict[str, Any]) -> tuple[list[dict[str, Any]], bool, str | None]:
        reviews = payload.get("reviews") or payload.get("result", {}).get("reviews") or []
        if not isinstance(reviews, list):
            reviews = []

        has_next = bool(payload.get("has_next"))
        last_id = payload.get("last_id")
        if last_id is not None:
            last_id = str(last_id)
        return reviews, has_next, last_id

    @staticmethod
    def _is_unanswered(raw: dict[str, Any]) -> bool:
        status = str(raw.get("status", "")).upper()
        if status == "PROCESSED":
            return False
        if status == "UNPROCESSED":
            return True

        comments_amount = raw.get("comments_amount")
        if isinstance(comments_amount, int):
            return comments_amount == 0

        answers = raw.get("answers") or raw.get("answer")
        if answers:
            return False
        return True

    @staticmethod
    def _matches_display_criteria(raw: dict[str, Any]) -> bool:
        if not OzonClient._is_unanswered(raw):
            return False

        text = str(raw.get("text") or "").strip()
        if not text:
            return False

        rating_raw = raw.get("rating")
        if rating_raw is None:
            return False
        try:
            rating = int(rating_raw)
        except (TypeError, ValueError):
            return False
        return MIN_RATING <= rating <= MAX_RATING

    async def fetch_unanswered_reviews(self, limit: int = 300) -> list[OzonReview]:
        limit = max(1, min(limit, 300))
        collected: list[dict[str, Any]] = []
        last_id: str | None = None
        active_path = self.cfg.review_list_path
        pages_fetched = 0

        while len(collected) < limit and pages_fetched < MAX_SCAN_PAGES:
            body = self._build_list_body(
                limit=100,
                last_id=last_id,
                list_path=active_path,
            )
            try:
                payload = await self._post_review_list(body)
            except OzonApiError as exc:
                if (
                    exc.status_code == 404
                    and active_path != FALLBACK_LIST_PATH
                ):
                    active_path = FALLBACK_LIST_PATH
                    continue
                raise
            reviews, has_next, last_id = self._extract_reviews(payload)
            pages_fetched += 1

            if not reviews:
                break

            for item in reviews:
                if not isinstance(item, dict):
                    continue
                if not self._matches_display_criteria(item):
                    continue
                collected.append(item)
                if len(collected) >= limit:
                    break

            if not has_next or not last_id:
                break
            await asyncio.sleep(0.35)

        unique_skus = {
            str(item.get("sku"))
            for item in collected
            if item.get("sku") is not None
        }
        await self._prefetch_product_names(unique_skus)
        self._fill_product_names_from_knowledge_base(unique_skus)

        return [self._to_review(item) for item in collected[:limit]]

    async def post_review_reply(
        self,
        review_id: str,
        text: str,
        *,
        mark_as_processed: bool = True,
    ) -> str | None:
        """Публикует ответ на отзыв. Требует Premium Plus у продавца."""
        cleaned = text.strip()
        if not cleaned:
            raise ValueError("Текст ответа не может быть пустым")

        body = {
            "review_id": review_id,
            "text": cleaned,
            "mark_review_as_processed": mark_as_processed,
        }
        payload = await self._post(self.cfg.review_reply_path, body)
        comment_id = payload.get("comment_id")
        if comment_id is None and isinstance(payload.get("result"), dict):
            comment_id = payload["result"].get("comment_id")
        return str(comment_id) if comment_id is not None else None

    async def resolve_product_names(self, skus: set[str]) -> dict[str, str | None]:
        await self._prefetch_product_names(skus)
        return {sku: self._product_names.get(sku) for sku in skus}

    async def _prefetch_product_names(self, skus: set[str]) -> None:
        pending = [sku for sku in skus if sku not in self._product_names]
        if not pending:
            return

        chunk_size = 100
        for start in range(0, len(pending), chunk_size):
            chunk = pending[start : start + chunk_size]
            try:
                payload = await self._post(
                    "/v3/product/info/list",
                    {"sku": chunk},
                )
            except OzonApiError:
                for sku in chunk:
                    self._product_names.setdefault(sku, None)
                continue

            items = payload.get("items") or []
            if not isinstance(items, list):
                items = []

            chunk_names = self._extract_names_from_product_items(items)
            for sku in chunk:
                self._product_names[sku] = chunk_names.get(sku)

    @staticmethod
    def _extract_names_from_product_items(items: list[dict[str, Any]]) -> dict[str, str]:
        names: dict[str, str] = {}

        for item in items:
            if not isinstance(item, dict):
                continue

            name = OzonClient._pick_product_name(item)
            if not name:
                continue

            sku_keys: set[str] = set()
            top_sku = item.get("sku")
            if top_sku is not None:
                sku_keys.add(str(top_sku))

            sources = item.get("sources") or []
            if isinstance(sources, list):
                for source in sources:
                    if not isinstance(source, dict):
                        continue
                    source_sku = source.get("sku")
                    if source_sku is not None:
                        sku_keys.add(str(source_sku))

            for sku in sku_keys:
                names[sku] = name

        return names

    @staticmethod
    def _pick_product_name(item: dict[str, Any]) -> str | None:
        for key in ("name", "offer_name", "title"):
            value = item.get(key)
            if isinstance(value, str) and value.strip():
                return value.strip()
        return None

    def _fill_product_names_from_knowledge_base(self, skus: set[str]) -> None:
        missing = [sku for sku in skus if not self._product_names.get(sku)]
        if not missing:
            return

        try:
            from src.config import INDEX_PATH, OZON_INDEX_PATH
            from src.knowledge_base import KnowledgeBase

            bases = []
            for path in (OZON_INDEX_PATH, INDEX_PATH):
                if path.exists():
                    bases.append(KnowledgeBase.load(path))
        except Exception:
            return

        if not bases:
            return

        for sku in missing:
            for kb in bases:
                product_name = kb.resolve_product_name(product_name=None, sku=sku)
                if product_name:
                    self._product_names[sku] = product_name
                    break

    async def _fetch_product_name(self, sku: str) -> str | None:
        try:
            payload = await self._post("/v3/product/info/list", {"sku": [sku]})
        except OzonApiError:
            return None

        items = payload.get("items") or []
        if not isinstance(items, list) or not items:
            return None

        return self._extract_names_from_product_items(items).get(sku)

    def _to_review(self, raw: dict[str, Any]) -> OzonReview:
        review_id = str(raw.get("id", ""))
        text = str(raw.get("text") or "").strip()
        rating_raw = raw.get("rating")
        rating = int(rating_raw) if rating_raw is not None else None
        sku_raw = raw.get("sku")
        sku = str(sku_raw) if sku_raw is not None else None
        product_name = self._product_names.get(sku) if sku else None
        published_at = raw.get("published_at")
        status = raw.get("status")
        if status is not None:
            status = str(status)

        return OzonReview(
            id=review_id,
            text=text,
            rating=rating,
            sku=sku,
            product_name=product_name,
            published_at=str(published_at) if published_at else None,
            status=status,
        )
