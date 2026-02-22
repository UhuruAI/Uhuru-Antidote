"""Shared sentence-transformer embedder (lazy-loaded singleton).

Uses sentence-transformers/all-MiniLM-L6-v2 (~80MB, runs entirely locally,
no API key or internet required after first download).

If sentence-transformers is not installed, all calls return None and the
callers fall back to keyword-only search gracefully.

Usage:
    from antidote.memory.embedder import get_embedder
    embedder = get_embedder()
    vector = embedder.encode("some text")   # numpy array or None
"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    import numpy as np

logger = logging.getLogger(__name__)

_MODEL_NAME = "all-MiniLM-L6-v2"
_embedder_instance = None
_embedder_unavailable = False  # Set to True after a failed import so we don't retry


class _Embedder:
    def __init__(self, model) -> None:
        self._model = model

    def encode(self, text: str) -> "np.ndarray | None":
        """Return a 1-D float32 embedding vector, or None on failure."""
        try:
            import numpy as np
            vec = self._model.encode(text, convert_to_numpy=True, normalize_embeddings=True)
            return vec.astype("float32")
        except Exception as exc:
            logger.warning("Embedding failed: %s", exc)
            return None

    def cosine(self, a: "np.ndarray", b: "np.ndarray") -> float:
        """Return cosine similarity between two normalised vectors (0-1)."""
        import numpy as np
        dot = float(np.dot(a, b))
        return max(0.0, min(1.0, (dot + 1.0) / 2.0))


def get_embedder() -> _Embedder | None:
    """Return the shared embedder, or None if sentence-transformers is absent."""
    global _embedder_instance, _embedder_unavailable
    if _embedder_instance is not None:
        return _embedder_instance
    if _embedder_unavailable:
        return None
    try:
        from sentence_transformers import SentenceTransformer
        logger.info("Loading embedding model '%s' (first run may take a moment)...", _MODEL_NAME)
        model = SentenceTransformer(_MODEL_NAME)
        _embedder_instance = _Embedder(model)
        logger.info("Embedding model loaded.")
        return _embedder_instance
    except ImportError:
        logger.info(
            "sentence-transformers not installed — using keyword-only memory search. "
            "Install it with: pip install sentence-transformers"
        )
        _embedder_unavailable = True
        return None
    except Exception as exc:
        logger.warning("Could not load embedding model: %s — falling back to keyword search", exc)
        _embedder_unavailable = True
        return None
