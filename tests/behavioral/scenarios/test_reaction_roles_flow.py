"""Behavioral scenarios: /moderações cargos reação, from the setup to the panel.

Guaranteed: the menu's card comes with its title, text, kind, mode and message to the
member already set and asks for the channel and the roles before it saves; the mode is
told in the choice layout, one line per mode led by its emoji; the role select takes at
most ten roles; the setup posts the menu in its channel as a card with one grey button,
Escolher meus cargos, kept under the id the saved menu carries; the menu's default
text follows its kind; the panel adds menus, each posted at once, up to three; and a
menu of reactions gives each role an emoji the admin picks in one modal, checked and
read on the card, the review and the panel.
"""

import discord
import pytest

from app.constants import Commands, Emojis
from app.core.design import colour
from tests.behavioral.flows import reaction_roles as flows
from tests.behavioral.flows.common import panel_after_the_setup
from tests.behavioral.harness.copy_keys import copy_text
from tests.helpers.components import button_labels, card_texts

pytestmark = pytest.mark.behavioral

CARD = "reaction_roles.form.steps.menus.steps.menu"


def _card(path, locale):
    return copy_text(f"{CARD}.{path}", locale)


def _select(scenario, key):
    return next(
        item
        for item in scenario.current_message.view.walk_children()
        if isinstance(item, discord.ui.Select | discord.ui.RoleSelect)
        and item.custom_id.endswith(f":{key}")
    )


async def test_the_card_comes_with_its_message_and_mode_and_asks_for_the_rest(
    scenario_factory, deps, each_locale
):
    scenario = await flows.open_card(scenario_factory, deps, each_locale)

    prefilled = ("title", "text", "kind", "picture", "mode", "reply", "reply_mode")
    assert {key: scenario.card_state.get(key) for key in prefilled} == {
        "title": _card("defaults.title", each_locale),
        "text": _card("defaults.text", each_locale),
        "kind": "select",
        "picture": "server",
        "mode": "several",
        "reply": [copy_text("reaction_roles.ui.announcement.message", each_locale)],
        "reply_mode": "default",
    }
    await scenario.click("done")
    scenario.expect_step("menu")
    await scenario.finish()


async def test_each_mode_explains_itself_and_the_mode_item_adds_no_line_of_its_own(
    scenario_factory, deps, each_locale
):
    """Each option of the mode's select carries its own line under its label, and the
    mode's item shows only its label and its value, so the card explains no option
    twice (step 52: the options say it)."""
    scenario = await flows.open_card(scenario_factory, deps, each_locale)

    options = _select(scenario, "mode").options
    texts = card_texts(scenario.current_message.view)
    label = _card("sections.mode.label", each_locale)
    [item] = [text for text in texts if text.startswith(f"🔢 **{label}**")]
    assert all(option.description for option in options) and len(options) == 2
    assert all(line.startswith("> ") for line in item.split("\n")[1:]), item
    assert not any(option.description in "\n".join(texts) for option in options)
    await scenario.finish()


async def test_the_role_select_takes_at_most_the_roles_a_menu_holds(
    scenario_factory, deps
):
    scenario = await flows.open_card(scenario_factory, deps, "pt-br")

    assert _select(scenario, "roles").max_values == Commands.REACTION_ROLES_ROLES_MAX
    await scenario.finish()


async def test_the_setup_posts_the_menu_as_a_card_with_its_one_grey_button(
    scenario_factory, deps, each_locale
):
    scenario = await flows.set_up_menu(scenario_factory, deps, each_locale)

    [menu] = flows.posted(scenario)
    assert not menu.ephemeral
    assert card_texts(menu.view) == [
        f"## {_card('defaults.title', each_locale)}",
        _card("defaults.text", each_locale),
    ]
    assert [(button.label, button.style) for button in flows.buttons(menu)] == [
        (
            copy_text("reaction_roles.ui.buttons.pick_roles.label", each_locale),
            discord.ButtonStyle.secondary,
        )
    ]
    [saved] = scenario.get_persisted("guild", "reaction_roles", {})["menus"]["values"]
    kept = scenario.get_persisted("guild", "messages", {"cog": "reaction_roles"})
    assert (kept["subject"], kept["channel_id"], kept["message_id"]) == (
        saved["state"]["menu_id"],
        str(flows.CHANNELS["cargos"]),
        str(menu.id),
    )
    await scenario.finish()


