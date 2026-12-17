# Database migrations

Every change to MongoDB is a migration file in `app/migrations/`. A change to the
structure (a database, a collection, an index) is a file in `schema/`. A change to
the data (a field every document needs, a copy from an old collection) is a file in
`data/`. The release deploy applies the pending ones with the new image before it
stops the running container. The bot refuses to start on a database that lacks a
migration its code has.

Which collection holds what, and where a new command's data goes, is in
`docs/data-model.md`. This page is about how a change reaches the database.

```
app/migrations/
  runner.py         the plan, the checks, the lock, the transactions, verify
  helpers.py        index, ttl, one_per (schema files); begin, insert_missing (data files)
  __main__.py       the CLI
  snapshot.json     the structure the schema files declare, plus the ledger's
  schema/           NNNN_slug.py: collections and indexes, numbered from 0001
  data/             NNNN_slug.py: data, one transaction each, numbered from 0001
```

## The CLI

```bash
python -m app.migrations status               # each file, per folder: applied, pending or newer
python -m app.migrations migrate --dry-run    # every check, then each data file in an aborted transaction
python -m app.migrations migrate              # apply every pending file: schema first, then data
python -m app.migrations verify               # the live database against snapshot.json
python -m app.migrations snapshot             # the live structure, as snapshot.json is written
python -m app.migrations snapshot --declared  # what the schema files declare, without Mongo
python -m app.migrations redis-cleanup --dry-run  # count the Redis keys of the retired families
python -m app.migrations redis-cleanup        # unlink them (Redis, not Mongo: docs/data-model.md)
python -m app.migrations redis-check          # fail on a key without a TTL, warn on one outside the four roles
make migrate                                  # migrate against the local docker-compose Mongo
```

Each step prints one line that starts with its result (`ok`, `fail`, `dry`,
`apply`, `newer`, `extra`). A run with nothing pending prints `nothing to apply`.
The exit code is 1 when any step failed.

Only the runner reads the URL: `MONGO_URL` from the environment (or `.env` when it
is not set), and SSM's `/keiko/mongo/url` when `APPLICATION_ENVIRONMENT=prod`.

## What a run guarantees

- **Checks before any write.** Mongo answers with a writable primary. It is a
  replica set (transactions need one) at 5.0 or later. The lock is free. The
  ledger agrees with the code (below). Every pending data file's `check` passes.
  No live index has the name of a declared one with another spec (both are
  printed), nor covers the same keys under another name. No unique index to
  create would meet duplicates.
- **Order, per folder.** `schema/` and `data/` each count from `0001`, without a
  gap or a repeat, and every file is named `NNNN_slug.py`. The boot check refuses
  the same files. An applied file whose sha256 changed stops the run. A pending
  number below the last applied one in the same folder (two branches merged out of
  order) stops the run. Ledger entries above the code's last number are allowed
  only as a contiguous tail of that folder: an older image running after a newer
  one migrated.
- **Schema before data.** `migrate` applies every pending schema file first, then
  every pending data file, in order. So a data file can always count on the
  collections and indexes of its own release.
- **Atomic per data file.** A data file and its ledger entry commit in one
  transaction, or neither does. A failure stops the run there: what was applied
  before stays applied, and the deploy stops with it.
- **One run at a time.** The lock is one document, `migrations.lock`
  `{_id: "lock"}`, taken by an insert. A second runner gets a duplicate key and
  stops, naming the holder. A TTL index on `expires_at` frees the lock of a killed
  run, and each file pushes the expiry forward.
- **Idempotent.** A second run finds nothing pending and writes nothing.
- **A time budget.** A data file over `Migrations.TRANSACTION_BUDGET_SECONDS`
  (30 s) aborts its transaction instead of half-writing. Split it.

The ledger is `migrations.changelog`, one entry per applied file:

```
{_id: "schema/0001", kind: "schema", number: 1, name: "baseline",
 sha256, applied_at, seconds, counts, app_version}
{_id: "data/0001", kind: "data", number: 1, name: "bot_defaults", ...}
{_id: "data/0008", ..., counts, notes: {notices_mixed: ["<guild id>", ...]}}
```

The folder is part of the id, so `schema/0001` and `data/0001` never collide.

## Writing a schema file

Create `app/migrations/schema/NNNN_slug.py`, the next number of that folder. It
declares `STRUCTURE`: database, then collection, then its indexes, written with
the helpers.

```python
"""One sentence: what this migration creates."""

from app.migrations.helpers import index, one_per, ttl

STRUCTURE = {
    "guild": {
        "logs": [
            ttl("ts", days=30),
            index("level", "ts"),
            index("guild_id", "ts"),
        ],
        "moderations": [one_per("guild_id")],
    },
    "audit": {"reminders": [ttl("expires_at")]},
}
```

