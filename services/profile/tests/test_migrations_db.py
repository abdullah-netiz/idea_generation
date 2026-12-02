"""Alembic up -> down -> up against a real Postgres (CI sets TEST_DATABASE_URL)."""

import os
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, inspect

from src.db.session import normalise_url

TEST_URL = os.environ.get("TEST_DATABASE_URL")
pytestmark = [
    pytest.mark.db,
    pytest.mark.skipif(not TEST_URL, reason="TEST_DATABASE_URL not set"),
]

SERVICE_ROOT = Path(__file__).resolve().parents[1]
TABLES = {
    "users",
    "profiles",
    "ideas",
    "idea_versions",
    "verdicts",
    "dimension_scores",
    "runs",
    "approvals",
    "traces_index",
    "conversations",
}


def alembic_config(url: str) -> Config:
    cfg = Config(str(SERVICE_ROOT / "alembic.ini"))
    cfg.set_main_option("sqlalchemy.url", url.replace("%", "%%"))  # configparser escaping
    cfg.attributes["configure_logger"] = False
    return cfg


def _tables(url: str) -> set[str]:
    engine = create_engine(url)
    try:
        return set(inspect(engine).get_table_names())
    finally:
        engine.dispose()


def test_upgrade_downgrade_upgrade():
    url = normalise_url(TEST_URL or "")
    cfg = alembic_config(url)

    command.upgrade(cfg, "head")
    assert TABLES <= _tables(url)

    command.downgrade(cfg, "base")
    assert not (TABLES & _tables(url))

    command.upgrade(cfg, "head")
    tables = _tables(url)
    assert TABLES <= tables

    engine = create_engine(url)
    try:
        insp = inspect(engine)
        assert {c["name"] for c in insp.get_columns("profiles")} >= {
            "user_id",
            "skills",
            "profile_version",
            "updated_at",
        }
        assert insp.get_pk_constraint("idea_versions")["constrained_columns"] == [
            "idea_id",
            "version",
        ]
        assert insp.get_pk_constraint("dimension_scores")["constrained_columns"] == [
            "verdict_id",
            "dimension",
        ]
        fks = insp.get_foreign_keys("dimension_scores")
        assert fks and fks[0]["referred_table"] == "verdicts"
    finally:
        engine.dispose()
