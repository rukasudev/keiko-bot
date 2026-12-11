"""Stories: one named capture of every variant of every component of the design
catalog (`app/design/components/<id>.yml`), drawn by the bot's real flows under the
harness, in both locales, like the stories of a Storybook.

A story is named `<component>.<variant>` and holds one state or several, each named
`<component>.<variant>.<state>`. It is either a walk, an async function registered
with `@walk(component, variant, form)` that drives the harness and shoots each
state it ends on, or a golden screen it points at by its book name with
`golden(component, variant, form, path, screen)`: the golden path runs as the
goldens run it, and the state is the first one its book names `screen` on the
path's pt-br flow (in en-us too: the same walk draws its states in the same order).
A variant no flow can reach is in `UNSHOWN` with its reason, and nowhere else.

A state drawn on a screen another component draws names the part it is about in
`PARTS`, by the words that part shows in each locale (a field's label, a list's
title and items), or, when the component is not on that screen at all, why the
walk shoots it in `AWAY`; both are keyed by the state's name or by the story's.

`pytest tests/behavioral/stories --stories DIR` writes each story, one file per
locale, to `DIR/catalog/<component>.<variant>.<locale>.json`: its states in the
order they were shot, each the story of `tests/behavioral/harness/stories.py` for
that drawn state (or the modal pending then, or a plain line it sent) with its
`story` name and the `variant` it shows (component, variant, state, the variant's
`says`, the words of its `part` in that locale and why it is `away`), and
`DIR/unshown.json` with every unshown variant and its reason.
"""

import importlib
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from app.core.design import catalog
from tests.behavioral.golden.paths import GoldenPath, all_paths
from tests.behavioral.harness.stories import (
    SHOWN,
    book_screens,
    copy_keys,
    mention_names,
    stories_of,
    strings,
    stripped,
)

LOCALES = ("pt-br", "en-us")
GOLDEN_ROOT = Path(__file__).resolve().parents[1] / "golden"
MODULES = ("setup", "panel", "posted")

UNSHOWN: dict[str, str] = {
    "expired.on_an_embed": (
        "every form a shipped command opens draws a Components V2 card, so no "
        "session expires on an embed"
    ),
    "group.toggles": (
        "no group of a shipped form holds a setting of several options drawn as "
        "toggles on its panel screen"
    ),
    "level_up.digest": (
        "the digest is posted in a server's channel at the server's midnight by a "
        "schedule, which no harness flow draws on a screen; the scenarios read it from "
        "the channel"
    ),
    "live_notice.ended": (
        "a live's end edits the notice posted in the server's channel, which no "
        "harness flow draws; the panel's preview draws a live in progress only"
    ),
    "member_picker.edit": (
        "the birthdays, the only list keyed by a member, give each setting its own "
        "Editar, so the panel's Editar that would ask for a member never shows"
    ),
    "member_picker.remove": (
        "the birthdays, the only list keyed by a member, have Pesquisar, which takes "
        "the panel's Remover away; a member is removed from the found item's screen"
    ),
    "notice.plain": (
        "the plain line answers a click no handler takes, or a removal pick the list "
        "no longer offers, and a click on a drawn screen sends neither: a stale "
        "click is answered with the current screen drawn again"
    ),
    "notice.warning": "no Response block of a shipped command sets `tone: warning`",
    "panel.edit_row": (
        "every setting of every shipped panel has an Editar of its own, so Editar "
        "never joins the bottom row"
    ),
    "review.required": "no review of a shipped form declares `required`",
    "setup_frame.without_footer": "no step of a shipped form sets `footer` to null",
    "single_choice.optional": (
        "the one single choice of a shipped form, the reach of a Bloqueio de Links "
        "rule, is required"
    ),
    "single_choice.styled": (
        "the one single choice of a shipped form, the reach of a Bloqueio de Links "
        "rule, styles none of its options"
    ),
    "text.subtitled": "no text step of a shipped form declares `subtitle`",
}


def _said(pt_br: tuple[str, ...], en_us: tuple[str, ...]) -> dict[str, tuple[str, ...]]:
    """The words a part shows, in each locale."""
    return {"pt-br": pt_br, "en-us": en_us}


