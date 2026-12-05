"""Give each saved welcome the mode of its texts, Keiko's default or the admin's own,
and its messages in the shape its card saves."""

from app.migrations.helpers import begin

COG = "welcome_messages"
LANGUAGES = ("en-us", "pt-br")
DEFAULT_LANGUAGE = "pt-br"
MODE = "welcome_messages_mode"
MESSAGES = "welcome_messages"
TITLE = "welcome_messages_title"
FOOTER = "welcome_messages_footer"
STYLE = "code-block"
DEFAULT_TITLES = {
    "en-us": "A new member has joined! 🎉",
    "pt-br": "Um novo membro chegou! 🎉",
}
DEFAULT_MESSAGES = {
    "en-us": [
        "Welcome {user} to {server}!",
        "Look who just arrived! {user}",
        "{user} just arrived!",
    ],
    "pt-br": [
        "{usuario} bem-vindo ao {servidor}!",
        "Olha quem chegou! {usuario}",
        "{usuario} acabou de chegar!",
    ],
}
DEFAULT_FOOTERS = {"en-us": "Have fun!", "pt-br": "Divirta-se!"}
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
    """Refuse a welcome without a mode whose messages are neither absent, a text nor
    a list of texts."""
    return [
        unsplittable(document)
        for document in db.client.guild.cogs.find({"cog": COG})
        if MODE not in _options(document) and not splittable(_messages(document))
    ]


def up(db):
    """Write each welcome's mode once, its messages as the card saves them: Keiko's
    texts in the server's language, or the admin's own kept as they are."""
    with begin(db) as tx:
        for document in tx.guild.cogs.find({"cog": COG}):
            if MODE in _options(document):
                tx.count("welcomes_kept")
                continue
            if not splittable(_messages(document)):
                raise ValueError(unsplittable(document))

            language = _language(tx, document.get("guild_id"))
            written, mode = welcome_options(document, language)
            tx.count(f"welcomes_{mode}")
            tx.guild.cogs.update_one(
                {"_id": document["_id"]},
                {"$set": {f"options.{key}": value for key, value in written.items()}},
            )


def welcome_options(document, language):
    """The options a welcome gets, by key, and its mode."""
    texts = split(_messages(document))
    mode = mode_of(document, texts)
    written = {MODE: mode}
    if mode == "default":
        written[MESSAGES] = {"style": STYLE, "values": list(DEFAULT_MESSAGES[language])}
        written[TITLE] = DEFAULT_TITLES[language]
        written[FOOTER] = DEFAULT_FOOTERS[language]
    else:
        written[MESSAGES] = {"style": STYLE, "values": texts}
    return written, mode


def mode_of(document, texts):
    """`default` when the messages, the title and the footer are each empty or
    Keiko's, in either language; `custom` otherwise."""
    options = _options(document)
    title = _text(options.get(TITLE))
    footer = _text(options.get(FOOTER))
    keikos = {canonical(text) for texts in DEFAULT_MESSAGES.values() for text in texts}
    if not all(canonical(text) in keikos for text in texts):
        return "custom"

    if not _kept_or_keikos(title, DEFAULT_TITLES):
        return "custom"

    if not _kept_or_keikos(footer, DEFAULT_FOOTERS):
        return "custom"

    return "default"


def _kept_or_keikos(text, defaults):
    if not text.strip():
        return True

    return canonical(text) in {canonical(default) for default in defaults.values()}


def canonical(text):
    """A text compared without its capitals, its extra spacing and the names of its
    variables."""
    return " ".join(english(text).split()).casefold()


def english(text):
    """`text` with each variable written by its Portuguese name written by its English
    one, the two names Keiko fills alike."""
    for alias, name in ENGLISH.items():
        text = text.replace("{" + alias + "}", "{" + name + "}")
    return text


def split(stored):
    """The messages a saved value holds, as `split_messages` reads them."""
    if stored is None:
        return []

    entries = stored if isinstance(stored, list) else str(stored).split(";")
    return [str(entry).lstrip() for entry in entries if str(entry).strip()]


def splittable(stored):
    """Whether a welcome's messages are absent, a text or a list of texts."""
    return (
        stored is None
        or isinstance(stored, str)
        or (isinstance(stored, list) and all(isinstance(text, str) for text in stored))
    )


def unsplittable(document):
    """The problem a welcome whose messages cannot be split is reported as."""
    return (
        f"guild.cogs {document['_id']}: the welcome has messages "
        "that are neither absent, a text nor a list of texts"
    )


def _unwrapped(value):
    if not isinstance(value, dict):
        return value

    if "values" in value:
        return value["values"]

    if "_raw_value" in value:
        return value["_raw_value"]

    return value["value"] if "value" in value else UNKNOWN


def _messages(document):
    return _unwrapped(_options(document).get(MESSAGES))


def _text(value):
    found = _unwrapped(value)
    return found if isinstance(found, str) else ""


def _options(document):
    return document.get("options") or {}


def _language(tx, guild_id):
    settings = tx.guild.settings.find_one({"_id": str(guild_id)}) or {}
    language = (settings.get("options") or {}).get("language")
    return language if language in LANGUAGES else DEFAULT_LANGUAGE
