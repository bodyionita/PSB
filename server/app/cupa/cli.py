"""Operator commands: ``python -m app.cupa.cli <command>``. Output never contains quiz content.

check <file|-> [name]    validate a question set without touching the database
import <file|-> [name]   store a set and offer it to the host; replaces a set of the same name
retire <name>            stop offering a set (``-`` above reads standard input)
status                   config, offered sets and current game, in numbers
new-game --yes           replace the current game with a fresh lobby, whatever its phase
standings                final standings of every finished game
purge --yes              delete every quiz row (games, answers, sessions, packs)
"""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path

from ..config import get_settings
from ..db import Database
from .access import config_problem
from .pack import Pack, PackError, load_pack
from .scoring import EXACT_POINTS, standings
from .service import CupaService

_RETIRE = "UPDATE cupa_packs SET active = false WHERE active AND lower(name) = lower($1)"


async def import_pack(db: Database, pack: Pack) -> bool:
    """Store and offer a set; return whether it was new. A stored version never changes."""
    async with db.transaction() as conn:
        await conn.execute("LOCK TABLE cupa_packs IN SHARE ROW EXCLUSIVE MODE")
        stored = await conn.fetchrow(
            "SELECT id, digest FROM cupa_packs WHERE version = $1", pack.version
        )
        if stored is not None and stored["digest"] != pack.digest:
            raise PackError(
                f"version {pack.version} is already stored with other content; use a new version"
            )
        await conn.execute(_RETIRE, pack.name)
        if stored is not None:
            await conn.execute(
                "UPDATE cupa_packs SET active = true, name = $2 WHERE id = $1",
                stored["id"],
                pack.name,
            )
            return False
        pack_id = await conn.fetchval(
            "INSERT INTO cupa_packs (version, digest, demo, name, active)"
            " VALUES ($1, $2, $3, $4, true) RETURNING id",
            pack.version,
            pack.digest,
            pack.demo,
            pack.name,
        )
        await conn.executemany(
            """
            INSERT INTO cupa_questions (pack_id, position, round, round_title, external_id, prompt,
                                        hint, unit, correct, source_title, source_url,
                                        reference_date, fact)
            VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10, $11, $12, $13)
            """,
            [
                (
                    pack_id,
                    number,
                    q.round,
                    q.round_title_ro,
                    q.id,
                    q.prompt_ro,
                    q.hint_ro,
                    q.unit,
                    q.correct,
                    q.source_title,
                    q.source_url,
                    q.reference_date,
                    q.fact_ro,
                )
                for number, q in enumerate(pack.questions, start=1)
            ],
        )
        return True


def _describe(pack: Pack) -> str:
    kind = "demo" if pack.demo else "real"
    size = f"{len(pack.questions)} questions in {pack.rounds} rounds"
    return f"{pack.name} = {pack.version} ({kind}, {size})"


async def _status(db: Database) -> None:
    settings = get_settings()
    problem = config_problem(settings)
    print(f"enabled: {settings.cupa_enabled}; config: {problem or 'complete'}")
    async with db.acquire() as conn:
        sets = await conn.fetch(
            "SELECT name, version, demo, (SELECT count(*) FROM cupa_questions WHERE pack_id = id)"
            " AS questions FROM cupa_packs WHERE active ORDER BY demo, imported_at"
        )
        print("sets offered to the host:" if sets else "no question set loaded")
        for s in sets:
            print(f"  {s['name']} = {s['version']} (demo={s['demo']}, {s['questions']} questions)")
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
            SELECT g.number, k.demo, p.seat, p.name, r.points, r.question_index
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
        best = EXACT_POINTS * len({row["question_index"] for row in game})
        print(f"game {number}{' (demo)' if game[0]['demo'] else ''}")
        for s in standings((row["seat"], row["points"]) for row in game):
            print(f"  {s.place}. {names[s.seat]}: {s.points}/{best}, {s.exact} exact")


async def _retire(db: Database, name: str) -> int:
    async with db.acquire() as conn:
        done = await conn.execute(_RETIRE, name)
    if done == "UPDATE 0":
        print("no set with this name is offered", file=sys.stderr)
        return 1
    print(f"no longer offered: {name}")
    return 0


async def _purge(db: Database) -> None:
    async with db.transaction() as conn:
        await conn.execute(
            "TRUNCATE cupa_commands, cupa_results, cupa_answers, cupa_participants,"
            " cupa_sessions, cupa_games, cupa_questions, cupa_packs"
        )
    print("all quiz rows deleted")


async def _run(command: str, pack: Pack | None = None, name: str = "") -> int:
    settings = get_settings()
    db = Database(settings)
    await db.connect()
    try:
        if pack is not None:
            fresh = await import_pack(db, pack)
            print(f"{'imported' if fresh else 'already stored'}, now offered: {_describe(pack)}")
        elif command == "status":
            await _status(db)
        elif command == "retire":
            return await _retire(db, name)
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


def _read_pack(source: str, name: str | None) -> Pack:
    raw = sys.stdin.buffer.read() if source == "-" else Path(source).read_bytes()
    return load_pack(raw, name)


def main(argv: list[str]) -> int:
    match argv:
        case ["check" | "import" as command, source, *rest] if len(rest) <= 1:
            try:
                pack = _read_pack(source, rest[0] if rest else None)
                if command == "check":
                    print(f"valid: {_describe(pack)}")
                    return 0
                return asyncio.run(_run(command, pack))
            except (PackError, OSError) as exc:
                print(f"error: {exc}", file=sys.stderr)
                return 1
        case ["status" | "standings" as command] | ["new-game" | "purge" as command, "--yes"]:
            return asyncio.run(_run(command))
        case ["retire", name]:
            return asyncio.run(_run("retire", name=name))
        case ["new-game" | "purge" as command]:
            print(f"{command} discards the current game; repeat with --yes", file=sys.stderr)
        case _:
            print(__doc__, file=sys.stderr)
    return 2


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
