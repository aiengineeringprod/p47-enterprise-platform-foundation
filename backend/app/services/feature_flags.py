"""Feature flags: global defaults from configuration, with per-tenant overrides stored in the database.

Resolution is deny by default for unknown keys: a flag must be declared in configuration before any
tenant can override it, so a typo cannot create a new switch.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass

from app.services.errors import PlatformError


@dataclass(frozen=True)
class FlagState:
    key: str
    enabled: bool
    default: bool
    source: str


def evaluate(defaults: Mapping[str, bool], overrides: Mapping[str, bool]) -> list[FlagState]:
    states: list[FlagState] = []
    for key in sorted(defaults):
        default = bool(defaults[key])
        if key in overrides:
            states.append(FlagState(key, bool(overrides[key]), default, "tenant override"))
        else:
            states.append(FlagState(key, default, default, "platform default"))
    return states


def check_declared(key: str, defaults: Mapping[str, bool]) -> None:
    if key not in defaults:
        raise PlatformError("not_found", f"feature flag '{key}' is not declared in configuration")


def is_enabled(key: str, defaults: Mapping[str, bool], overrides: Mapping[str, bool]) -> bool:
    check_declared(key, defaults)
    return bool(overrides.get(key, defaults[key]))
