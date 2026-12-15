# Release rehearsal

Tools that run a release the way `.github/workflows/release.yml` runs it on the VPS, in a
local VM shaped like the VPS, over a restored copy of a database, with a test bot in
place of Keiko. They never touch production: no AWS key enters the VM, and no deploy
step starts before `envcheck` passed its env file.

## The VM

`vm.sh create` builds the VM with Lima from `lima.yaml` (`keiko-rehearsal`, or the
`VM_NAME` of `~/.keiko/rehearsal.conf`): AlmaLinux 9.5, 1 vCPU, about 3.6 GB of memory
and 49 GB of disk, with nothing of the Mac mounted. On Apple Silicon it is aarch64, and
its kernel boots with `arm64.nosve arm64.nosme`: the Mac's virtual CPU advertises SVE it
cannot run, and the OpenSSL inside `cryptography` (which `pymongo` imports) dies with
SIGILL when it probes it. `provision.sh` installs Docker CE from Docker's repository, as
on the VPS, and starts a single-node Mongo replica set (`rehearsal-mongo`) and a Redis
(`rehearsal-redis`) on a private network, `rehearsal`, that publishes no port. The
webhooks (5000) and the metrics (8000) reach the Mac on 15000 and 18000.

The tools live in the VM as the package `/opt/keiko-rehearsal/rehearsal`; everything but
`vm.sh` runs there as root: `vm.sh run <script> [args]`.

| Script | What it does |
|---|---|
| `vm.sh` | create, start, stop or destroy the VM; copy these tools, a source tree (`git archive`) or a file into it |
| `provision.sh` | Docker, Mongo and Redis in the VM |
| `build.sh <tag>` | the image, with the build job's command (`APPLICATION_ENVIRONMENT=prod`) |
| `restore.sh <archive>` | the rollback of `docs/migrations.md` on the VM's throwaway database, then `overlay.sh` |
| `overlay.sh` | the test bot's admin server and channels over the copy's, Notion and OpenAI off |
| `deploy.sh <tag>` | the deploy job of that version's own `release.yml`, through `release_steps.py` |
| `release_steps.py` | checks the env file with `envcheck`, then runs each deploy step with `bash -e` and its `if:` as GitHub reads it; a SIGTERM or SIGINT cancels the job as the cancel button does; swaps only the image and the AWS keys, and refuses anything else |
| `envcheck.py` | refuses an env file that could reach production; prints key names, never values |
| `canary-guilds.sh` | the servers the test bot is in that the copy also configures |
| `webhooks.sh` | signed and forged requests to every webhook route, from inside the VM |
| `soak.sh`, `soak_report.py` | the memory soak of the running container: a sample every 5 minutes, and the verdict against the alert's 10 MB a day (`make soak` is the in-process soak of the suite) |
| `rollback.sh` | the way back to the version before, step by step |

`restore.sh` drops every database the dump or the server holds except `admin`, `config`
and `local`, a list it computes on a database that exists only for the rehearsal. On
production the list is written out by hand and checked against the release's schema
(`docs/migrations.md`, "Rollback").

## Test values instead of production's

The image says `APPLICATION_ENVIRONMENT=prod`; every run in the VM passes `--env-file`
with `APPLICATION_ENVIRONMENT=dev`, so the configuration and the migrations read the
environment (`app/config.py`) and never SSM. `dev` also keeps the bot from renewing or
resyncing the platforms' subscriptions and from writing reminders with the copy's data.
The secrets live in one file the maintainer fills from `rehearsal.env.example`, kept
outside the repository and copied into the VM readable by root only; the values that are
not secret go in `rehearsal.conf` (`rehearsal.conf.example`). `deploy.sh <tag>
--migrations-only` and `--no-token` use a file of their own that holds only the VM's
Mongo and Redis, so a release can be rehearsed up to the Discord login with no secret.
