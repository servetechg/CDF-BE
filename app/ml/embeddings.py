"""`all-MiniLM-L6-v2`, loaded once at boot, kept warm. See §6.

384 dimensions, ~22.7M parameters, ~80 MB on disk, ~14,000 sentences/second on
a plain CPU. Local — no paid AI APIs, ever (§14). Weights are pulled at
build time into `ml/weights/`.
"""

from __future__ import annotations

from app.config import settings

_model = None  # loaded lazily, kept warm across requests


def _get_model():
    global _model
    if _model is None:
        from sentence_transformers import SentenceTransformer

        _model = SentenceTransformer(settings.embedding_model)
    return _model


def embed(texts: list[str]) -> list[list[float]]:
    model = _get_model()
    return model.encode(texts).tolist()