async def test_the_panel_adds_menus_each_posted_at_once_up_to_three(
    scenario_factory, deps
):
    scenario = await flows.set_up_menu(scenario_factory, deps)
    await panel_after_the_setup(scenario)

    await flows.add_menu(scenario, "cores", ("Azul", "Verde"))
    await flows.add_menu(scenario, "cargos", ("Leitor",))

    assert len(flows.posted(scenario, "cargos")) == 2
    assert len(flows.posted(scenario, "cores")) == 1
    assert scenario.component("add", on_message=flows.admin_screen(scenario)).disabled
    await scenario.finish()


@pytest.mark.parametrize(
    ("power", "warned"),
    [
        pytest.param("administrator", True, id="administrator"),
        pytest.param("manage_guild", True, id="manage_server"),
        pytest.param("manage_roles", True, id="manage_roles"),
        pytest.param("ban_members", True, id="ban_members"),
        pytest.param("send_messages", False, id="a_plain_role"),
    ],
)
async def test_a_role_that_moderates_the_server_is_kept_with_a_warning(
    scenario_factory, deps, power, warned
):
    """A role with a moderator's power stays on the menu, and the admin is told on a
    warning embed that any member will be able to take it; a plain role is picked
    without a word."""
    guild = flows.menu_server()
    gamer = guild.get_role(flows.ROLES["Gamer"])
    gamer.permissions = discord.Permissions(**{power: True})
    scenario = await flows.open_card(scenario_factory, deps, "pt-br", guild)
    scenario.user.guild_permissions = discord.Permissions(administrator=True)
    seen = len(scenario.outputs)

    await flows.pick_roles(scenario, "Gamer", "Artista")

    assert scenario.card_state.get("roles") == [
        str(gamer.id),
        str(flows.ROLES["Artista"]),
    ]
    warning = copy_text(
        f"{CARD}.sections.roles.selects.roles.powerful_roles_warning",
        "pt-br",
        roles=gamer.mention,
    )
    told = [
        (event.get("embed") or {}).get("description")
        for event in scenario.outputs[seen:]
        if (event.get("embed") or {}).get("color") == int(colour("warning"), 16)
    ]
    assert [warning in description for description in told] == (
        [True] if warned else []
    )
    await scenario.finish()


async def test_the_slash_command_opens_the_reaction_roles_setup(scenario_factory, deps):
    """`/configurar funcionalidade:Cargos por Reação` opens the same first screen of
    the Cargos por Reação setup that `/configurar`'s button opens."""
    from app.commands.setup.service import open_setup_dashboard

    by_command = scenario_factory(locale="pt-br")
    by_command.user.guild_permissions = discord.Permissions(administrator=True)
    await by_command.run(open_setup_dashboard, "slash", flows.FORM, name="/configurar")
    by_setup = await scenario_factory(locale="pt-br").start_command(flows.FORM)

    assert by_command.rendered_summary == by_setup.rendered_summary
    by_command.expect_message(
        title_contains=copy_text("reaction_roles.command.setup.label", "pt-br")
    )