PARTS: dict[str, dict[str, tuple[str, ...]]] = {
    "card.edited_by_field": _said(
        ("**Cargos para membros:**",),
        ("**Roles for members:**",),
    ),
    "design_gallery.on_card": _said(("**Design do banner**",), ("**Banner design**",)),
    "expired.expired": _said(("esse formulário expirou!",), ("this form expired!",)),
    "expired.closed": _said(
        ("Esse formulário já foi fechado!",),
        ("This form is already closed!",),
    ),
    "field.value_select": _said(("**Fuso horário**",), ("**Time zone**",)),
    "field.multi_select": _said(
        ("**Sites populares permitidos**",),
        ("**Allowed popular websites**",),
    ),
    "field.channel_select": _said(("**Canal**",), ("**Channel**",)),
    "field.selects": _said(("**Cargos para membros**",), ("**Roles for members**",)),
    "field.user_select": _said(("**Membro**",), ("**Member**",)),
    "field.modal_input": _said(("**Dia do aniversário**",), ("**Day of the month**",)),
    "field.title_content": _said(
        ("**Mensagem de parabéns**",),
        ("**Birthday message**",),
    ),
    "field.file_upload": _said(
        ("**Imagem/GIF personalizada**",),
        ("**Custom image/GIF**",),
    ),
    "field.default_or_custom": _said(
        ("**Mensagens de notificação**",),
        ("**Notification messages**",),
    ),
    "field.one_typed_value": _said(
        ("**Minha resposta ao bloquear**",),
        ("**My response when blocking**",),
    ),
    "field.member_picture": _said(("**Dia do aniversário:**",), ("**Birthday:**",)),
    "group.on_card": _said(
        ("**Cargos por tempo no servidor**",),
        ("**Roles by time in the server**",),
    ),
    "group.collapsed": _said(
        ("**Cargos por tempo no servidor**",),
        ("**Roles by time in the server**",),
    ),
    "group.opens_a_screen": _said(
        ("**Cargos por tempo no servidor:**",),
        ("**Roles by time in the server:**",),
    ),
    "group.beside_a_heading": _said(
        ("### 📋 Resumo", "Configurações"),
        ("### 📋 Summary", "Settings"),
    ),
    "group.plain_lines": _said(
        ("**Total de aniversários:**", "**Próximos aniversários**"),
        ("**Total birthdays:**", "**Next birthdays**"),
    ),
    "list.bullets": _said(("**Links bloqueados**",), ("**Blocked links**",)),
    "list.blocks": _said(
        ("**Notificações:**", "### Notificação #1"),
        ("**Notifications:**", "### Notification #1"),
    ),
    "list.collapsed": _said(("**Cargos (",), ("**Roles (",)),
    "list.searched": _said(
        ("### 🎈 Lista de aniversários", "Pesquisar"),
        ("### 🎈 Birthday list", "Search"),
    ),
    "looked_up_picture.pictured": _said(("**Streamer**",), ("**Streamer**",)),
    "looked_up_picture.unknown": _said(("**Streamer**",), ("**Streamer**",)),
    "looked_up_picture.on_review_and_panel": _said(
        ("### Notificação #1",),
        ("### Notification #1",),
    ),
    "messages.several": _said(
        ("**Mensagens de notificação**",),
        ("**Notification messages**",),
    ),
    "messages.one": _said(
        ("**Mensagem para o membro**",),
        ("**Message to the member**",),
    ),
    "messages.none_offered": _said(
        ("**Mensagem para o membro**",),
        ("**Message to the member**",),
    ),
    "optionals_page.edited": _said(("**Exceções**",), ("**Exceptions**",)),
    "value_texts.one_modal": _said(
        ("**Emoji de cada cargo**",), ("**Emoji for each role**",)
    ),
    "value_texts.several_modals.card": _said(
        ("**Emoji de cada cargo**",),
        ("**Emoji for each role**",),
    ),
    "value_texts.on_review_and_panel": _said(
        ("**Emoji de cada cargo**",),
        ("**Emoji for each role**",),
    ),
    "question.answered": _said(("Sim", "Depois"), ("Yes", "Later")),
    "question.with_note": _said(
        ("Para ver todos os membros",),
        ("To see every member",),
    ),
}

