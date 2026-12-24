# Cupa Faraonului: operator notes

A private live quiz for up to a dozen phones at `https://braindan.cc/cupa-faraonului`. It is isolated
from Braindan: own page bundle, own cookie, own `cupa_*` tables, no graph or model access. The
decisions are in [ADR-066](../../../../second-brain-docs/adr/066-cupa-faraonului-isolated-live-quiz.md).

**This repo is public.** Player names, codes and the real questions never go into it.

## Configuration

GitHub, repository settings, environment `production`, secrets. CI renders them into `deploy/.env`.
Without them the quiz stays off, and an incomplete set only disables the quiz (the reason is logged
at boot, without values).

| Secret | Meaning |
|---|---|
| `CUPA_ENABLED` | `true` or `false` |
| `CUPA_ROSTER` | comma-separated names, in seat order |
| `CUPA_HOST_NAME` | the roster name that also needs the host code |
| `CUPA_GROUP_CODE` | at least 4 characters, shared with the players |
| `CUPA_HOST_CODE` | at least 8 characters, for the host only |

`gh secret set CUPA_GROUP_CODE --env production` asks for the value without echoing it. A changed
secret takes effect on the next run of the `ci` workflow (`gh workflow run ci.yml`). A changed roster
applies to the next game, not to the open one.

## Publish

1. Set the secrets, merge to `main` and push. CI builds, deploys, reloads Caddy and runs
   `alembic upgrade head` (migration 024).
2. On the VPS, define a shortcut for the commands below:

   ```sh
   cd /srv/app
   cupa() { docker compose --env-file deploy/defaults.env -f deploy/docker-compose.yml exec -T api python -m app.cupa.cli "$@"; }
   ```
3. Rehearse with the synthetic questions: `cupa import app/cupa/demo_pack.json`. A banner on every
   phone says that it is a rehearsal.
4. Load the real pack from the machine that has it. It travels through standard input and leaves no
   file on the server. From Windows, in `cmd`, from the workspace folder:

   ```bat
   ssh USER@VPS "cd /srv/app && docker compose --env-file deploy/defaults.env -f deploy/docker-compose.yml exec -T api python -m app.cupa.cli import -" < cupa-private\pack.json
   ```
5. `cupa new-game --yes` discards the rehearsal and opens a fresh lobby. `cupa status` must show the
   real pack (`demo=False`) and `LOBBY`.

A game pins its pack when it starts. A stored version never changes: edited content needs a new
`version`. `check FILE` validates a pack without a database, and no command prints quiz content.

## During the game

- `cupa status` shows phase and seats. A restart or redeploy does not lose the game: phases are
  derived from stored times.
- Lost phone: the host frees the seat (button "Gazda"), and the player picks the name again.
- Lost host phone: open the page on another one, pick the host name, type the host code.
- Avoid deploying mid-game: phones show "Reconectare…" until the new container is up.

## After the trip

`cupa standings` prints every finished game. Then set `CUPA_ENABLED` to `false` and run the `ci`
workflow. `cupa purge --yes` deletes all quiz data (database backups keep it until they expire).

**Rollback:** disabling is enough in an emergency. To remove the code, revert the merge. Migration
024 is additive and can stay; to drop the tables, run `alembic downgrade 023` *before* deploying the
revert.

## Development and tests

```sh
docker run -d --name cupa-test-db -e POSTGRES_USER=cupa -e POSTGRES_HOST_AUTH_METHOD=trust \
  -e POSTGRES_DB=cupa_test -p 127.0.0.1:55432:5432 pgvector/pgvector:pg16

cd server
uv run pytest tests/test_cupa_rules.py                       # pure rules, also in CI
CUPA_TEST_DATABASE_URL=postgresql://cupa@127.0.0.1:55432/cupa_test \
  uv run pytest tests/test_cupa_game.py                      # needs Postgres, skipped in CI
```

`tests/test_cupa_game.py` empties the quiz tables and refuses any database not named `*_test`.

Browser scenarios need a running server with the quiz configured (roster `Ana,Bob,Cati,Dan,Ema,Flo,Gazda,Hugo`,
host `Gazda`), the demo pack and a fresh lobby. `CHROMIUM_PATH` points at any Chromium.
`CUPA_COUNTDOWN_SECONDS=1 CUPA_ANSWER_SECONDS=8` shortens `full`; `live` needs the real 3 and 30.

```sh
cd web
export CUPA_GROUP_CODE=… CUPA_HOST_CODE=… CUPA_DEMO_PACK=../server/app/cupa/demo_pack.json
node e2e/cupa.mjs full https://localhost:8443 shots
node e2e/cupa.mjs live https://localhost:8444 shots
```
