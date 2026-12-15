#!/usr/bin/env bash
# The memory soak of the running keiko-bot: a systemd timer samples it every 5 minutes
# into evidence/soak.csv, for 48 to 72 hours, and soak_report.py reads the curve.
#
#   soak.sh start     install and start the timer (keeps sampling across reboots)
#   soak.sh sample    take one sample now (what the timer runs)
#   soak.sh status    the last samples and the timer
#   soak.sh report    the verdict, also written to evidence/soak-report.md
#   soak.sh stop      stop the timer; the CSV stays
. "$(dirname "$0")/lib.sh"
require_root

csv=$EVIDENCE/soak.csv
columns=ts_utc,epoch,status,restarts,oom_killed,started_at,cgroup_bytes,rss_bytes,held_entries,guilds,gateway,vm_available_bytes,load1,poke

metric() {
  awk -v name="$1" '$1 == name || index($1, name "{") == 1 {s += $NF; found = 1}
    END {if (found) printf "%.0f", s}' <<< "$2"
}

sample() {
  local id state cgroup scrape held poke
  mkdir -p "$EVIDENCE"
  [ -f "$csv" ] || echo "$columns" > "$csv"
  id=$(docker inspect -f '{{.Id}}' keiko-bot 2>/dev/null || true)
  if [ -z "$id" ]; then
    echo "$(date -u +%FT%TZ),$(date +%s),absent,,,,,,,,,,," >> "$csv"
    return 0
  fi
  state=$(docker inspect -f '{{.State.Status}},{{.RestartCount}},{{.State.OOMKilled}},{{.State.StartedAt}}' keiko-bot)
  cgroup=$(cat "/sys/fs/cgroup/system.slice/docker-$id.scope/memory.current" 2>/dev/null || true)
  scrape=$(curl -s --max-time 10 http://127.0.0.1:8000/metrics || true)
  held=$(awk -F'"' '/^keiko_held_entries\{/ {split($0, v, " "); printf "%s%s=%s", sep, $2, v[2]; sep = ";"}' <<< "$scrape")
  poke=$(poke)
  echo "$(date -u +%FT%TZ),$(date +%s),$state,$cgroup,$(metric process_resident_memory_bytes "$scrape"),$held,$(metric discord_stat_total_guilds "$scrape"),$(metric discord_connected "$scrape"),$(free -b | awk '/^Mem:/ {print $7}'),$(cut -d' ' -f1 /proc/loadavg),$poke" >> "$csv"
}

poke() {
  # One signed Twitch verification per sample, so the webhook thread keeps working.
  local secret id stamp body signature
  secret=$(grep -m 1 '^TWITCH_HMAC_SECRET=' "$ENV_FILE" | cut -d= -f2- || true)
  id=$(cat /proc/sys/kernel/random/uuid)
  stamp=$(date -u +%FT%T.000Z)
  body='{"challenge":"soak","subscription":{"type":"stream.online"}}'
  signature="sha256=$(printf '%s%s%s' "$id" "$stamp" "$body" \
    | openssl dgst -sha256 -hmac "$secret" | awk '{print $NF}')"
  curl -s -o /dev/null -w '%{http_code}' --max-time 10 -X POST \
    http://127.0.0.1:5000/v1/webhooks/twitch -H 'Content-Type: application/json' \
    -H "Twitch-Eventsub-Message-Id: $id" -H "Twitch-Eventsub-Message-Timestamp: $stamp" \
    -H 'Twitch-Eventsub-Message-Type: webhook_callback_verification' \
    -H "Twitch-Eventsub-Message-Signature: $signature" --data-binary "$body" || true
}

case "${1:-}" in
  start)
    cat > /etc/systemd/system/keiko-soak.service <<EOF
[Unit]
Description=Sample keiko-bot's memory for the rehearsal soak
[Service]
Type=oneshot
ExecStart=$TOOLS/soak.sh sample
EOF
    cat > /etc/systemd/system/keiko-soak.timer <<EOF
[Unit]
Description=Sample keiko-bot's memory every 5 minutes
[Timer]
OnActiveSec=10s
OnUnitActiveSec=5min
AccuracySec=10s
[Install]
WantedBy=timers.target
EOF
    systemctl daemon-reload
    systemctl enable --now keiko-soak.timer
    say "ok soak started: $csv, every 5 minutes; soak.sh report after 48 h"
    ;;
  sample) sample ;;
  status)
    systemctl list-timers keiko-soak.timer --no-pager || true
    tail -n 5 "$csv" | cut -d, -f1-8,10-14
    ;;
  report)
    py soak_report "$csv" | tee "$EVIDENCE/soak-report.md"
    ;;
  stop)
    systemctl disable --now keiko-soak.timer
    say "ok soak stopped; $csv stays"
    ;;
  *) fail "usage: soak.sh start|sample|status|report|stop" ;;
esac
