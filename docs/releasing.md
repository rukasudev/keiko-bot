# Releasing and running Keiko

Merging into `main` never deploys. Production changes only when a version is
published. This page is also the operations manual: how to watch the running bot,
and how to read the logs and the analytics it records.

## Publish a version

1. Merge the pull request into `main`. The CI workflow runs the test suite on
   every pull request and on every push to `main`.
2. Publish the version from `main`:

   ```bash
   gh release create v1.0.1 --target main --generate-notes
   ```

   The Release workflow runs the suite on that commit, builds the image as
   `keiko-bot:v1.0.1` (and `keiko-bot:latest`), deploys exactly that version,
   and waits for the bot to say it is connected to Discord and ready (step 5).
3. Once the deploy applied a migration for the first time, freeze it in the next
   pull request: its path or glob joins `FROZEN` in `scripts/keiko/style/rules.py`
   and `extend-exclude` in `pyproject.toml`, and its path with its sha256
   (`shasum -a 256 <file>`) joins `APPLIED_MIGRATIONS` in `tests/test_structure.py`.
   From then on no tool rewrites it, and `test_no_applied_migration_changed` fails
   on any byte that moves (`docs/migrations.md`, "The rules").

A pre-release (`gh release create v1.1.0-beta.1 --prerelease`) never deploys:
the check skips it, the build is skipped with the check, and the deploy only
follows a build that succeeded (or a version run again by hand), so no image is
built either. Promoting it to a release afterwards does not deploy it; publish a
new version instead.

## What a deploy does to the running bot

0. Before anything stops, the deploy refuses to go on when a `keiko-bot-previous`
   is still there: a run that did not finish (cancelled after the fallback could
   not run, or a runner lost) left it, and it may be the last version that passed
   its check, so a person looks at it and removes it by hand. Then the new image
   checks the database migrations (`docker run --rm <image> python -m
   app.migrations`): `status`, then a dry run. A failed check stops the deploy
   there, and the running container keeps serving. Then the running container stops (step 1) and only then the new
   image runs `migrate`, so nothing the old version writes lands in a collection
   the migration already copied. A failed migration starts the stopped container
   again (`docker start keiko-bot`, the same name and arguments) and fails the
   deploy (`docs/migrations.md`).
1. `docker stop -t 30` sends SIGTERM. Keiko closes its Discord connection,
   writes the analytics events and log records still queued, and exits
   (`run` in `app/bot.py`). Docker kills it only if it is still running after
   `STOP_GRACE_SECONDS` (30). The first release with this behaviour still
   stops a container of the version before it, which has no SIGTERM handler:
   that stop waits the full 30 seconds, ends in a kill and loses its queues
   one last time. Only the release after it stops in seconds.
2. The stopped container is kept, renamed `keiko-bot-previous`, and the new one
   starts as `keiko-bot`. It publishes 5000 (webhooks) and 8000 (Prometheus) on
   `127.0.0.1` only: nginx and Prometheus run on the VPS and reach it through
   localhost, and nothing else can.
3. It runs with `--memory` and `--memory-swap` both set to `MEMORY_LIMIT`
   (1536m), so it cannot spill into swap either. Read `docker stats keiko-bot`
   after a few days and move the value in `.github/workflows/release.yml` if
   the bot sits close to it.
4. It receives the version it runs as `APP_VERSION` (`v1.0.1`).
5. "Check the bot stayed up" proves the bot logged in rather than only that
   nothing failed yet. When discord.py delivers READY, Keiko logs one INFO line,
   `DBConfigs.READY_PHRASE` ("Keiko is connected to Discord and ready"). Every
   5 seconds the check reads `docker logs keiko-bot` once, along with the
   container's restart count. It fails at once on a restart or on a refused
   start (below), and says so when `docker logs` itself fails. It passes once
   the container has stayed up `SETTLE_SECONDS` (30) without a restart, counted
   from the poll that first saw that line however late it came; then it still
   wants it `running 0`, so a bot that dies just after READY fails the deploy
   too. Without the line by `READY_DEADLINE_SECONDS` (120) it fails and prints
   the last 30 lines; a bot ready at the deadline is still watched for its 30
   seconds, so the check lasts 150 seconds at most. A start that stalls (a Mongo
   that does not answer, discord.py reconnecting on its own) therefore fails the
   deploy instead of passing it.

   A bot that cannot start writes its queues and ends its process with 1, so
   the restart policy restarts it, and the check fails on the restart.

   A start Discord refuses (a bad token, a privileged intent the developer
   portal does not grant, a gateway close Discord never lifts: 4004, 4010 to
   4013, of which 4011 "sharding required" is the one a growing bot meets)
   never clears by itself. Restarting at once would identify about once per
   start, and Discord resets the token after 1,000 IDENTIFYs in a day. So the
   process logs one CRITICAL line that begins with
   `DBConfigs.FATAL_START_PHRASE` ("Discord refused to start the bot"), writes
   its queues, and waits `FATAL_START_BACKOFF_SECONDS` (5 minutes); it writes
   them again before it exits with 1. The check fails on that line at once and
   prints it; the container itself would keep retrying every few minutes, and the
   step after the check stops it (step 6).
   To find such a start afterwards, run
   `python -m scripts.keiko logs errors --level CRITICAL --since 7d`: it reads Loki
   for the last 14 days and the hourly files of R2 before them ("Reading the logs"
   below), and shows ERROR and above by default.
6. When the new version fails to start, fails the check or is cancelled while it
   starts, "Start the previous version again" stops it (`docker stop -t 30`),
   keeps it as `keiko-bot-failed` for its logs, renames `keiko-bot-previous` back
   to `keiko-bot` and starts it (`docker start`: the same image, name and
   arguments, and no migration check, which an image from before the migrations
   could not run). It wants that container `running 0` after `SETTLE_SECONDS`,
   and the job fails either way. The database stays migrated, which the older
   version reads as it did before (`docs/migrations.md`, "Rollback"); when the
   release copied data into new collections, as v1.0.0 does, restore the dump
   before deploying the release again.
7. Once the check passes, "Remove the kept containers" removes
   `keiko-bot-previous` and any `keiko-bot-failed`. The last step, which runs only
   when the Redis cleanup (step 8) passed too, removes the images no container
   uses, the previous version's among them. Until then the VPS keeps them, so the
   fallback never pulls anything.
8. Once the check passes, the new image cleans Redis (`python -m app.migrations
   redis-cleanup`, after its `--dry-run`) and then checks it (`redis-check`). The
   cleanup unlinks, with SCAN and UNLINK in batches, every key of a retired family
   (`Migrations.REDIS_RETIRED_PATTERNS`); run again it finds nothing. The check
   fails the deploy on any key without a TTL and names up to 20 of them; a key
   outside `cache:`, `claim:`, `throttle:` and `window:` that has a TTL (v0.9.0's
   translations, cached for a day under their raw text) is listed as a warning and
   left to expire. It runs after the old
   container has stopped because the old version writes the retired keys until
   then: a cleanup run while it still serves would leave counters without a TTL
   behind. A failure here leaves the new bot running; read the keys it names,
   fix the writer, and release again.

## Choose the number

Versions follow `vMAJOR.MINOR.PATCH`:

- a fix that changes nothing else bumps PATCH (`v1.0.0` → `v1.0.1`);
- a new feature, or a visible change to an existing one, bumps MINOR
  (`v1.0.1` → `v1.1.0`);
- a change that breaks what admins or stored documents rely on bumps MAJOR.

## Run a previous version again

Actions → Release → Run workflow, with the version to run (`v1.0.0`). Nothing
is rebuilt: the deploy pulls the image that version published.

A version from before the migrations (v0.9.x) cannot come back this way: the
workflow first runs `python -m app.migrations status` with that version's image,
which has no `app.migrations`, so the deploy stops there and the running version
stays. Bring it back by hand on the VPS: stop the bot first (`docker stop -t 30
keiko-bot`), restore the dump (`docs/migrations.md`, "Rollback", steps 1 to 5),
then `docker rm keiko-bot` and the `docker run` of that version's own
`release.yml`, after a `docker login` and a `docker pull` of its image, which the
deploy's last step removed.

## Rehearse a release

`scripts/keiko/rehearsal/` runs a release the way this workflow runs it, in a local VM
shaped like the VPS, over a restored copy of a database and with a test bot in place of
Keiko: the deploy job of the version's own `release.yml` step by step, the fallback, the
rollback of `docs/migrations.md`, the webhooks and a memory soak of the running
container. What each script does, and how the rehearsal keeps production's values out of
the VM: `scripts/keiko/rehearsal/README.md`.

## Credentials

The image carries no credential. The deploy hands the AWS keys to the
container when it starts, and the bot reads every other secret from SSM with
them (`AppConfig.get_ssm_configs`).

- Rotating `/keiko/youtube/hub_secret` changes every YouTube callback token: restart the
  bot right after, so its start subscribes every followed channel on its new callback; the
  old callbacks answer 403 until their leases end, five days at most.
- A leaked callback token is revoked only by rotating that secret.
- Seven optional parameters send the logs to Grafana Cloud Loki and the files to
  Cloudflare R2. The bot starts without any of them: without the three of Loki the
  logs stay on stdout and in the hourly files; without the four of R2 the backup and
  the monthly archive are posted to the logs files channel as before, and the hourly
  files stay on disk 7 days. Locally, the same values go in `.env` under the names of
  the second column, with the dev bucket and its token.

  | Parameter | Locally | Type |
  |---|---|---|
  | `/keiko/loki/url` | `LOKI_URL` | String, the Loki card's URL |
  | `/keiko/loki/user` | `LOKI_USER` | String, the Loki card's user |
  | `/keiko/loki/token` | `LOKI_TOKEN` | SecureString, a `logs:write` access policy token |
  | `/keiko/r2/endpoint` | `R2_ENDPOINT` | String, `https://<ACCOUNT_ID>.r2.cloudflarestorage.com` |
  | `/keiko/r2/bucket` | `R2_BUCKET` | String, `keiko-prod` (`keiko-dev` locally) |
  | `/keiko/r2/access_key_id` | `R2_ACCESS_KEY_ID` | SecureString, a token with Object Read & Write on that bucket only |
  | `/keiko/r2/secret_access_key` | `R2_SECRET_ACCESS_KEY` | SecureString |

  The bot reads them at start (`AppConfig`), so a change needs a restart. Its R2
  client is its own (`app/integrations/r2.py`), apart from the SSM one, so neither
  provider's keys reach the other. The laptop reads R2 with a read-only token of its
  own (`R2_READ_*`, "Reading the logs" below), never the bot's.
