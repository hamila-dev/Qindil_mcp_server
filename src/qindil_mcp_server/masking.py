"""Hide contact details before anything reaches an AI app.

1. Structured fields (phone, email, address) are masked by code, always.
2. Free text (bios, notes, event descriptions) goes through redactors: pattern
   rules first, then an optional self-hosted PII model.

Locale-specific patterns belong in the private policy file.
"""

import re
from collections.abc import Callable, Mapping, Sequence
from typing import Any, Protocol

from .config import Policy

EMAIL = re.compile(r"[\w.%+-]{1,64}@[\w-]{1,63}(?:\.[\w-]{1,63})+")
# \d also matches Arabic-Indic digits. ISO dates are not phone numbers.
PHONE = re.compile(
    r"(?<![\w-])(?!\d{4}-\d{2}-\d{2}(?!\d))\(?\+?\d(?:[\s().\-/]{0,3}\d){6,14}(?!\w)"
)
PRIVATE_LINK = re.compile(
    r"(?:https?://\S+\?\S+|(?:https?://)?(?:wa\.me|t\.me)/\S+)", re.IGNORECASE
)
MAX_FREE_TEXT = 4000


def mask_phone(phone: str | None, visible_last: int = 3) -> str | None:
    if not phone:
        return None
    digits = sum(c.isdigit() for c in phone)
    # Never show more than a third of a short number.
    first_visible = digits - min(visible_last, digits // 3)
    out: list[str] = []
    seen = 0
    for char in phone:
        if char.isdigit():
            out.append(char if seen >= first_visible else "*")
            seen += 1
        elif char in "+ -().":
            out.append(char)
    return "".join(out)


def mask_email(email: str | None, show_domain: bool = True) -> str | None:
    if not email:
        return None
    local, at, domain = email.rpartition("@")
    if not at:
        return "[email hidden]"
    return f"{local[:1]}*****@{domain if show_domain else '*****'}"


def mask_address(address: str | None, mode: str = "hidden") -> str | None:
    if not address:
        return None
    parts = [p.strip() for p in address.split(",") if p.strip()]
    # With a single part there is no telling a city from a street.
    if mode == "city_only" and len(parts) > 1 and not any(c.isdigit() for c in parts[-1]):
        return parts[-1]
    return "[address hidden]"


class Redactor(Protocol):
    def redact(self, text: str) -> str: ...


class RuleRedactor:
    def __init__(self, extra_patterns: Mapping[str, str] | None = None) -> None:
        extra = {label.upper(): re.compile(p) for label, p in (extra_patterns or {}).items()}
        self._patterns = {**extra, "LINK": PRIVATE_LINK, "EMAIL": EMAIL, "PHONE": PHONE}

    def redact(self, text: str) -> str:
        for label, pattern in self._patterns.items():
            text = pattern.sub(f"[{label}]", text)
        return text


class ModelRedactor:
    """A self-hosted token-classification model that finds PII inside sentences."""

    ALWAYS = ("email", "phone", "address", "account", "secret", "url")

    def __init__(
        self, pipe: Callable[[str], Sequence[Mapping[str, Any]]], redact_names: bool
    ) -> None:
        self._pipe = pipe
        self._redact_names = redact_names

    @classmethod
    def load(cls, model_id: str, redact_names: bool) -> "ModelRedactor":
        # If the model was asked for but cannot load, stop: running on without it
        # would quietly show more than the operator expects.
        try:
            from transformers import pipeline  # ty: ignore[import-not-found]
        except ImportError as exc:
            raise RuntimeError(
                "QINDIL_PII_MODEL_ID is set, but the 'transformers' library (with PyTorch) "
                "is not installed."
            ) from exc
        pipe = pipeline("token-classification", model=model_id, aggregation_strategy="simple")
        return cls(pipe, redact_names)

    def _wanted(self, label: str) -> bool:
        label = label.lower()
        if "person" in label or label in {"name", "per"}:
            return self._redact_names
        return any(key in label for key in self.ALWAYS)

    def redact(self, text: str) -> str:
        spans = [s for s in self._pipe(text) if self._wanted(str(s["entity_group"]))]
        for span in sorted(spans, key=lambda s: s["start"], reverse=True):
            label = str(span["entity_group"]).upper().removeprefix("PRIVATE_")
            text = f"{text[: span['start']]}[{label}]{text[span['end'] :]}"
        return text


class Masker:
    def __init__(self, policy: Policy, model: Redactor | None = None) -> None:
        self._rules = policy.masking
        rules = RuleRedactor(policy.extra_pii_patterns)
        self._redactors: list[Redactor] = [rules, model] if model else [rules]
        self._label_rules = rules
        self.is_slow = model is not None

    def phone(self, value: str | None) -> str | None:
        return mask_phone(value, self._rules.phone_visible_last)

    def email(self, value: str | None) -> str | None:
        return mask_email(value, self._rules.email_show_domain)

    def address(self, value: str | None) -> str | None:
        return mask_address(value, self._rules.address_mode)

    def label(self, value: str | None) -> str | None:
        """Short fields such as names and tags: rules only, so a name stays a name."""
        return self._label_rules.redact(value) if value else None

    def text(self, value: str | None) -> str | None:
        if not value:
            return None
        value = value[:MAX_FREE_TEXT]
        for redactor in self._redactors:
            value = redactor.redact(value)
        return value


def build_masker(policy: Policy, model_id: str | None = None) -> Masker:
    model = ModelRedactor.load(model_id, policy.redact_names_in_free_text) if model_id else None
    return Masker(policy, model)
