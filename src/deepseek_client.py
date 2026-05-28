"""Клиент DeepSeek API (OpenAI-совместимый формат)."""

from __future__ import annotations

from openai import OpenAI

from src.config import DeepSeekConfig


def create_client(cfg: DeepSeekConfig) -> OpenAI:
    return OpenAI(api_key=cfg.api_key, base_url=cfg.base_url)


def chat_completion(
    messages: list[dict[str, str]],
    cfg: DeepSeekConfig,
    temperature: float | None = None,
) -> str:
    client = create_client(cfg)
    response = client.chat.completions.create(
        model=cfg.model,
        messages=messages,
        temperature=cfg.temperature if temperature is None else temperature,
        max_tokens=cfg.max_tokens,
    )
    return response.choices[0].message.content.strip()
