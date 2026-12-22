"""AI engine settings (prefix ``SCAI_AI_``). Kept separate from ``scai`` on purpose."""

from enum import StrEnum
from typing import Literal, Self

from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Environment(StrEnum):
    LOCAL = "local"
    TEST = "test"
    STAGING = "staging"
    PRODUCTION = "production"


class AiEngineSettings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="SCAI_AI_", extra="ignore", frozen=True)

    environment: Environment = Environment.LOCAL
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"
    release: str = Field(default="dev", min_length=1, max_length=64)
    # Only the mock provider exists until the model gateway is built (Prompt 21).
    # Real providers will be enabled per tenant by policy, never by default (FR-AI-02).
    model_provider: Literal["mock"] = "mock"

    @model_validator(mode="after")
    def _deployed_requires_release(self) -> Self:
        deployed = self.environment in (Environment.STAGING, Environment.PRODUCTION)
        if deployed and self.release == "dev":
            raise ValueError("SCAI_AI_RELEASE must be set to the build version when deployed")
        return self
