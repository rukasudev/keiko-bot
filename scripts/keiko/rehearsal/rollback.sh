#!/usr/bin/env bash
# The rollback drill, from v1 back to the version before it, as docs/migrations.md writes it:
#   rollback.sh <archive> <old tag> <v1 tag> [--no-token]    e.g. rollback.sh prod.archive v0.9.1 v1.0.0
. "$(dirname "$0")/lib.sh"
require_root

archive=${1:?usage: rollback.sh <archive> <old tag> <v1 tag> [--no-token]}
old=${2:?usage: rollback.sh <archive> <old tag> <v1 tag> [--no-token]}
new=${3:?usage: rollback.sh <archive> <old tag> <v1 tag> [--no-token]}
token=${4:-}
[ -z "$token" ] || [ "$token" = "--no-token" ] || fail "unknown argument $token: only --no-token"
[ -f "$EVIDENCE/baseline-$archive.counts" ] || fail "no baseline for $archive: restore.sh it before the deploy"
docker image inspect "$(image_of_tag "$old")" >/dev/null 2>&1 \
  || fail "no image of $old (the deploy's prune removed it, as on the VPS): build.sh $old first"
out=$(evidence_file "rollback-$old")

ledger() {
  mongo_eval 'print(db.getSiblingDB("migrations").changelog.countDocuments({}) + " ledger entries")'
}

drill() {
  say "1. stop $new as a deploy stops a container (docker stop -t 30), keeping its logs"
  docker logs keiko-bot > "$EVIDENCE/keiko-bot-$new-before-rollback.log" 2>&1 || true
  docker stop -t 30 keiko-bot || return 1

  say "2. Release > Run workflow with $old would run $new's migration check with $old's image:"
  IMAGE=$(image_of_tag "$old") VERSION=$old NETWORK=$NETWORK ENV_FILE=$(vm_only_env) CONF=$CONF \
    py release_steps "$SRC/$new/.github/workflows/release.yml" --run \
    --only '^Check the migrations with the new image$' 2>&1 | tail -n 4

  say "3. the rollback of docs/migrations.md: every database dropped by name, then the dump:"
  bash "$TOOLS/restore.sh" "$archive" || return 1
  say "   after it: $(ledger); what $new's image reads now:"
  docker run --rm --network "$NETWORK" --env-file "$(vm_only_env)" "$(image_of_tag "$new")" \
    python -m app.migrations status 2>&1 | grep -E '^ok +ledger|pending' | head -n 2

  say "4. start $old with its own release.yml:"
  bash "$TOOLS/deploy.sh" "$old" ${token:+--no-token} || return 1
  say "   $old answers on 5000: $(curl -s -o /dev/null -w '%{http_code}' --max-time 10 http://127.0.0.1:5000/v1/health)"

  say "5. the Redis keys $new left to $old, by family:"
  docker exec "$REDIS_NAME" redis-cli --scan --count 1000 \
    | awk -F: '{print $1 ":" $2}' | sort | uniq -c | sort -rn | head -n 20
}

if drill 2>&1 | tee "$out"; [ "${PIPESTATUS[0]}" -eq 0 ]; then
  say "ok rollback to $old ($out)"
else
  say "fail rollback to $old ($out)"
  exit 1
fi
