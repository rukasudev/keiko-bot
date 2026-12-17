#!/usr/bin/env bash
# Prove the webhook routes of the running bot from inside the VM, with requests signed
# here with the rehearsal's own secrets: nothing leaves the VM, and no value is printed.
# Each route must answer a real-looking request and refuse a forged one, and every
# refusal must be counted in keiko_webhook_refusals_total.
. "$(dirname "$0")/lib.sh"
require_root

base=http://127.0.0.1:5000
metrics=http://127.0.0.1:8000/metrics
secret() { grep -m 1 "^$1=" "$ENV_FILE" | cut -d= -f2-; }
out=$(evidence_file webhooks)
failures=0

expect() {
  local label=$1 want=$2 got=$3
  if [ "$got" = "$want" ]; then
    say "ok $label: $got"
  else
    say "fail $label: answered $got, expected $want"
    failures=$((failures + 1))
  fi
}

status() { curl -s -o /dev/null -w '%{http_code}' --max-time 10 "$@"; }

twitch_post() {
  local signature=$1 body=$2 id=$3 stamp=$4
  curl -s --max-time 10 -w '\n%{http_code}' -X POST "$base/v1/webhooks/twitch" \
    -H 'Content-Type: application/json' \
    -H "Twitch-Eventsub-Message-Id: $id" \
    -H "Twitch-Eventsub-Message-Timestamp: $stamp" \
    -H 'Twitch-Eventsub-Message-Type: webhook_callback_verification' \
    -H "Twitch-Eventsub-Message-Signature: $signature" \
    --data-binary "$body"
}

refusals() {
  curl -s --max-time 10 "$metrics" | awk '/^keiko_webhook_refusals_total\{/ {s += $2} END {print s + 0}'
}

check() {
  local before after challenge body id stamp signature answer reminder_password
  before=$(refusals)
  expect "GET /v1/health" 200 "$(status "$base/v1/health")"
  expect "GET /v1/webhooks/healthcheck" 200 "$(status "$base/v1/webhooks/healthcheck")"

  challenge="rehearsal-$(date +%s)"
  id=$(cat /proc/sys/kernel/random/uuid)
  stamp=$(date -u +%FT%T.000Z)
  body="{\"challenge\":\"$challenge\",\"subscription\":{\"type\":\"stream.online\",\"status\":\"webhook_callback_verification_pending\"}}"
  signature="sha256=$(printf '%s%s%s' "$id" "$stamp" "$body" \
    | openssl dgst -sha256 -hmac "$(secret TWITCH_HMAC_SECRET)" | awk '{print $NF}')"
  answer=$(twitch_post "$signature" "$body" "$id" "$stamp")
  expect "POST twitch challenge, signed" "200 $challenge" "$(tail -n 1 <<< "$answer") $(head -n 1 <<< "$answer")"
  answer=$(twitch_post "sha256=0000" "$body" "$id" "$stamp")
  expect "POST twitch challenge, forged" 403 "$(tail -n 1 <<< "$answer")"

  expect "GET youtube verification without token" 404 "$(status \
    "$base/v1/webhooks/youtube?hub.mode=subscribe&hub.topic=https%3A%2F%2Fwww.youtube.com%2Fxml%2Ffeeds%2Fvideos.xml%3Fchannel_id%3DUCrehearsal&hub.challenge=x")"
  expect "POST youtube notice without token" 410 "$(status -X POST "$base/v1/webhooks/youtube" --data-binary '<feed/>')"
  expect "POST youtube notice, forged" 403 "$(status -X POST "$base/v1/webhooks/youtube?token=rehearsal" \
    -H 'X-Hub-Signature: sha1=0000' --data-binary '<feed/>')"

  expect "POST reminder, wrong password" 401 "$(status -X POST "$base/v1/webhooks/reminder" \
    -u keiko:rehearsal-wrong -H 'Content-Type: application/json' --data '{}')"
  reminder_password=$(secret REMINDER_AUTH_PASSWORD)
  if [ -n "$reminder_password" ]; then
    expect "POST reminder, right password, nothing notified" 200 "$(status -X POST \
      "$base/v1/webhooks/reminder" -u "keiko:$reminder_password" \
      -H 'Content-Type: application/json' --data '{"reminders_notified": []}')"
  else
    say "skip reminder with the right password: REMINDER_AUTH_PASSWORD is empty"
  fi

  answer=$(status -X POST "$base/v1/webhooks/kick" -H 'Content-Type: application/json' --data '{}')
  case "$answer" in
    403) say "ok POST kick, unsigned: 403" ;;
    503) say "ok POST kick, unsigned: 503 (Kick's signing key could not be read; the route answers)" ;;
    *) expect "POST kick, unsigned" "403 or 503" "$answer" ;;
  esac

  sleep 2
  after=$(refusals)
  expect "refusals counted (twitch, youtube x3, reminder, kick)" "at least 5" \
    "$([ $((after - before)) -ge 5 ] && echo 'at least 5' || echo "$((after - before))")"
  [ "$failures" -eq 0 ]
}

if check 2>&1 | tee "$out"; [ "${PIPESTATUS[0]}" -eq 0 ]; then
  say "ok webhooks ($out)"
else
  say "fail webhooks ($out)"
  exit 1
fi