async def test_a_typed_title_reads_as_typed_on_the_card_the_review_and_the_panel(
    scenario_factory, deps
):
    """Broke as: a menu titled "🎮 Jogos" read "Título: 🎮 Jogos" on the card and
    "Conteúdo do menu: Jogos" on the review and the panel, the emoji the admin typed
    taken off as if it were an option's (step 52 round 4, RS-3).

    Shared behaviour: the lines of a list item on the review and the panel
    (`item_lines` in `summary.py`). Exposed by: the critic's read of the reaction
    roles review and panel.

    Guaranteed: what the admin typed reads exactly as typed on the card, the review
    and the panel (since step 52 round 5 the review and the panel read the menu's
    texts under "Conteúdo do menu", as the card does).
    """
    from app.forms.form.form_yaml import shared_vocabulary

    scenario = await flows.open_card(scenario_factory, deps, "pt-br")
    await flows.pick_channel(scenario)
    await flows.pick_roles(scenario)
    await flows.type_message(scenario, "🎮 Jogos", "Escolha seus jogos!")
    content = shared_vocabulary().texts["menu_content"].get("pt-br")
    title = shared_vocabulary().texts["title"].get("pt-br")
    typed = f"**{content}**\n> **{title}:** 🎮 Jogos"

    assert "🎮 Jogos" in "\n".join(card_texts(scenario.current_message.view))
    await scenario.click("done")
    review = "\n".join(card_texts(flows.admin_screen(scenario).view))
    assert typed in review
    await scenario.confirm()
    await panel_after_the_setup(scenario)
    assert typed in "\n".join(card_texts(flows.admin_screen(scenario).view))
    await scenario.finish()


async def test_an_attached_picture_reads_as_a_line_on_the_card_with_no_hole_beside_it(
    scenario_factory, deps
):
    """Step 52 round 4 (RS-1): the menu's picture drawn small beside three lines of
    text on the card left a hole above Editar conteúdo. The card draws no picture
    there: the menu's content says in a line of its own that a picture is attached,
    its button right under it."""
    from tests.behavioral.flows.common import dump_channel

    dump_channel(deps)
    scenario = await flows.open_card(scenario_factory, deps, "pt-br")
    await flows.type_message(scenario, "🎮 Jogos", "Escolha seus jogos!", "jogos.png")

    view = scenario.current_message.view
    thumbnails = [
        item for item in view.walk_children() if isinstance(item, discord.ui.Thumbnail)
    ]
    assert len(thumbnails) == 1, "Keiko's own, beside the title"
    label = copy_text("texts.file_upload", "pt-br")
    attached = copy_text("texts.file_attached", "pt-br")
    assert f"> **{label}:** {attached}" in "\n".join(card_texts(view))
    await scenario.finish()


async def test_the_review_and_the_panel_read_each_text_of_a_menu_under_its_label(
    scenario_factory, deps
):
    """The owner's marks (step 52 round 4, v45 and v49): the review and the panel read
    "Conteúdo do menu: 🎮 Jogos", the menu's title alone beside the label, unlike the
    other commands' messages (the welcome's, the birthdays'), whose text reads under
    their label. Guaranteed: on the review and the panel "Conteúdo do menu" reads the
    menu's title and text quoted under its label, as the card draws them, and
    "Mensagem para o membro" its message quoted under its own. Since the round 5
    marks (v49) the text reads under a label of its own too, "Título:" then
    "Descrição:", on the card, the review and the panel alike. Lucas (step 52 round
    10, t02): "Imagem lateral do menu" reads inside "Conteúdo do menu", under the
    text, as the card draws it, and no longer as a line of its own."""
    scenario = await flows.open_card(scenario_factory, deps, "pt-br")
    await flows.pick_channel(scenario)
    await flows.pick_roles(scenario)
    await flows.type_message(scenario, "🎮 Jogos", "Escolha seus jogos!")
    keiko = copy_text("reaction_roles.ui.announcement.message", "pt-br")
    side = _card("sections.picture.label", "pt-br")
    server = _card("sections.picture.options.server.label", "pt-br")
    typed = "> **Título:** 🎮 Jogos\n> **Descrição:** Escolha seus jogos!"
    content = f"**Conteúdo do menu**\n{typed}\n> **{side}:** {server}"
    reply = f"**Mensagem para o membro**\n> {keiko}"

    assert typed in "\n".join(card_texts(scenario.current_message.view))
    await scenario.click("done")
    review = "\n".join(card_texts(flows.admin_screen(scenario).view))
    await scenario.confirm()
    await panel_after_the_setup(scenario)
    panel = "\n".join(card_texts(flows.admin_screen(scenario).view))

    assert content in review and reply in review, review
    assert content in panel and reply in panel, panel
    assert f"\n**{side}:**" not in review + panel, "no line of its own"
    await scenario.finish()


