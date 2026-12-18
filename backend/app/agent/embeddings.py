import hashlib
import logging
import math
import re

from langchain_core.embeddings import Embeddings

from app.config import Settings

logger = logging.getLogger(__name__)

TOKEN_RE = re.compile(r"[a-z0-9]+")


class EmbeddingConfigurationError(RuntimeError):
    """Raised when the configured embedding provider is invalid or missing credentials."""


class MockEmbeddings(Embeddings):
    """Deterministic feature-hashed embeddings for offline dev and pgvector pytest."""

    def __init__(self, dimensions: int = 1536) -> None:
        self.dimensions = dimensions

    def _embed(self, text: str) -> list[float]:
        vec = [0.0] * self.dimensions
        tokens = TOKEN_RE.findall(text.lower())
        if not tokens:
            vec[0] = 1.0
            return vec

        features: list[str] = list(tokens)
        for token in tokens:
            if len(token) >= 4:
                for i in range(len(token) - 2):
                    features.append(f"3g:{token[i : i + 3]}")

        for feat in features:
            digest = hashlib.sha256(feat.encode("utf-8")).digest()
            idx = int.from_bytes(digest[:4], "big") % self.dimensions
            sign = 1.0 if (digest[4] & 1) == 0 else -1.0
            vec[idx] += sign

        norm = math.sqrt(sum(v * v for v in vec))
        if norm > 0.0:
            vec = [v / norm for v in vec]
        return vec

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return [self._embed(t) for t in texts]

    def embed_query(self, text: str) -> list[float]:
        return self._embed(text)

    async def aembed_documents(self, texts: list[str]) -> list[list[float]]:
        return self.embed_documents(texts)

    async def aembed_query(self, text: str) -> list[float]:
        return self.embed_query(text)


def build_embeddings(settings: Settings) -> Embeddings:
    provider = settings.embedding_provider.strip().lower()

    if provider == "mock":
        return MockEmbeddings(dimensions=settings.embedding_dimensions)

    if provider == "openai":
        if not settings.openai_api_key:
            raise EmbeddingConfigurationError(
                "OPENAI_API_KEY is not set for OpenAI embeddings."
            )
        from langchain_openai import OpenAIEmbeddings

        return OpenAIEmbeddings(
            model=settings.embedding_model,
            dimensions=settings.embedding_dimensions,
            api_key=settings.openai_api_key,
        )

    if provider in ("google_genai", "gemini", "google"):
        if not settings.google_api_key:
            raise EmbeddingConfigurationError(
                "GOOGLE_API_KEY is not set for Google Gemini embeddings."
            )
        from langchain_google_genai import GoogleGenerativeAIEmbeddings

        return GoogleGenerativeAIEmbeddings(
            model=settings.embedding_model,
            google_api_key=settings.google_api_key,
            output_dimensionality=settings.embedding_dimensions,
            vertexai=True,
            location="global",
        )

    if provider in ("voyage", "voyageai", "voyage_ai"):
        if not settings.voyage_api_key:
            raise EmbeddingConfigurationError(
                "VOYAGE_API_KEY is not set for Voyage AI embeddings."
            )
        from langchain_voyageai import VoyageAIEmbeddings

        return VoyageAIEmbeddings(
            model=settings.embedding_model,
            voyage_api_key=settings.voyage_api_key,
            output_dimension=settings.embedding_dimensions,
        )

    if provider == "ollama":
        from langchain_ollama import OllamaEmbeddings

        return OllamaEmbeddings(
            model=settings.embedding_model,
            base_url=settings.ollama_base_url,
        )

    raise EmbeddingConfigurationError(
        f"Unsupported EMBEDDING_PROVIDER '{settings.embedding_provider}'. "
        "Supported values: openai, google_genai, voyage, ollama, mock."
    )


async def embed_text_safe(text: str, settings: Settings) -> list[float] | None:
    """Generate an embedding vector, returning None gracefully if unavailable."""
    cleaned = text.strip()
    if not cleaned:
        return None
    try:
        model = build_embeddings(settings)
        vec = await model.aembed_query(cleaned)
        if len(vec) != settings.embedding_dimensions:
            logger.warning(
                "Embedding dimension mismatch: got %d, expected %d",
                len(vec),
                settings.embedding_dimensions,
            )
            return None
        return [float(x) for x in vec]
    except EmbeddingConfigurationError as exc:
        logger.debug("Embeddings not configured: %s", exc)
        return None
    except Exception as exc:
        logger.warning("Embedding generation failed: %s", exc)
        return None
