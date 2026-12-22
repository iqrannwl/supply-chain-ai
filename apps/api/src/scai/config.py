"""API process settings."""

from typing import Self

from pydantic import Field, SecretStr, field_validator, model_validator

from scai.shared.config import Environment, ServiceSettings

POSTGRES_SCHEME = "postgresql+psycopg://"


class ApiSettings(ServiceSettings):
    expose_api_docs: bool = True
    # Runtime connection as the least-privilege `scai_app` role. Optional only for local runs
    # without infrastructure; required when deployed.
    database_url: SecretStr | None = None

    # OIDC resource server (ADR-0009). Issuer and JWKS URL come from the identity provider; locally
    # Keycloak. Without an issuer every protected endpoint answers 401 (local runs without auth).
    auth_issuer: str | None = None
    auth_jwks_url: str | None = None
    auth_audience: str = "scai-api"
    auth_portal_audience: str = "scai-portal"
    auth_org_claim: str = "org_id"
    auth_leeway_seconds: int = Field(default=30, ge=0, le=120)
    # `amr` values that count as multi-factor when a tenant requires MFA.
    auth_mfa_amr_values: tuple[str, ...] = ("mfa", "otp", "hwk", "swk", "otp_totp")

    # HMAC keys sealing tenant context into background jobs (scai.shared.job_context).
    job_context_key: SecretStr | None = None
    job_context_previous_key: SecretStr | None = None
    # Salt for the audit log's ip_hash; without it no IP-derived value is stored.
    audit_ip_salt: SecretStr | None = None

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
        if self.is_deployed and not (self.auth_issuer and self.auth_jwks_url):
            raise ValueError("SCAI_AUTH_ISSUER and SCAI_AUTH_JWKS_URL are required when deployed")
        if self.is_deployed and self.job_context_key is None:
            raise ValueError("SCAI_JOB_CONTEXT_KEY is required in staging and production")
        if self.is_deployed and self.auth_issuer and not self.auth_issuer.startswith("https://"):
            raise ValueError("SCAI_AUTH_ISSUER must use https when deployed")
        for key in (self.job_context_key, self.job_context_previous_key):
            if key is not None and len(key.get_secret_value().encode()) < 32:
                raise ValueError("job context keys must be at least 32 bytes")
        return self
