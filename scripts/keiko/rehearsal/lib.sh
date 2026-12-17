#!/usr/bin/env bash
# Paths and helpers shared by the rehearsal scripts that run inside the VM, as root.

set -euo pipefail

ROOT=/opt/keiko-rehearsal
TOOLS=$ROOT/rehearsal
SRC=$ROOT/src
IN=$ROOT/in
EVIDENCE=$ROOT/evidence
ENV_FILE=$IN/rehearsal.env
CONF=$IN/rehearsal.conf
NETWORK=rehearsal
MONGO_NAME=rehearsal-mongo
REDIS_NAME=rehearsal-redis
MONGO_URI="mongodb://$MONGO_NAME:27017/?replicaSet=rs0"

if [ -f "$CONF" ]; then
  # shellcheck disable=SC1090
  . "$CONF"
fi
MONGO_IMAGE=${MONGO_IMAGE:-mongo:7.0}
REDIS_IMAGE=${REDIS_IMAGE:-redis:7}

say() { printf '%s %s\n' "$(date -u +%FT%TZ)" "$*"; }
fail() { say "fail $*"; exit 1; }

require_root() {
  [ "$(id -u)" = 0 ] || fail "run as root: vm.sh run $(basename "$0")"
}

py() {
  PYTHONPATH=$ROOT python3 -m "rehearsal.$1" "${@:2}"
}

evidence_file() {
  mkdir -p "$EVIDENCE"
  printf '%s/%s-%s.log' "$EVIDENCE" "$(date -u +%Y%m%dT%H%M%SZ)" "$1"
}

mongo_eval() {
  docker exec "$MONGO_NAME" mongosh --quiet "$MONGO_URI" --eval "$1"
}

mongo_tools() {
  docker run --rm --network "$NETWORK" -v "$IN:/in" --entrypoint "$1" "$MONGO_IMAGE" "${@:2}"
}

dump_databases() {
  mongo_tools mongorestore --uri "$MONGO_URI" --gzip --archive="/in/$1" --dryRun -v 2>&1 \
    | sed -n 's/.*archive prelude `\([^.`]*\)\..*/\1/p' | grep -vx -E 'admin|config|local' | sort -u
}

live_databases() {
  mongo_eval 'db.adminCommand({listDatabases: 1, nameOnly: true}).databases.forEach(d => print(d.name))' \
    | grep -vx -E 'admin|config|local' | sort -u
}

vm_only_env() {
  printf 'APPLICATION_ENVIRONMENT=dev\nMONGO_URL=%s\nREDIS_URL=redis://%s:6379/0\nRUN_LOCAL_WEBHOOK_API=true\n' \
    "$MONGO_URI" "$REDIS_NAME" > "$IN/vm-only.env"
  chmod 600 "$IN/vm-only.env"
  printf '%s' "$IN/vm-only.env"
}

counts() {
  mongo_eval '
    db.adminCommand({listDatabases: 1}).databases
      .map(d => d.name)
      .filter(n => !["admin", "config", "local"].includes(n))
      .sort()
      .forEach(n => db.getSiblingDB(n).getCollectionNames().sort()
        .forEach(c => print(n + "." + c, db.getSiblingDB(n)[c].countDocuments({}))))'
}

image_of_tag() {
  printf 'keiko-bot:%s' "$1"
}
