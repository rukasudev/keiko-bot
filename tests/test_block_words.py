"""What /moderação bloquear palavras declares and asks of AutoMod, checked offline."""

import pytest

from app.commands import COMMANDS
from app.commands.block_words import COMMAND
from app.commands.block_words.service import Rule, rule_id_of, rule_of
from app.constants import DiscordLimits
from app.core.commands import form_file
from app.forms.form.copy import error_message
from app.forms.form.form_yaml import DiskSource, registry
from app.forms.form.responses.validations import validator
from tests.behavioral.flows.block_words import ENABLED

pytestmark = pytest.mark.unit


def test_the_command_is_in_the_list():
    assert COMMAND in COMMANDS


def test_the_command_opens_the_form_of_its_folder():
    assert form_file(COMMAND.key).parent.name == "block_words"
    assert COMMAND.key in DiskSource().list()


def test_the_rule_holds_what_the_document_saved():
    assert rule_of(ENABLED, True) == Rule(
        words=("nitro grátis", "compre seguidores", "spoiler"),
        match="exact",
        message="Opa! Essa palavra não é permitida aqui. 🐶",
        channels=(100,),
        roles=(201,),
        enabled=True,
    )
    assert rule_id_of(ENABLED) == 7000
    assert rule_id_of({**ENABLED, "state": {}}) is None


@pytest.mark.parametrize(
    "match,keywords",
    [
        ("exact", ["spoiler", "nitro grátis"]),
        ("prefix", ["spoiler*", "nitro grátis*"]),
        ("anywhere", ["*spoiler*", "*nitro grátis*"]),
        (None, ["spoiler", "nitro grátis"]),
    ],
)
def test_automod_reads_the_words_with_the_wildcards_of_their_match(match, keywords):
    saved = {**ENABLED, "words": "spoiler\nnitro grátis", "match": match}

    assert rule_of(saved, True).keywords == keywords


def test_an_empty_response_leaves_discords_own_message():
    assert rule_of({**ENABLED, "answer": None}, False).message == ""


def test_the_card_asks_no_more_than_automod_takes():
    sections = {
        section.key: section
        for section in registry.get("block_words").steps[1].sections
    }
    words = sections["words"].modal.inputs[0]
    answer = sections["answer"].modal.inputs[0]
    [channels] = sections["allowed_chats"].selects
    [roles] = sections["allowed_roles"].selects

    assert words.max_length <= DiscordLimits.TEXT_INPUT
    assert answer.max_length <= DiscordLimits.AUTOMOD_BLOCK_MESSAGE
    assert channels.max <= DiscordLimits.AUTOMOD_EXEMPT_CHANNELS
    assert roles.max <= DiscordLimits.AUTOMOD_EXEMPT_ROLES


@pytest.mark.parametrize("locale", ["en-us", "pt-br"])
def test_the_word_list_refusal_names_automods_limits(locale):
    check = validator("word_list")
    message = error_message(
        "block_words.ui.errors.words_refused", dict(check.facts), locale
    )

    assert f"**{DiscordLimits.AUTOMOD_KEYWORDS}**" in message
    assert f"**{DiscordLimits.AUTOMOD_WORD_LENGTH}**" in message
    assert DiscordLimits.AUTOMOD_WORD_LENGTH + 2 == DiscordLimits.AUTOMOD_KEYWORD_LENGTH