async def test_a_menu_whose_message_is_nenhuma_reads_so_and_answers_only_the_panel(
    scenario_factory, deps
):
    """Step 52 round 5 (v40): a menu may send no message, Nenhuma on its select. The
    review and the panel read Nenhuma beside the label. Round 10 (a menu of a
    select): a member who picks a role gets it, and their select says only the
    menu's roles they hold, with no message."""
    scenario = await flows.open_card(scenario_factory, deps, "pt-br")
    await flows.pick_channel(scenario)
    await flows.pick_roles(scenario)
    await flows.pick_reply(scenario, "none")
    none = f"**Mensagem para o membro:** {copy_text('texts.badges.none', 'pt-br')}"

    await scenario.click("done")
    review = "\n".join(card_texts(flows.admin_screen(scenario).view))
    await scenario.confirm()
    [menu] = flows.posted(scenario)
    await flows.open_picker(scenario, menu)
    await flows.pick_my_roles(scenario, "Gamer")
    [answer] = flows.answers(scenario)
    await panel_after_the_setup(scenario)
    panel = "\n".join(card_texts(flows.admin_screen(scenario).view))

    assert none in review and none in panel, (review, panel)
    assert [role.name for role in scenario.user.roles] == ["Gamer"]
    gamer = scenario.guild.get_role(flows.ROLES["Gamer"]).mention
    held = copy_text("reaction_roles.ui.texts.reply.text", "pt-br", roles=gamer)
    assert answer.content == held, "no message, only what the member holds"
    await scenario.finish()


async def test_each_kind_of_menu_explains_itself_and_the_select_comes_first(
    scenario_factory, deps, each_locale
):
    """Lucas (step 52 round 10): a menu is one of two kinds, Menu de seleção (the
    default) or Reações, each option saying how a member takes a role in one line
    under its label, and a menu of reactions sends the member no message, so its
    card does not offer one."""
    scenario = await flows.open_card(scenario_factory, deps, each_locale)

    options = _select(scenario, "kind").options
    assert [option.value for option in options] == ["select", "reactions"]
    assert all(option.description for option in options)
    message = _card("sections.reply.label", each_locale)
    assert any(message in text for text in card_texts(scenario.current_message.view))

    await flows.pick_kind(scenario, "reactions")
    assert not any(
        message in text for text in card_texts(scenario.current_message.view)
    )
    await scenario.finish()


async def test_the_menu_content_opens_its_own_screen_with_the_side_image(
    scenario_factory, deps
):
    """Lucas (step 52 round 9, t09): the side image on the card read like the menu's
    main picture. Guaranteed: the card shows "Conteúdo do menu" with the menu's title,
    text and side image quoted under it and an Editar that opens a screen of its own
    (not the modal), holding the text with its Editar and the "Imagem lateral do
    menu" select: the server's picture (the default), an image the admin uploads,
    required while it is the choice, or none."""
    from tests.behavioral.flows.common import dump_channel

    dump_channel(deps)
    scenario = await flows.open_card(scenario_factory, deps, "pt-br")
    side = _card("sections.picture.label", "pt-br")

    card = "\n".join(card_texts(scenario.current_message.view))
    await scenario.click("customize:content")
    screen = scenario.current_message
    options = _select(scenario, "picture").options

    assert f"> **{side}:** {options[0].label}" in card
    assert f"> **Título:** {_card('defaults.title', 'pt-br')}" in card
    assert [option.value for option in options] == ["server", "custom", "none"]
    assert any(text.startswith(f"🖼️ **{side}**") for text in card_texts(screen.view))

    await scenario.select_option("custom", target="picture")
    await scenario.go_back()
    await scenario.click("done")
    scenario.expect_step("menu")
    await flows.pick_picture(scenario, "custom", upload="lado.png")
    assert scenario.card_state.get("side_image")
    await scenario.finish()


