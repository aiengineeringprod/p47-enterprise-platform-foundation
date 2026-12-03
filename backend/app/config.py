"""Configuration service: layered settings with provenance.

Precedence, lowest to highest:
  1. code defaults (DEFAULTS below)
  2. backend/config/base.json
  3. backend/config/overlays/<PLATFORM_ENV>.json
  4. PLATFORM_<SECTION>__<KEY> environment variables (e.g. PLATFORM_LIMITS__REQUEST_DEADLINE_MS=300)

Two values are secrets and come only from the environment: DATABASE_URL and AUTH_KEYS.
Every effective value records the layer it came from, so the UI and the audit trail can show why a
setting has the value it has. Secret values are redacted in every view.
"""

from __future__ import annotations

import copy
import json
import os
from collections.abc import Mapping
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any

from app.services.purpose import parse_allowlist
from app.services.rate_limit import BucketSpec

CONFIG_DIR = Path(__file__).resolve().parent.parent / "config"
ENVIRONMENTS = ("dev", "test", "prod")
ROLES = ("viewer", "admin")
SECRET_PATHS = {"database_url": "env (secret)", "auth_keys": "env (secret)"}

DEFAULTS: dict[str, Any] = {
    "service": {"name": "p47-enterprise-platform", "version": "1.0.0"},
    "security": {"fixture_mode": False, "policy_version": "2026-12-03.1", "min_key_length": 24},
    "limits": {
        "request_deadline_ms": 500,
        "retry_max_attempts": 2,
        "max_body_bytes": 16384,
        "trace_buffer_size": 200,
    },
    "flags": {
        "defaults": {
            "dependency_probe": False,
            "audit_export": False,
            "tenant_switcher": True,
        }
    },
    "rate_limits": {
        "tenant": {"capacity": 200, "refill_per_second": 50},
        "caller": {"capacity": 60, "refill_per_second": 10},
    },
    "purposes": {"allowlist": {}},  # tenant id -> permitted purposes of use; no entry means none permitted
}


class ConfigError(ValueError):
    """Raised when configuration is missing, malformed or unsafe for the selected environment."""


def deep_merge(base: Mapping[str, Any], override: Mapping[str, Any]) -> dict[str, Any]:
    merged: dict[str, Any] = copy.deepcopy(dict(base))
    for key, value in override.items():
        if isinstance(value, Mapping) and isinstance(merged.get(key), Mapping):
            merged[key] = deep_merge(merged[key], value)
        else:
            merged[key] = copy.deepcopy(value)
    return merged


def flatten(data: Mapping[str, Any], prefix: str = "") -> dict[str, Any]:
    flat: dict[str, Any] = {}
    for key, value in data.items():
        path = f"{prefix}.{key}" if prefix else key
        if isinstance(value, Mapping):
            flat.update(flatten(value, path))
        else:
            flat[path] = value
    return flat


def _parse_env_value(raw: str) -> Any:
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        return raw


def _env_overrides(environ: Mapping[str, str]) -> dict[str, Any]:
    overrides: dict[str, Any] = {}
    for name, raw in environ.items():
        if not name.startswith("PLATFORM_") or name == "PLATFORM_ENV":
            continue
        path = name[len("PLATFORM_") :].lower().split("__")
        node = overrides
        for part in path[:-1]:
            node = node.setdefault(part, {})
        node[path[-1]] = _parse_env_value(raw)
    return overrides