- Two optional parameters open the screen-share rooms of `/tela` (below, "Screen-share
  rooms"). Without either, `/tela` answers that rooms are closed and the bot starts as
  before. The secret is the one the rooms service holds as its Worker secret
  `ROOMS_SECRET`: both sides sign with it, so rotating it means putting the new value in
  both places and restarting the bot; personal links posted before stop working, the
  public links keep working.

  | Parameter | Locally | Type |
  |---|---|---|
  | `/keiko/rooms/url` | `ROOMS_URL` | String, the service's address with no trailing slash (`http://localhost:8787` locally, `https://tela.keikobot.com` in production) |
  | `/keiko/rooms/secret` | `ROOMS_SECRET` | SecureString, at least 32 random bytes in base64 (`local-dev-only` locally) |
- The nginx access log on the VPS keeps query strings, so it holds those tokens; keep the log
  private. On the way in they travel encrypted, because the callback is built from
  `WEBHOOK_URL`, which is https: Twitch EventSub already refuses any other callback.

## Screen-share rooms

`/tela` (`/sharescreen` in English) opens a room on the rooms service, a Cloudflare
Worker in `rooms/` with its own deploy (`make rooms`, `make rooms-test`,
`make rooms-deploy`), and posts the room's invite in the channel. The bot and the
service share one secret and talk only through their contract, which both sides test
against the same vectors (`rooms/test/vectors/`): the bot creates, changes, reads and
ends a room on `{ROOMS_URL}/api/admin` (`app/integrations/rooms/client.py`, timed as
the `rooms` dependency), signs the personal links of a room's owner and of the members
it lets in, and the Discord sign-in of a member who taps Entrar on a room whoever asks
may enter (below), and takes the service's reports on `/v1/webhooks/rooms`
(`app/integrations/rooms/webhook.py`: signature and clock checked, each report claimed
once in Redis, handed to `screen_share`), which draw the invite again and keep each
room in `guild.rooms` (`docs/data-model.md`).

Locally, `make rooms` serves the service on port 8787 and reports to the
`BOT_WEBHOOK_URL` of `rooms/.dev.vars`; the bot's webhook API listens on
`WEBHOOK_API_PORT` (5000 unless set; on a Mac whose AirPlay holds 5000, 5055 in both).
`ROOMS_TEST_URL=http://localhost:8787 WEBHOOK_API_PORT=5055 pytest -m rooms` runs
`/tela` against that service, its reports included.

A room nobody uses closes by itself, as `idle`, so an open tab never spends a member's
day of room time (`rooms/src/room.ts`, `closeIfIdle`). After `IDLE_SECONDS` (900) with
nobody sharing, the owner's page warns, with the ending sound, that the room closes in
`IDLE_WARNING_SECONDS` (300) because nobody is sharing, with Manter aberta; with no
answer the room ends. With nobody in it at all (no owner, viewer or knock) for
`EMPTY_SECONDS` (600) it ends with no warning. A share, or Manter aberta, starts the
count again, and nothing counts while the screen is shared. A connection that said
nothing for 3 minutes (`SILENT_FOR`), not even the ping its page sends every 30 seconds
(at least once a minute in a hidden tab), counts as gone, so a computer that vanished
while it shared does not keep the room open; the room looks each time its alarm rings,
every minute while the screen is shared, and a page that wakes up comes back on its own.
The idle, warning and empty times are `[vars]` of
`rooms/wrangler.toml`, like `KNOCK_SECONDS`; the bot counts the room's time until the
`at` of its `room.ended`. On Keiko's admin server, the day's limit card also offers
Resetar tempo de sala, which counts the member's day again from that moment
(`window:rooms:day:`, `docs/data-model.md`), for testing; no other server shows it.

Who comes in, and who comes back (`rooms/src/guests.ts`, one record per person in the
room's own storage, erased with the room):

- The room hands each guest's browser a random key for that room, which the page keeps in
  localStorage and sends with every join. No one else sees it: not the other people, not
  the owner, not the bot, not the logs. A person is their Discord id, when they have one,
  and that browser. A visitor who typed a name is only the browser, so a private window is
  a new person, who still needs the owner's yes.
- A person is in the room on one device at a time. The last one that opens it stays, and the
  other says that the room opened somewhere else, with a button to bring it back. So a
  personal link passed on takes the seat of whoever it belongs to.
- Once the owner says yes, that browser comes back in directly while the room lives: after
  a reload, a dropped connection or Sair da sala, with no password and whatever the room's
  access is by then. The return takes the place of the connection the room still holds, so
  nobody shows up twice. Only a room that filled up meanwhile turns them away.
- Someone the owner removes, a member with a personal link included, enters again only with
  a new yes: the page shows the join screen and they ask, in an invite-only room too.
- So does someone who leaves the picks on Discord, with the link they already had; whoever
  is inside at that moment stays until they leave. The room does not know who has a role,
  so when a role leaves the picks, every link signed until then asks, unless its member is
  picked by name or the owner said yes to them; a link the bot signs afterwards comes
  straight in. Picking the person again gives the straight entry back. The bot sends the
  whole list as `invitees`, or one person as `invite`, which the room adds to the list it
  holds, so two yeses at once keep both.
- A person asks at most `MAX_ASKS` (3, `rooms/src/protocol.ts`) times without a yes; then
  the page says they can't ask again in that room and shows no ask button. An ask the owner
  refused and one the person cancelled count. One nobody answered in `KNOCK_SECONDS`, one
  closed because the room became invite only and the return of a dropped connection do
  not. A yes, or the owner picking the member on Discord, starts the count again.

The waiting room has no limit. From 20 people on, the owner's list shows a search by name,
with no care for case or accents. Each arrival and each departure is one message, to the
owner alone (`knock` and `knock-left`); the people inside hear nothing of the line.

The rest of the `[vars]`, and of `[env.production.vars]`, which a deploy reads:

| Key | Value | Effect |
|---|---|---|
| `TURN_CAP_GB` | `500` | the GB of TURN relay the service allows itself a month: at the cap, whoever joins gets no relay, so a guest whose network needs one cannot watch |
| `TURN_REVOKE_AT` | `1.1` | how many times the cap the month reaches before every relay credential handed out in it is revoked, which cuts the connections still using one |
| `UPDATE_SECONDS` | `15` | the least time between two `room.updated` reports of a room, each of which draws its invite again |
| `STUN_URL` | `stun:stun.cloudflare.com:3478` | the STUN server a browser asks for its public address when it gets no relay (no TURN key, or the cap reached); empty hands none |
| `ICE_SERVERS` | empty | `none` hands the browsers neither STUN nor TURN, as the browser tests do |
| `DISCORD_URL` | `https://discord.com` | the address "Entrar com Discord" goes through; the browser tests point it at a stand-in |

The relay is counted by what the browsers at both ends of each connection say it carried,
and the larger of the two counts, since the service never sees the video. Three limits hold
a false number: a connection counts at most `RELAY_BYTES_PER_SECOND` (400,000, the 2.5 Mb/s
of a relayed viewer, the sound and some overhead) for the time it has lasted, a room at most
`RELAY_ROOM_BYTES` (20 GB, about 17 hours of one relayed viewer), and the month
`TURN_CAP_GB`. A room at its own ceiling adds nothing else to the month, gets no more relay
and has its credentials revoked; the other rooms go on. All of them are in
`rooms/src/room.ts` and `rooms/src/budget.ts`. Known limit: nothing compares the count with
the usage Cloudflare bills, so a browser that says less than it carried is not noticed;
the Cloudflare budget alert (step 6 below) is what covers that.

`make rooms` starts the service with `TEST_TOOLS=1`, a `--var` of
`rooms/scripts/local.mjs` and never a line of `rooms/wrangler.toml`, and only then the
room's Configurações end with a Testes group: the owner's "Mostrar aviso de sala parada"
asks the room for the idle warning at once (the same warning, sound and Manter aberta,
and the room ends 5 minutes later), and "Simular conexão lenta" makes a slow connection
out of a good one. It shows Conexão lenta at once in the top bar of whoever turns it on
(a viewer, or the owner sharing or not), and holds the video at 400 kb/s with every
reading counted as held back by the network, so the rule below runs with its real waits:
about 6 seconds to go down and about 12 to come back once it is turned off. The owner's
switch slows every viewer; a viewer's slows only their own picture, through a signal the
owner's page obeys only with the test tools. Frames give way only where there is movement,
as on a real slow connection, and a second round within a minute takes twice as long to
come back. Only then, too, the owner's browser writes to its console, every 2 seconds,
what it captures and what it sends each viewer.

The owner's Testes also compare how the video goes out, on the share that is on, with no
need to share again:

- "Formato do vídeo": H264 (as production sends it), VP8, and VP9 and AV1 where the browser
  sends them. It puts that format first in each connection's list and drops none, so a
  viewer without it stays on another format, and the group says for how many.
- "O que cai quando o computador não aguenta": the frame rate (as production does), or the
  resolution, which only applies at 60 fps and after a connection's first 10 seconds
  (`SETTLE_MS`), because holding the resolution is what keeps the picture from starting at
  360p.
- "O que está saindo agora": the format, size and frame rate the browser reports sending,
  to how many people, and whether the graphics card encodes it. A browser only says the
  last one during a real screen capture.

Without the variable the group does not show and the room ignores the request, so
production, whose `[env.production.vars]` leave it out, never offers them.

The owner's page compresses one black frame as soon as it opens (`warmEncoder`, in
`rooms/src/page/warm.ts`), because the first use of the graphics card's encoder in a
browser that was just opened takes more than a second, and the first picture would wait
for it. Each connection also declares its highest bitrate (`CEILING_KBPS`, in
`rooms/src/page/quality.ts`): without it Chrome checks the line only up to 5 Mb/s at the
start, and the picture takes seconds to reach the mode's own bitrate.

On a slow connection the owner's browser sends that viewer a smaller picture, each
connection on its own (`Fit`, in `rooms/src/page/quality.ts`): after a connection's first
10 seconds, three readings in a row (6 seconds) held back by the network take 1080p to
720p, and 1440p to 1080p and then to 720p. Held back means the browser says so and the
connection has less than 55% of the bitrate that size asks for: a game with too much
movement for the mode's own bitrate loses frames at 1080p, and is no slow connection.
From 720p on, the size stays and the frame rate gives way, so a room at 720p a 60 fps
only ever loses frames. The size comes back after 10 seconds with room for it (70% of the
mode's bitrate available, or a screen so still that it costs little); a return that does
not hold for a minute doubles that wait, up to 160 seconds. The viewer reads "Conexão
lenta" for as long as the picture is smaller than the one the owner chose.

The room's sounds are notes the page makes (`SOUNDS`, in `rooms/src/page/sounds.ts`), never
two at once. A share starts with two rising notes and ends with the same two falling, for
everyone, under "Avisos com som": a viewer hears the start when the picture arrives, the
owner as soon as they share, and switching the screen plays nothing. A sharer who leaves is
heard once, as the end of the share. The end plays after the capture stopped; the start
stays silent for an owner whose browser would send the page's own sounds along with the
shared sound (a screen or a window, in a browser without `restrictOwnAudio`).

While the owner shares with the preview hidden, the stage wears a red band under the
bar, "Ao vivo para N pessoas" with a white live dot, over Keiko waving
(`rooms/public/assets/keiko-acenando.png`) in place of Keiko sitting; the owner's tab
says "Compartilhando: {assunto}" and its icon wears a red dot.

The gate screens (the join screen, the waiting room, the room that ended...) show in a
green label, top left, how many people share their screen in Keiko's rooms right now,
and hide it at none. The count lives in one global Durable Object, `SharingCount`
(`rooms/src/sharing.ts`, the `SHARING` binding, created by the `v2` migration at the
first `make rooms-deploy` after it): a room tells it when its owner starts and stops
sharing and when it ends, and renews a lease every minute while it shares; a lease not
renewed for 3 minutes falls out, so a room that crashed never leaves the count stuck.
`GET /api/sharing` answers the number alone, held 15 seconds by each Worker and by the
browser; the page asks on every gate screen and again every minute while one is open.

The join screen of a public link offers "Entrar com Discord" first, above the name
field, when the service holds the three Discord values below; without any of them the
button does not show and typing a name works as before. The sign-in asks Discord for the
`identify` scope alone (`rooms/src/discord.ts`): `/auth/discord?room=<id>` sends the
person to Discord's authorize page with `prompt=none`, so a returning person skips the
consent screen, and a `state` signed with `ROOMS_SECRET` that carries the room and a
nonce, also kept in an
HttpOnly, SameSite=Lax cookie on `/auth/discord` (Secure on https) for 10 minutes: a
callback from another browser, or after those minutes, is turned away before any call to
Discord. `/auth/discord/callback` trades the code for a token with the client secret, reads
`/users/@me` (id, display name or username, avatar hash) and drops the token; no email, no
guilds, nothing stored. It sends the person back to `/<room>#discord=<session>`, a
15-minute sign-in for that one room signed with `ROOMS_SECRET` under its own purpose, so it
never passes for a personal link. The page keeps it in the tab's sessionStorage, like a
personal link's token, and joins with it; the room treats it as a typed name (the knock,
the password and the seats apply) with the Discord picture from `cdn.discordapp.com`,
unless it names the room's owner, who enters as the owner. The callback asks the room
whether the account is its owner and, when it is, adds `owner: true` to the sign-in,
signed with the rest and never the owner's id, so the page skips the join screen, shows
"Entrando na sua sala..." and enters as the owner; the room still checks the id, and when
it refuses (the room ended, a sign-in signed before the secret changed) the page shows
that case's screen. The bot signs the same
sign-in (`mint_login`, its own vectors in `rooms/test/vectors/token.json`) for a member
who taps Entrar on the invite of a room whoever asks may enter, and answers with the
room's link carrying it in `#discord=`, so the page shows their name and picture without
a trip to Discord; the room's owner who taps Entrar gets the owner's link instead. A
browser that entered a room as its owner keeps the owner's link for that room in
localStorage until it expires, so the room's public link, opened there later, enters as
the owner. An owner who came in through the sign-in gets that link from the room, in the
`welcome` only they receive: signed like the bot's and good for as long (an hour past the
room's end, 7 days in a room with no end), so a connection that drops after the 15 minutes
of the sign-in still comes back on its own.

How it shows on the bot's side:

- the run of each `/tela` and of each button of its cards is one `command.finished`,
  and the report route runs in the webhook trace, silent when clean;
- a room whose screen started is one `value.delivered` of `screen_share`;
- the `keiko_screen_room` and `keiko_relay` metrics ("Operational metrics" below), and
  the relay alert.

Steps before the release, in order (until they are done `/tela` answers that rooms are
closed, so the bot can ship first):

1. Cloudflare: the keikobot.com zone active in the account (its nameservers already moved
   there), because `rooms/wrangler.toml` serves the rooms on `tela.keikobot.com`, a custom
   domain the deploy creates in that zone and refuses without it; then
   `cd rooms && npx wrangler login`.
2. Realtime TURN key: dashboard, Realtime, TURN Server, Create; then
   `npx wrangler secret put TURN_KEY_ID --env production` and
   `npx wrangler secret put TURN_KEY_API_TOKEN --env production`.
3. The shared secret: `openssl rand -base64 32`; `npx wrangler secret put ROOMS_SECRET
   --env production`; the same value in SSM, `/keiko/rooms/secret` (SecureString,
   `sa-east-1`).
4. nginx on the VPS forwards `https://api.keikobot.com/v1/webhooks/rooms` like
   `/v1/webhooks/kick`: an unsigned `curl -X POST` answers 403.
5. `make rooms-deploy`, then `https://tela.keikobot.com` in SSM as `/keiko/rooms/url`
   (String). Check: `https://tela.keikobot.com/healthz` answers 200.
6. A Cloudflare budget alert, as a second warning beside the relay alert.
7. "Entrar com Discord", once: in the Discord Developer Portal, the Keiko app, OAuth2:
   under Redirects add `https://tela.keikobot.com/auth/discord/callback` and
   `http://localhost:8787/auth/discord/callback` (for local tests), then Save Changes;
   copy the Client ID; under Client Secret, Reset Secret and copy the value (Discord shows
   it once; the bot does not use it). Then `npx wrangler secret put DISCORD_CLIENT_SECRET
   --env production`, and in `rooms/wrangler.toml`, `[env.production.vars]`,
   `DISCORD_CLIENT_ID` = the Client ID (`DISCORD_REDIRECT_URI` is already the address
   above), then `make rooms-deploy`. Check: a public link shows the button, and signing
   in comes back with the picture. Locally, the same id and secret go in `rooms/.dev.vars`
   with the localhost redirect.

At the deploy the bot reads both parameters at start, and the slash command reaches
Discord at the command sync.

## The platforms' emojis and logos

The live notices of Kick, Twitch and YouTube, and the YouTube video notices, name the
account beside the platform's logo and end with a link button, "Assistir na Kick"
("Watch on Kick"). The logos ship with the image (`app/assets/platforms/`). The button,
and the title of the notification and StreamElements commands on their setup screens
and their panel, wear the platform's application emoji once it is uploaded to the
bot's own Discord application; until then the button has none and the titles keep
their own emoji. Upload them once per Discord application:

1. In the Developer Portal (discord.com/developers/applications), open the
   application, then Emojis, and upload four images named exactly `kick`, `twitch`,
   `youtube` and `streamelements`. The logos of `app/assets/platforms/` fit as they
   are (PNG, 128×128, under Discord's 256 KiB), StreamElements' included.
2. Restart the bot: at startup it asks Discord for its application's emojis
   (`Client.fetch_application_emojis`, `app/core/app_emojis.py`) and keeps them by
   name. No setting holds an id, so nothing else changes.
3. An application emoji belongs to its application: Keiko and Keiko Canary each read
   their own, so upload the four images to each. A name left out leaves only that
   button or title with its fallback; a Discord that refuses the list at startup
   leaves every one with its fallback until the next restart.

Where each logo comes from, and the brand rule it follows (the logos are drawn
unchanged, scaled with their proportions and centred on a transparent 128×128 square,
with the margin Discord's round crop of an author icon needs):

| File | Source | Rule followed |
| --- | --- | --- |
| `kick.png` | Kick's "K" symbol, `kick-logo-k.svg` from static.kick.com, in its green `#53FC18` on Kick's black, as Kick's app icon | Kick's developer terms: the marks only attribute Kick's offerings as the source (3.1), never modified or covered (D.1) |
| `twitch.png` | the Glitch, `twitch-glitch-purple.svg` from Wikimedia Commons, Twitch's purple `#9146FF` with its white inside | Twitch's brand guidelines and developer agreement: the asset unaltered in colour and shape, used only to attribute Twitch as the source |
| `youtube.png` | the YouTube icon, `youtube-icon-2024.svg` from Wikimedia Commons, red `#FF0033` with the white triangle | YouTube API branding guidelines: the icon attributes YouTube content in an app that gathers several sources; colours unchanged, never stretched, and "YouTube" never in the app's name. Not met: the icon should be at least 20 px tall on screen, and Discord draws an author icon in a 24 px circle, where the wider-than-tall icon is about 14 px tall |

## Backup and restore

Every day at 01:00 UTC the bot keeps a backup of its own databases in R2, and once a
month, at 01:30 UTC, the analytics events of the month just ended (a month a pass
missed goes out on the next pass that can, while its events last). Both are sealed to
one age public key, so nobody who can read the bucket or the channel can read them;
only the private key opens them, and the bot never holds it.

| What | Key in R2 | Kept |
|---|---|---|
| Backup | `backups/YYYY/MM/keiko_backup_<YYYY-MM-DD>.zip.age`, one object of every collection, no parts | 31 days (the bucket's lifecycle on `backups/`; a 30-day lock on `keiko-prod`) |
| Monthly events archive | `events/keiko_events_<YYYY-MM>.jsonl.gz.age` | for good |
| Hourly log files | `logs/YYYY/MM/DD/keiko_logs_<YYYY-MM-DDTHH>.jsonl.gz` | 90 days (the lifecycle on `logs/`) |

The backup object carries `collections` and `documents` as metadata, the archive
`events`, and each hourly file `records`. After the archive, at 01:30 UTC, one files
card on the logs files channel tells the night: the backup and each archived month
with a download link, and the day before's logs as records in hourly files with a
Grafana link. Without R2 (any of its four parameters missing) the backup is built at
01:00 as before, in parts under the channel's upload limit, with a collection too
large on its own left out and named, and the card at 01:30 carries the night's files
inside it (the backup, the day before's logs joined from the hourly files, and any
month archived), with a part that would take the message over the limit in a message
of its own; that fallback keeps a missing parameter from ever stopping the backup.
Each night records `job.files_kept` (where the backup and each month went and how it
ended; without R2, the backup is recorded `built` at 01:00 and `kept` once its card
is posted), which the daily report reads for its backup line. A night a restart or a
stop lost (no backup kept or skipped since 01:00 of the UTC day) is built again when
Keiko boots, and past 01:30 its files card is posted at once, as a missed month is
caught up. A pass whose upload or card fails is an error in the log channel, and the
channel's old backups stay until a new one is kept.

The backup leaves out four collections on purpose
(`DBConfigs.BACKUP_SKIPPED_COLLECTIONS`): `configs.integrations` and
`keiko.integrations` (each integration's settings, which can hold third-party
credentials; `keiko.integrations` is the one the bot reads), `audit.errors` (raw
exception text, which can quote a URL with a key in it) and `guild.logs` (the debug
logs of before Loki, no longer written and emptied by its TTL). A full restore needs
them from elsewhere: re-create the Notion
document in `keiko.integrations` by hand (`_id: "notion"`,
`options: {enabled, database_id}`; its token stays in SSM), since the bot reads it at
start and, without it, starts with Notion off; `audit.errors` starts empty, and the
last 90 days of logs stay readable in the hourly files in R2.

1. Make the key pair once, on your own machine, and keep `key.txt` offline (it is
   the only way to open any backup or archive, so keep a second copy):

   ```bash
   age-keygen -o key.txt        # prints "Public key: age1..."
   ```

2. Store the public key where the bot reads it, then restart the bot (the
   configuration is read at start). Locally, set `BACKUP_AGE_PUBLIC_KEY` instead.

   ```bash
   aws ssm put-parameter --name /keiko/backup/age_public_key --type String --value age1...
   ```

   Without it nothing is posted, and the log channel says so every day.

3. Restore a backup: download `keiko_backup_<date>.zip.age` from R2 (with the
   laptop's read-only token, or from the dashboard), or from the channel each
   `_<n>-of-<total>` part (each a zip of its own) of a backup posted there, open it,
   and import each collection, one canonical Extended JSON Lines file per
   collection, with its `_id` and types:

   ```bash
   aws s3 cp --endpoint-url "$R2_ENDPOINT" \
     s3://keiko-prod/backups/2026/10/keiko_backup_2026-10-05.zip.age .
   age -d -i key.txt keiko_backup_2026-10-05.zip.age > backup.zip
   unzip backup.zip -d backup                        # manifest.json counts each collection
   mongoimport --uri "$MONGO_URL" --db guild --collection cogs \
     --file backup/guild/cogs.jsonl --mode upsert
   ```

   Import into a scratch database first (`--db restore_guild`) when you only need
   to look something up.

4. Read a month of events the same way:

   ```bash
   age -d -i key.txt keiko_events_2026-09.jsonl.gz.age | gunzip \
     | mongoimport --uri "$MONGO_URL" --db keiko_archive --collection events
   ```

A new key pair only seals what is posted after the restart: keep every old
private key for as long as you keep the files it opens.

### What the logs files channel keeps

With R2 configured, no file is posted to the channel any more: the backup and the
archive go to R2, and the daily logs gave way to the hourly files. The channel keeps
the files posted before, and the backup and the archive of a night R2 was not
configured. Right after the backup, the same daily pass deletes the bot's own files
on that channel once they are past their kind's age
(`logs_archive.delete_old_files`, `app/core/logs_archive.py`):

| Kind | File names | Kept |
| --- | --- | --- |
| Backup | `keiko_backup_<YYYY-MM-DD>.zip.age`, or `_<n>-of-<total>` parts | 30 days (`Commands.BACKUP_RETENTION_DAYS`), and deleted only on a day a new backup was kept, in R2 or on the channel, so failing backups never take the last copies |
| Daily log | `keiko_logs_<YYYY-MM-DD>.jsonl.gz` (the export, 2026-08 until the hourly files) and `keiko_log.log` (the text file, 2024-03 until the hourly files) | 90 days (`Commands.DAILY_LOGS_RETENTION_DAYS`): they carry guild, user and session ids |
| Monthly events archive | `keiko_events_<YYYY-MM>.jsonl.gz.age`, or its parts | for good: it names no server and no member |

Once the channel holds no daily log younger than 90 days, a later release removes
this cleanup and the channel source of `make logs`.

A file counts only when the bot posted it and every file of its message fully
matches one kind's names; anything else (another author's file, any other name,
a message mixing kinds) is never deleted. A pass makes at most 100 delete
attempts (`Commands.LOGS_FILES_DELETES_PER_PASS`), failed ones included, oldest
first, so the first passes after this release, which meet years of daily logs,
clear them over days without holding Discord's rate limits, and the log channel
says how many are left. Once a pass that included the backups leaves nothing
behind, it records in `guild.logs_files` how far back the channel is clear (the
longest age before that pass), and the next passes read the channel's history
only from there, never the whole channel.

The log channel gets one line per pass, and only when there is something to
say: how many files the pass deleted and how many it left (the ones it failed to
delete included), each delete error once with how many files it hit, or, when
reading the history or writing the mark fails, that the pass stopped and after
how many deletes. A file already gone (deleted by hand, or by the other instance
during a deploy's overlap) counts as deleted. What a pass left is tried again
the next day. Download a backup or a daily log you want to keep longer.

When a kind or a file name changes (a new kind, a renamed file, a longer age),
delete the mark in the same deploy, so the next pass reads the whole channel
again; a pass never reads what is older than the mark:

```js
db.getSiblingDB("guild").logs_files.deleteOne({_id: "retention"})
```

**On the deploy that brings this retention**, before the first 01:00 UTC pass
after it: from that pass on, the daily logs older than 90 days go, 100 a day,
and nothing else holds them. Keep a copy first, with a full sync of the logs
tool (no `--incremental`, so every daily file still on the channel is indexed),
then copy the index somewhere safe; or download the attachments themselves:

```bash
python -m scripts.keiko logs sync
cp ~/.keiko/logs.db /somewhere/safe/keiko-logs-$(date +%F).db
```

## Watching the bot

### Operational metrics

`PrometheusCog` (`app/core/monitoring.py`) serves the default Prometheus
registry on port 8000 once the bot is ready, so a metric defined anywhere in the
process is scraped. Keiko's own:

| Metric | Labels | Recorded by |
|---|---|---|
| `keiko_event_loop_lag_seconds` (a histogram, buckets `Commands.HEARTBEAT_LAG_BUCKETS`) | `le` | every heartbeat tick, `metrics.record_loop_lag` |
| `keiko_build_info` | `version` | the heartbeat cog when it loads, `metrics.record_build_info` |
| `keiko_interactions_total` | `outcome` (`in_time`, `deferred`, `failed`), `code` (Discord's error code, such as `10062` or `40060`, or empty) | the form adapter (`open_feature`, `handle`, a click on a lost session), `run_feature_command` (a feature a button opens) and `Errors.on_app_command_error` |
| `keiko_webhook_refusals_total` | `route` (the URL rule, never the path a request typed), `status` (the 4xx it was answered with) | the refusal hook of `app/integrations/http.py` |
| `keiko_dependency_latency_seconds` (a histogram, buckets `Dependencies.LATENCY_BUCKETS`) | `dependency` (one of `Dependencies.NAMES`: `mongo`, `redis`, `discord`, `twitch`, `youtube`, `reminders`, `notion`, `translate`, `stream_elements`, `kick`) | every call, answered or not: the shared HTTP client (`app/integrations/__init__.py`) for the HTTP services, `MongoLatency` (a pymongo command listener on the async Mongo client) and `TimedRedis` with its `TimedPipeline`, one call per round trip (`app/__init__.py`), `discord_latency` (the aiohttp trace discord.py sends its requests through, `app/bot.py`), and `metrics.timed("translate")` around the language detection, which brings its own HTTP client |
| `keiko_form_*` | see `observability.py` | the form adapter |
| `keiko_interaction_first_answer_age_seconds` (a histogram, buckets `Dependencies.FIRST_ANSWER_AGE_BUCKETS`) | `kind` (`command`, `component`, `modal`, `other`) | the form adapter's first answer (`Answering.first`), once it came back from Discord: how much of Discord's three seconds the interaction had used, measured from its snowflake time (`interaction.created_at`) |
| `keiko_interaction_discord_requests` (a histogram, buckets `Dependencies.INTERACTION_REQUESTS_BUCKETS`) | `route` (`Dependencies.DISCORD_ROUTES`: `callback`, `original_get`, `followup_send`, `followup_edit`, `followup_delete`, `channel_send`, `attachments_refresh`, else `other`; read from the method and the path's shape, never an id) | `metrics.counting_discord_requests` around each form interaction (`open_feature`, a click), fed by `discord_latency`; every route is observed once per interaction, 0 when unused, so `_sum / _count` reads requests per interaction |
| `keiko_held_entries` (a gauge read at every scrape) | `structure` (`form_sessions`, `looked_up_accounts`, `journeys`, `settings_cache`, `images`, `analytics_queue`, `debug_logs_queue`, `discord_messages`, `discord_members`, `recent_members`, `tallies`: the keys every counter buffer of `app/core/tallies.py` holds, `cooldowns`: the keys every cooldown of `app/core/cooldowns.py` holds, `flow_links`: the messages and interactions `app/core/flows.py` knows the flow of, `flow_cards`: the flows the log channels' handler holds for their next action; `levels_calls`: the members XP follows in a call, `levels_call_days`: the members it counted in a call lately, both registered by `app/commands/levels/service.py` when it is imported) | `watch_held_entries` in `app/core/monitoring.py`, when the heartbeat cog loads; a count that cannot be read is NaN |
| `keiko_hook_messages_total` | `command` (a command's key), `outcome` (`seen`: a message its hook read in a server where it is on, `counted`: one it counted, for XP a message that earned XP) | `metrics.record_hook_message`, from the command's message hook (`earn_from_message` of `levels`) |
| `keiko_voice_members` (a gauge read at every scrape) | `command` (a command's key) | the members in a call the command's voice hook follows, bots left out: `app/commands/levels/service.py`, when it is imported |
| `keiko_voice_credited_total` | `command` (a command's key), `unit` (`xp`, `seconds`) | `metrics.record_voice_credit`, each time the voice hook of `levels` credits a member: the XP of the day, the XP by the minute and the seconds in a call with someone |
| `keiko_tallies_flush_keys` and `keiko_tallies_flush_seconds` (histograms, buckets `Commands.TALLIES_FLUSH_KEYS_BUCKETS` and `Dependencies.LATENCY_BUCKETS`) | `tally` (the name a command gave its `Tallies`: `levels`) | every write of a counter buffer, a flush or an early one, with its keys and how long its bulks took (`Tallies._written`) |
| `keiko_pictures_painted_seconds` (a histogram, buckets `Dependencies.LATENCY_BUCKETS`) | `picture` (the name a command gave the picture: `profile`, the `/perfil` picture of `levels`) | every picture painted through `painting.painted` (`app/ui/painting.py`), on its thread: its count is the pictures painted, its sum the time the drawing took, never whom it was for |
| `keiko_runs_total` | `outcome` (how the run ended: `ran`, `saved`, `turned_on`, `changed`, `turned_off`, `paused`, `resumed`, `given_up`, `stopped`, `failed`), `source` (where it started, one of the catalog's `sources`); `other` for a value outside either list | `metrics.observe`, an analytics observer the heartbeat cog registers when it loads, from each `command.finished`: one count per run, whatever started it |
| `keiko_setups_total` | `outcome` (`finished`: a setup that ended `saved`, `turned_on` or `changed`; `given_up`: one left idle, sent back from its intro or replaced by a newer one; `failed`: one whose save raised) | the same observer, from a `command.finished` whose `kind` is `setup`; a panel never counts here |
| `keiko_server_changes_total` | `change` (`joined`, `left`) | the same observer, from `guild.joined` and `guild.removed` |
| `keiko_subscription_failures_total` | `platform` (the service, one of `Dependencies.NAMES`, the names `keiko_dependency_latency_seconds` uses: `twitch`, `youtube`, `kick` record it), `reason` (the reasons `subscription.failed` records: `refused`, `not_found`, `rate_limited`, `server_error`, `unreachable`, `unconfigured`, `expiring`, `denied`, and Twitch's `authorization_revoked`, `user_removed`, `notification_failures_exceeded`, `version_removed`, `revoked`); `other` for a value outside either list | the same observer, from `subscription.failed`; the account is never a label, the daily report names it |
| `keiko_screen_rooms_total` | `command` (a command's key: `screen_share`), `stage` (`opened`, `limited`: refused by the day's room time, `started`: its screen was first shared, `ended`), `plan` (`free`, `premium`) | `metrics.record_screen_room`, from `/tela` and the rooms service's reports |
| `keiko_screen_room_ends_total` | `command`, `reason` (`expired`, `owner`, `replaced`, `idle`), `relayed` (`yes` when a connection of the room needed the TURN relay) | `metrics.record_screen_room_end`, from each `room.ended` report |
| `keiko_screen_room_asks_total` | `command`, `answer` (`asked`, `admitted`, `denied`) | `metrics.record_screen_room_ask`: a member asking to watch a room of picked people, and the owner's answer |
| `keiko_screen_room_peak_people` and `keiko_screen_room_minutes` (histograms, buckets `Commands.ROOMS_PEOPLE_BUCKETS` and `Commands.ROOMS_MINUTE_BUCKETS`) | `command` | each `room.ended` report: the most people at once and the minutes its screen was shared |
| `keiko_relay_month_gigabytes` and `keiko_relay_cap_gigabytes` (gauges) | none | each `room.ended` report: what the rooms service relayed through TURN this month and its cap |
| `keiko_log_delivery_failures_total` | `part` (`loki_push`: a push Loki refused or never answered, counted at each try; `r2_upload`: a pass of the hourly upload to R2 that failed; `log_card`: a card Discord refused, the join and leave cards included; `other` for a part outside the list) | `debug_logs.report_flush_failure`, the one report those three parts already wrote to stderr |

The two interaction probes read, per route, the requests one interaction sends,
`sum by (route) (rate(keiko_interaction_discord_requests_sum[1h])) / sum by (route) (rate(keiko_interaction_discord_requests_count[1h]))`,
and the share of first answers that came back after two seconds,
`1 - sum(rate(keiko_interaction_first_answer_age_seconds_bucket{le="2.0"}[1h])) / sum(rate(keiko_interaction_first_answer_age_seconds_count[1h]))`.

The launch counters read what analytics records, so they add no call to a command,
and a product event stays the record: Prometheus gets a count by closed labels,
never the event's ids (`docs/analytics.md`, boundary rules). The observer runs only
while analytics does: `ANALYTICS_ENABLED=false` stops the four counters that read
events, and `keiko_log_delivery_failures_total` goes on. They hold 381 series:
176 runs (11 outcomes by 16 sources, `other` included in both), 3 setups, 2 server
changes, 196 subscription failures (14 services by 14 reasons, though only three
services subscribe) and 4 log deliveries. The heartbeat cog creates every one of
them at 0 when it loads (`metrics.watch_launch`), so the first count after a restart
shows in `increase()` and `rate()`.

`PrometheusCog` adds the library's own, among them `discord_connected{shard}` (1
while the gateway is up), `discord_stat_total_guilds` (the servers Keiko is in) and
`discord_event_on_interaction_total{shard, interaction, command}`, every
interaction the gateway delivered: slash commands, context menus, buttons, selects,
modals and autocomplete.

**No label is ever a guild or a user id.** A label takes one series per value, so
an id is both a privacy leak and an unbounded number of series; every label above
is a closed list (`tests/test_metrics.py`, `tests/test_outside_calls.py`).
`app/core/metrics.py` is the
generic home for what every layer records, so a cog never imports the form
adapter to record a number. A dependency outside `Dependencies.NAMES` is refused
before the call is sent, so a typo cannot open a new series.

Every call an integration makes waits at most `Dependencies.HTTP_CONNECT_TIMEOUT_SECONDS`
to connect and `Dependencies.HTTP_READ_TIMEOUT_SECONDS` between two reads, unless the
call names its own (YouTube's and StreamElements' shorter ones); the language detection
brings its own client and keeps its 5 s (`Dependencies.LANGUAGE_DETECTION_TIMEOUT_SECONDS`).
Two `requests` calls stay outside the shared client on purpose, with their own bounds:
the heartbeat's ping and the welcome's picture downloads (`OWN_REQUESTS` in
`tests/test_outside_calls.py` names them and why). The Mongo clients give up after
`DBConfigs.MONGO_SERVER_SELECTION_TIMEOUT_SECONDS` without a server, and a read after
`DBConfigs.MONGO_SOCKET_TIMEOUT_SECONDS`; only the boot's first ping asks again, for up
to `DBConfigs.MONGO_BOOT_WAIT_SECONDS`, so a deploy that starts during a primary
election waits for it. A secret never travels in a URL: Twitch's
client secret goes in the body of the token request and the YouTube key in the
`X-Goog-Api-Key` header (`tests/test_outside_calls.py`).

Each interaction is counted once: a form command when it opens (a command that
raises is counted by the error handler instead), a feature a `/setup` or greeting
button opens when it raises (`run_feature_command`, which has no error handler
behind it), a click when it ends (`failed` when an effect raised, or anything
else, with the code Discord answered). The 1.5 second clock that defers a late
answer decides `deferred`, or `failed` when Discord refused the deferral itself.

### Alerts to create in Grafana

The first three are kept in the repository as Grafana alert rules,
`docs/grafana/keiko-launch-alerts.json`, imported as "Launch watch" says; the
others are created by hand, with a first threshold to tune against real traffic:

| Alert | Expression | For | What it means |
|---|---|---|---|
| Interactions or runs failing | `(sum(rate(keiko_interactions_total{outcome="failed"}[15m])) / sum(rate(discord_event_on_interaction_total{interaction!="autocomplete"}[15m])) > 0.05 and sum(increase(keiko_interactions_total{outcome="failed"}[15m])) >= 3) or (sum(rate(keiko_runs_total{outcome="failed"}[15m])) / sum(rate(keiko_runs_total[15m])) > 0.05 and sum(increase(keiko_runs_total{outcome="failed"}[15m])) >= 3)` | 5m | more than one interaction, or one run, in twenty failed, at least three of them; the code label says why an interaction failed (`10062`: answered too late, `40060`: answered twice) |
| Memory near the limit | `max(process_resident_memory_bytes and on (instance, job) keiko_build_info) / 1024^3 > 1.2` | 15m | the process holds 1.2 GiB, 80% of the container's `MEMORY_LIMIT` (1536 MiB); the deploy's limit kills it at 100%. The join on `keiko_build_info` leaves out the other processes the VPS Prometheus scrapes |
| No log line in Loki | in Grafana's alerting on the Loki data source: `sum(count_over_time({app="keiko", env="prod"}[15m])) < 1`, no data counting as firing | 0m | no line reached Loki in 15 minutes: the bot is down, or its push is failing (`keiko_log_delivery_failures_total{part="loki_push"}`, `debug_logs.stats()`, stderr in `docker logs`) |
| Event loop late | `sum(increase(keiko_event_loop_lag_seconds_count[10m])) - sum(increase(keiko_event_loop_lag_seconds_bucket{le="5.0"}[10m])) > 0` | 0m | a heartbeat tick woke up more than five seconds after its time in the last ten minutes: something blocked the loop |
| Gateway down | `max(discord_connected) == 0` | 5m | the process is up but not connected to Discord |
| Webhook sender refused | `sum by (route) (increase(keiko_webhook_refusals_total{status=~"40[13]"}[1h])) > 0` | 0m | a request was refused for its signature or its credentials in the last hour: one forged request, or a secret that no longer matches, which stops every real notice of that route without a word |
| Webhook refusal flood | `sum by (route, status) (increase(keiko_webhook_refusals_total[15m])) > 20` | 0m | a route refusing in bulk: someone is flooding it |
| Memory growing | `(deriv(process_resident_memory_bytes[6h]) and on (instance, job) keiko_build_info) * 86400 > 10e6` | 6h | the process gained more than 10 MB a day for six hours; `keiko_held_entries` says which structure grows, or none does and the growth is outside Python's objects |
| Relay near its cap | `max(keiko_relay_month_gigabytes) / max(keiko_relay_cap_gigabytes) > 0.8` | 0m | the rooms service relayed 80% of the TURN it allows itself this month; past the cap, a guest whose network needs the relay cannot watch |
| Dependency slow | `histogram_quantile(0.95, sum by (le, dependency) (rate(keiko_dependency_latency_seconds_bucket[10m]))) > 5 and sum by (dependency) (rate(keiko_dependency_latency_seconds_count[10m])) > 0.02` | 10m | one call in twenty to one dependency took more than five seconds for ten minutes: it is on its way to its timeout, and every feature behind it with it; the `dependency` label names which, and the second half keeps a dependency called a few times an hour from paging on one slow call |

`discord_event_on_interaction_total` without autocomplete is the denominator of
the interactions: it counts every interaction Discord delivered, whatever handled
it, and an autocomplete is never answered by anything that counts a failure, so
leaving it in would only dilute the ratio. The runs' denominator is every run, each
counted once as it ends, so that share is exact. The counters reset together when
the process restarts, so `rate()` keeps the ratios honest across deploys. When the
process itself is gone there is nothing left to scrape: that is the heartbeat
monitor's job, not Grafana's, so the memory rule reads no data as fine.

The failure alert keeps for both shares the one-in-twenty threshold the
interactions alone had, so a page means the same for either. A failed interaction
is one a person saw fail even when the run behind it went on, and a failed run is
one whose own code raised even when Discord got its answer: either alone is worth a
page. The floor of three failures in the window is for a quiet hour, when twenty
runs in fifteen minutes make one failure 5% already. While all is well, the query
returns nothing, which the rule reads as fine. It waits 5 minutes instead of the 15
the interactions alone waited: the 15-minute window already smooths the share, and
the wait only keeps one evaluation at the edge from paging.

The log rule fires at once (0m instead of 15m), since its own 15-minute window is
the wait, and it fires on no data too, since a Loki that holds no line for the
query answers nothing rather than 0.

The two refusal alerts answer different questions. Twitch, YouTube and the
reminders API send a handful of requests an hour, so a secret that stopped
matching never reaches twenty refusals in fifteen minutes: the first alert fires
on a single 401 or 403, because nothing else would say the notices stopped. The
flood alert is for the other case, a stranger sending garbage.

The lag is a histogram because a gauge keeps only the last tick: after a freeze,
discord.py runs the missed ticks back to back until it is on schedule again, so
a second later the gauge reads an on-time tick and the freeze is gone. The
histogram keeps every tick, and the alert asks whether any tick in the window
was more than five seconds late (`le="5.0"` is how the client names that bucket).

### Launch watch

The dashboard an operator keeps open on the day of a release, and the three alerts
the repository keeps, live in `docs/grafana/`, and this section says how to import
them: nothing in `app/` reads them and nothing runs them. `keiko-launch.json` is the
dashboard, in Grafana's export format, and `keiko-launch-alerts.json` the alert
rules, in Grafana's provisioning format; `tests/test_metrics.py` refuses either one
reading a metric the process does not export. The dashboard's rows, top to bottom:
up and serving (the gateway, the version, the servers, the memory, the failed runs
of the last hour, the log lines of the last 15 minutes), interactions and runs,
servers and notices, the process, the logs.

Import both into the Grafana Cloud stack once, and again after a change to either:

1. The dashboard: Dashboards > New > Import, upload `docs/grafana/keiko-launch.json`,
   pick the Prometheus data source that holds Keiko's metrics and the Loki the bot
   pushes to, then Import. Its uid, `keiko-launch`, makes a later import replace it.
2. A folder for the rules: Dashboards > New > New folder, `Keiko`. Its uid is the end
   of its address (`/dashboards/f/<uid>/`).
3. The two data sources' uids: under Connections > Data sources, each one's uid is
   the end of its address (`/connections/datasources/edit/<uid>`).
4. A token: Administration > Users and access > Service accounts, one with the Admin
   role and a token. Delete the account once the rules are in.
5. The rules, through the alerting provisioning API, from the repository's root:

   ```bash
   GRAFANA_URL=https://<stack>.grafana.net GRAFANA_TOKEN=<token> FOLDER=<folder uid> \
     PROMETHEUS=<prometheus uid> LOKI=<loki uid>
   jq -c --arg folder "$FOLDER" --arg prometheus "$PROMETHEUS" --arg loki "$LOKI" '
     .groups[] as $group | $group.rules[]
     | .data |= map(.datasourceUid |= ({"${KEIKO_PROMETHEUS_UID}": $prometheus,
         "${KEIKO_LOKI_UID}": $loki}[.] // .))
     | . + {folderUID: $folder, ruleGroup: $group.name, orgID: 1}' \
     docs/grafana/keiko-launch-alerts.json |
   while read -r rule; do
     curl -sS -X POST "$GRAFANA_URL/api/v1/provisioning/alert-rules" \
       -H "Authorization: Bearer $GRAFANA_TOKEN" -H "Content-Type: application/json" \
       -H "X-Disable-Provenance: true" --data "$rule"; echo
   done
   ```

   Each answer is the rule as stored. A rule already there answers 409: send the
   same body with `PUT` to `/api/v1/provisioning/alert-rules/<uid>` instead.
   `X-Disable-Provenance` keeps the rules editable in the interface.
6. Alerting > Alert rules: the group `keiko-launch` sits in the folder `Keiko`; set
   it to evaluate every minute if it shows another interval. The rules notify through
   the default notification policy, so point that policy at where the team reads
   alerts.

A Grafana that reads provisioning files takes `keiko-launch-alerts.json` as it is,
from its `provisioning/alerting` folder, with `KEIKO_PROMETHEUS_UID` and
`KEIKO_LOKI_UID` in its environment.

### The heartbeat

The `Heartbeat` cog (`app/core/monitoring.py`) ticks every `Commands.HEARTBEAT_SECONDS`. Each tick is
counted with how late it woke up against the time it was scheduled for, the loop
lag a blocked event loop shows first, then pings `HEARTBEAT_URL` through
`app.core.threads.to_thread`. A monitor that stops hearing the ping is how a stopped,
frozen or disconnected bot gets noticed: a frozen loop never runs the tick, and
while the gateway is down (`on_disconnect`, until `on_ready` or `on_resumed`) the
tick records the lag and skips the ping.

The lag is read against the schedule, not against the previous tick. discord.py
anchors a relative loop to its schedule: during a tick, `next_iteration` is this
tick's time plus the interval, and a late tick does not move the next one. So
`now - (next_iteration - interval)` is how late this tick is, while the gap
between two ticks minus the interval is only how much later it is than the last
one, which reads zero for a loop that is always three seconds behind.

`HEARTBEAT_URL` is optional: empty turns the ping off (the local default), and in
production it is the SSM parameter `/keiko/heartbeat/url`, read without failing
the boot when it was never created or the bot may not read it. A failed ping is a
warning under a silent trace: pushed to Loki, never posted, and it names
the error type only, because the URL carries the monitor's token. For the same
reason `urllib3` logs at INFO at most (`app/logger.py`): at DEBUG it writes every
request line, path included.

### The version it runs

`app_version()` (`app/config.py`) reads `APP_VERSION`, which the deploy sets to
the release tag, and is the one place that does; it reads `dev` anywhere else.
The version is on every analytics envelope, every log line, the
`Version` field of every trace and journey message, the startup message, and
`keiko_build_info`.

## When analytics fails

| Situation | What happens |
|---|---|
| Mongo down | the batch is dropped, a warning is logged, commands keep working |
| Redis down | events and counts are unaffected, since the writer writes no Redis key |
| Queue full | the newest event is dropped and counted |
| Event not in the catalog | dropped and counted |
| Exception inside `record` | swallowed at the boundary, never propagates |
| Mongo down when a change is written | the change is lost, counted in `change_failures` and logged as a warning; the command goes on |
| Bot stops: a deploy's SIGTERM, `/admin`'s Restart (the same SIGTERM), a run that fails | both queues are written before the process ends (`run` in `app/bot.py`); a start Discord refused writes them again after its five-minute wait, unless a SIGTERM ends the wait first |
| SIGKILL, an OOM kill or a hard crash of the interpreter | up to a few seconds of queued events are lost, by design |

`ANALYTICS_ENABLED=false` turns `record` into a no-op without a deploy, except for a
change: `events.changes` is the only history a server has, so a `collection: changes`
event is still written, and only the queue and the journey go quiet
(`tests/behavioral/regressions/test_analytics.py`).
The `/admin` hub quotes a problem when events were dropped since the last restart, when the
logs stop reaching Grafana, or when last night's backup was not stored.

## The event loop and its threads

Everything runs on one loop: the gateway heartbeat, every interaction, every
listener, every job. `requests`, the sync pymongo client and `time.sleep` are
synchronous, so a coroutine that reaches them directly stops the bot, and Discord
gives an interaction three seconds, so a blocking call between the click and the
acknowledgement is a failed interaction the person sees.

Mongo is reached only through the async repositories of `app/data/`, awaited on the
loop; the sync pymongo client stays in `app/migrations/` (which runs before the loop)
and the scripts. A thread job that cannot be a coroutine (the daily backup and the
archives, the YouTube hub calls, the settings cache's fallback read, a Flask webhook)
waits on a repository through the client's loop with `app.data.wait` or
`app.data.iterate`. `app.core.threads.to_thread` stays the way through for `requests`, Redis and
the other synchronous calls, and `app/forms/` never reaches them at all
(`tests/forms/test_boundary.py` refuses `requests`, `pymongo` and `time.sleep` there).
`tests/behavioral/regressions/test_event_loop_is_never_blocked.py` reads every
coroutine of `app/` and fails on a direct or indirect call to a blocking function;
its docstring keeps what it cannot see, and its `ALLOWED` list is empty and only
shrinks.

The calls a thread takes run on Keiko's own pool, not asyncio's: `DiscordBot.setup_hook`
calls `app.core.threads.install` before any cog loads, and `app.core.threads.to_thread`
hands every call to `Dependencies.BLOCKING_IO_THREADS` threads named `keiko-io`. The
loop's own work, the host name lookup and the TLS handshake of every new Mongo
connection and every Discord request, runs on `Dependencies.LOOP_IO_THREADS` threads
named `keiko-loop`, the loop's default executor, so a burst of thread jobs waiting on
Mongo through `app.data.wait` never leaves the lookups their reads wait for without a
thread (`tests/behavioral/regressions/test_cache_and_data.py`, which also refuses
`asyncio.to_thread` and `run_in_executor` anywhere else in `app/`). `app.data.wait`
gives up after `DBConfigs.MONGO_THREAD_WAIT_SECONDS` with a `TimeoutError`, cancelling
the read, so no thread waits forever on a loop that is gone. What a thread is handed never walks
Discord's cache, which the loop changes as servers and channels come and go: the `/admin`
hub and its find read servers on the loop and hand over only their Mongo, Twitch and
reminders reads.

A stop has thirty seconds before Docker kills the process (step 1 of "What a deploy
does to the running bot"). Closing the loop drops the calls still queued and waits for
none under way; closing the bot unloads the Analytics cog, which gives a flush writing
its batch up to `Dependencies.BLOCKING_IO_STOP_WAIT_SECONDS` to end before its last
flush; the pool calls under way and the changes being written (`analytics.written`)
get as long again each, and only then the log writer and the Mongo client close. What
is logged after the loop is gone is written by `run` on a loop and a client of its
own, bound with `app.data.bind_loop` (`tests/behavioral/contracts/test_graceful_stop.py`).

## Reading the logs

The Discord channels render logs for a person to read, and rendering costs
information: `format_traceback_message` keeps the last 15 frames and 3000
characters. Every record at INFO and above, the full traceback included, goes to
three places at once (`app/logger.py`):

| Piece | Where | Holds |
|---|---|---|
| `StoredLogsHandler`, `debug_logs` | Grafana Cloud Loki, 14 days | every line within seconds, searchable |
| `HourlyLogFiles` | `/app/logs` (`/opt/keiko/logs` on the host), then R2 `logs/`, 90 days | one JSON Lines file per UTC hour |
| the console | `docker logs keiko-bot` | the text lines, while the container lives |

Each line is the same JSON document in Loki and in the files: its time, level,
message, the module, function and line that logged it, the traceback, the trace,
session, server and user ids, and the release that wrote it (`app_version`), so a
line from before a deploy and one from after it never read alike. An error's line
also carries what its error card says it is (`error`, `signature`, `subject`), so the
log reader groups and names errors as the cards do. In Loki, the
stream labels are `app="keiko"`, `env` (`prod` or `dev`), `level` and `source`;
`trace_id`, `session_id`, `guild_id`, `user_id`, `feature`, `log_type` and
`app_version` are structured metadata, filtered with `| trace_id="..."`.

The push (`app/integrations/loki.py`) leaves on a writer task as records arrive, up
to `DEBUG_LOGS_FLUSH_BATCH` lines per request. A push Loki refuses for a while
(429, a 5xx, the network) keeps its lines and tries again after
`Observability.LOKI_BACKOFF_SECONDS`, 5 seconds doubling up to 60, while the queue
of 5,000 holds the new ones; a push Loki refuses for good (another 4xx) drops its
lines, counted by status. `debug_logs.stats()` counts what was pushed, refused,
held and lost in the last hour, and the last push and upload. None of it ever logs:
a failure goes to stderr and to `keiko_log_delivery_failures_total`.

Every hour, at two past (`Analytics.upload_log_files`), the hours that ended are
gzipped and uploaded with their record count; a stop does the same with the hour
it cuts short. A local file goes 48 hours after its upload; one that never reached
R2 (no R2, or R2 failing) goes after 7 days, and an upload that failed is tried
again the next hour. A restart inside an hour uploads the whole hour again at its
end, so R2 keeps one object per hour.

Inside 14 days, search Loki in Grafana's Explore: `{app="keiko", env="prod"}`, then
`| trace_id="<id>"` for every line of one run. From a terminal, or for an agent,
the log reader (`make logs`, `scripts/keiko/logs/`) answers the same questions over
the whole 90 days: it reads Loki for the last 14 days, the current hour included,
and the hourly files of R2 before them, downloaded once into a local SQLite index
(`~/.keiko/logs.db`); an hour both hold is read from Loki. Its tokens are the
laptop's own, never the bot's and never in SSM: `LOKI_URL`, `LOKI_USER` and
`LOKI_READ_TOKEN` (a Grafana access policy with `logs:read` only), and
`R2_ENDPOINT`, `R2_READ_BUCKET`, `R2_READ_ACCESS_KEY_ID` and
`R2_READ_SECRET_ACCESS_KEY` (an Object Read token on `keiko-prod`), from the shell or
the local `.env`. `trace` also reads the run's `traces.runs` record, from `MONGO_URL`
(`--mongo dev`, the default) or `MONGO_URL_PROD` (`--mongo prod`, a read-only user).
Each command takes `--env prod|dev` and `--json`, and ends with the sources it read:

```bash
python -m scripts.keiko logs errors --since 24h      # failures grouped as the error cards group them
python -m scripts.keiko logs trace 526cff            # every line of one run, and its traces.runs record
python -m scripts.keiko logs server 921659827523051530 --since 7d
python -m scripts.keiko logs find "Unknown interaction" --since 30d
```

`query` is `find` under its old name. The daily files posted to the logs files channel
before the hourly ones are read once `sync` indexed them, while the channel keeps them
(`DISCORD_BOT_TOKEN_PROD`, `ADMIN_LOGS_FILES_CHANNEL_ID`); `sync` also indexes every
hourly file of R2 at once, and `--source r2` or `--source channel` reads one:

```bash
python -m scripts.keiko logs sync --incremental   # index new hourly and daily files
```

The skill `.claude/skills/keiko-investigate/SKILL.md` turns an error, a log card or
a print of one into these commands.

`scripts/` never ships in the deploy image and `app/` never imports it
(`tests/scripts/test_scripts_boundary.py`).

How a log call becomes one message per unit of work (the trace, its boundaries,
silent and quiet traces) is `docs/analytics.md`, "The trace".

### The log channels

Each admin log channel gets one card per unit of work, never one per line
(`app/core/log_cards.py` builds them from plain data, `DiscordLogsHandler` in
`app/logger.py` posts and edits them; the bot creates the handler before any cog
loads). A card never writes a server's name: a server is its ID in code style on the
line that names who acted (`By @x in `1001``), and its grey **Inspect** button
(`ka:inspect_server:<id>`) opens it for an operator alone; a card about several
servers carries a select of their IDs instead. Only a server's Today and Since the
start, opened privately from those, name it.

| Channel | Gets |
|---|---|
| Commands | one **day card** per UTC day (the flows that began that day grouped by how they ended, `LogChannels.DAY_PAGE_FLOWS` a page with **Previous** and **Next** under it, and in a group under the ID of the server they ran in, each with who, when and how many actions when more than one; a select of the day's servers), and its thread, with one **flow card** per flow, posted when its first run ends and edited at each action after it |
| Errors | one **error card** per error signature, edited with ×N while it repeats within `ERROR_REPEAT_WINDOW_SECONDS`, naming the last run's `trace_id` |
| System | the **start card**, once per process, edited when the same process reconnects; the **daily report** at 00:05 UTC for the day before; the weekly digest; a record logged outside any trace that is not an error |
| Bot actions | the **join and leave cards** (the system channel while none is set), and the birthday reconciliation |

Every run (a slash command, a context menu, a prefix command, a routed action, a
form session) records one `command.finished`, and the handler tells it on the card of
its flow as an analytics observer, so the thread and the day card read the same events.

A **flow** is a command and everything pressed afterwards on the messages it produced
(`app/core/flows.py`), one card with one timed line per action (`18:52 Pressed End
room`), a press by someone else naming that person. Its id is the interaction that
began it, found from the message pressed: Discord writes on a message which
interaction it answered (`interaction_metadata`), so nothing names a command and a new
one groups with no work of its own. A message sent with `channel.send` says of no
interaction: the command that sends one while answering calls
`flows.posted(interaction, message)`, and without it the presses on that message are a
flow of their own. How a flow behaves:

- It takes actions for `LogChannels.FLOW_HOURS` (24) after it began and belongs to the
  day it began, past midnight too; a later press begins another one.
- A form opened from a button keeps its own story card and its own line of the day,
  since it has steps, refusals and an ending of its own.
- The first run posts the card at once; after that it is edited at most once every
  `FLOW_CARD_EDIT_SECONDS`, what waits being drawn by the loop of the day card. An edit
  or a post Discord refuses waits `DAY_CARD_EDIT_SECONDS`, a card someone deleted is
  posted again whole, and one in an archived thread opens it for the edit alone.
- A card holds `RUN_CARD_LINES` lines: the first ones, how many are left out, and the
  latest.
- The process holds `FLOWS_HELD` flows and `FLOW_LINKS_HELD` messages and
  interactions, the ones used longest ago leaving first. A flow it no longer holds, a
  restart included, finds its card in `guild.messages` (subject `flow:<id>`, forgotten
  when the flow ends) and its runs in `events.commands`, a run whose card
  told more (`Opened the help`) reading `Ran <command>` from then on. After a restart only the
  messages that answered the command itself are known to be of its flow: a press on a
  message a button had opened, or on one sent with `channel.send`, begins another.

The day card is posted at the day's first run, kept in `guild.messages` (subject
`day:<YYYY-MM-DD>`, expiring after 90 days) so a restart edits the same card, and
drawn again from `events.commands` at most every `DAY_CARD_EDIT_SECONDS`; an edit
Discord refuses (30046) waits for the next window. The card is one message for the
whole channel, so its page is too: only an operator turns it, at once whatever the
window, and it stays there when a run draws the card again or Keiko restarts. Its thread hides after
`DAY_THREAD_ARCHIVE_MINUTES` (a day) without a run, and opening a day's thread
archives the threads of the days before, so the channel list shows today's alone; a
run that ends late still posts in its day's thread, which reopens it. A form session's card tells
its story (`app/core/journey.py`): where it was opened from, each step by its English
name (Intro, Review, Settings, a step's title, `List › Item`) with its time, and how it
ended. The story reads nothing and posts nothing until the session ends, and its lines
never hold a value: a refusal names the step and the error key, an edit names nothing,
an item added or removed is named by what its list calls one (`items.item` in the
form, `Link added`). A step drawn again in a row is one line, and a saved setup ends
on Saved, its card's header already saying it was turned on. A run outside a form
tells what its events say it did, from the catalog's `run_line` (`Opened the help`),
since `keiko_command` stamps the interaction with its trace and the run's end carries
it; a run whose events say nothing reads `Ran <command>`.

A job posts only when it fails, as its error card, named as the command that runs it
declares it in `Command.jobs` (a schedule kind, a reminder title or a job of its own:
`Birthday notices` with the command's emoji); a reminder's work runs as the job of its
title. The registry refuses a schedule kind or a reminder title with no name there.
The daily report's jobs line reads the same names, in the order the commands are
declared: `<name> in <n> servers` when the job fans out, else `<count> <name>s`. A
server's Since the start tells each change once, Keiko's own joining and leaving
without who added it, and a run only when it changed nothing.

An error that names a form session gets a ✅ reaction once the same person uses
the same feature in the same server without a failure, in that session or a new
one (`journey.recovered` with `journey.recovery_key`, called from
`observability.log_effects`): the person carried on. An error nobody got past keeps
none, and the handler forgets a pending error after
`Commands.ANALYTICS_RECOVERY_WINDOW_SECONDS`.

Log Inspection on a card reads the server from its Inspect button, or from its
select when the card names one server; a card of several asks for the select. An old
embed is still read from its fields.

## Reading the analytics

Analytics that waits to be asked for does not get read, so the surfaces are
ordered by how little effort they need.

### The weekly digest

`app/commands/admin/digest.py`, posted to the admin channel every Monday by a
second `@tasks.loop(time=...)` in the `Analytics` cog. It leads with what needs
a decision and keeps the rest short:

```
📊 Keiko — week of 08/08 – 14/08
82 guilds (+3 joined, -1 left)
14 of them delivered value this week

⚠️ Needs attention
• block_links: 4 setups died at `custom_link` (repeated validation failure)
• reminders_birthday: 1 setup died before the first step (left without a recorded problem)
• 2 guilds where Discord refused an action

📉 Settings nobody uses
• welcome_messages / `welcome_custom_image` — 0 of 31 guilds
• block_links / `mode` — 0 of 9 guilds, all on the default `block_all`

⏱️ Slowest steps
• block_links / `custom_link` — median 48s

✅ Delivered value
• 210 links blocked
• 47 welcomes sent
• 8 birthdays celebrated
```

The window is a rolling 7 days with no stored watermark, so a restart never
skips or duplicates a week. A quiet week still gets a message: a digest that
sometimes fails to arrive makes you doubt it every week. The guild count comes
from the bot (`len(bot.guilds)`), never from the analytics lifetimes, which exist
only for the guilds that did something. "Delivered value" is the window, read from
each server's daily counts, never a lifetime's `last_value_at`; the joined, left and
delivered totals come from Keiko's own `day:YYYY-MM` counters. The drop-off and
step-time sections are rebuilt from the raw events, so they cover the 90 days those
are kept, and say so. Tunables live in `Commands.ANALYTICS_DIGEST_*`.

### The /admin hub

`/admin` is the one operator command of the admin server, for an Administrator
there (`app/commands/admin/`). Without an option it opens the hub: how long Keiko
has been online, its latency, its memory, how many commands failed in 30 days and
the last restart, a `> ⚠️` line for each pipeline that is not keeping what it
should, and one row per area:

| Row | Opens |
|---|---|
| 🏠 Servers, 👤 People | Find: a server or a person by name or ID; a server's card (owner, deliveries, settings, the features on, the latest events, History, Full timeline, Forget analytics) and a person's (the servers they added Keiko to, then the ones they own whose inviter is unknown) |
| 📡 Subscriptions | each Twitch streamer and YouTube renewal with how many servers follow it, the ones nobody needs quoted; Sync asks, then removes them |
| 🐶 Keiko | the status, the activity, the rotation (pin one, or rotate again) and the seven operator channels, each saved at once |
| 🧪 Previews | posts a command's real card (the welcome, a level up, the digest, the podium) for a member in a channel of the admin server, saving nothing |

Under the card: Today's log (today's hourly files joined as one attachment, or
Grafana when it is over what Discord takes), Sync commands (the global commands
and the admin server's) and Restart, which asks and then stops Keiko as a deploy
does, so Docker starts it again. `/admin find:` opens a server or a person at once,
and Log Inspection and User Inspect, the two menus, open the server a log card is
about and a person's card. Forget analytics asks first, with the counts it erases.

The reports of before (`ReportBrowser` over `app/commands/admin/analytics.py`) wait
for the Reports screens after v1; the weekly digest above still reads them.

Two reading rules the surfaces enforce for you:

- **N is always shown.** With fewer than a hundred guilds a percentage without
  its population is noise, and the churn section says so explicitly below 30.
- **Correlation is not cause.** Discord does not report why a bot was removed,
  and a slow step is not proof of confusion. Both screens carry that caveat in
  their own footer.

### Settings nobody uses

`analytics_reports.config_usage(feature)` answers "which configuration options
does nobody touch" by reading what is already stored, so it covers every guild
configured before analytics existed:

1. `configurable_fields(feature)` enumerates every configurable key from the
   compiled form, and the `defaults:` its step declares for them;
2. `feature_config_states(feature)` (`app/core/cogs.py`) reads every guild's stored
   configuration **in the shape the form names it**;
3. each field gets a fill rate, and a field whose **YAML declares its options**
   also gets the distribution of chosen values.

A YAML-driven cog stores exactly the keys its form names, so its document *is*
that shape and `GenericCogFeature.config_states` just reads the collection. A
feature that owns its persistence stores other keys (birthdays keep the channel as
`channel_id`, fold three settings into a nested `default_message` and keep the
birthdays in `guild.members`), and reading its raw document would report settings
every guild uses as used by nobody.
Such a command overrides `config_states` on the `FeatureModule` its own
`service.py` declares (`BirthdayFeature.config_states` in
`app/commands/birthdays/service.py`), with the translation the **manager already
renders** (`birthday_manager_cog_data`), and `feature_config_states` reaches it
through `feature_for(feature)` (`app/forms/features/`), which reads the registry
(`app/core/commands.py`), never by importing the command, so the report depends on
no command and no command imports the report. One mapping, two consumers: a report
cannot disagree with the screen. A new command with its own storage overrides that
one method the same way, or, better, keeps the form's keys and needs nothing.

A setting the YAML gives a `default:` is in effect in every guild whether or not
a document stores it (nobody stores `block_links / mode`, and all of them run
`block_all`). `configurable_fields` carries that default, and both surfaces print
`— all on the default \`block_all\`` next to a zero, because the section is read
as a list of settings to delete.

The privacy line is the same one the engine uses, and it is structural:
`analytics.records_raw_choice(node)` returns true only when the YAML itself
declares where the value comes from (`options:`, a boolean toggle).
A typed answer, a channel id and a role id never qualify, whatever the step
type is called. `test_no_free_text_or_id_field_of_any_form_is_ever_tabulated`
sweeps every real form to keep that true as forms change.