- `index(*fields, unique=False, partial=None, name=None)`: a field written with a
  leading `-` is descending (`index("guild_id", "-ts")`). Without `name`, the
  index gets Mongo's default name, built from the keys.
- `ttl(field, days=None, seconds=0)`: documents expire that long after the date
  in `field`. `ttl("expires_at")` expires each document at its own date.
- `one_per(field)`: one document per value of `field`, for the documents where it
  is a string (a unique index with that partial filter).
- A collection listed with `[]` is created with no index.

Structure is create-if-not-exists only, so a schema file is safe to run on any
database. A changed spec on an existing index name is refused: a new spec needs a
new index name. A schema file has no data step and no `check`.

## Writing a data file

Create `app/migrations/data/NNNN_slug.py`, the next number of that folder. It
exposes `up(run)`, and every write happens inside one `with begin(run) as transaction:`
block.

```python
"""One sentence: what this migration writes."""

from app.migrations.helpers import begin

BOT_DEFAULTS = {"prefix": "ke!", "status": "online", "activity": 0, "description": "/help", "owner_id": None}


def check(run):
    return []


def up(run):
    with begin(run) as transaction:
        created = transaction.configs.data.update_one(
            {}, {"$setOnInsert": BOT_DEFAULTS}, upsert=True
        )
        transaction.count("configs_data_created", created.upserted_id is not None)
```

Read the block like a SQL transaction:

- **`begin(run)` opens it.** `transaction` is the Mongo client bound to the
  transaction's session. `transaction.<database>.<collection>` works as usual, and every read and write
  inside the block passes the session without the file naming it.
- **`transaction.count(name, n)` records what the file did.** The counts are printed on the
  run's line and saved in the ledger entry.
- **`transaction.note(name, value)` names what someone must be told.** Each value is kept
  once, as text, printed after the counts (`and lists {"name": [...]}`) and saved in
  the ledger entry as `notes`, which only a file that noted something has. A count
  says how many; a note says which (the servers whose admin must hear of a change).
- **The end of the block is the commit.** The runner checks the time budget,
  inserts the ledger entry inside the same transaction, and commits. When the
  commit's outcome is unknown (`UnknownTransactionCommitResult`), only the commit
  is retried, never the block.
- **An exception aborts.** Nothing is written, the error is printed, and the run
  stops. A failed run is safe to repeat because nothing was committed.
- **`--dry-run` aborts at the end of the block** instead of committing, and prints
  the counts it would have written.
- **One `begin` per file, exactly.** A data file that returns without entering
  `begin`, or enters it twice, fails.

`check(run)` is optional. It runs in the preflight, before anything is written, and
returns the problems that must stop the run (a value the file does not know how to
map, for example).

## The rules

- **Never edit an applied file.** Its hash is in the ledger, and a changed file
  stops every later run. Write a new one instead. Reformatting counts as an edit.
- **The applied files are frozen against the style tools.** Schema 0001-0009 and
  data 0001-0018 sit outside every layout rule of the code standards: `make fix`
  never reads them, no ruff run reads them (`extend-exclude` in `pyproject.toml`),
  and `test_no_applied_migration_changed` (`tests/test_structure.py`) pins each
  one's sha256. A file written after them follows every rule; once a release
  applies it, it joins the three lists (`docs/releasing.md`).
- **A pull request's migrations reach their final shape before it merges.** Until
  it merges they have run only on its testers' databases, so each review round
  folds into the files instead of stacking a new one: one file per feature, in the
  shape the code finally saves, never a file that undoes another. Once a version
  ships, an applied file is never edited (above). A local database that applied
  the earlier files is fixed by hand in its ledger, never by editing a file back.
- **Literals only.** A migration file imports nothing from the app except
  `app.migrations.helpers` (`tests/test_migrations.py` refuses it). A constant
  moved or renamed later would change what an old migration means. Where a value
  must match an app constant (a TTL), a test compares the two.
- **Expand, then contract.** A release only adds: new collections, new indexes,
  new fields, copies into the new place. Dropping or renaming what the old
  version reads is a migration of the next release, once no deployed version
  reads it. During a deploy the old container still runs on the migrated
  database until it is replaced, and this is what keeps it working.
- **A data file is idempotent by its filter** (`$setOnInsert`,
  `{"field": {"$exists": False}}`), so it means the same thing on any database.
- **One concern per file**, small enough for one transaction.

Then update the snapshot and run the tests. The tests that need a real Mongo run
on a throwaway replica set on colima (the recipe is in `CLAUDE.md`,
"The gate"). The suite drops every database it finds and refuses a server that
holds data it did not write.

