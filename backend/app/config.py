"""Typed settings, read from the environment or the repo-root .env file."""

from functools import lru_cache
from pathlib import Path
from urllib.parse import urlsplit

from pydantic import AliasChoices, Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

from app.core.pricing import FeePolicy

REPO_ROOT = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=REPO_ROOT / ".env", env_ignore_empty=True, extra="ignore", populate_by_name=True
    )

    database_url: SecretStr
    data_dir: Path = REPO_ROOT / "data" / "twiggy_genie_v1"

    # Render sets RENDER_EXTERNAL_URL itself, so a deploy needs no manual URL.
    public_base_url: str = Field(
        default="http://127.0.0.1:8000",
        validation_alias=AliasChoices("PUBLIC_BASE_URL", "RENDER_EXTERNAL_URL"),
    )
    allowed_hosts: list[str] = ["127.0.0.1:*", "localhost:*"]
    allowed_origins: list[str] = ["http://localhost:3000"]

    eval_token_ttl_hours: int = Field(default=24, gt=0)
    web_token_ttl_hours: int = Field(default=24 * 7, gt=0)
    confirmation_ttl_seconds: int = Field(default=300, gt=0)
    # Orders can be cancelled during the first two stages.
    order_stage_seconds: int = Field(default=60, gt=0)

    # The dataset has no fees, so totals equal dish prices unless these are set.
    delivery_fee: int = Field(default=0, ge=0)
    packaging_fee: int = Field(default=0, ge=0)
    gst_rate: float = Field(default=0.0, ge=0, le=1)

    @property
    def fees(self) -> FeePolicy:
        return FeePolicy(self.delivery_fee, self.packaging_fee, self.gst_rate)

    @property
    def trusted_hosts(self) -> list[str]:
        """Host headers /mcp accepts: the configured ones plus our own public host."""
        return [*self.allowed_hosts, urlsplit(self.public_base_url).netloc]


@lru_cache
def get_settings() -> Settings:
    return Settings()
