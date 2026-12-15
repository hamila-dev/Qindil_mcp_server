from pathlib import Path

import pytest
from pydantic import ValidationError

from qindil_mcp_server.backend.demo import DemoBackend
from qindil_mcp_server.backend.http import HttpBackend
from qindil_mcp_server.config import DEV_REF_SECRET, EXAMPLE_POLICY, Policy, Settings
from qindil_mcp_server.limits import MemoryCounter, RedisCounter
from qindil_mcp_server.main import build_service, create_app
from qindil_mcp_server.refs import RefCodec

GOOD = {
    "environment": "prod",
    "auth_mode": "authkit",
    "authkit_domain": "https://login.example",
    "backend": "http",
    "backend_url": "https://api.example",
    "backend_service_token": "service-token",
    "base_url": "https://mcp.example",
    "redis_url": "redis://redis:6379/0",
    "ref_secret": "r" * 48,
    "policy_file": "config/private/policy.yaml",
}


def test_good_production_settings() -> None:
    settings = Settings.model_validate(GOOD)
    assert settings.host == "mcp.example"
    Settings.model_validate(GOOD | {"backend_url": "http://api:8080"})


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("auth_mode", "dev"),
        ("authkit_domain", "http://login.example"),
        ("backend", "demo"),
        ("backend_url", "http://api.example"),
        ("backend_url", "http://localhost:9000"),
        ("backend_service_token", None),
        ("base_url", "http://mcp.example"),
        ("redis_url", None),
        ("ref_secret", DEV_REF_SECRET),
        ("ref_secret", "short"),
        ("policy_file", str(EXAMPLE_POLICY)),
    ],
)
def test_production_refuses_unsafe_settings(name: str, value: str | None) -> None:
    with pytest.raises(ValidationError):
        Settings.model_validate(GOOD | {name: value})


def test_authkit_needs_a_domain() -> None:
    with pytest.raises(ValidationError, match="AUTHKIT_DOMAIN"):
        Settings(auth_mode="authkit")


def test_settings_do_not_print_secrets() -> None:
    text = repr(Settings.model_validate(GOOD))
    assert "service-token" not in text
    assert "r" * 48 not in text


def test_environment_variables_are_read(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("QINDIL_LOG_LEVEL", "DEBUG")
    monkeypatch.setenv("QINDIL_REDIS_URL", "")
    assert Settings().log_level == "DEBUG"
    assert Settings().redis_url is None


@pytest.mark.parametrize(
    "broken",
    [
        {"rate_limit_per_minut": 5},
        {"default_plan": "gold"},
        {"extra_pii_patterns": {"x": "("}},
        {"rate_limit_per_minute": 0},
    ],
)
def test_a_broken_policy_is_refused(broken: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        Policy.model_validate(Policy.load(EXAMPLE_POLICY).model_dump() | broken)


def test_parts_follow_the_settings(tmp_path: Path) -> None:
    dev = build_service(Settings())
    assert isinstance(dev.backend, DemoBackend)
    assert isinstance(dev.limits.counter, MemoryCounter)
    private = tmp_path / "policy.yaml"
    private.write_text(EXAMPLE_POLICY.read_text())
    prod = build_service(Settings.model_validate(GOOD | {"policy_file": private}))
    assert isinstance(prod.backend, HttpBackend)
    assert isinstance(prod.limits.counter, RedisCounter)
    assert create_app(Settings())


def test_refs_are_stable_and_bound_to_member_and_kind() -> None:
    contacts, events = RefCodec("s", "c"), RefCodec("s", "e")
    ref = contacts.encode("m1", "k1")
    assert ref == RefCodec("s", "c").encode("m1", "k1")
    assert ref != contacts.encode("m2", "k1")
    assert contacts.decode("m1", ref) == "k1"
    for codec, member, value in [
        (contacts, "m2", ref),
        (events, "m1", ref),
        (events, "m1", ref.replace("c_", "e_", 1)),
        (RefCodec("other", "c"), "m1", ref),
        (contacts, "m1", ref[:-4] + "AAAA"),
        (contacts, "m1", "c_" + "A" * 2000),
        (contacts, "m1", "c_é"),
        (contacts, "m1", ""),
    ]:
        with pytest.raises(Exception, match="Unknown reference"):
            codec.decode(member, value)


def test_a_startup_error_never_prints_secrets() -> None:
    with pytest.raises(ValidationError) as error:
        Settings.model_validate(GOOD | {"base_url": "http://mcp.example"})
    text = str(error.value)
    assert "QINDIL_BASE_URL must be https" in text
    assert "input_value" not in text
    assert "service-token" not in text
    assert "r" * 48 not in text