```bash
python -m app.migrations snapshot --declared > app/migrations/snapshot.json
pytest tests/test_migrations.py -q
MONGO_URL=<the replica set> MONGO_TEST_URL=<the replica set> pytest -m mongo -q
```

`-m mongo` also runs `tests/test_query_plans.py`, which explains every query the
code in `app/data/` sends and fails on a collection scan. A new query needs its
index in a schema file of the same pull request.

## The snapshot

`app/migrations/snapshot.json` holds one key per `database.collection`, and one
string per index in the helpers' notation, sorted. The ledger's own collections
are included.

```json
{
  "audit.reminders": ["ttl(expires_at)"],
  "guild.logs": ["index(guild_id, ts)", "index(level, ts)", "index(session_id, ts)", "ttl(ts, days=30)"],
  "guild.moderations": ["one_per(guild_id)"],
  "reminders.birthdays": []
}
```

`snapshot` (the live database) and `snapshot --declared` (the schema files) use
the same renderer, so CI compares them byte for byte. An index the helpers cannot
express is printed as its full spec in JSON, so nothing is hidden. A unit test
keeps the committed file equal to `snapshot --declared`.

## Dry run

`migrate --dry-run` runs every check and lists each collection and index it would
create. It then runs each pending data file in a transaction of its own that is
aborted at the end of the block: the counts are real and nothing is written. One
transaction per file keeps a release with two heavy files under Atlas's 60 s
transaction lifetime. The cost is that a file's dry run does not see what the
files before it would write, so its counts are read on the database as it is now.
A file that reads what an earlier pending file writes prints zeros there. Its real
numbers come from a rehearsal of the release on a restored dump: restore the
`mongodump` taken for the rollback into the rehearsal VM's replica set
(`scripts/keiko/rehearsal/restore.sh`), run the release's migration steps against it
(`scripts/keiko/rehearsal/deploy.sh <tag> --migrations-only`), and read that file's
`counts` and `notes` in `migrations.changelog` (or on its `status` line).
The schema step is listed, not rehearsed: no collection or index is created, so a
data file that needs one a pending schema file creates runs without it. The dry
run does not take the lock, and it fails when another run holds it.

## Where it runs

- **Production**: `.github/workflows/release.yml`, deploy job, with the same AWS
  environment the bot gets. Step "Check the migrations with the new image", while
  the old container still serves: `docker run --rm <new image> python -m
  app.migrations status`, then `migrate --dry-run`; a failure stops the deploy and
  the old container keeps running. Step "Stop the running container and migrate":
  `docker stop` the old container, then `migrate`, so nothing the old version
  writes during the copy lands in a collection already copied; a failed `migrate`
  starts the old container again (`docker start keiko-bot`, the same name and
  arguments) and fails the job. Then "Replace the running container" keeps the old
  container aside and starts the new version; if it fails its ready check, the old
  one starts again on the migrated database (`docs/releasing.md`). Redis is cleaned
  only after "Check the bot stayed up", once the new version serves.
- **CI**: the `mongo` job in `.github/workflows/ci.yml` starts a single-node
  replica set and runs `migrate` twice from empty. It fails when the second run
  applies anything or changes any count. Then it runs `verify`, compares
  `snapshot` with `snapshot.json`, and runs `pytest -m mongo` (the migration tests
  and the query-plan test).
- **Locally**: `make run` runs `make migrate` first.

## Rollback

Nothing undoes a migration. The rollback is the `mongodump` taken before the release,
restored over a database emptied of everything the release added, then the older
image. The deploy does not take the dump: before you publish a release that has data
migrations, stop the bot, take the dump, start it again.

```bash
mongodump --uri "<production url>" --gzip --archive=keiko-before-v1.0.1.archive
```

`mongorestore --drop` alone is not a rollback. It drops only the collections the dump
holds. The databases and collections the release created stay, the ledger
`migrations.changelog` among them. The next deploy of the release then finds every
file applied and copies nothing again, so what the older version wrote in between
never reaches the release's collections. So, with the bot stopped
(`docker stop -t 30 keiko-bot`):

