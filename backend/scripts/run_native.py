"""Run the API natively on 127.0.0.1:8247 without Compose.

Reads the local .env in-process (so JSON values such as AUTH_KEYS are not mangled by a shell), points
DATABASE_URL at a local PostgreSQL on 127.0.0.1:55471 by default, and replaces this process with uvicorn.

  python3 backend/scripts/make_env.py                 # once; writes .env locally
  python3 backend/scripts/run_native.py               # from the project root
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
ROOT = BACKEND.parent


def main() -> None:
    env_file = ROOT / ".env"
    if not env_file.exists():
        raise SystemExit("No .env found. Run: python3 backend/scripts/make_env.py")
    env = dict(os.environ)
    for raw in env_file.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if line and not line.startswith("#") and "=" in line:
            key, value = line.split("=", 1)
            env[key] = value
    port = os.getenv("P47_DB_PORT", "55471")
    password = env["POSTGRES_PASSWORD"]
    env.setdefault("DATABASE_URL", f"postgresql+asyncpg://p47:{password}@127.0.0.1:{port}/p47")
    if "@db:" in env["DATABASE_URL"]:  # the Compose host name does not resolve natively
        env["DATABASE_URL"] = f"postgresql+asyncpg://p47:{password}@127.0.0.1:{port}/p47"
    os.chdir(BACKEND)
    os.execvpe(sys.executable, [sys.executable, "-m", "uvicorn", "app.main:create_app", "--factory",
                                "--host", "127.0.0.1", "--port", "8247", "--workers", "1", "--no-access-log"], env)


if __name__ == "__main__":
    main()
