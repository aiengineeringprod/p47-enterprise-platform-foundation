"""Schema copies stay identical, and the learning allowlist only names real files."""

from pathlib import Path

from app.db import schema_statements
from app.main import APP_DIR, CODE_MODULES

REPO = Path(__file__).resolve().parents[3]


def test_deploy_init_sql_is_an_identical_copy_of_the_app_schema():
    assert (REPO / "deploy" / "init.sql").read_text() == (APP_DIR / "schema.sql").read_text()


def test_schema_defines_forced_row_level_security_on_every_tenant_table():
    sql = (APP_DIR / "schema.sql").read_text()
    for table in ["tenants", "resources", "flag_overrides", "audit_events", "idempotency_records"]:
        assert f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY" in sql


def test_schema_splits_into_executable_statements():
    statements = schema_statements()
    assert len(statements) >= 15
    assert all(s.strip() for s in statements)


def test_every_allowlisted_module_exists_and_no_secret_file_is_listed():
    for module, relative in CODE_MODULES.items():
        assert (APP_DIR / relative).exists(), module
    assert not any(".env" in value for value in CODE_MODULES.values())
