"""Cupa Faraonului: named question sets of any shape, a host reset, and new scoring (ADR-066).

Rounds, their titles and an optional hint become data of the set. Sets stored before this had
always four rounds of five, so they are filled in from that rule.

Several sets can be ``active`` now, which means offered to the host under a unique name.

Revision ID: 025
Revises: 024
"""

from __future__ import annotations

from alembic import op

revision = "025"
down_revision = "024"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        ALTER TABLE cupa_questions
            ADD COLUMN round smallint CHECK (round >= 1),
            ADD COLUMN round_title text,
            ADD COLUMN hint text
        """
    )
    op.execute(
        """
        UPDATE cupa_questions SET
            round = (position - 1) / 5 + 1,
            round_title = coalesce(
                (ARRAY['Welcome to Egypt', 'Useless Knowledge', 'The Price Is Right',
                       'What the Actual Fuck?!'])[(position - 1) / 5 + 1],
                'Runda ' || ((position - 1) / 5 + 1))
        """
    )
    op.execute(
        "ALTER TABLE cupa_questions ALTER COLUMN round SET NOT NULL,"
        " ALTER COLUMN round_title SET NOT NULL"
    )
    op.execute("ALTER TABLE cupa_packs ADD COLUMN name text")
    op.execute("UPDATE cupa_packs SET name = CASE WHEN demo THEN 'Repetitie' ELSE version END")
    op.execute("ALTER TABLE cupa_packs ALTER COLUMN name SET NOT NULL")
    op.execute("DROP INDEX cupa_packs_one_active")
    op.execute(
        "CREATE UNIQUE INDEX cupa_packs_active_name ON cupa_packs (lower(name)) WHERE active"
    )
    op.execute("ALTER TABLE cupa_commands DROP CONSTRAINT cupa_commands_kind_check")
    op.execute(
        "ALTER TABLE cupa_commands ADD CONSTRAINT cupa_commands_kind_check"
        " CHECK (kind IN ('start', 'next', 'new_game', 'reset'))"
    )
    # 7/4/3/2/1/0 instead of 5/3/2/1/0. Points already earned stay as they were.
    op.execute("ALTER TABLE cupa_results DROP CONSTRAINT cupa_results_points_check")
    op.execute(
        "ALTER TABLE cupa_results ADD CONSTRAINT cupa_results_points_check"
        " CHECK (points BETWEEN 0 AND 7)"
    )


def downgrade() -> None:
    op.execute("ALTER TABLE cupa_results DROP CONSTRAINT cupa_results_points_check")
    op.execute(  # NOT VALID: new points only have to follow the old rule from here on
        "ALTER TABLE cupa_results ADD CONSTRAINT cupa_results_points_check"
        " CHECK (points IN (0, 1, 2, 3, 5)) NOT VALID"
    )
    op.execute("DELETE FROM cupa_commands WHERE kind = 'reset'")
    op.execute("ALTER TABLE cupa_commands DROP CONSTRAINT cupa_commands_kind_check")
    op.execute(
        "ALTER TABLE cupa_commands ADD CONSTRAINT cupa_commands_kind_check"
        " CHECK (kind IN ('start', 'next', 'new_game'))"
    )
    # The code before this always plays 20 questions and one active set, and breaks on anything
    # else: set aside a current game on another size, and offer only the latest set that fits.
    op.execute(
        """
        UPDATE cupa_games g SET superseded_at = now(), seq = seq + 1
        WHERE superseded_at IS NULL AND pack_id IS NOT NULL
          AND (SELECT count(*) FROM cupa_questions q WHERE q.pack_id = g.pack_id) <> 20
        """
    )
    op.execute(
        """
        UPDATE cupa_packs SET active = false WHERE active AND id IS DISTINCT FROM (
            SELECT k.id FROM cupa_packs k WHERE k.active
              AND (SELECT count(*) FROM cupa_questions q WHERE q.pack_id = k.id) = 20
            ORDER BY k.imported_at DESC, k.id LIMIT 1)
        """
    )
    op.execute("DROP INDEX cupa_packs_active_name")
    op.execute("CREATE UNIQUE INDEX cupa_packs_one_active ON cupa_packs (active) WHERE active")
    op.execute("ALTER TABLE cupa_packs DROP COLUMN name")
    op.execute(
        "ALTER TABLE cupa_questions DROP COLUMN round, DROP COLUMN round_title, DROP COLUMN hint"
    )
