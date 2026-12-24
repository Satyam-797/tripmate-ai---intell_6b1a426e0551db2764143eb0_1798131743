"""Application configuration loaded from environment variables."""

from functools import lru_cache
from pathlib import Path
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """TripMate AI configuration settings."""

    app_name: str = "TripMate AI"
    app_env: str = "development"
    debug: bool = False
    demo_mode: bool = True

    groq_api_key: str = ""
    groq_model: str = "llama-3.3-70b-versatile"
    tavily_api_key: str = ""
    aviationstack_api_key: str = ""
    flight_provider: str = "auto"
    hotel_provider: str = "auto"
    duffel_api_token: str = ""
    duffel_base_url: str = "https://api.duffel.com"
    amadeus_client_id: str = ""
    amadeus_client_secret: str = ""
    amadeus_base_url: str = "https://test.api.amadeus.com"
    database_url: str = "postgresql://postgres:postgres@localhost:5432/tripmate_ai"

    model_config = SettingsConfigDict(
        env_file=Path(__file__).resolve().parents[2] / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )


@lru_cache
def get_settings() -> Settings:
    """Return cached application settings."""
    return Settings()
