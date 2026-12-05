"""Give each saved reaction roles menu the message a member who picks a role gets and
its mode, Keiko's default, the admin's own or none, in the shape its card saves."""

from app.migrations.helpers import begin

COG = "reaction_roles"
LANGUAGES = ("en-us", "pt-br")
DEFAULT_LANGUAGE = "pt-br"
REPLY = "reply"
MODE = "reply_mode"
STYLE = "quote"
TITLES = {"en-us": "Message to the member", "pt-br": "Mensagem para o membro"}
REPLIES = {
    "en-us": "Congrats, {user}! You got the {role} role! 🐶",
    "pt-br": "Parabéns, {usuario}! Você recebeu o cargo {cargo}! 🐶",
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
    """Refuse a reaction roles document whose menus are not a list, or a menu without
    a mode whose message is neither absent, a text nor a list of texts."""
    problems = []
    for document in db.client.guild.cogs.find({"cog": COG}):
        if not listed(document):
            problems.append(unlisted(document))
            continue
        problems += [
            unsplittable(document, index)
            for index, menu in enumerate(_menus(document))
            if MODE not in menu and not splittable(_reply(menu))
        ]
    return problems


def up(db):
    """Write each menu's mode once, its message rewritten as the card saves it:
    Keiko's default in the server's language, the admin's own as typed, or none."""
    with begin(db) as tx:
        for document in tx.guild.cogs.find({"cog": COG}):
            if not listed(document):
                raise ValueError(unlisted(document))
            menus = _menus(document)
            for index, menu in enumerate(menus):
                if MODE not in menu and not splittable(_reply(menu)):
                    raise ValueError(unsplittable(document, index))

            language = None
            written = []
            for menu in menus:
                if MODE in menu:
                    tx.count("menus_kept")
                    written.append(menu)
                    continue
                if language is None:
                    language = _language(tx, document.get("guild_id"))
                moded, mode = menu_item(menu, language)
                tx.count(f"menus_{mode}")
                written.append(moded)

            if written != menus:
                tx.guild.cogs.update_one(
                    {"_id": document["_id"]},
                    {"$set": {"options.menus.values": written}},
                )


def menu_item(menu, language):
    """A menu with the mode of its message and the message in the card's shape, and
    the mode."""
    texts = split(_reply(menu))
    mode = mode_of(menu, texts)
    if mode == "default":
        texts = [REPLIES[language]]

    entry = menu.get(REPLY)
    kept = (
        {key: value for key, value in entry.items() if key != "_raw_value"}
        if isinstance(entry, dict)
        else {}
    )
    title = kept.get("title") or TITLES[language]
    moded = {
        **menu,
        REPLY: {**kept, "value": texts, "title": title, "style": STYLE},
        MODE: {"value": mode, "title": title, "hidden": True},
    }
    return moded, mode


def mode_of(menu, texts):
    """`none` for a message the admin emptied, `default` for Keiko's in either
    language or no message saved at all, `custom` otherwise."""
    if REPLY in menu and not texts:
        return "none"

    if all(is_default(text) for text in texts):
        return "default"

    return "custom"


def is_default(text):
    """Whether a message is Keiko's default, in any language, capitals and spacing."""
    return any(canonical(text) == canonical(reply) for reply in REPLIES.values())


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


def split(stored):
    """The messages a saved value holds: a text as one message, `;` and all."""
    if stored is None:
        return []

    entries = stored if isinstance(stored, list) else [stored]
    return [str(entry).strip() for entry in entries if str(entry).strip()]


def splittable(stored):
    """Whether a menu's message is absent, a text or a list of texts."""
    return (
        stored is None
        or isinstance(stored, str)
        or (isinstance(stored, list) and all(isinstance(text, str) for text in stored))
    )


def listed(document):
    """Whether the document's menus are absent or a list of menus."""
    menus = _options(document).get("menus")
    if menus is None:
        return True

    values = menus.get("values", []) if isinstance(menus, dict) else None
    return isinstance(values, list) and all(isinstance(menu, dict) for menu in values)


def unlisted(document):
    """The problem a document whose menus are not a list is reported as."""
    return f"guild.cogs {document['_id']}: the reaction roles menus are not a list"


def unsplittable(document, index):
    """The problem a menu whose message cannot be read is reported as."""
    return (
        f"guild.cogs {document['_id']}: menu {index} has a message that is neither "
        "absent, a text nor a list of texts"
    )


def _reply(menu):
    entry = menu.get(REPLY)
    if not isinstance(entry, dict):
        return entry

    if "_raw_value" in entry:
        return entry["_raw_value"]

    return entry["value"] if "value" in entry else UNKNOWN


def _menus(document):
    return list((_options(document).get("menus") or {}).get("values") or [])


def _options(document):
    return document.get("options") or {}


def _language(tx, guild_id):
    settings = tx.guild.settings.find_one({"_id": str(guild_id)}) or {}
    language = (settings.get("options") or {}).get("language")
    return language if language in LANGUAGES else DEFAULT_LANGUAGE
