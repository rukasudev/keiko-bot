#!/usr/bin/env bash
# Put the dev values over production's in the restored copy, in the shape before v1
# (configs.admin, configs.integrations) and after it (keiko.settings,
# keiko.integrations): the operator's server and channels become the dev ones Keiko
# Canary uses, and Notion and OpenAI are off, so nothing the rehearsal does lands in
# production's admin channels or its Notion. restore.sh runs it after every restore.
. "$(dirname "$0")/lib.sh"
require_root

fields=(
  admin_guild_id:OPERATOR_ADMIN_GUILD_ID
  admin_reports_channel_id:OPERATOR_ADMIN_REPORTS_CHANNEL_ID
  admin_logs_channel_id:OPERATOR_ADMIN_LOGS_CHANNEL_ID
  admin_logs_command_call_id:OPERATOR_ADMIN_LOGS_COMMAND_CALL_ID
  admin_logs_error_channel_id:OPERATOR_ADMIN_LOGS_ERROR_CHANNEL_ID
  admin_logs_files_channel_id:OPERATOR_ADMIN_LOGS_FILES_CHANNEL_ID
  admin_dump_channel_id:OPERATOR_ADMIN_DUMP_CHANNEL_ID
  admin_logs_bot_actions_channel_id:OPERATOR_ADMIN_LOGS_BOT_ACTIONS_CHANNEL_ID
)
operator=""
for pair in "${fields[@]}"; do
  field=${pair%%:*}
  variable=${pair#*:}
  value=${!variable:-}
  if [ -z "$value" ]; then
    [ "$field" = admin_logs_bot_actions_channel_id ] && continue
    fail "$CONF has no $variable: the copy would keep production's operator ids"
  fi
  [[ "$value" =~ ^[0-9]{17,20}$ ]] || fail "$variable is not a Discord id"
  operator+="$field: NumberLong(\"$value\"), "
done

mongo_eval "
  const operator = {${operator}};
  const configs = db.getSiblingDB('configs');
  const keiko = db.getSiblingDB('keiko');
  let admins = 0, settings = 0;
  configs.admin.find({admin_guild_id: {\$exists: true}}).forEach(document => {
    const old = Object.keys(document).filter(name => name.startsWith('admin_'));
    configs.admin.updateOne({_id: document._id},
      {\$unset: Object.fromEntries(old.map(name => [name, '']))});
    admins += configs.admin.updateOne({_id: document._id}, {\$set: operator}).modifiedCount;
  });
  if (keiko.settings.findOne({_id: 'keiko'})) {
    keiko.settings.updateOne({_id: 'keiko'}, {\$unset: {'options.operator': ''}});
    settings = keiko.settings.updateOne({_id: 'keiko'},
      {\$set: {'options.operator': operator}}).modifiedCount;
  }
  const off = configs.integrations.updateMany({name: {\$in: ['notion', 'openai']}},
      {\$set: {'configs.enabled': false}}).matchedCount
    + keiko.integrations.updateMany({_id: {\$in: ['notion', 'openai']}},
      {\$set: {'options.enabled': false}}).matchedCount;
  if (admins + settings === 0) {
    print('fail overlay: the copy has neither configs.admin nor keiko.settings');
    quit(1);
  }
  const now = keiko.settings.findOne({_id: 'keiko'})?.options?.operator
    ?? configs.admin.findOne({admin_guild_id: {\$exists: true}});
  print('ok overlay: configs.admin ' + admins + ', keiko.settings ' + settings
    + ', integrations off ' + off + '; admin_guild_id now ' + now.admin_guild_id);
"