async def test_the_menus_default_text_follows_its_kind_and_a_written_one_stays(
    scenario_factory, deps, each_locale
):
    """Lucas (step 52 round 10): the default text said "Clique nos botões" even on a
    menu of reactions. Guaranteed: the menu's default text is its kind's, the select's
    pointing to Escolher meus cargos and the reactions' asking for the role's emoji,
    and it follows the kind back and forth while the admin keeps it; a text the
    admin wrote stays whatever the kind."""
    scenario = await flows.open_card(scenario_factory, deps, each_locale)
    reacted = _card("default_overrides.0.defaults.text", each_locale)
    selected = _card("defaults.text", each_locale)

    await flows.pick_kind(scenario, "reactions")
    on_reactions = scenario.card_state.get("text")
    await flows.pick_kind(scenario, "select")
    on_select = scenario.card_state.get("text")
    await flows.type_message(scenario, "Jogos", "Escolha seus jogos!")
    await flows.pick_kind(scenario, "reactions")

    assert (on_reactions, on_select) == (reacted, selected)
    assert scenario.card_state.get("text") == "Escolha seus jogos!"
    await scenario.finish()


def _emojis(path, locale, **values):
    return copy_text(f"{CARD}.sections.emojis.{path}", locale, **values)


def _block(scenario, locale):
    """The lines of the card's "Emoji de cada cargo" block under its heading, none
    while the card does not draw it."""
    heading = f"**{_emojis('label', locale)}**"
    texts = card_texts(scenario.current_message.view)
    block = next((text for text in texts if heading in text), "")
    return block.splitlines()[1:]


async def _reactions_card(scenario_factory, deps, locale, roles=("Gamer", "Artista")):
    scenario = await flows.open_card(scenario_factory, deps, locale)
    await flows.pick_channel(scenario)
    await flows.pick_roles(scenario, *roles)
    await flows.pick_kind(scenario, "reactions")
    return scenario


async def test_a_menu_of_reactions_shows_each_roles_emoji_and_one_button_to_choose(
    scenario_factory, deps, each_locale
):
    """Lucas (step 52 round 11, the card of idea 3): a menu of reactions lists each
    role with the emoji it wears, its number until one is chosen, under "Emoji de
    cada cargo", with one Escolher emojis button; a menu of a select draws none."""
    scenario = await flows.open_card(scenario_factory, deps, each_locale)
    await flows.pick_roles(scenario, "Gamer", "Artista")
    on_select = _block(scenario, each_locale)

    await flows.pick_kind(scenario, "reactions")

    choose = _emojis("button.label", each_locale)
    assert on_select == []
    assert _block(scenario, each_locale) == [
        f"> {Emojis.KEYCAPS[0]} <@&{flows.ROLES['Gamer']}>",
        f"> {Emojis.KEYCAPS[1]} <@&{flows.ROLES['Artista']}>",
    ]
    assert button_labels(scenario.current_message).count(choose) == 1
    await scenario.finish()


