"""Give each saved notice the mode of its messages, Keiko's default or the admin's own,
and its messages in the shape its card saves."""

from app.migrations.helpers import begin

LANGUAGES = ("en-us", "pt-br")
DEFAULT_LANGUAGE = "pt-br"
MODE = "notification_messages_mode"
MESSAGES = "notification_messages"
STYLE = "code-block"
TITLES = {"en-us": "Notification messages", "pt-br": "Mensagens de notificação"}
LIVE = {
    "en-us": "{streamer} is live! {stream_link}",
    "pt-br": "{streamer} está ao vivo! {link_da_live}",
}
NOTICES = {
    "notifications_twitch": (
        "streamer",
        LIVE,
        {"streamer": "{name}", "stream_link": "https://twitch.tv/{name}"},
    ),
    "notifications_kick": (
        "streamer",
        LIVE,
        {"streamer": "{name}", "stream_link": "https://kick.com/{name}"},
    ),
    "notifications_youtube_live": (
        "youtuber",
        {
            "en-us": "{youtuber} is live! {stream_link}",
            "pt-br": "{youtuber} está ao vivo! {link_da_live}",
        },
        {"youtuber": "{name}"},
    ),
    "notifications_youtube_video": (
        "youtuber",
        {
            "en-us": "{youtuber} just posted a new video!",
            "pt-br": "{youtuber} acabou de postar um novo vídeo!",
        },
        {"youtuber": "{name}"},
    ),
}
UNKNOWN = object()
ENGLISH = {
    "usuario": "user",
    "servidor": "server",
    "total_membros": "member_count",
    "cargo": "role",
    "data": "date",
    "link_da_live": "stream_link",
    "link_do_video": "video_link",
}


def check(db):
    """Refuse a notice without a mode whose messages are neither absent, a text nor a
    list of texts."""
    return [
        unsplittable(document, index)
        for document in db.client.guild.cogs.find({"cog": {"$in": list(NOTICES)}})
        for index, item in enumerate(_items(document))
        if MODE not in item and not splittable(_messages(item))
    ]


def up(db):
    """Write each notice's mode once, its messages rewritten as the card saves them:
    Keiko's default with its variables, or the admin's own as a list."""
    with begin(db) as tx:
        for document in tx.guild.cogs.find({"cog": {"$in": list(NOTICES)}}):
            items = _items(document)
            for index, item in enumerate(items):
                if MODE not in item and not splittable(_messages(item)):
                    raise ValueError(unsplittable(document, index))

            language = None
            written = []
            for item in items:
                if MODE in item:
                    tx.count("notices_kept")
                    written.append(item)
                    continue
                if language is None:
                    language = _language(tx, document.get("guild_id"))
                moded, mode = notice_item(document["cog"], item, language)
                tx.count(f"notices_{mode}")
                written.append(moded)

            if written != items:
                tx.guild.cogs.update_one(
                    {"_id": document["_id"]},
                    {"$set": {"options.notifications.values": written}},
                )


def notice_item(cog, item, language):
    """A notice with its mode and its messages in the card's shape, and the mode."""
    _key, defaults, _tokens = NOTICES[cog]
    name = notice_name(cog, item)
    texts = split(_messages(item))
    mode = mode_of(cog, texts, name)
    if mode == "default":
        texts = [defaults[language]]

    entry = item.get(MESSAGES)
    kept = (
        {key: value for key, value in entry.items() if key != "_raw_value"}
        if isinstance(entry, dict)
        else {}
    )
    kept.setdefault("title", TITLES[language])
    moded = {
        **item,
        MESSAGES: {**kept, "value": texts, "style": STYLE},
        MODE: {"value": mode, "title": TITLES[language], "hidden": True},
    }
    return moded, mode


def mode_of(cog, texts, name):
    """`default` when every message is Keiko's default for the cog, in either
    language, or there is none; `custom` otherwise."""
    if all(is_default(cog, text, name) for text in texts):
        return "default"

    return "custom"


def is_default(cog, text, name):
    """Whether a message is Keiko's default for the cog, its variables filled for the
    notice or not, in any capitals and spacing."""
    _key, defaults, _tokens = NOTICES[cog]
    written = canonical(filled(text, cog, name))
    return any(
        written == canonical(filled(default, cog, name))
        for default in defaults.values()
    )


def filled(text, cog, name):
    """`text` with the variables the cog's card fills written for `name`, as it is
    when the notice names nobody."""
    text = english(text)
    if not name:
        return text

    _key, _defaults, tokens = NOTICES[cog]
    for token, template in tokens.items():
        text = text.replace("{" + token + "}", template.replace("{name}", name))
    return text


def canonical(text):
    """A message compared without its capitals, its extra spacing and the names of
    its variables."""
    return " ".join(english(text).split()).casefold()


def english(text):
    """`text` with each variable written by its Portuguese name written by its English
    one, the two names Keiko fills alike."""
    for alias, name in ENGLISH.items():
        text = text.replace("{" + alias + "}", "{" + name + "}")
    return text


def notice_name(cog, item):
    """The account the notice follows, empty when it names none."""
    key, _defaults, _tokens = NOTICES[cog]
    entry = item.get(key)
    if isinstance(entry, dict):
        entry = entry.get("_raw_value", entry.get("value"))
    return str(entry or "").strip()


def split(stored):
    """The messages a saved value holds, as `split_messages` reads them."""
    if stored is None:
        return []

    entries = stored if isinstance(stored, list) else str(stored).split(";")
    return [str(entry).lstrip() for entry in entries if str(entry).strip()]


def splittable(stored):
    """Whether a notice's messages are absent, a text or a list of texts."""
    return (
        stored is None
        or isinstance(stored, str)
        or (isinstance(stored, list) and all(isinstance(text, str) for text in stored))
    )


def unsplittable(document, index):
    """The problem a notice whose messages cannot be split is reported as."""
    return (
        f"guild.cogs {document['_id']}: notice {index} has messages "
        "that are neither absent, a text nor a list of texts"
    )


def _messages(item):
    entry = item.get(MESSAGES)
    if not isinstance(entry, dict):
        return entry

    if "_raw_value" in entry:
        return entry["_raw_value"]

    return entry["value"] if "value" in entry else UNKNOWN


def _items(document):
    notifications = (document.get("options") or {}).get("notifications") or {}
    return list(notifications.get("values") or [])


def _language(tx, guild_id):
    settings = tx.guild.settings.find_one({"_id": str(guild_id)}) or {}
    language = (settings.get("options") or {}).get("language")
    return language if language in LANGUAGES else DEFAULT_LANGUAGE
