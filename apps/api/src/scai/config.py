"""API process settings."""

from typing import Self

from pydantic import SecretStr, field_validator, model_validator

from scai.shared.config import Environment, ServiceSettings

POSTGRES_SCHEME = "postgresql+psycopg://"


class ApiSettings(ServiceSettings):
    expose_api_docs: bool = True
    # Runtime connection as the least-privilege `scai_app` role. Optional only for local runs
    # without infrastructure; required when deployed.
    database_url: SecretStr | None = None

    @field_validator("database_url")
    @classmethod
    def _psycopg_url(cls, value: SecretStr | None) -> SecretStr | None:
        if value is not None and not value.get_secret_value().startswith(POSTGRES_SCHEME):
            raise ValueError(f"SCAI_DATABASE_URL must start with {POSTGRES_SCHEME}")
        return value

    @model_validator(mode="after")
    def _deployed_rules(self) -> Self:
        if self.environment == Environment.PRODUCTION and self.expose_api_docs:
            raise ValueError("SCAI_EXPOSE_API_DOCS must be false in production")
        if self.is_deployed and self.database_url is None:
            raise ValueError("SCAI_DATABASE_URL is required in staging and production")
        return self
