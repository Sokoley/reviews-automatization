"""Семантические эмбеддинги для поиска по смыслу отзывов."""

from __future__ import annotations

import os
from functools import lru_cache

import numpy as np

DEFAULT_MODEL = "intfloat/multilingual-e5-small"


@lru_cache(maxsize=1)
def _get_model():
    from sentence_transformers import SentenceTransformer

    model_name = os.getenv("EMBEDDING_MODEL", DEFAULT_MODEL)
    return SentenceTransformer(model_name)


def encode_reviews(texts: list[str], batch_size: int = 64) -> np.ndarray:
    if not texts:
        return np.empty((0, 0))
    model = _get_model()
    prefixed = [f"passage: {text}" for text in texts]
    vectors = model.encode(
        prefixed,
        batch_size=batch_size,
        normalize_embeddings=True,
        show_progress_bar=len(texts) > 200,
    )
    return np.asarray(vectors, dtype=np.float32)


def encode_query(text: str) -> np.ndarray:
    model = _get_model()
    vector = model.encode(
        [f"query: {text}"],
        normalize_embeddings=True,
        show_progress_bar=False,
    )
    return np.asarray(vector[0], dtype=np.float32)


def cosine_scores(query_vector: np.ndarray, matrix: np.ndarray) -> np.ndarray:
    if matrix.size == 0:
        return np.array([], dtype=np.float32)
    scores = matrix @ query_vector
    return np.nan_to_num(scores, nan=0.0, posinf=0.0, neginf=0.0)
