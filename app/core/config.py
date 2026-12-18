from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    APP_NAME: str = "FlareGuard"
    APP_VERSION: str = "0.1.0"
    ENVIRONMENT: str = "development"

    DATABASE_URL: str = "sqlite:///./flareguard.db"
    CHROMA_PATH: str = "./chroma_data"

    NASA_FIRMS_MAP_KEY: str = ""
    LLM_API_KEY: str = ""
    GROQ_API_KEY: str = ""
    GROQ_MODEL: str = "llama-3.3-70b-versatile"

    JWT_SECRET_KEY: str = "dev-insecure-secret-change-in-production"
    JWT_ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 60

    OPERATOR_USERNAME: str = "ndma_officer"
    OPERATOR_PASSWORD_HASH: str = ""

    CORS_ORIGINS: list[str] = ["http://127.0.0.1:8000", "http://localhost:8000"]

    # Deterministic Engine Defaults (SIH26162)
    SAFETY_BUFFER_METERS: float = 500.0
    PERSISTENCE_WINDOW_DAYS: int = 21
    MIN_CONFIDENCE_THRESHOLD: int = 30

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    def validate_for_environment(self) -> None:
        """Refuse insecure default or short JWT secrets outside development."""
        if self.ENVIRONMENT.lower() == "development":
            return
        insecure_defaults = {
            "",
            "dev-insecure-secret-change-in-production",
            "change-me-in-production",
        }
        if self.JWT_SECRET_KEY in insecure_defaults or len(self.JWT_SECRET_KEY) < 32:
            raise RuntimeError(
                "Insecure JWT_SECRET_KEY configured for non-development environment."
            )


@lru_cache
def get_settings() -> Settings:
    return Settings()