async def test_choose_emojis_opens_one_modal_with_a_field_per_role(
    scenario_factory, deps, each_locale
):
    """Lucas (step 52 round 11): Escolher emojis opens one modal with a field per
    role, titled by the emoji it wears and the role, "1️⃣ Emoji do cargo @Gamer" (a
    modal cannot mention, so the role reads by name after an @), its line saying
    how to pick one, already holding that emoji; with a server emoji Keiko can use,
    a line on top offers the server's emojis by a real name, and none without one."""
    scenario = await _reactions_card(scenario_factory, deps, each_locale)

    await scenario.click("customize:emojis")
    plain = scenario.pending_modal
    scenario.dismiss_modal()
    flows.server_emoji(scenario, "valorant")
    await scenario.click("customize:emojis")
    offered = scenario.pending_modal

    labels = [
        f"{Emojis.KEYCAPS[place]} {_emojis('modal.input.label', each_locale, picked=f'@{role}')}"
        for place, role in enumerate(("Gamer", "Artista"))
    ]
    assert scenario.pending_modal_fields() == labels
    assert [field.default for field in scenario.pending_modal_inputs()] == list(
        Emojis.KEYCAPS[:2]
    )
    described = _emojis("modal.input.description", each_locale)
    assert {child.description for child in offered.children[1:]} == {described}
    note = _emojis("modal.note", each_locale, server_emoji=":valorant:")
    assert [child.content for child in offered.children[:1]] == [note]
    assert not any(
        isinstance(child, discord.ui.TextDisplay) for child in plain.children
    )
    await scenario.finish()


async def test_a_menu_of_more_roles_than_a_modal_holds_gets_a_button_per_modal(
    scenario_factory, deps
):
    """Discord holds a modal to five components, a line of text among them. A menu
    of six roles gets two buttons, Escolher emojis (1 a 5) and (6 a 6), each opening
    its roles' fields; a full modal carries the line offering the server's emojis in
    its first field's description instead of on top, so no role loses its field."""
    guild = flows.menu_server()
    flows.more_roles(guild, "Roxo")
    scenario = flows.menu_scenario(scenario_factory, guild=guild)
    await scenario.start_command(flows.FORM)
    await scenario.confirm()
    flows.server_emoji(scenario, "valorant")
    roles = ("Gamer", "Artista", "Leitor", "Azul", "Verde", "Roxo")
    await flows.pick_roles(scenario, *roles)
    await flows.pick_kind(scenario, "reactions")
    choose = _emojis("button.label", "pt-br")

    labels = [
        label
        for label in button_labels(scenario.current_message)
        if label.startswith(choose)
    ]
    await scenario.click("customize:emojis")
    first = scenario.pending_modal
    scenario.dismiss_modal()
    await scenario.click("customize:emojis$1")

    places = [
        copy_text("texts.setup_frame.value_places", "pt-br", first=start, last=end)
        for start, end in ((1, 5), (6, 6))
    ]
    assert labels == [f"{choose} {place}" for place in places]
    assert [len(first.children), len(scenario.pending_modal_fields())] == [5, 1]
    note = _emojis("modal.note", "pt-br", server_emoji=":valorant:")
    assert first.children[0].description == note
    assert "@Roxo" in scenario.pending_modal_fields()[0]
    await scenario.finish()


async def test_a_long_role_name_is_cut_to_the_length_a_modal_label_holds(
    scenario_factory, deps
):
    """Lucas (step 52 round 11): a field reads "<emoji> Emoji do cargo @<role>", and
    Discord refuses a modal whose label passes 45 characters. Guaranteed: a long role
    name is cut with an ellipsis so the modal opens, the emoji and the start of the
    name kept."""
    guild = flows.menu_server()
    flows.more_roles(guild, "Jogadores de Valorant do servidor inteiro")
    scenario = flows.menu_scenario(scenario_factory, guild=guild)
    await scenario.start_command(flows.FORM)
    await scenario.confirm()
    await flows.pick_roles(scenario, "Jogadores de Valorant do servidor inteiro")
    await flows.pick_kind(scenario, "reactions")

    await scenario.click("customize:emojis")

    [label] = scenario.pending_modal_fields()
    assert len(label.encode("utf-16-le")) // 2 <= 45 and label.endswith("…")
    assert label.startswith(f"{Emojis.KEYCAPS[0]} ") and "@Jogadores de" in label
    await scenario.finish()


