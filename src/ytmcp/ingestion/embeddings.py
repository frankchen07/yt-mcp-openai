from sentence_transformers import SentenceTransformer

from ytmcp.config import settings

_model: SentenceTransformer | None = None


def _get_model() -> SentenceTransformer:
    global _model
    if _model is None:
        # force CPU: sentence-transformers auto-selects MPS on Apple Silicon,
        # whose Metal command-buffer backend crashes the whole process under
        # concurrent asyncio.to_thread calls (IOGPUMetalCommandBuffer assertion)
        _model = SentenceTransformer(settings.embedding_model, device="cpu")
    return _model


def embed_texts(texts: list[str]) -> list[list[float]]:
    model = _get_model()
    vectors = model.encode(texts, batch_size=32, show_progress_bar=False, normalize_embeddings=True)
    return vectors.tolist()
