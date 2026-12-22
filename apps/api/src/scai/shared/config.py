"""Validated settings shared by every process in the ``scai`` codebase.

Settings are read from process environment variables only (prefix ``SCAI_``). Local development
loads ``.env`` through ``uv run --env-file .env``; containers receive real environment variables.
Secrets never have defaults here.
"""

from enum import StrEnum
from typing import Literal, Self

from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Environment(StrEnum):
    LOCAL = "local"
    TEST = "test"
    STAGING = "staging"
    PRODUCTION = "production"


LogLevel = Literal["DEBUG", "INFO", "WARNING", "ERROR"]


class ServiceSettings(BaseSettings):
    """Settings common to the API and workers."""

    model_config = SettingsConfigDict(env_prefix="SCAI_", extra="ignore", frozen=True)

    environment: Environment = Environment.LOCAL
    log_level: LogLevel = "INFO"
    log_format: Literal["json", "text"] = "json"
    release: str = Field(default="dev", min_length=1, max_length=64)

    @property
    def is_deployed(self) -> bool:
        return self.environment in (Environment.STAGING, Environment.PRODUCTION)

    @model_validator(mode="after")
    def _deployed_environments_are_strict(self) -> Self:
        if self.is_deployed and self.log_level == "DEBUG":
            raise ValueError("SCAI_LOG_LEVEL=DEBUG is not allowed in staging or production")
        if self.is_deployed and self.log_format != "json":
            raise ValueError("SCAI_LOG_FORMAT must be 'json' in staging or production")
        if self.is_deployed and self.release == "dev":
            raise ValueError("SCAI_RELEASE must be set to the build version when deployed")
        return self


class WorkerSettings(ServiceSettings):
    """Settings for background worker processes (health endpoint for container probes)."""

    health_host: str = "127.0.0.1"
    health_port: int = Field(default=8090, ge=1, le=65535)
