"""API process settings."""

from typing import Self

from pydantic import model_validator

from scai.shared.config import Environment, ServiceSettings


class ApiSettings(ServiceSettings):
    expose_api_docs: bool = True

    @model_validator(mode="after")
    def _no_public_docs_in_production(self) -> Self:
        if self.environment == Environment.PRODUCTION and self.expose_api_docs:
            raise ValueError("SCAI_EXPOSE_API_DOCS must be false in production")
        return self
