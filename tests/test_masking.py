import sys

import pytest

from qindil_mcp_server.config import EXAMPLE_POLICY, Policy
from qindil_mcp_server.masking import (
    Masker,
    ModelRedactor,
    RuleRedactor,
    build_masker,
    mask_address,
    mask_email,
    mask_phone,
)


@pytest.mark.parametrize(
    ("phone", "masked"),
    [
        ("+216 22 123 456", "+*** ** *** 456"),
        ("22123456", "******56"),
        ("12345", "****5"),
        ("call 22 123 456 ext Bob", " ** *** *56  "),
        (None, None),
    ],
)
def test_phone(phone: str | None, masked: str | None) -> None:
    result = mask_phone(phone)
    if phone and "Bob" in phone:
        assert result
        assert "Bob" not in result
        assert "123" not in result
    else:
        assert result == masked


def test_email_and_address() -> None:
    assert mask_email("sami@x.example") == "s*****@x.example"
    assert mask_email("sami@x.example", show_domain=False) == "s*****@*****"
    assert mask_email("not an email") == "[email hidden]"
    assert mask_email(None) is None
    assert mask_address("12 Rue X, Sousse") == "[address hidden]"
    assert mask_address("12 Rue X, Sousse", "city_only") == "Sousse"
    assert mask_address("12 Rue X", "city_only") == "[address hidden]"
    assert mask_address("Villa Y, 4000", "city_only") == "[address hidden]"
    assert mask_address("") is None


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Call +216 98 765 432 now", "Call [PHONE] now"),
        ("98765432", "[PHONE]"),
        ("98.765.432", "[PHONE]"),
        ("(+216) 98-765-432", "[PHONE]"),
        ("0021698765432", "[PHONE]"),
        ("رقمي ٩٨٧٦٥٤٣٢", "رقمي [PHONE]"),
        ("اتصل بي 98 765 432", "اتصل بي [PHONE]"),
        ("mail a.b+c@mail.example.", "mail [EMAIL]."),
        ("see https://x.example/a?token=1", "see [LINK]"),
        ("wa.me/21698765432", "[LINK]"),
        ("We met on 2026-12-15 in room 204", "We met on 2026-12-15 in room 204"),
        ("Raised 250 000 in 2025", "Raised 250 000 in 2025"),
        ("https://x.example/about", "https://x.example/about"),
    ],
)
def test_free_text_rules(text: str, expected: str) -> None:
    assert RuleRedactor().redact(text) == expected


def test_private_patterns_are_applied() -> None:
    assert RuleRedactor({"badge": r"B-\d{3}"}).redact("badge B-123") == "badge [BADGE]"


def test_long_text_is_cut_before_it_is_searched() -> None:
    masker = Masker(Policy.load(EXAMPLE_POLICY))
    assert len(masker.text("1 " * 100_000) or "") <= 4000


def fake_model(text: str) -> list[dict[str, object]]:
    found = [("private_person", "Amal"), ("private_address", "5 Rue Z"), ("date", "Monday")]
    return [
        {"entity_group": label, "start": text.index(value), "end": text.index(value) + len(value)}
        for label, value in found
    ]


def test_model_redactor() -> None:
    text = "Amal lives at 5 Rue Z, see you Monday"
    assert (
        ModelRedactor(fake_model, False).redact(text) == "Amal lives at [ADDRESS], see you Monday"
    )
    assert ModelRedactor(fake_model, True).redact(text).startswith("[PERSON] lives at [ADDRESS]")


def test_a_missing_model_stops_the_server(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setitem(sys.modules, "transformers", None)
    with pytest.raises(RuntimeError, match="not installed"):
        build_masker(Policy.load(EXAMPLE_POLICY), "some/model")
