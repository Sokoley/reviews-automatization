"""Выгрузка ответов продавца на отзывы Ozon в отдельную базу знаний.

База не заменяет data/knowledge_base.json: это дополнительный источник
пар «отзыв + ответ» за скользящий год.
"""

from __future__ import annotations

import argparse
import asyncio
import json
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import httpx

from src.config import DATA_DIR
from src.ozon_client import OzonApiError, OzonClient, OzonConfig
from src.schema import (
    FIELD_ANSWER,
    FIELD_PRODUCT,
    FIELD_RATING,
    FIELD_REVIEW,
    FIELD_SKU,
    normalize_entry,
)

BASE_URL = "https://api-seller.ozon.ru"
REVIEW_LIST_PATH = "/v2/review/list"
COMMENT_LIST_PATH = "/v1/review/comment/list"
DEFAULT_OUTPUT = DATA_DIR / "ozon_knowledge_last_year.json"
CACHE_DIR = DATA_DIR / ".cache"
REVIEW_CACHE = CACHE_DIR / "ozon_processed_reviews_last_year.json"
PROGRESS_PATH = CACHE_DIR / "ozon_knowledge_last_year.progress.jsonl"
FIELD_DATE = "дата"
FIELD_REVIEW_ID = "id отзыва"


def _parse_time(value: str | None) -> datetime | None:
    if not value:
        return None
    text = value.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=timezone.utc)
    return parsed


def seller_answer(comments: list[dict[str, Any]]) -> str:
    owned: list[dict[str, Any]] = []
    for comment in comments:
        if not comment.get("is_owner"):
            continue
        if comment.get("is_rejected"):
            continue
        if comment.get("is_published") is False:
            continue
        text = str(comment.get("text") or "").strip()
        if not text:
            continue
        owned.append(comment)
    owned.sort(key=lambda item: str(item.get("published_at") or ""))
    return "\n\n".join(str(item.get("text") or "").strip() for item in owned)


class OzonKnowledgeFetcher:
    def __init__(self, cfg: OzonConfig, concurrency: int = 8):
        self.cfg = cfg
        self.concurrency = max(1, concurrency)
        self._client: httpx.AsyncClient | None = None

    def _headers(self) -> dict[str, str]:
        return {
            "Client-Id": self.cfg.client_id,
            "Api-Key": self.cfg.api_key,
            "Content-Type": "application/json",
        }

    async def __aenter__(self) -> "OzonKnowledgeFetcher":
        self._client = httpx.AsyncClient(
            base_url=BASE_URL,
            timeout=httpx.Timeout(40.0),
            limits=httpx.Limits(max_connections=self.concurrency + 4, max_keepalive_connections=self.concurrency),
            headers=self._headers(),
        )
        return self

    async def __aexit__(self, *exc: object) -> None:
        if self._client is not None:
            await self._client.aclose()

    async def _post(self, path: str, body: dict[str, Any]) -> dict[str, Any]:
        if self._client is None:
            raise RuntimeError("Клиент Ozon не открыт")

        delay = 1.0
        last_error: Exception | None = None
        for _ in range(6):
            response = await self._client.post(path, json=body)
            if response.status_code == 429 or response.status_code >= 500:
                last_error = OzonApiError(
                    f"Ozon API {path}: HTTP {response.status_code}",
                    status_code=response.status_code,
                )
                await asyncio.sleep(delay)
                delay = min(delay * 2, 30)
                continue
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

        raise last_error or OzonApiError(f"Ozon API {path}: не удалось выполнить запрос")

    async def list_processed_reviews(
        self,
        published_from: datetime,
        published_to: datetime,
        limit: int | None = None,
    ) -> list[dict[str, Any]]:
        collected: list[dict[str, Any]] = []
        last_id = ""
        pages = 0

        while True:
            body: dict[str, Any] = {
                "filters": {
                    "published_from": published_from.strftime("%Y-%m-%dT%H:%M:%SZ"),
                    "published_to": published_to.strftime("%Y-%m-%dT%H:%M:%SZ"),
                    "status": "PROCESSED",
                    "order_status": "ALL",
                },
                "limit": 100,
                "sort_dir": "DESC",
            }
            if last_id:
                body["last_id"] = last_id

            payload = await self._post(REVIEW_LIST_PATH, body)
            reviews = payload.get("reviews") or []
            if not isinstance(reviews, list) or not reviews:
                break

            pages += 1
            for item in reviews:
                if not isinstance(item, dict):
                    continue
                collected.append(
                    {
                        "id": str(item.get("id") or ""),
                        "text": str(item.get("text") or "").strip(),
                        "rating": item.get("rating"),
                        "sku": item.get("sku"),
                        "published_at": item.get("published_at"),
                        "comments_amount": int(item.get("comments_amount") or 0),
                    }
                )
                if limit is not None and len(collected) >= limit:
                    return collected

            if pages % 20 == 0:
                oldest = collected[-1].get("published_at")
                print(f"Список отзывов: {len(collected)}, страница {pages}, до {oldest}", flush=True)

            if not payload.get("has_next") or not payload.get("last_id"):
                break
            last_id = str(payload["last_id"])
            if pages >= 2000:
                print("Остановлена выгрузка списка: достигнут предел 2000 страниц", flush=True)
                break

        return collected

    async def fetch_comments(self, review_id: str) -> list[dict[str, Any]]:
        payload = await self._post(
            COMMENT_LIST_PATH,
            {
                "review_id": review_id,
                "limit": 100,
                "offset": 0,
                "sort_dir": "ASC",
            },
        )
        comments = payload.get("comments") or []
        if not isinstance(comments, list):
            return []
        return [item for item in comments if isinstance(item, dict)]


