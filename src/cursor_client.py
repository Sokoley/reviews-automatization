"""Генерация текста ответа через Cursor Cloud Agents API."""

from __future__ import annotations

import time

import httpx

from src.config import CursorConfig
from src.prompts import sanitize_answer_text

_API_BASE = "https://api.cursor.com"
_TERMINAL_STATUSES = {"FINISHED", "ERROR", "CANCELLED", "EXPIRED"}
_POLL_SECONDS = 2.0
_WAIT_SECONDS = 180.0


def _prompt_from_messages(messages: list[dict[str, str]]) -> str:
    parts = [message["content"] for message in messages]
    parts.append(
        "Не используй инструменты, не создавай файлы и не меняй код. "
        "В ответе не должно быть рассуждений, пояснений и текста на английском. "
        "Первая строка — «Здравствуйте!». После подписи ничего не пиши."
    )
    return "\n\n".join(parts)


def _strip_fences(text: str) -> str:
    cleaned = text.strip()
    if not cleaned.startswith("```"):
        return cleaned
    lines = [line for line in cleaned.splitlines() if not line.startswith("```")]
    return "\n".join(lines).strip()


def _raise_for_status(response: httpx.Response) -> None:
    if response.status_code < 400:
        return
    detail = response.text.strip()
    if len(detail) > 500:
        detail = detail[:500]
    raise RuntimeError(f"Cursor API {response.status_code}: {detail}")


def chat_completion(
    messages: list[dict[str, str]],
    cfg: CursorConfig,
    temperature: float | None = None,
) -> str:
    del temperature
    auth = (cfg.api_key, "")
    body = {
        "name": "Ответ на отзыв",
        "prompt": {"text": _prompt_from_messages(messages)},
        "model": {"id": cfg.model},
    }
    with httpx.Client(base_url=_API_BASE, timeout=60) as client:
        created = client.post("/v1/agents", json=body, auth=auth)
        _raise_for_status(created)
        payload = created.json()
        agent_id = payload["agent"]["id"]
        run_id = payload["run"]["id"]
        try:
            text = _wait_for_result(client, auth, agent_id, run_id)
        finally:
            client.delete(f"/v1/agents/{agent_id}", auth=auth)
    return _strip_fences(sanitize_answer_text(text))


def _wait_for_result(
    client: httpx.Client,
    auth: tuple[str, str],
    agent_id: str,
    run_id: str,
) -> str:
    deadline = time.monotonic() + _WAIT_SECONDS
    while True:
        response = client.get(f"/v1/agents/{agent_id}/runs/{run_id}", auth=auth)
        _raise_for_status(response)
        run = response.json()
        status = str(run.get("status") or "")
        if status in _TERMINAL_STATUSES:
            if status != "FINISHED":
                detail = (run.get("result") or "").strip() or status
                raise RuntimeError(f"Cursor API завершился со статусом {status}: {detail}")
            text = (run.get("result") or "").strip()
            if not text:
                raise RuntimeError("Cursor API вернул пустой ответ.")
            return text
        if time.monotonic() >= deadline:
            raise RuntimeError("Cursor API не успел ответить за 3 минуты.")
        time.sleep(_POLL_SECONDS)
