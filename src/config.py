"""Настройки приложения из переменных окружения."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = PROJECT_ROOT / "data"
KNOWLEDGE_BASE_PATH = DATA_DIR / "knowledge_base.json"
INDEX_PATH = DATA_DIR / "knowledge_index.pkl"
OZON_KNOWLEDGE_BASE_PATH = DATA_DIR / "ozon_knowledge_last_year.json"
OZON_INDEX_PATH = DATA_DIR / "ozon_knowledge_index.pkl"


@dataclass(frozen=True)
class CursorConfig:
    api_key: str
    model: str
    top_k_examples: int

    @classmethod
    def from_env(cls) -> "CursorConfig":
        api_key = os.getenv("CURSOR_API_KEY", "").strip()
        if not api_key:
            raise ValueError(
                "Не задан CURSOR_API_KEY. Добавьте ключ Cursor в файл .env."
            )
        return cls(
            api_key=api_key,
            model=os.getenv("CURSOR_MODEL", "composer-2.5").strip() or "composer-2.5",
            top_k_examples=int(os.getenv("TOP_K_EXAMPLES", "5")),
        )


@dataclass(frozen=True)
class DeepSeekConfig:
    api_key: str
    base_url: str
    model: str
    temperature: float
    max_tokens: int
    top_k_examples: int

    @classmethod
    def from_env(cls) -> "DeepSeekConfig":
        api_key = os.getenv("DEEPSEEK_API_KEY", "").strip()
        if not api_key:
            raise ValueError(
                "Не задан DEEPSEEK_API_KEY. Скопируйте .env.example в .env и укажите ключ."
            )
        return cls(
            api_key=api_key,
            base_url=os.getenv("DEEPSEEK_BASE_URL", "https://api.deepseek.com"),
            model=os.getenv("DEEPSEEK_MODEL", "deepseek-chat"),
            temperature=float(os.getenv("DEEPSEEK_TEMPERATURE", "0.3")),
            max_tokens=int(os.getenv("DEEPSEEK_MAX_TOKENS", "600")),
            top_k_examples=int(os.getenv("TOP_K_EXAMPLES", "5")),
        )
