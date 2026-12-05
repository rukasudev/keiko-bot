"""The Twitch account behind a login, as every command that looks a streamer up
reads it."""

import app as app_module
from app.core.threads import to_thread
from app.forms.features.subscriptions import Account
from app.integrations.twitch.client import TWITCH_PAGE_URL


async def find_streamer(login: str) -> Account:
    """The Twitch account behind a login, its id, picture and page in one request;
    raises when Twitch does not answer or answers with an error."""
    info = await to_thread(app_module.bot.twitch.get_user_info, login) or {}
    return Account(
        info.get("id"),
        str(info.get("profile_image_url") or ""),
        TWITCH_PAGE_URL.format(name=login) if info else "",
    )
