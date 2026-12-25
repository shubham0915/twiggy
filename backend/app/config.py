"""Typed settings, read from the environment or the repo-root .env file."""

from functools import lru_cache
from pathlib import Path

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

REPO_ROOT = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=REPO_ROOT / ".env", env_ignore_empty=True, extra="ignore"
    )

    database_url: SecretStr
    data_dir: Path = REPO_ROOT / "data" / "twiggy_genie_v1"

    public_base_url: str = "http://127.0.0.1:8000"
    allowed_hosts: list[str] = ["127.0.0.1:*", "localhost:*"]
    allowed_origins: list[str] = ["http://localhost:3000"]

    eval_token_ttl_hours: int = Field(default=24, gt=0)
    confirmation_ttl_seconds: int = Field(default=300, gt=0)

    # The dataset has no fees, so totals equal dish prices unless these are set.
    delivery_fee: int = Field(default=0, ge=0)
    packaging_fee: int = Field(default=0, ge=0)
    gst_rate: float = Field(default=0.0, ge=0, le=1)


@lru_cache
def get_settings() -> Settings:
    return Settings()
