from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    database_url: str = "postgresql+psycopg://agent:agent@postgres:5432/agent"
    searxng_url: str = "http://searxng:8080"
    puter_service_url: str = "http://puter:3001"
    puter_image_model: str = "openai/gpt-image-2.6-flare"
    genai_tts_model: str = "gemini-2.5-flash-preview-tts"
    genai_tts_voice: str = "Kore"
    artifacts_dir: str = "/app/artifacts"

    app_timezone: str = "UTC"
    agent_name: str = "Personal Agent"
    agent_system_prompt: str = "You are a helpful, proactive personal assistant."

    llm_provider: str = "openai"
    llm_model: str = "gpt-4o-mini"
    llm_temperature: float = 0.2

    embedding_provider: str = "openai"
    embedding_model: str = "text-embedding-3-small"
    embedding_dimensions: int = 1536

    openai_api_key: str | None = None
    anthropic_api_key: str | None = None
    google_api_key: str | None = None
    gemini_api_key: str | None = None
    groq_api_key: str | None = None
    voyage_api_key: str | None = None
    ollama_base_url: str = "http://host.docker.internal:11434"


@lru_cache
def get_settings() -> Settings:
    return Settings()
