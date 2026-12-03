"""Identity, role gating and feature-flag resolution (pure logic, no database)."""

import pytest

from app.config import validate_auth_keys
from app.services.errors import PlatformError
from app.services.feature_flags import check_declared, evaluate, is_enabled
from app.services.identity import IdentityService, Principal, require_role

KEY_A = "a" * 32
KEY_B = "b" * 32
ENTRIES = {
    KEY_A: {"tenant_id": "acme", "caller": "acme-admin", "role": "admin"},
    KEY_B: {"tenant_id": "globex", "caller": "globex-viewer", "role": "viewer"},
}


def test_valid_key_maps_to_its_tenant_caller_and_role():
    principal = IdentityService(ENTRIES).authenticate(KEY_B)
    assert principal == Principal("globex", "globex-viewer", "viewer")


@pytest.mark.parametrize("presented", [None, "", "c" * 32, KEY_A + "x"])
def test_missing_or_unknown_keys_are_unauthenticated(presented):
    with pytest.raises(PlatformError) as refused:
        IdentityService(ENTRIES).authenticate(presented)
    assert refused.value.code == "unauthenticated"
    assert refused.value.status == 401


def test_viewer_cannot_satisfy_an_admin_requirement():
    with pytest.raises(PlatformError) as refused:
        require_role(Principal("globex", "globex-viewer", "viewer"), "admin")
    assert refused.value.code == "forbidden"
    require_role(Principal("acme", "acme-admin", "admin"), "viewer")  # admin covers viewer


def test_keys_shorter_than_the_minimum_are_rejected_at_the_boundary():
    too_short = '{"%s": {"tenant_id": "acme", "caller": "c", "role": "admin"}}' % ("k" * 23)
    exact = '{"%s": {"tenant_id": "acme", "caller": "c", "role": "admin"}}' % ("k" * 24)
    with pytest.raises(ValueError):
        validate_auth_keys(too_short, 24)
    assert validate_auth_keys(exact, 24)


def test_unknown_role_in_key_configuration_is_rejected():
    bad = '{"%s": {"tenant_id": "acme", "caller": "c", "role": "root"}}' % ("k" * 30)
    with pytest.raises(ValueError):
        validate_auth_keys(bad, 24)


def test_flag_override_wins_and_is_labelled_as_such():
    states = {s.key: s for s in evaluate({"audit_export": False, "dependency_probe": True}, {"audit_export": True})}
    assert states["audit_export"].enabled is True
    assert states["audit_export"].source == "tenant override"
    assert states["dependency_probe"].enabled is True
    assert states["dependency_probe"].source == "platform default"


def test_undeclared_flag_is_refused_deny_by_default():
    with pytest.raises(PlatformError) as refused:
        check_declared("secret_switch", {"audit_export": False})
    assert refused.value.code == "not_found"
    with pytest.raises(PlatformError):
        is_enabled("secret_switch", {"audit_export": False}, {})


def test_is_enabled_uses_default_when_no_override_exists():
    assert is_enabled("dependency_probe", {"dependency_probe": True}, {}) is True
    assert is_enabled("dependency_probe", {"dependency_probe": True}, {"dependency_probe": False}) is False
