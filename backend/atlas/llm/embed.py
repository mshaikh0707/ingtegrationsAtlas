"""Local text embeddings."""

from functools import lru_cache

from fastembed import TextEmbedding

from atlas.config.loader import get_config
from atlas.settings import get_settings

BATCH_SIZE = 64


@lru_cache
def _model(name: str) -> TextEmbedding:
    return TextEmbedding(name, cache_dir=str(get_settings().data_dir / "models"))


def embed(texts: list[str]) -> list[list[float]]:
    spec = get_config().models.embeddings
    vectors = [v.tolist() for v in _model(spec.model).embed(texts, batch_size=BATCH_SIZE)]
    if vectors and len(vectors[0]) != spec.dim:
        raise ValueError(f"{spec.model} returned {len(vectors[0])} dims, config says {spec.dim}")
    return vectors
