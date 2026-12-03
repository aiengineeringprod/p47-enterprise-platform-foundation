"""Export the OpenAPI document from the application code to api/openapi.json.

Generation needs no database connection, so placeholder settings are enough. The running API's
/openapi.json must match this file; the verification log records that comparison.
Run from the backend folder: python3 scripts/export_openapi.py
"""

from __future__ import annotations

import json
import secrets
import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))

from app.config import load_config  # noqa: E402
from app.main import create_app  # noqa: E402

ROOT = BACKEND.parent


def main() -> None:
    placeholder_key = secrets.token_urlsafe(24)
    environ = {
        "PLATFORM_ENV": "dev",
        "DATABASE_URL": "postgresql+asyncpg://export@127.0.0.1:1/unused",
        "AUTH_KEYS": json.dumps({placeholder_key: {"tenant_id": "acme", "caller": "export", "role": "admin"}}),
    }
    app = create_app(load_config(environ).settings)
    target = ROOT / "api" / "openapi.json"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(app.openapi(), indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(f"wrote {target}")


if __name__ == "__main__":
    main()
