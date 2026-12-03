"""Error taxonomy. Every refusal maps to one code, an HTTP status and a retry flag."""

from __future__ import annotations

from dataclasses import dataclass

# code -> (HTTP status, retryable). The set covers the PRD's distinct classes:
# validation, authentication, authorization, conflict, dependency timeout, rate limit,
# unknown remote outcome and internal failure, plus not_found and payload size.
TAXONOMY: dict[str, tuple[int, bool]] = {
    "validation_error": (422, False),
    "unauthenticated": (401, False),
    "forbidden": (403, False),
    "not_found": (404, False),
    "conflict": (409, False),
    "payload_too_large": (413, False),
    "rate_limited": (429, True),
    "dependency_failure": (502, True),
    "unknown_remote_outcome": (502, False),
    "dependency_timeout": (504, True),
    "internal_error": (500, False),
}


@dataclass
class PlatformError(Exception):
    code: str
    message: str
    retry_after: int | None = None  # seconds; sent as the Retry-After header on rate_limited responses

    def __post_init__(self) -> None:
        if self.code not in TAXONOMY:
            raise ValueError(f"unknown error code {self.code}")

    @property
    def status(self) -> int:
        return TAXONOMY[self.code][0]

    @property
    def retryable(self) -> bool:
        return TAXONOMY[self.code][1]