AWAY: dict[str, str] = {
    "message_actions.under_a_card": (
        "it is the error card a setup ends on, its Reportar o problema and Suporte "
        "in the row under it"
    ),
    "message_actions.under_an_embed": (
        "it is the generic error's embed, its Reportar o problema and Suporte under it"
    ),
    "card.with_optionals": (
        "it is the optionals page the card's Avançar opens, where the fields that can "
        "stay empty wait"
    ),
    "dialog_delete.active.panel": (
        "it is the panel the dialog opens from: its grey Desativar asks the question"
    ),
    "dialog_delete.active.after_back": (
        "it is the panel again: Voltar closes the dialog and changes nothing"
    ),
    "dialog_delete.active.after_pause": (
        "it is the panel paused: the dialog's Pausar pauses the feature in place of "
        "deleting it"
    ),
    "dialog_delete.active.pause_notice": "it is the notice the pause posts",
    "dialog_delete.paused.after_delete": (
        "it is the message Desativar e apagar ends the feature with"
    ),
    "value_texts.refused": (
        "it is the warning card the refused text is answered with, under the card, "
        "which keeps what was typed"
    ),
    "activation.from_setup.page": (
        "it is the /setup page the setup hands its message back to, which says once "
        "that the feature was turned on"
    ),
    "text.checked.refused": (
        "it is the error card the validator answers with; the step comes back next"
    ),
}


@dataclass(frozen=True)
class Story:
    """One variant of one component, and the walk that ends on it."""

    component: str
    variant: str
    form: str
    run: Callable[["Walk"], Awaitable[None]]
    golden: str = ""

    @property
    def id(self) -> str:
        return f"{self.component}.{self.variant}"


@dataclass
class Shot:
    """One state a walk ends on: the scenario that drew it and which drawn state,
    or the modal pending then."""

    state: str
    scenario: Any
    index: int
    modal: dict[str, Any] | None = None
    screen: str | None = None
    said: dict[str, Any] | None = None


@dataclass
class Walk:
    """One walk of a story in one locale: the harness it drives, the golden path it
    runs when it points at one, every scenario it opened and every state it shoots,
    in order."""

    story: Story
    factory: Callable[..., Any]
    deps: Any
    locale: str
    monkeypatch: Any = None
    shots: list[Shot] = field(default_factory=list)
    scenarios: list[Any] = field(default_factory=list)

    def __post_init__(self) -> None:
        made, factory = self.scenarios, self.factory

        def remembered(*args, **kwargs):
            scenario = factory(*args, **kwargs)
            made.append(scenario)
            return scenario

        self.factory = remembered

    def scenario(self, guild=None, user=None):
        """A new admin session on `guild` (a fresh server when None)."""
        return self.factory(locale=self.locale, guild=guild, user=user)

    async def open(self, guild=None, user=None):
        """The story's form opened by its slash command."""
        return await self.scenario(guild=guild, user=user).start_command(
            self.story.form
        )

    def shoot(self, scenario, state: str = "", message=None) -> None:
        """Name the newest state `scenario` drew, of `message` when given."""
        drawn = scenario.drawn
        alias = scenario.alias(message) if message is not None else None
        index = next(
            (
                place
                for place in range(len(drawn) - 1, -1, -1)
                if alias is None or drawn[place].event.get("message") == alias
            ),
            None,
        )
        if index is None:
            raise AssertionError(
                f"{self.story.id}: nothing drawn to shoot as {state!r}"
            )
        self.shots.append(Shot(state, scenario, index))

    def shoot_said(self, scenario, state: str = "") -> None:
        """Name the newest plain message `scenario` sent: a line with no card and no
        embed, which no drawn state holds."""
        event = next(
            (
                event
                for event in reversed(scenario.outputs)
                if event.get("content")
                and "components" not in event
                and "embed" not in event
            ),
            None,
        )
        if event is None:
            raise AssertionError(
                f"{self.story.id}: no plain line to shoot as {state!r}"
            )
        said = {name: event[name] for name in SHOWN if name in event}
        self.shots.append(Shot(state, scenario, len(scenario.drawn), said=said))

    def shoot_modal(self, scenario, state: str) -> None:
        """Name the modal `scenario` has open."""
        modal = scenario.pending_modal
        if modal is None:
            raise AssertionError(
                f"{self.story.id}: no modal open to shoot as {state!r}"
            )
        self.shots.append(Shot(state, scenario, len(scenario.drawn), modal.to_dict()))

    def shoot_screen(self, scenario, path: str, state: str, screen: str) -> None:
        """Name the first state `scenario` drew that the book of the story's form
        names `screen` on the pt-br flow of the golden path `path`, which a walk in
        en-us takes step by step."""
        book = GOLDEN_ROOT / f"{self.story.form}.yml"
        named = book_screens(book, f"{path}.{LOCALES[0]}", scenario.outputs)
        index = next(
            (
                place
                for place, drawn in enumerate(scenario.drawn)
                if named.get(drawn.event["seq"]) == screen
            ),
            None,
        )
        if index is None:
            raise AssertionError(
                f"{self.story.id}: {path} draws no screen {screen!r} in {self.locale}"
            )
        self.shots.append(Shot(state, scenario, index, screen=screen))

    def records(self, trace=None) -> list[dict[str, Any]]:
        """Every state shot, as its story with its name and the variant it shows."""
        named = catalog().components[self.story.component]
        says = named.variant(self.story.variant).description
        drawn: dict[int, list[dict[str, Any]]] = {}
        records = []
        for number, shot in enumerate(self.shots, start=1):
            if shot.modal is not None or shot.said is not None:
                record = self._undrawn(shot, trace)
            else:
                key = id(shot.scenario)
                if key not in drawn:
                    drawn[key] = stories_of(
                        shot.scenario,
                        GOLDEN_ROOT / f"{self.story.form}.yml",
                        self.story.form,
                        self.story.golden or self.story.id,
                        self.locale,
                        trace,
                    )
                record = dict(drawn[key][shot.index])
                record["screen"] = shot.screen or record["screen"]
            name = ".".join(part for part in (self.story.id, shot.state) if part)
            part = PARTS.get(name) or PARTS.get(self.story.id) or {}
            record.update(
                {
                    "state": number,
                    "story": name,
                    "variant": {
                        "component": self.story.component,
                        "name": self.story.variant,
                        "state": shot.state,
                        "says": says,
                        "part": list(part.get(self.locale, ())),
                        "away": AWAY.get(name) or AWAY.get(self.story.id) or "",
                    },
                }
            )
            records.append(record)
        return records

    def _undrawn(self, shot: Shot, trace) -> dict[str, Any]:
        modal = shot.modal or {}
        components = stripped(modal.get("components") or [])
        event = shot.said or {"kind": "modal", "title": modal.get("title") or ""}
        texts = [event.get("title") or event.get("content") or "", *strings(components)]
        keyer = trace.keyer() if trace is not None else None
        return {
            "form": self.story.form,
            "path": self.story.golden or self.story.id,
            "locale": self.locale,
            "screen": None,
            "event": event,
            "components": components,
            "embeds": [],
            "files": {},
            "component": None,
            "kinds": [],
            "frame": None,
            "copy": copy_keys(keyer, texts),
            "names": mention_names(shot.scenario.guild, texts),
        }


