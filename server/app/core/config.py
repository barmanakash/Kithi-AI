from functools import lru_cache
from pathlib import Path

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

SERVER_DIR = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=SERVER_DIR / ".env", env_file_encoding="utf-8", extra="ignore"
    )

    app_name: str = "Kithi AI"
    app_version: str = "0.1.0"
    environment: str = "development"
    api_prefix: str = "/api"
    cors_origins: str = "http://localhost:3000"

    mongodb_uri: str = "mongodb://localhost:27017"
    mongodb_db: str = "kithi_ai"

    jwt_secret_key: str
    jwt_algorithm: str = "HS256"
    access_token_expire_minutes: int = 60

    ollama_base_url: str = "http://localhost:11434"
    ollama_model: str = "qwen2.5:3b"
    ollama_timeout_seconds: int = 180
    ollama_num_ctx: int = 4096

    upload_dir: str = "uploads"
    max_upload_mb: int = 5

    # Adzuna job search API (free key from https://developer.adzuna.com). Leave empty to disable.
    adzuna_app_id: str = ""
    adzuna_app_key: str = ""
    adzuna_country: str = "in"
    # Countries searched together when no place is typed (worldwide search). Comma-separated Adzuna country codes.
    adzuna_global_countries: str = "in,us,gb,ca,au,de,sg,nl"

    # JSearch (Google for Jobs listings, including LinkedIn) through RapidAPI. Leave empty to disable.
    rapidapi_key: str = ""
    jsearch_country: str = "in"

    @field_validator("jwt_secret_key")
    @classmethod
    def _validate_secret(cls, value: str) -> str:
        if len(value) < 32 or value.startswith("CHANGE_ME"):
            raise ValueError(
                "JWT_SECRET_KEY in server/.env must be a random string of at least 32 characters. "
                'Generate one with: python -c "import secrets; print(secrets.token_urlsafe(48))"'
            )
        return value

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]

    @property
    def upload_path(self) -> Path:
        path = Path(self.upload_dir)
        return path if path.is_absolute() else SERVER_DIR / path


@lru_cache
def get_settings() -> Settings:
    return Settings()
