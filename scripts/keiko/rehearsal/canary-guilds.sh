#!/usr/bin/env bash
# The servers Keiko Canary is in that also hold a configuration in the restored copy:
# in those, the rehearsal acts on production's settings (a welcome, a birthday, a live
# notice), so each one is a decision before the bot starts. Asks Discord only after
# envcheck proved the token is the test bot's, over REST, never through the gateway.
. "$(dirname "$0")/lib.sh"
require_root

py envcheck "$ENV_FILE" "$CONF" >/dev/null || fail "envcheck refused $ENV_FILE"
headers=$(mktemp)
answer=$(mktemp)
trap 'rm -f "$headers" "$answer"' EXIT
chmod 600 "$headers"
printf 'Authorization: Bot %s\n' "$(grep -m 1 '^DISCORD_BOT_TOKEN=' "$ENV_FILE" | cut -d= -f2-)" > "$headers"
code=$(curl -s -o "$answer" -w '%{http_code}' --max-time 20 -H @"$headers" \
  'https://discord.com/api/v10/users/@me/guilds?limit=200')
[ "$code" = 200 ] || fail "Discord answered $code to the guild list"

configured=$(mongo_eval '
  const ids = new Set();
  ["moderations", "settings", "cogs", "welcome_messages", "reminders_birthday",
   "notifications_twitch", "notifications_youtube_video", "default_roles",
   "block_links", "stream_elements_commands"].forEach(c =>
    db.getSiblingDB("guild")[c].distinct("guild_id").forEach(id => ids.add(String(id))));
  print([...ids].join(" "))')

out=$(evidence_file canary-guilds)
python3 - "$answer" "$configured" <<'EOF' | tee "$out"
import json, sys
guilds = json.load(open(sys.argv[1]))
configured = set(sys.argv[2].split())
both = [g for g in guilds if g["id"] in configured]
print(f"Keiko Canary is in {len(guilds)} servers; the copy configures {len(configured)}.")
for guild in both:
    print(f"  in both: {guild['id']} {guild['name']}")
print("ok: no server in both" if not both else f"decide: {len(both)} server(s) in both")
EOF
