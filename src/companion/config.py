from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

_REPO_ROOT = Path(__file__).resolve().parent.parent.parent
_ENV_FILE = _REPO_ROOT / ".env"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=_ENV_FILE,
        env_file_encoding="utf-8",
        extra="ignore",
    )

    api_key: str | None = Field(default=None, validation_alias="API_KEY")
    model_id: str | None = Field(default=None, validation_alias="MODEL_ID")
    model_url: str | None = Field(default=None, validation_alias="MODEL_URL")
    tavily_api_key: str | None = Field(default=None, validation_alias="TAVILY_API_KEY")
    root_dir: str | None = Field(default=None, validation_alias="ROOT_DIR")
    bucket: str | None = Field(default=None, validation_alias="BUCKET")
    minio_url: str | None = Field(default=None, validation_alias="MINIO_URL")
    use_ssl: bool = Field(default=True, validation_alias="USE_SSL")


@lru_cache
def get_settings() -> Settings:
    return Settings()