def _read_json(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise ConfigError(f"{path.name} is not valid JSON: {exc.msg}") from exc
    if not isinstance(data, dict):
        raise ConfigError(f"{path.name} must contain a JSON object")
    return data


@dataclass(frozen=True)
class Settings:
    env: str
    database_url: str
    auth_keys: Mapping[str, dict[str, str]]
    fixture_mode: bool
    policy_version: str
    min_key_length: int
    request_deadline_ms: int
    retry_max_attempts: int
    max_body_bytes: int
    trace_buffer_size: int
    flag_defaults: Mapping[str, bool]
    rate_tenant_capacity: float
    rate_tenant_refill_per_second: float
    rate_caller_capacity: float
    rate_caller_refill_per_second: float
    purpose_allowlist: Mapping[str, tuple[str, ...]]
    service_name: str = "p47-enterprise-platform"
    service_version: str = "1.0.0"
    config_items: tuple = ()


@dataclass(frozen=True)
class ConfigItem:
    path: str
    value: Any
    source: str
    secret: bool = False


@dataclass(frozen=True)
class ConfigSnapshot:
    settings: Settings
    items: tuple[ConfigItem, ...] = field(default_factory=tuple)


def validate_auth_keys(raw: str, min_length: int = 24) -> dict[str, dict[str, str]]:
    """Parse AUTH_KEYS: {"<api key>": {"tenant_id": "...", "caller": "...", "role": "viewer|admin"}}."""
    if not raw.strip():
        raise ConfigError("AUTH_KEYS is required (generate it with scripts/make_env.py)")
    try:
        parsed = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise ConfigError("AUTH_KEYS must be a JSON object") from exc
    if not isinstance(parsed, dict) or not parsed:
        raise ConfigError("AUTH_KEYS must be a non-empty JSON object")
    for key, entry in parsed.items():
        if len(key) < min_length:
            raise ConfigError(f"API keys must be at least {min_length} characters")
        if not isinstance(entry, dict) or set(entry) != {"tenant_id", "caller", "role"}:
            raise ConfigError("each AUTH_KEYS entry needs exactly tenant_id, caller and role")
        if entry["role"] not in ROLES:
            raise ConfigError(f"role must be one of {', '.join(ROLES)}")
    return parsed


def load_config(
    environ: Mapping[str, str] | None = None,
    config_dir: Path = CONFIG_DIR,
) -> ConfigSnapshot:
    env_map = dict(os.environ if environ is None else environ)
    env = env_map.get("PLATFORM_ENV", "dev").strip().lower()
    if env not in ENVIRONMENTS:
        raise ConfigError(f"PLATFORM_ENV must be one of {', '.join(ENVIRONMENTS)}")

    layers: list[tuple[str, dict[str, Any]]] = [
        ("code default", DEFAULTS),
        ("base.json", _read_json(config_dir / "base.json")),
        (f"overlays/{env}.json", _read_json(config_dir / "overlays" / f"{env}.json")),
        ("environment PLATFORM_*", _env_overrides(env_map)),
    ]

    merged: dict[str, Any] = {}
    provenance: dict[str, str] = {}
    for label, layer in layers:
        for path in flatten(layer):
            provenance[path] = label
        merged = deep_merge(merged, layer)

    security = merged["security"]
    if env == "prod" and security["fixture_mode"]:
        raise ConfigError("fixture_mode must be false in the prod environment")

    database_url = env_map.get("DATABASE_URL", "")
    if not database_url:
        raise ConfigError("DATABASE_URL is required")
    auth_raw = env_map.get("AUTH_KEYS", "")
    auth_keys = validate_auth_keys(auth_raw, int(security["min_key_length"]))

    flags = merged["flags"]["defaults"]
    if not all(isinstance(value, bool) for value in flags.values()):
        raise ConfigError("flag defaults must be booleans")

    limits = merged["rate_limits"]
    try:
        tenant_spec = BucketSpec(float(limits["tenant"]["capacity"]), float(limits["tenant"]["refill_per_second"]))
        caller_spec = BucketSpec(float(limits["caller"]["capacity"]), float(limits["caller"]["refill_per_second"]))
    except (TypeError, ValueError) as exc:
        raise ConfigError(f"rate_limits need numeric capacity and refill_per_second: {exc}") from exc
    if not isinstance(merged["purposes"]["allowlist"], dict):
        raise ConfigError("purposes.allowlist must be an object keyed by tenant id")
    try:
        allowlist = parse_allowlist(merged["purposes"]["allowlist"])
    except ValueError as exc:
        raise ConfigError(str(exc)) from exc

    settings = Settings(
        env=env,
        database_url=database_url,
        auth_keys=auth_keys,
        fixture_mode=bool(security["fixture_mode"]),
        policy_version=str(security["policy_version"]),
        min_key_length=int(security["min_key_length"]),
        request_deadline_ms=int(merged["limits"]["request_deadline_ms"]),
        retry_max_attempts=int(merged["limits"]["retry_max_attempts"]),
        max_body_bytes=int(merged["limits"]["max_body_bytes"]),
        trace_buffer_size=int(merged["limits"]["trace_buffer_size"]),
        flag_defaults={key: bool(value) for key, value in flags.items()},
        rate_tenant_capacity=tenant_spec.capacity,
        rate_tenant_refill_per_second=tenant_spec.refill_per_second,
        rate_caller_capacity=caller_spec.capacity,
        rate_caller_refill_per_second=caller_spec.refill_per_second,
        purpose_allowlist=allowlist,
        service_name=str(merged["service"]["name"]),
        service_version=str(merged["service"]["version"]),
    )

    items: list[ConfigItem] = []
    for path, value in sorted(flatten(merged).items()):
        if path in SECRET_PATHS:
            continue
        items.append(ConfigItem(path=path, value=value, source=provenance.get(path, "code default")))
    items.append(ConfigItem("database_url", "[redacted]", SECRET_PATHS["database_url"], secret=True))
    items.append(ConfigItem("auth_keys", f"[{len(auth_keys)} keys, redacted]", SECRET_PATHS["auth_keys"], secret=True))
    settings = replace(settings, config_items=tuple(items))
    return ConfigSnapshot(settings=settings, items=tuple(items))
