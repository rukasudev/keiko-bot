"""Count in analytics.keiko the joins, the leaves and the features turned on of before
the counters, so they stay once what they came from is erased, and date the leave of
each server Keiko left with none."""

from datetime import datetime, timedelta, timezone

from app.migrations.helpers import begin

COUNTED = ("guild.joined", "guild.removed", "feature.enabled")

SAME_FACT = timedelta(days=1)


def up(run):
    """Raise each day's count to what the events and the dates kept prove, never add to
    it, so an event a counter already has is counted once."""
    with begin(run) as transaction:
        changes = transaction.events.changes.find(
            {"type": {"$in": list(COUNTED)}},
            {"type": 1, "ts": 1, "guild_id": 1, "cog": 1},
        )
        settings = transaction.guild.settings.find({}, {"created_at": 1, "state": 1})
        cogs = transaction.guild.cogs.find(
            {}, {"guild_id": 1, "cog": 1, "created_at": 1}
        )
        facts = facts_of(changes, settings, cogs)

        now = datetime.now(timezone.utc)
        for month, counts in counts_by_month(facts).items():
            transaction.analytics.keiko.update_one(
                {"_id": f"day:{month}"},
                {
                    "$max": counts,
                    "$setOnInsert": {"month": month, "updated_at": now},
                },
                upsert=True,
            )
        for metric, _moment in facts:
            transaction.count(metric.split("|")[0])

        dated = transaction.guild.settings.update_many(
            {"state.present": False, "state.left_at": None},
            {"$set": {"state.left_at": now}},
        )
        transaction.count("leaves_dated", dated.modified_count)


def facts_of(changes, settings, cogs):
    """Each join, leave and feature turned on, as its metric and its moment: every
    event, then every date of a document no event of that server is a day from."""
    facts, seen = [], {}

    for change in changes:
        metric = metric_of(change["type"], change.get("cog"))
        facts.append((metric, change["ts"]))
        seen.setdefault((metric, change["guild_id"]), []).append(change["ts"])

    for metric, guild_id, moment in dates_of(settings, cogs):
        known = seen.setdefault((metric, guild_id), [])
        if any(abs(moment - other) < SAME_FACT for other in known):
            continue

        facts.append((metric, moment))
        known.append(moment)

    return facts


def dates_of(settings, cogs):
    """The dates the documents keep of a join, a leave and a feature turned on."""
    for server in settings:
        state = server.get("state") or {}
        for metric, moment in (
            ("guild_joined", server.get("created_at")),
            ("guild_joined", state.get("joined_at")),
            ("guild_removed", state.get("left_at")),
        ):
            if isinstance(moment, datetime):
                yield metric, server["_id"], moment

    for cog in cogs:
        if isinstance(cog.get("created_at"), datetime):
            metric = metric_of("feature.enabled", cog["cog"])
            yield metric, cog["guild_id"], cog["created_at"]


def metric_of(event, cog):
    """The name a day's counter gives an event: `feature_enabled|levels`."""
    name = event.replace(".", "_")
    return f"{name}|{cog}" if cog else name


def counts_by_month(facts):
    """How many facts each day of each month has, by the path of its counter."""
    months = {}
    for metric, moment in facts:
        counts = months.setdefault(f"{moment:%Y-%m}", {})
        path = f"days.{moment:%d}.{metric}"
        counts[path] = counts.get(path, 0) + 1
    return months
