"""An toàn migration: không thao tác phá môi trường dùng chung."""

from __future__ import annotations

import pathlib
import re

import pytest

MIGRATIONS = pathlib.Path(__file__).resolve().parents[2] / "backend" / "migrations" / "versions"

FORBIDDEN_ANYWHERE = {
    r"\bDROP\s+ROLE\b": "không được DROP ROLE (role dùng chung mọi database trên cluster)",
    r"\bDROP\s+DATABASE\b": "không được DROP DATABASE",
    r"\bDROP\s+SCHEMA\b": "không được DROP SCHEMA",
    r"\bTRUNCATE\s+TABLE\b": "không được TRUNCATE dữ liệu",
    r"\bDELETE\s+FROM\b": "migration không được xoá dữ liệu",
}


def _files() -> list[pathlib.Path]:
    return sorted(MIGRATIONS.glob("0*.py"))


def _sql_bodies(text: str) -> str:
    """Chỉ lấy thân upgrade()/downgrade(), bỏ comment và docstring module."""
    bodies = re.findall(r"def (?:upgrade|downgrade)\(\) -> None:(.*?)(?=\ndef |\Z)", text, re.S)
    joined = "\n".join(bodies)
    return "\n".join(line for line in joined.splitlines() if not line.strip().startswith("#"))


def _downgrade_body(text: str) -> str:
    match = re.search(r"def downgrade\(\) -> None:(.*)\Z", text, re.S)
    return match.group(1) if match else ""


@pytest.mark.parametrize("pattern", sorted(FORBIDDEN_ANYWHERE))
def test_no_destructive_statements_in_any_migration(pattern):
    for path in _files():
        code = _sql_bodies(path.read_text(encoding="utf-8"))
        assert not re.search(pattern, code, re.I), f"{path.name}: {FORBIDDEN_ANYWHERE[pattern]}"


def test_downgrade_does_not_drop_tables():
    for name in ("0002_rls.py", "0003_least_privilege.py"):
        body = _downgrade_body((MIGRATIONS / name).read_text(encoding="utf-8"))
        assert "DROP TABLE" not in body.upper(), f"{name}: downgrade không được DROP TABLE"


def test_security_definer_functions_pin_search_path():
    for path in _files():
        text = path.read_text(encoding="utf-8")
        for statement in re.findall(r"CREATE OR REPLACE FUNCTION.*?\$\$", text, re.S):
            if "SECURITY DEFINER" in statement:
                assert "SET search_path" in statement, f"{path.name}: SECURITY DEFINER phải pin search_path"


def test_single_migration_head():
    from alembic.config import Config
    from alembic.script import ScriptDirectory

    backend = MIGRATIONS.parents[1]
    config = Config(str(backend / "alembic.ini"))
    config.set_main_option("script_location", str(backend / "migrations"))
    heads = ScriptDirectory.from_config(config).get_heads()
    assert len(heads) == 1, f"Có nhiều head migration: {heads}"
