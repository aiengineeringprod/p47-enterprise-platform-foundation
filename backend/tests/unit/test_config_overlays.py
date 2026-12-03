"""Configuration overlay precedence and secret handling."""

import pytest

from app.config import CONFIG_DIR, ConfigError, load_config
from tests.support import environ_for, mint_keys

KEYS = mint_keys()
BASE_ENV = environ_for("postgresql+asyncpg://p47:x@127.0.0.1:1/p47_test", KEYS)


def item(snapshot, path):
    return next(i for i in snapshot.items if i.path == path)


def test_test_overlay_overrides_base_and_records_its_source():
    snap = load_config(BASE_ENV, CONFIG_DIR)
    assert snap.settings.request_deadline_ms == 80  # base.json says 500, test overlay says 80
    assert item(snap, "limits.request_deadline_ms").source == "overlays/test.json"


def test_environment_variable_beats_overlay_and_base():
    env = {**BASE_ENV, "PLATFORM_LIMITS__REQUEST_DEADLINE_MS": "123"}
    snap = load_config(env, CONFIG_DIR)
    assert snap.settings.request_deadline_ms == 123
    assert item(snap, "limits.request_deadline_ms").source == "environment PLATFORM_*"


def test_base_value_is_used_when_no_layer_overrides_it():
    snap = load_config(BASE_ENV, CONFIG_DIR)
    assert snap.settings.max_body_bytes == 16384
    assert item(snap, "limits.max_body_bytes").source == "base.json"


def test_environment_values_are_parsed_as_json_scalars():
    env = {**BASE_ENV, "PLATFORM_FLAGS__DEFAULTS__AUDIT_EXPORT": "true"}
    snap = load_config(env, CONFIG_DIR)
    assert snap.settings.flag_defaults["audit_export"] is True


def test_prod_overlay_refuses_fixture_mode_even_when_forced_by_environment():
    env = {**BASE_ENV, "PLATFORM_ENV": "prod", "PLATFORM_SECURITY__FIXTURE_MODE": "true"}
    with pytest.raises(ConfigError, match="prod"):
        load_config(env, CONFIG_DIR)


def test_prod_overlay_turns_audit_export_on_by_default():
    env = {**BASE_ENV, "PLATFORM_ENV": "prod"}
    snap = load_config(env, CONFIG_DIR)
    assert snap.settings.fixture_mode is False
    assert snap.settings.flag_defaults["audit_export"] is True


def test_secrets_are_redacted_in_every_config_view():
    snap = load_config(BASE_ENV, CONFIG_DIR)
    serialised = repr([(i.path, i.value) for i in snap.items])
    assert "x@127.0.0.1" not in serialised  # the database password never appears
    assert all(i.value != BASE_ENV["AUTH_KEYS"] for i in snap.items)
    assert item(snap, "database_url").secret is True
    assert item(snap, "auth_keys").value.startswith("[")


@pytest.mark.parametrize("missing", ["DATABASE_URL", "AUTH_KEYS"])
def test_required_secrets_must_be_present(missing):
    env = {k: v for k, v in BASE_ENV.items() if k != missing}
    with pytest.raises(ConfigError):
        load_config(env, CONFIG_DIR)


def test_unknown_environment_is_rejected():
    with pytest.raises(ConfigError, match="PLATFORM_ENV"):
        load_config({**BASE_ENV, "PLATFORM_ENV": "staging"}, CONFIG_DIR)


def test_malformed_base_file_is_reported_not_ignored(tmp_path):
    (tmp_path / "base.json").write_text("{not json", encoding="utf-8")
    with pytest.raises(ConfigError, match="base.json"):
        load_config(BASE_ENV, tmp_path)