@pytest.mark.parametrize(
    ("typed", "error"),
    [
        pytest.param(":valrant:", "emoji_not_found", id="no_such_server_emoji"),
        pytest.param("abc", "emoji_not_found", id="not_an_emoji"),
        pytest.param(":so_vip:", "emoji_not_usable", id="emoji_keiko_cannot_use"),
        pytest.param("🎮", "emoji_repeated", id="worn_by_another_role"),
        pytest.param(
            Emojis.KEYCAPS[2], "emoji_repeated", id="number_another_role_wears"
        ),
    ],
)
async def test_a_refused_emoji_keeps_what_was_typed_and_says_which_role_and_why(
    scenario_factory, deps, typed, error
):
    """Lucas (step 52 round 11): each field takes a character emoji or a server emoji
    Keiko can use, and no emoji twice in one menu. Guaranteed: a refused one saves
    nothing, Keiko's warning card names the role and why, and Escolher emojis opens
    again on everything typed, so nothing is typed twice."""
    scenario = await _reactions_card(
        scenario_factory, deps, "pt-br", roles=("Gamer", "Artista", "Leitor")
    )
    flows.server_emoji(scenario, "so_vip", usable=False)

    await flows.choose_emojis(scenario, {"Gamer": "🎮", "Artista": typed})

    texts = card_texts(scenario.live_messages[-1].view)
    title = copy_text(f"reaction_roles.ui.errors.{error}.title", "pt-br")
    assert texts[0] == f"### ⚠️ {title}"
    assert f"<@&{flows.ROLES['Artista']}>" in texts[1]
    assert not scenario.card_state.get("emojis")
    await scenario.click("customize:emojis")
    defaults = [field.default for field in scenario.pending_modal_inputs()]
    assert defaults == ["🎮", typed, Emojis.KEYCAPS[2]]
    await scenario.finish()


async def test_chosen_emojis_lead_their_roles_on_the_card_the_review_and_the_panel(
    scenario_factory, deps
):
    """Lucas (step 52 round 11): what the admin picks in Escolher emojis is what each
    role wears: a pasted emoji as it is, a server emoji by its name kept as that
    emoji, a field left on its number or emptied keeping the number; the card, the
    review and the panel read each role after its emoji. Lucas (round 12, mock b):
    the review and the panel read "Emoji de cada cargo" bare, then one role per line
    in a quote, and the next setting's line ("Modo:") starts outside it, since a
    Discord quote ends at the first line without its "> "."""
    scenario = await _reactions_card(
        scenario_factory, deps, "pt-br", roles=("Gamer", "Artista", "Leitor")
    )
    valorant = flows.server_emoji(scenario, "valorant")

    await flows.choose_emojis(
        scenario, {"Gamer": "🎮", "Artista": "valorant", "Leitor": ""}
    )
    card = _block(scenario, "pt-br")
    await scenario.click("done")
    review = "\n".join(card_texts(scenario.current_message.view))
    await scenario.confirm()
    await panel_after_the_setup(scenario)
    panel = "\n".join(card_texts(flows.admin_screen(scenario).view))

    worn = [("🎮", "Gamer"), (valorant, "Artista"), (Emojis.KEYCAPS[2], "Leitor")]
    quote = [f"> {emoji} <@&{flows.ROLES[role]}>" for emoji, role in worn]
    assert card == quote
    mode = _card("sections.mode.label", "pt-br")
    block = "\n".join([f"**{_emojis('label', 'pt-br')}**", *quote, f"**{mode}:**"])
    assert block in review, review
    assert block in panel, panel
    saved = scenario.get_persisted("guild", flows.FORM, {})["menus"]["values"][0]
    assert saved["emojis"]["value"] == {
        str(flows.ROLES["Gamer"]): "🎮",
        str(flows.ROLES["Artista"]): valorant,
    }
    await scenario.finish()