REGISTRY: list[Story] = []


def walk(component: str, variant: str, form: str):
    """Register the decorated walk as the story of `component`'s `variant`."""

    def register(run: Callable[[Walk], Awaitable[None]]):
        REGISTRY.append(Story(component, variant, form, run))
        return run

    return register


def golden(
    component: str,
    variant: str,
    form: str,
    path: str,
    screen: str = "",
    /,
    **states: str,
) -> None:
    """Register as the story of `component`'s `variant` the golden path
    `<form>/<path>`, shot at `screen`, or at each named state's screen in order."""
    shots: tuple[tuple[str, str], ...] = (
        (("", screen),) if screen else tuple(states.items())
    )

    async def run(walked: Walk) -> None:
        found = golden_path(f"{form}/{path}")
        scenario = await found.run(walked.factory, walked.deps, walked.locale)
        await scenario.finish()
        for state, name in shots:
            walked.shoot_screen(scenario, path, state, name)

    REGISTRY.append(Story(component, variant, form, run, golden=path))


def golden_path(path_id: str) -> GoldenPath:
    """The golden path `<form>/<path>`."""
    return next(path for path in all_paths() if path.id == path_id)


def all_stories() -> list[Story]:
    """Every story the modules of this package register, in the catalog's order."""
    for module in MODULES:
        importlib.import_module(f"{__name__}.{module}")
    order = {name: place for place, name in enumerate(variants())}
    return sorted(REGISTRY, key=lambda story: order.get(story.id, len(order)))


def variants() -> list[str]:
    """Every variant of the catalog, as `<component>.<variant>`."""
    return [
        f"{name}.{variant.name}"
        for name, component in sorted(catalog().components.items())
        for variant in component.interface.variants
    ]
