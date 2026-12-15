"""What Keiko follows outside Discord: the Twitch subscriptions and the YouTube
renewals, how many servers follow each, and the ones nobody needs."""

from dataclasses import dataclass
from typing import Any

from app.core.threads import to_thread
from app.forms.features.subscriptions import platform_announcers, subscription_feature


@dataclass(frozen=True)
class ReminderOverview:
    """The YouTube renewals on the reminders API, with their youtubers and followers."""

    guilds_by_reminder: dict[str, int]
    streamers_by_reminder: dict[str, str]
    reminders_count_by_streamers: dict[str, int]
    guilds_by_streamer: dict[str, int]
    untracked: list[str]


@dataclass(frozen=True)
class Following:
    """What Keiko follows: each Twitch streamer and each youtuber with a renewal, by
    how many servers follow them."""

    streamers: dict[str, int]
    renewals: ReminderOverview

    def duplicates(self) -> dict[str, list[str]]:
        """The renewals Keiko does not track, by youtuber, one kept for a youtuber
        whose every renewal is untracked."""
        found: dict[str, list[str]] = {}
        renewals = self.renewals
        for streamer, count in renewals.reminders_count_by_streamers.items():
            if count == 1:
                continue

            extras = [
                reminder
                for reminder in renewals.untracked
                if renewals.streamers_by_reminder[reminder] == streamer
            ]
            if len(extras) == count:
                extras = extras[1:]
            if extras:
                found[streamer] = extras
        return found

    def unneeded(self) -> "Unneeded":
        """The streamers and renewals no server needs."""
        renewals = self.renewals
        return Unneeded(
            streamers=tuple(
                name for name, count in self.streamers.items() if not count
            ),
            renewals=tuple(
                reminder
                for reminder, count in renewals.guilds_by_reminder.items()
                if not count
            ),
            duplicates=tuple(
                reminder for extras in self.duplicates().values() for reminder in extras
            ),
        )


@dataclass(frozen=True)
class Unneeded:
    """What the Sync removes: streamers to stop following, renewals of youtubers no
    server follows, and duplicated renewals, each by its reminder id."""

    streamers: tuple[str, ...]
    renewals: tuple[str, ...]
    duplicates: tuple[str, ...]

    def count(self) -> int:
        """How many subscriptions the Sync removes."""
        return len(self.streamers) + len(self.renewals) + len(self.duplicates)


async def following(bot: Any) -> Following:
    """What Keiko follows now, read from Twitch and from the reminders API."""
    return Following(
        streamers=await twitch_followers(bot), renewals=await reminder_overview(bot)
    )


async def reminder_overview(bot: Any) -> ReminderOverview:
    """The YouTube renewals on the reminders API, told apart by their schedules."""
    youtube = subscription_feature("notifications_youtube_video")
    answer = await to_thread(bot.reminder.get_reminders)
    tracked = await youtube.renewals()
    streamers_by_reminder: dict[str, str] = {}
    reminders_count_by_streamers: dict[str, int] = {}
    untracked: list[str] = []

    for reminder in answer["data"]:
        reminder_id = str(reminder["id"])
        streamer = tracked.get(reminder_id)
        if streamer is None:
            if reminder.get("title") != youtube.renewal_title:
                continue
            streamer = reminder["notes"]
            untracked.append(reminder_id)

        streamers_by_reminder[reminder_id] = streamer
        reminders_count_by_streamers[streamer] = (
            reminders_count_by_streamers.get(streamer, 0) + 1
        )

    guilds_by_streamer = {
        streamer: await platform_announcers(youtube.external, streamer)
        for streamer in reminders_count_by_streamers
    }
    return ReminderOverview(
        guilds_by_reminder={
            reminder_id: guilds_by_streamer[streamers_by_reminder[reminder_id]]
            for reminder_id in streamers_by_reminder
            if reminder_id not in untracked
        },
        streamers_by_reminder=streamers_by_reminder,
        reminders_count_by_streamers=reminders_count_by_streamers,
        guilds_by_streamer=guilds_by_streamer,
        untracked=untracked,
    )


async def twitch_followers(bot: Any) -> dict[str, int]:
    """The Twitch subscriptions, each streamer with how many servers follow it."""
    twitch = subscription_feature("notifications_twitch")
    subscriptions = (await to_thread(bot.twitch.get_subscriptions))["data"]
    followers = {}

    for subscription in subscriptions:
        user_id = subscription["condition"]["broadcaster_user_id"]
        streamer = await to_thread(bot.twitch.get_user_info_by_id, user_id)
        followers[streamer["login"]] = await twitch.announcers(streamer["login"])
    return followers


async def remove_unneeded(bot: Any, interaction: Any, unneeded: Unneeded) -> None:
    """Stop following the streamers no server follows, delete the renewals of the
    youtubers no server follows, with their schedules, and delete the duplicates."""
    twitch = subscription_feature("notifications_twitch")
    for streamer in unneeded.streamers:
        await twitch.unsubscribe(interaction, {"streamer": {"value": streamer}})

    youtube = subscription_feature("notifications_youtube_video")
    for reminder in unneeded.renewals:
        await youtube.forget_renewal(reminder)

    for reminder in unneeded.duplicates:
        await to_thread(bot.reminder.delete_reminder, reminder)