1. List the databases the dump holds, read from the archive (nothing is written):

   ```bash
   mongorestore --uri "<production url>" --gzip --archive=keiko-before-v1.0.1.archive \
     --dryRun -v 2>&1 | sed -n 's/.*archive prelude `\([^.`]*\)\..*/\1/p' | sort -u
   ```

2. List the databases the server holds:

   ```bash
   mongosh "<production url>" --quiet --eval \
     'db.adminCommand({listDatabases: 1, nameOnly: true}).databases.forEach(d => print(d.name))'
   ```

   Every name here that the first list lacks came with a release since the dump. For
   v1.0.0 they are `analytics`, `keiko`, `migrations` and `traces`; its new
   collections inside `events` and `guild` are dropped with those two databases.

3. Drop the databases the release declares, each written out by name: the names
   before the dot in the release's `app/migrations/snapshot.json`, which holds the
   ledger's own `migrations`. For v1.0.0, the six databases `schema/0001_baseline`
   declares and the four v1.0.0 added. Never write `admin`, `config` or `local`, and
   never build the list with a filter. A database either list shows outside these,
   other than `admin`, `config` and `local`, stops the rollback for a person to
   check; it never goes in the list:

   ```bash
   mongosh "<production url>" --quiet --eval \
     'for (const name of ["analytics", "audit", "configs", "events", "guild", "keiko", "migrations", "notifications", "reminders", "traces"]) printjson(db.getSiblingDB(name).dropDatabase())'
   ```

4. Restore the dump, leaving out the system databases:

   ```bash
   mongorestore --uri "<production url>" --gzip --archive=keiko-before-v1.0.1.archive \
     --drop --nsExclude 'admin.*' --nsExclude 'config.*' --nsExclude 'local.*'
   ```

5. Check it: step 2 now lists only the dump's databases besides `admin`, `config`
   and `local`, and the release's image reports every one of its files as pending:

   ```bash
   docker run --rm -e AWS_ACCESS_KEY_ID -e AWS_SECRET_ACCESS_KEY -e AWS_REGION \
     <release image> python -m app.migrations status
   ```

6. Start the older version (`docs/releasing.md`, "Run a previous version again").

On the VPS, `mongodump`, `mongorestore` and `mongosh` run from the Mongo image:
`docker run --rm -v "$PWD:/dump" -w /dump --entrypoint <tool> mongo:7.0 <arguments>`.
The rehearsal's `scripts/keiko/rehearsal/restore.sh` computes the list of step 3 on a
database that exists only for the rehearsal; on production it is written out.

An older image also starts on the migrated database without a restore. Its code
knows fewer files than the ledger holds; the runner reports the newer ones as
`newer` and changes nothing, and the boot check only asks that every file the code
knows is applied. That works because a release only adds. It is the quick way back
when the data is fine and only the code is wrong, and it is what the deploy does
itself when the new version fails its ready check (`docs/releasing.md`). When the
release copied data into new collections, as v1.0.0 does, that way back leaves the
copies behind: restore the dump as above before deploying the release again.

## A fresh database

On an empty database every file runs, in order. `schema/0001_baseline` creates the
collections and indexes the bot had before its database was versioned, and the
later schema files the ones it reads now. `data/0001_bot_defaults` seeds, each only
when missing, the bot's defaults in `configs.data` (prefix `ke!`, status `online`,
activity 0, description `/help`, `owner_id` null, which lets discord.py use the
application's owner) and the Notion switch in `configs.integrations`
(`enabled: false`), and `data/0003_cogs_and_keiko` writes `keiko.settings` and
`keiko.integrations` from them. Every other data file copies or rewrites saved
documents, so on an empty database it finds none and writes nothing; what each one
writes on a database with data is its docstring, and how much its `counts` and
`notes` in the ledger. No migration writes a secret: tokens and keys stay in SSM or
`.env`. Nothing writes the operator ids either, the admin server and channel ids,
which have no neutral value: set them by hand before the first boot, in
`keiko.settings` under `options.operator`: `admin_guild_id`,
`admin_reports_channel_id`, `admin_logs_channel_id`, `admin_logs_command_call_id`,
`admin_logs_error_channel_id`, `admin_logs_files_channel_id`,
`admin_dump_channel_id` (numbers), and optionally
`admin_logs_bot_actions_channel_id`; or in `configs.admin` before `data/0003` runs.

## Converting an existing local volume

docker-compose's `mongodb` starts as a single-node replica set (`--replSet rs0`),
and its healthcheck initiates the set once. The data in `keiko_mongodb_data` stays
as it is:

```bash
docker compose up -d --force-recreate --wait mongodb   # restart with --replSet; the healthcheck runs rs.initiate
docker exec mongo-server mongosh --quiet --eval 'rs.status().members[0].stateStr'  # PRIMARY
make migrate
```

The member is named `localhost:27017`, so a client on the host connects as before
(`mongodb://localhost:27017`). A client inside another container adds
`?directConnection=true` to its URL.

## Comparing with another database

`python -m app.migrations snapshot` prints any database's structure in the format
of `snapshot.json`, so the two can be diffed. `verify` does the comparison and
lists what the live database has beyond it (`extra`), without removing anything.
On production, run it from the VPS with the release image:

```bash
docker run --rm -e AWS_ACCESS_KEY_ID -e AWS_SECRET_ACCESS_KEY -e AWS_REGION <image> python -m app.migrations snapshot
```
