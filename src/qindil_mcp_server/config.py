"""Settings from the environment, and the policy file (quotas, limits, masking)."""

import re
from functools import cached_property
from pathlib import Path
from typing import Literal, Self
from urllib.parse import urlsplit

import yaml
from pydantic import BaseModel, ConfigDict, Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

EXAMPLE_POLICY = Path("config/policy.example.yaml")
DEV_REF_SECRET = "dev-only-secret-do-not-use-in-production"  # noqa: S105
MIN_SECRET_LENGTH = 32


class _Strict(BaseModel):
    # A typo in the policy file must fail at startup, not silently change a limit.
    model_config = ConfigDict(extra="forbid", frozen=True)


class Plan(_Strict):
    monthly_calls: int = Field(ge=0)


class MaskingPolicy(_Strict):
    phone_visible_last: int = Field(default=3, ge=0, le=4)
    email_show_domain: bool = True
    address_mode: Literal["hidden", "city_only"] = "hidden"


class Policy(_Strict):
    plans: dict[str, Plan]
    default_plan: str
    rate_limit_per_minute: int = Field(ge=1)
    max_results: int = Field(default=25, ge=1, le=100)
    limit_message: str = "You have reached this month's limit for AI apps on your plan."
    masking: MaskingPolicy = MaskingPolicy()
    extra_pii_patterns: dict[str, str] = {}
    redact_names_in_free_text: bool = False
    # Kill switches: turn off one tool, or cut off one AI app, without a release.
    disabled_tools: frozenset[str] = frozenset()
    blocked_clients: frozenset[str] = frozenset()

    @field_validator("extra_pii_patterns")
    @classmethod
    def _patterns_compile(cls, value: dict[str, str]) -> dict[str, str]:
        for label, pattern in value.items():
            try:
                re.compile(pattern)
            except re.error as exc:
                raise ValueError(f"pattern '{label}' is not a valid regex: {exc}") from exc
        return value

    @model_validator(mode="after")
    def _default_plan_exists(self) -> Self:
        if self.default_plan not in self.plans:
            raise ValueError(f"default_plan '{self.default_plan}' is not listed under plans")
        return self

    def monthly_calls(self, plan: str | None) -> int:
        return self.plans.get(plan or "", self.plans[self.default_plan]).monthly_calls

    @classmethod
    def load(cls, path: Path) -> Self:
        return cls.model_validate(yaml.safe_load(path.read_text(encoding="utf-8")))


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="QINDIL_",
        env_file=".env",
        env_ignore_empty=True,
        extra="ignore",
        hide_input_in_errors=True,  # the input holds secrets, and startup errors are logged
    )

    environment: Literal["dev", "prod"] = "dev"
    log_level: str = "INFO"
    log_json: bool = True

    base_url: str = "http://localhost:8000"
    allowed_origins: list[str] = []

    auth_mode: Literal["dev", "authkit"] = "dev"
    authkit_domain: str | None = None
    member_claim: str = "sub"

    backend: Literal["demo", "http"] = "demo"
    backend_url: str | None = None
    backend_service_token: SecretStr | None = None
    backend_timeout_seconds: float = Field(default=10, gt=0, le=60)

    ref_secret: SecretStr = SecretStr(DEV_REF_SECRET)
    redis_url: SecretStr | None = None
    policy_file: Path = EXAMPLE_POLICY
    pii_model_id: str | None = None

    @cached_property
    def host(self) -> str:
        return urlsplit(self.base_url).hostname or ""

    @model_validator(mode="after")
    def _complete(self) -> Self:
        problems: list[str] = []
        if self.auth_mode == "authkit" and not self.authkit_domain:
            problems.append("QINDIL_AUTHKIT_DOMAIN is required with QINDIL_AUTH_MODE=authkit")
        if self.backend == "http" and not (self.backend_url and self.backend_service_token):
            problems.append("QINDIL_BACKEND_URL and QINDIL_BACKEND_SERVICE_TOKEN are required")
        if self.environment == "prod":
            problems += self._production_problems()
        if problems:
            raise ValueError("; ".join(problems))
        return self

    def _production_problems(self) -> list[str]:
        secret = self.ref_secret.get_secret_value()
        checks = {
            "QINDIL_AUTH_MODE must be authkit": self.auth_mode == "authkit",
            "QINDIL_AUTHKIT_DOMAIN must be https": _is_https(self.authkit_domain),
            "QINDIL_BACKEND must be http": self.backend == "http",
            "QINDIL_BACKEND_URL must be https (or a private one-word host)": _is_https(
                self.backend_url
            )
            or _is_private_host(self.backend_url),
            "QINDIL_BASE_URL must be https": _is_https(self.base_url),
            "QINDIL_REDIS_URL is required": self.redis_url is not None,
            f"QINDIL_REF_SECRET must be your own, {MIN_SECRET_LENGTH}+ characters": (
                secret != DEV_REF_SECRET and len(secret) >= MIN_SECRET_LENGTH
            ),
            "QINDIL_POLICY_FILE must be your private policy, not the example": (
                self.policy_file.name != EXAMPLE_POLICY.name
            ),
        }
        return [message for message, ok in checks.items() if not ok]


def _is_https(url: str | None) -> bool:
    return bool(url) and urlsplit(url).scheme == "https"


def _is_private_host(url: str | None) -> bool:
    """A one-word host such as `http://api:8080` only resolves inside a private network."""
    host = urlsplit(url or "").hostname
    return bool(host) and "." not in host and ":" not in host and host != "localhost"
