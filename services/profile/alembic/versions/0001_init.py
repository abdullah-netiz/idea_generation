"""Initial app schema: users, profiles, ideas, versions, verdicts, runs, approvals, traces.

Revision ID: 0001_init
Revises:
Create Date: 2026-12-03
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0001_init"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

JSONB = postgresql.JSONB(astext_type=sa.Text())
NOW = sa.text("now()")
EMPTY_LIST = sa.text("'[]'::jsonb")


def _ts(name: str, nullable: bool = False) -> sa.Column:
    return sa.Column(
        name,
        sa.DateTime(timezone=True),
        nullable=nullable,
        server_default=None if nullable else NOW,
    )


def upgrade() -> None:
    op.create_table(
        "users",
        sa.Column("id", sa.Text(), nullable=False),
        sa.Column("email", sa.Text(), nullable=False),
        sa.Column("password_hash", sa.Text(), nullable=False),
        _ts("created_at"),
        sa.PrimaryKeyConstraint("id", name="pk_users"),
        sa.UniqueConstraint("email", name="uq_users_email"),
    )

    op.create_table(
        "profiles",
        sa.Column("user_id", sa.Text(), nullable=False),
        sa.Column("skills", JSONB, nullable=False, server_default=EMPTY_LIST),
        sa.Column("hours_per_week", sa.Integer(), nullable=False),
        sa.Column("weeks_available", sa.Integer(), nullable=False),
        sa.Column("team_size", sa.Integer(), nullable=False, server_default=sa.text("1")),
        sa.Column("compute", sa.Text(), nullable=False, server_default=sa.text("'laptop'")),
        sa.Column("goal", sa.Text(), nullable=False, server_default=sa.text("'portfolio'")),
        sa.Column("interests", JSONB, nullable=False, server_default=EMPTY_LIST),
        sa.Column("profile_version", sa.Integer(), nullable=False, server_default=sa.text("1")),
        _ts("updated_at"),
        sa.ForeignKeyConstraint(
            ["user_id"], ["users.id"], name="fk_profiles_user_id_users", ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("user_id", name="pk_profiles"),
    )

    op.create_table(
        "ideas",
        sa.Column("id", sa.Text(), nullable=False),
        sa.Column("user_id", sa.Text(), nullable=False),
        sa.Column("title", sa.Text(), nullable=False),
        sa.Column("source", sa.Text(), nullable=False, server_default=sa.text("'own'")),
        _ts("created_at"),
        sa.ForeignKeyConstraint(
            ["user_id"], ["users.id"], name="fk_ideas_user_id_users", ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id", name="pk_ideas"),
    )
    op.create_index("ix_ideas_user_id", "ideas", ["user_id"])

    op.create_table(
        "idea_versions",
        sa.Column("idea_id", sa.Text(), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("parent_version", sa.Integer(), nullable=True),
        _ts("created_at"),
        sa.ForeignKeyConstraint(
            ["idea_id"], ["ideas.id"], name="fk_idea_versions_idea_id_ideas", ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("idea_id", "version", name="pk_idea_versions"),
    )

    op.create_table(
        "verdicts",
        sa.Column("id", sa.Text(), nullable=False),
        sa.Column("idea_id", sa.Text(), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("run_id", sa.Text(), nullable=False),
        sa.Column("verdict", sa.Text(), nullable=False),
        sa.Column("stability", sa.Text(), nullable=True),
        sa.Column("score", sa.Float(), nullable=True),
        sa.Column("confidence", sa.Float(), nullable=False),
        sa.Column("payload", JSONB, nullable=False),
        _ts("created_at"),
        sa.PrimaryKeyConstraint("id", name="pk_verdicts"),
    )
    op.create_index("ix_verdicts_idea_id", "verdicts", ["idea_id"])
    op.create_index("ix_verdicts_run_id", "verdicts", ["run_id"])

    op.create_table(
        "dimension_scores",
        sa.Column("verdict_id", sa.Text(), nullable=False),
        sa.Column("dimension", sa.Text(), nullable=False),
        sa.Column("score", sa.Float(), nullable=True),
        sa.Column("confidence", sa.Float(), nullable=False),
        sa.Column("evidence", JSONB, nullable=False, server_default=EMPTY_LIST),
        sa.ForeignKeyConstraint(
            ["verdict_id"],
            ["verdicts.id"],
            name="fk_dimension_scores_verdict_id_verdicts",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("verdict_id", "dimension", name="pk_dimension_scores"),
    )

    op.create_table(
        "runs",
        sa.Column("id", sa.Text(), nullable=False),
        sa.Column("user_id", sa.Text(), nullable=True),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("state", sa.Text(), nullable=False),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column("result", JSONB, nullable=True),
        sa.Column("context", JSONB, nullable=True),
        _ts("created_at"),
        _ts("updated_at"),
        sa.PrimaryKeyConstraint("id", name="pk_runs"),
    )
    op.create_index("ix_runs_user_id", "runs", ["user_id"])

    op.create_table(
        "approvals",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),  # SERIAL
        sa.Column("run_id", sa.Text(), nullable=False),
        sa.Column("action", sa.Text(), nullable=False),
        sa.Column("cost_estimate", sa.Float(), nullable=False, server_default=sa.text("0")),
        sa.Column("decision", sa.Text(), nullable=False),
        _ts("decided_at", nullable=True),
        sa.PrimaryKeyConstraint("id", name="pk_approvals"),
    )
    op.create_index("ix_approvals_run_id", "approvals", ["run_id"])

    op.create_table(
        "traces_index",
        sa.Column("run_id", sa.Text(), nullable=False),
        sa.Column("total_cost", sa.Float(), nullable=False, server_default=sa.text("0")),
        sa.Column("total_latency_ms", sa.BigInteger(), nullable=False, server_default=sa.text("0")),
        sa.Column("steps", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("status", sa.Text(), nullable=False),
        _ts("updated_at"),
        sa.PrimaryKeyConstraint("run_id", name="pk_traces_index"),
    )

    op.create_table(
        "conversations",
        sa.Column("idea_id", sa.Text(), nullable=False),
        sa.Column("turns", JSONB, nullable=False, server_default=EMPTY_LIST),
        sa.PrimaryKeyConstraint("idea_id", name="pk_conversations"),
    )


def downgrade() -> None:
    op.drop_table("conversations")
    op.drop_table("traces_index")
    op.drop_index("ix_approvals_run_id", table_name="approvals")
    op.drop_table("approvals")
    op.drop_index("ix_runs_user_id", table_name="runs")
    op.drop_table("runs")
    op.drop_table("dimension_scores")
    op.drop_index("ix_verdicts_run_id", table_name="verdicts")
    op.drop_index("ix_verdicts_idea_id", table_name="verdicts")
    op.drop_table("verdicts")
    op.drop_table("idea_versions")
    op.drop_index("ix_ideas_user_id", table_name="ideas")
    op.drop_table("ideas")
    op.drop_table("profiles")
    op.drop_table("users")