def _load_progress(path: Path) -> dict[str, dict[str, Any]]:
    if not path.exists():
        return {}
    done: dict[str, dict[str, Any]] = {}
    with path.open("r", encoding="utf-8") as handle:
        for line in handle:
            line = line.strip()
            if not line:
                continue
            item = json.loads(line)
            review_id = str(item.get(FIELD_REVIEW_ID) or "")
            if review_id:
                done[review_id] = item
    return done


def _review_record(raw: dict[str, Any], answer: str, product_name: str | None) -> dict[str, Any]:
    entry = normalize_entry(
        {
            FIELD_PRODUCT: product_name,
            FIELD_SKU: raw.get("sku"),
            FIELD_RATING: raw.get("rating"),
            FIELD_REVIEW: raw.get("text"),
            FIELD_ANSWER: answer,
        }
    )
    entry[FIELD_DATE] = raw.get("published_at")
    entry[FIELD_REVIEW_ID] = raw.get("id")
    return entry


async def build_knowledge(
    *,
    output_path: Path,
    days: int,
    limit: int | None,
    concurrency: int,
    refresh_list: bool,
) -> dict[str, Any]:
    now = datetime.now(timezone.utc)
    published_to = now
    published_from = now - timedelta(days=days)
    cfg = OzonConfig.from_env()

    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    reviews: list[dict[str, Any]]
    if REVIEW_CACHE.exists() and not refresh_list and limit is None:
        with REVIEW_CACHE.open("r", encoding="utf-8") as handle:
            reviews = json.load(handle)
        print(f"Список отзывов взят из кэша: {len(reviews)}", flush=True)
    else:
        async with OzonKnowledgeFetcher(cfg, concurrency=concurrency) as fetcher:
            reviews = await fetcher.list_processed_reviews(published_from, published_to, limit=limit)
        if limit is None:
            with REVIEW_CACHE.open("w", encoding="utf-8") as handle:
                json.dump(reviews, handle, ensure_ascii=False)
        print(f"Получено обработанных отзывов: {len(reviews)}", flush=True)

    candidates = [
        item
        for item in reviews
        if item.get("id") and item.get("text") and int(item.get("comments_amount") or 0) > 0
    ]
    progress = _load_progress(PROGRESS_PATH) if limit is None else {}
    pending = [item for item in candidates if item["id"] not in progress]
    print(
        f"С текстом и комментариями: {len(candidates)}, уже собрано: {len(progress)}, осталось: {len(pending)}",
        flush=True,
    )

    stats: Counter[str] = Counter()
    stats["reviews"] = len(reviews)
    stats["candidates"] = len(candidates)
    semaphore = asyncio.Semaphore(concurrency)
    ozon = OzonClient(cfg)

    async with OzonKnowledgeFetcher(cfg, concurrency=concurrency) as fetcher:
        progress_handle = PROGRESS_PATH.open("a", encoding="utf-8") if limit is None else None

        async def one(raw: dict[str, Any]) -> dict[str, Any] | None:
            async with semaphore:
                try:
                    comments = await fetcher.fetch_comments(str(raw["id"]))
                except OzonApiError as exc:
                    stats["comment_errors"] += 1
                    print(f"Ошибка комментариев {raw['id']}: {exc}", flush=True)
                    return None
            answer = seller_answer(comments)
            if not answer:
                stats["no_seller_answer"] += 1
                return None
            stats["saved"] += 1
            return _review_record(raw, answer, None)

        batch_size = 200
        try:
            for start in range(0, len(pending), batch_size):
                batch = pending[start : start + batch_size]
                results = await asyncio.gather(*(one(item) for item in batch))
                for raw, record in zip(batch, results):
                    if record is None:
                        if limit is None and progress_handle is not None:
                            marker = {FIELD_REVIEW_ID: raw["id"], "_skip": True}
                            progress[raw["id"]] = marker
                            progress_handle.write(json.dumps(marker, ensure_ascii=False) + "\n")
                        continue
                    progress[raw["id"]] = record
                    if progress_handle is not None:
                        progress_handle.write(json.dumps(record, ensure_ascii=False) + "\n")
                if progress_handle is not None:
                    progress_handle.flush()
                done = min(start + batch_size, len(pending))
                print(
                    f"Ответы: {done}/{len(pending)}, сохранено {stats['saved']}, без ответа продавца {stats['no_seller_answer']}, ошибок {stats['comment_errors']}",
                    flush=True,
                )
        finally:
            if progress_handle is not None:
                progress_handle.close()

    records = [item for item in progress.values() if not item.get("_skip") and item.get(FIELD_ANSWER)]
    skus = {str(item[FIELD_SKU]) for item in records if item.get(FIELD_SKU)}
    names = await ozon.resolve_product_names(skus)
    named = 0
    for item in records:
        sku = item.get(FIELD_SKU)
        if not sku:
            continue
        product_name = names.get(str(sku))
        if product_name:
            item[FIELD_PRODUCT] = product_name
            named += 1

    records.sort(key=lambda item: str(item.get(FIELD_DATE) or ""), reverse=True)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    with output_path.open("w", encoding="utf-8") as handle:
        json.dump(records, handle, ensure_ascii=False, indent=2)

    ratings = Counter(item.get(FIELD_RATING) for item in records)
    meta = {
        "period_from": published_from.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "period_to": published_to.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "processed_reviews": len(reviews),
        "entries": len(records),
        "with_product_name": named,
        "ratings": {str(key): value for key, value in sorted(ratings.items(), key=lambda pair: str(pair[0]))},
        "no_seller_answer": stats["no_seller_answer"],
        "comment_errors": stats["comment_errors"],
        "output": str(output_path),
    }
    meta_path = output_path.with_suffix(".meta.json")
    with meta_path.open("w", encoding="utf-8") as handle:
        json.dump(meta, handle, ensure_ascii=False, indent=2)
    print(json.dumps(meta, ensure_ascii=False, indent=2), flush=True)
    return meta


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Собрать дополнительную базу знаний из ответов на отзывы Ozon за последний год"
    )
    parser.add_argument("--days", type=int, default=365, help="Глубина выгрузки в днях")
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument("--limit", type=int, default=None, help="Ограничить число отзывов, для проверки")
    parser.add_argument("--concurrency", type=int, default=8)
    parser.add_argument("--refresh-list", action="store_true", help="Заново запросить список отзывов")
    args = parser.parse_args()

    if args.days < 1:
        raise SystemExit("--days должен быть больше 0")

    asyncio.run(
        build_knowledge(
            output_path=args.output,
            days=args.days,
            limit=args.limit,
            concurrency=args.concurrency,
            refresh_list=args.refresh_list,
        )
    )


if __name__ == "__main__":
    main()
