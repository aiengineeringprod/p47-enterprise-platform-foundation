"""Purpose-of-use decisions: missing, disallowed and allowed values, per-tenant lists, and allowlist config."""

import pytest

from app.config import CONFIG_DIR, ConfigError, load_config
from app.services.purpose import REASON_MISSING, REASON_NOT_ALLOWED, parse_allowlist, refusal_reason
from tests.support import environ_for, mint_keys

KEYS = mint_keys()
BASE_ENV = environ_for("postgresql+asyncpg://p47:x@127.0.0.1:1/p47_test", KEYS)
ALLOW = {"acme": ("audit_review", "customer_support", "service_operations"), "initech": ()}


@pytest.mark.parametrize("value", [None, "", "   "])
def test_a_missing_or_blank_purpose_is_refused_as_missing(value):
    assert refusal_reason(ALLOW, "acme", value) == REASON_MISSING


def test_an_allowed_purpose_passes_and_surrounding_spaces_do_not_matter():
    assert refusal_reason(ALLOW, "acme", " customer_support ") is None


def test_a_purpose_from_another_tenants_list_is_refused():
    assert refusal_reason(ALLOW, "acme", "research") == REASON_NOT_ALLOWED


def test_a_tenant_with_no_entry_permits_nothing_by_default():
    assert refusal_reason(ALLOW, "globex", "service_operations") == REASON_NOT_ALLOWED


def test_an_empty_list_permits_nothing():
    assert refusal_reason(ALLOW, "initech", "service_operations") == REASON_NOT_ALLOWED


def test_the_allowlist_is_parsed_sorted_and_without_duplicates():
    assert parse_allowlist({"acme": ["research", "research", "audit_review"]}) == {"acme": ("audit_review", "research")}


@pytest.mark.parametrize("bad", [["Bad Purpose"], ["ok"], ["has-dash"], "research", [7]])
def test_malformed_purposes_are_rejected_when_the_allowlist_is_parsed(bad):
    with pytest.raises(ValueError, match="acme"):
        parse_allowlist({"acme": bad})


def test_the_configured_allowlist_is_per_tenant_and_overridable_with_provenance():
    snap = load_config(BASE_ENV, CONFIG_DIR)
    assert snap.settings.purpose_allowlist["acme"] == ("audit_review", "customer_support", "service_operations")
    assert snap.settings.purpose_allowlist["globex"] == ("research", "service_operations")
    assert next(i for i in snap.items if i.path == "purposes.allowlist.acme").source == "base.json"

    forced = load_config({**BASE_ENV, "PLATFORM_PURPOSES__ALLOWLIST__INITECH": '["research"]'}, CONFIG_DIR)
    assert forced.settings.purpose_allowlist["initech"] == ("research",)
    assert forced.settings.purpose_allowlist["acme"] == ("audit_review", "customer_support", "service_operations")


def test_a_malformed_allowlist_in_the_environment_is_refused_at_startup():
    with pytest.raises(ConfigError, match="acme"):
        load_config({**BASE_ENV, "PLATFORM_PURPOSES__ALLOWLIST__ACME": '["Bad Purpose"]'}, CONFIG_DIR)
