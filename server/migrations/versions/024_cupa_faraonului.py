"""Cupa Faraonului — isolated tables for the live quiz (ADR-066).

Revision ID: 024
Revises: 023
Create Date: 2026-12-24

Hand-authored plain SQL (ADR-011). Eight ``cupa_*`` tables, with no foreign key to or from any
Braindan table: the feature can be dropped without a trace.

* ``cupa_packs`` / ``cupa_questions`` — private, versioned question sets (loaded by the CLI).
* ``cupa_games`` — one row per game. ``superseded_at IS NULL`` marks the single current game,
  enforced by a partial unique index. ``revision`` counts phase transitions (what a host command is
  checked against); ``seq`` counts every visible change (what clients order snapshots by).
* ``cupa_sessions`` — opaque game sessions (hash only), unrelated to ``auth_sessions``.
* ``cupa_participants`` — the seats of a game; ``session_id`` is the phone currently holding one.
* ``cupa_answers`` / ``cupa_results`` — one row per game + question + participant, by primary key.
* ``cupa_commands`` — applied host commands, so a retry can never repeat a transition.

RLS is enabled with no policy on every table: the deny-all posture of ADR-065 (migration 023 only
covered the tables that existed then).
"""

from __future__ import annotations

from alembic import op

revision = "024"
down_revision = "023"
branch_labels = None
depends_on = None

_TABLES = (
    "cupa_packs",
    "cupa_questions",
    "cupa_games",
    "cupa_sessions",
    "cupa_participants",
    "cupa_answers",
    "cupa_results",
    "cupa_commands",
)


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE cupa_packs (
            id          uuid        PRIMARY KEY DEFAULT gen_random_uuid(),
            version     text        NOT NULL UNIQUE,
            digest      text        NOT NULL,
            demo        boolean     NOT NULL,
            active      boolean     NOT NULL DEFAULT false,
            imported_at timestamptz NOT NULL DEFAULT now()
        )
        """
    )
    op.execute("CREATE UNIQUE INDEX cupa_packs_one_active ON cupa_packs (active) WHERE active")
    op.execute(
        """
        CREATE TABLE cupa_questions (
            pack_id        uuid     NOT NULL REFERENCES cupa_packs (id) ON DELETE CASCADE,
            position       smallint NOT NULL CHECK (position >= 1),
            external_id    text     NOT NULL,
            prompt         text     NOT NULL,
            unit           text     NOT NULL,
            correct        numeric  NOT NULL CHECK (correct > 0),
            source_title   text     NOT NULL,
            source_url     text     NOT NULL,
            reference_date date     NOT NULL,
            fact           text     NOT NULL,
            PRIMARY KEY (pack_id, position),
            UNIQUE (pack_id, external_id)
        )
        """
    )
    op.execute(
        """
        CREATE TABLE cupa_games (
            id             uuid        PRIMARY KEY DEFAULT gen_random_uuid(),
            number         integer     GENERATED ALWAYS AS IDENTITY,
            phase          text        NOT NULL DEFAULT 'LOBBY'
                CHECK (phase IN ('LOBBY', 'COUNTDOWN', 'OPEN', 'RESULTS', 'FINISHED')),
            question_index smallint    NOT NULL DEFAULT 0 CHECK (question_index >= 0),
            revision       integer     NOT NULL DEFAULT 0,
            seq            bigint      NOT NULL DEFAULT 0,
            pack_id        uuid        REFERENCES cupa_packs (id),
            opens_at       timestamptz,
            closes_at      timestamptz,
            created_at     timestamptz NOT NULL,
            started_at     timestamptz,
            finished_at    timestamptz,
            superseded_at  timestamptz,
            CHECK (phase = 'LOBBY' OR (pack_id IS NOT NULL AND question_index >= 1
                                       AND opens_at IS NOT NULL AND closes_at > opens_at))
        )
        """
    )
    op.execute(
        "CREATE UNIQUE INDEX cupa_games_one_current ON cupa_games ((true)) "
        "WHERE superseded_at IS NULL"
    )
    op.execute(
        """
        CREATE TABLE cupa_sessions (
            id         uuid        PRIMARY KEY DEFAULT gen_random_uuid(),
            token_hash text        NOT NULL UNIQUE,
            created_at timestamptz NOT NULL,
            expires_at timestamptz NOT NULL
        )
        """
    )
    op.execute(
        """
        CREATE TABLE cupa_participants (
            id           uuid        PRIMARY KEY DEFAULT gen_random_uuid(),
            game_id      uuid        NOT NULL REFERENCES cupa_games (id) ON DELETE CASCADE,
            seat         smallint    NOT NULL,
            name         text        NOT NULL,
            is_host      boolean     NOT NULL,
            in_lot       boolean     NOT NULL DEFAULT false,
            session_id   uuid        REFERENCES cupa_sessions (id) ON DELETE SET NULL,
            last_seen_at timestamptz,
            UNIQUE (game_id, seat),
            UNIQUE (game_id, name),
            UNIQUE (game_id, session_id)
        )
        """
    )
    op.execute(
        "CREATE UNIQUE INDEX cupa_participants_one_host ON cupa_participants (game_id) "
        "WHERE is_host"
    )
    op.execute(
        """
        CREATE TABLE cupa_answers (
            game_id        uuid        NOT NULL REFERENCES cupa_games (id) ON DELETE CASCADE,
            question_index smallint    NOT NULL,
            participant_id uuid        NOT NULL REFERENCES cupa_participants (id) ON DELETE CASCADE,
            value          numeric     NOT NULL CHECK (value >= 0),
            submitted_at   timestamptz NOT NULL,
            PRIMARY KEY (game_id, question_index, participant_id)
        )
        """
    )
    op.execute(
        """
        CREATE TABLE cupa_results (
            game_id        uuid     NOT NULL REFERENCES cupa_games (id) ON DELETE CASCADE,
            question_index smallint NOT NULL,
            participant_id uuid     NOT NULL REFERENCES cupa_participants (id) ON DELETE CASCADE,
            value          numeric,
            points         smallint NOT NULL CHECK (points IN (0, 1, 2, 3, 5)),
            PRIMARY KEY (game_id, question_index, participant_id)
        )
        """
    )
    op.execute(
        """
        CREATE TABLE cupa_commands (
            game_id         uuid        NOT NULL REFERENCES cupa_games (id) ON DELETE CASCADE,
            idempotency_key uuid        NOT NULL,
            kind            text        NOT NULL CHECK (kind IN ('start', 'next', 'new_game')),
            applied_at      timestamptz NOT NULL,
            PRIMARY KEY (game_id, idempotency_key)
        )
        """
    )
    for table in _TABLES:
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")


def downgrade() -> None:
    for table in reversed(_TABLES):
        op.execute(f"DROP TABLE IF EXISTS {table}")
