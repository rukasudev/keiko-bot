#!/usr/bin/env bash
# Restore a mongodump archive into the VM's Mongo as docs/migrations.md's rollback does,
# then put the dev values over it (overlay.sh); the first restore of an archive keeps its
# counts as the baseline every later one is compared with.
#   restore.sh <archive>               drop every database by name, then mongorestore --drop
#   restore.sh <archive> --drop-only   mongorestore --drop alone, what the dump lacks stays
. "$(dirname "$0")/lib.sh"
require_root

name=${1:?usage: restore.sh <archive> [--drop-only]}
mode=reset
[ "${2:-}" = "--drop-only" ] && mode=drop-only
[ -f "$IN/$name" ] || fail "no $IN/$name: vm.sh push-file <archive> first"
if [ "$(docker container inspect -f '{{.State.Running}}' keiko-bot 2>/dev/null)" = "true" ]; then
  fail "keiko-bot is running: docker stop -t 30 keiko-bot first"
fi
out=$(evidence_file "restore-$name-$mode")
baseline=$EVIDENCE/baseline-$name.counts

restore() {
  local summary now in_dump names list
  say "restore $name, $(du -h "$IN/$name" | cut -f1), sha256 $(sha256sum "$IN/$name" | cut -c1-16), mode $mode"
  in_dump=$(dump_databases "$name") || return 1
  say "the dump holds: $(echo $in_dump)"
  if [ "$mode" = reset ]; then
    names=$(printf '%s\n' $in_dump $(live_databases) | sort -u)
    list=$(printf '"%s", ' $names)
    say "dropping by name first: $(echo $names)"
    mongo_eval "for (const name of [${list%, }]) db.getSiblingDB(name).dropDatabase()" || return 1
  fi
  summary=$(mongo_tools mongorestore --uri "$MONGO_URI" --gzip --archive="/in/$name" --drop \
    --nsExclude 'admin.*' --nsExclude 'config.*' --nsExclude 'local.*' 2>&1 \
    | grep -E 'document\(s\) restored|Failed:' | tail -n 3) || true
  say "mongorestore: $summary"
  [[ "$summary" == *" 0 document(s) failed to restore"* ]] || return 1

  if [ "$mode" = reset ] && [ "$(live_databases)" != "$in_dump" ]; then
    say "the live databases differ from the dump's: $(echo $(live_databases))"
    return 1
  fi

  bash "$TOOLS/overlay.sh" || return 1

  now=$(mktemp)
  counts > "$now" || return 1
  cp "$now" "$EVIDENCE/counts-$name-$mode-$(date -u +%Y%m%dT%H%M%SZ).txt"
  if [ ! -f "$baseline" ]; then
    cp "$now" "$baseline"
    say "baseline kept: $(wc -l < "$baseline") collections, $(awk '{s += $2} END {print s}' "$baseline") documents"
  elif diff "$baseline" "$now" > "$now.diff"; then
    say "the copy equals the baseline: $(wc -l < "$now") collections, same counts"
  else
    say "the copy differs from the baseline (< baseline, > now):"
    cat "$now.diff"
    [ "$mode" = reset ] && return 1
  fi
  return 0
}

if restore 2>&1 | tee "$out"; [ "${PIPESTATUS[0]}" -eq 0 ]; then
  say "ok restore $name ($out)"
else
  say "fail restore $name ($out)"
  exit 1
fi
