"""Operator commands: ``python -m app.cupa.cli <command>``. Output never contains quiz content.

check <file|->     validate a pack without touching the database
import <file|->    validate, store and activate a pack (``-`` reads standard input)
status             config, active pack and current game, in numbers
new-game --yes     replace the current game with a fresh lobby, whatever its phase
standings          final standings of every finished game
purge --yes        delete every quiz row (games, answers, sessions, packs)
"""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path

from ..config import get_settings
from ..db import Database
from .access import config_problem
from .pack import Pack, PackError, load_pack
from .scoring import standings
from .service import CupaService


async def import_pack(db: Database, pack: Pack) -> bool:
    """Store and activate a pack; return whether it was new. A stored version never changes."""
    async with db.transaction() as conn:
        await conn.execute("LOCK TABLE cupa_packs IN SHARE ROW EXCLUSIVE MODE")
        stored = await conn.fetchrow(
            "SELECT id, digest FROM cupa_packs WHERE version = $1", pack.version
        )
        if stored is not None and stored["digest"] != pack.digest:
            raise PackError(
                f"version {pack.version} is already stored with other content; use a new version"
            )
        await conn.execute("UPDATE cupa_packs SET active = false WHERE active")
        if stored is not None:
            await conn.execute("UPDATE cupa_packs SET active = true WHERE id = $1", stored["id"])
            return False
        pack_id = await conn.fetchval(
            "INSERT INTO cupa_packs (version, digest, demo, active) VALUES ($1, $2, $3, true)"
            " RETURNING id",
            pack.version,
            pack.digest,
            pack.demo,
        )
        await conn.executemany(
            """
            INSERT INTO cupa_questions (pack_id, position, external_id, prompt, unit, correct,
                                        source_title, source_url, reference_date, fact)
            VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10)
            """,
            [
                (
                    pack_id,
                    q.position,
                    q.id,
                    q.prompt_ro,
                    q.unit,
                    q.correct,
                    q.source_title,
                    q.source_url,
                    q.reference_date,
                    q.fact_ro,
                )
                for q in pack.questions
            ],
        )
        return True


def _describe(pack: Pack) -> str:
    kind = "demo" if pack.demo else "real"
    return f"{pack.version} ({kind}, {len(pack.questions)} questions)"


async def _status(db: Database) -> None:
    settings = get_settings()
    problem = config_problem(settings)
    print(f"enabled: {settings.cupa_enabled}; config: {problem or 'complete'}")
    async with db.acquire() as conn:
        pack = await conn.fetchrow("SELECT version, demo FROM cupa_packs WHERE active")
        print(f"active pack: {pack['version']} (demo={pack['demo']})" if pack else "no active pack")
        game = await conn.fetchrow(
            """
            SELECT g.number, g.phase, g.question_index, count(p.session_id) AS seated
            FROM cupa_games g JOIN cupa_participants p ON p.game_id = g.id
            WHERE g.superseded_at IS NULL GROUP BY g.id
            """
        )
    if game:
        print(
            f"game {game['number']}: {game['phase']}, question {game['question_index']},"
            f" {game['seated']} seated"
        )
    else:
        print("no game yet")


async def _standings(db: Database) -> None:
    async with db.acquire() as conn:
        rows = await conn.fetch(
            """
            SELECT g.number, k.demo, p.seat, p.name, r.points
            FROM cupa_results r
            JOIN cupa_games g ON g.id = r.game_id
            JOIN cupa_participants p ON p.id = r.participant_id
            JOIN cupa_packs k ON k.id = g.pack_id
            WHERE g.phase = 'FINISHED' ORDER BY g.number
            """
        )
    if not rows:
        print("no finished game")
    for number in sorted({row["number"] for row in rows}):
        game = [row for row in rows if row["number"] == number]
        names = {row["seat"]: row["name"] for row in game}
        print(f"game {number}{' (demo)' if game[0]['demo'] else ''}")
        for s in standings((row["seat"], row["points"]) for row in game):
            print(f"  {s.place}. {names[s.seat]}: {s.points}/100, {s.exact} exact")


async def _purge(db: Database) -> None:
    async with db.transaction() as conn:
        await conn.execute(
            "TRUNCATE cupa_commands, cupa_results, cupa_answers, cupa_participants,"
            " cupa_sessions, cupa_games, cupa_questions, cupa_packs"
        )
    print("all quiz rows deleted")


async def _run(command: str, pack: Pack | None) -> int:
    settings = get_settings()
    db = Database(settings)
    await db.connect()
    try:
        if pack is not None:
            fresh = await import_pack(db, pack)
            print(f"{'imported' if fresh else 'already stored'}, now active: {_describe(pack)}")
        elif command == "status":
            await _status(db)
        elif command == "standings":
            await _standings(db)
        elif command == "purge":
            await _purge(db)
        elif problem := config_problem(settings):
            print(f"cannot open a game: {problem}", file=sys.stderr)
            return 1
        else:
            await CupaService(settings, db).force_new_game()
            print("fresh lobby opened")
    finally:
        await db.disconnect()
    return 0


def _read_pack(source: str) -> Pack:
    return load_pack(sys.stdin.buffer.read() if source == "-" else Path(source).read_bytes())


def main(argv: list[str]) -> int:
    match argv:
        case ["check" | "import" as command, source]:
            try:
                pack = _read_pack(source)
                if command == "check":
                    print(f"valid: {_describe(pack)}")
                    return 0
                return asyncio.run(_run(command, pack))
            except (PackError, OSError) as exc:
                print(f"error: {exc}", file=sys.stderr)
                return 1
        case ["status" | "standings" as command] | ["new-game" | "purge" as command, "--yes"]:
            return asyncio.run(_run(command, None))
        case ["new-game" | "purge" as command]:
            print(f"{command} discards the current game; repeat with --yes", file=sys.stderr)
        case _:
            print(__doc__, file=sys.stderr)
    return 2


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
