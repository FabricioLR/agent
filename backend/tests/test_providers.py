import pytest
from langchain_groq import ChatGroq
from langchain_voyageai import VoyageAIEmbeddings

from app.agent.embeddings import EmbeddingConfigurationError, build_embeddings
from app.agent.llm import LLMConfigurationError, build_chat_model
from app.config import Settings


def test_build_chat_model_groq():
    settings = Settings(
        llm_provider="groq",
        llm_model="llama-3.3-70b-versatile",
        llm_temperature=0.3,
        groq_api_key="gsk_test_key",
    )
    model = build_chat_model(settings)
    assert isinstance(model, ChatGroq)
    assert model.model_name == "llama-3.3-70b-versatile"
    assert model.temperature == 0.3
    assert model.streaming is True


def test_build_chat_model_groq_missing_key():
    settings = Settings(
        llm_provider="groq",
        llm_model="llama-3.3-70b-versatile",
        groq_api_key=None,
    )
    with pytest.raises(LLMConfigurationError, match="GROQ_API_KEY"):
        build_chat_model(settings)


@pytest.mark.parametrize("provider", ["voyage", "voyageai", "voyage_ai"])
def test_build_embeddings_voyage(provider: str):
    settings = Settings(
        embedding_provider=provider,
        embedding_model="voyage-3.5",
        embedding_dimensions=1024,
        voyage_api_key="pa-test-key",
    )
    embeddings = build_embeddings(settings)
    assert isinstance(embeddings, VoyageAIEmbeddings)
    assert embeddings.model == "voyage-3.5"
    assert embeddings.output_dimension == 1024


def test_build_embeddings_voyage_missing_key():
    settings = Settings(
        embedding_provider="voyage",
        embedding_model="voyage-3.5",
        embedding_dimensions=1024,
        voyage_api_key=None,
    )
    with pytest.raises(EmbeddingConfigurationError, match="VOYAGE_API_KEY"):
        build_embeddings(settings)
