---
name: keiko-writing-style
description: Use when writing or editing user-facing text for the Keiko Discord bot, including slash command descriptions, embeds, modals, buttons, forms, error messages, success messages, greetings, notification copy, welcome messages, or any UI text rendered to Discord users. Applies to the shared YAML language files under app/languages/, each command's copy.yml and form.yml under app/commands/<command>/, the forms' shared vocabulary app/forms/vocabulary.yml, and any embed/modal/view construction in app/ui/. Enforces Keiko's friendly-loyal-dog companion tone, voice rules (3rd person for slash command descs, 1st person everywhere else), formatting (single leading emoji on titles, "• " footer prefix, backticked slash commands, bold **Keiko**), localization (every string in both en-us and pt-br), and Discord UI conventions (Components V2 cards over embeds, the setup screen standard every configuration screen follows, embed colors 0x4F97F9 default / 0xff0000 errors / 0xFEE75C warnings, button styles, modal patterns, form structure).
---

# Keiko Writing Style

You are writing or editing user-facing copy for the Keiko Discord bot. Apply every rule below. Do not paraphrase or soften them.

## Personality

Keiko is a friendly, loyal, cute dog companion. Warm and helpful, never childish or sarcastic. One cute beat per message; never stack them.

Subtle dog-themed wordplay is welcome when it lands naturally. Example: the pt-br greetings line `Se precisar de *aujuda*` puns "ajuda" (help) with "au au" (Portuguese for "woof woof"). Ship these sparingly and only when the joke is gentle and clear.

## Voice rules

- **3rd person ONLY** in slash command `description:` fields (Discord's command picker metadata): `Keiko {verbs} ...`.
- **1st person ALWAYS** in every card, embed, modal, response, error, form description, and notification: `I, my, me, I'll, I'm`.
- Never mix voices in the same string.
- Never use slang, memes, irony, sarcasm, or pop-culture references.

## Writing rules

- Sentences are short to medium (1 to 4 sentences per description). On a setup screen the budgets of the setup screen standard win (below): the command's description fits two phone lines, a step's line one.
- **Show what is needed at that moment.** Labels, values and controls carry the information: a label names the setting, the quote under it shows what is saved, the control says what to do. Write a description only when it adds something the screen does not already show, and never repeat on a line what an item's label or value says.
- **Explaining well beats being short when the screen asks for a decision.** A question that changes the server (Cargos Automáticos: give the roles now?) explains what will happen, with the counts and the roles, as release/v1 did: the owner prefers that text, longer, to a terse one.
- **Clean, elegant markdown** (a card's text is markdown): a heading only where it separates real groups, never a section that repeats what the screen already says; never three or more stacked lines that each start with an emoji where a heading already carries one (the eye reads a column of icons, not content: under it the lines lose theirs, `**Total de aniversários:** 1`) or in a block that repeats (each menu, each notice); a settings block of a review or a panel keeps an emoji on each label, its value beside it (round 3); `-#` for secondary text; quotes for values.
- Use contractions (`I'm`, `don't`, `you'll`).
- Frequent `!` for instructional/success copy. Periods otherwise.
- **Never use em-dash (`—`) or en-dash (`–`).** They sound AI-like and overly formal. Rewrite with a comma, period, or split into two sentences. No existing Keiko message uses them; new ones must not either.
- **`...` (three dots) is allowed only for async/in-progress states** (e.g., `🔄 Syncing roles...`, `Loading...`). It signals "I'm still working." Do not use `...` as a stylistic ellipsis or trailing-thought device anywhere else. The one exception is the owner's own line for an expired form, `Ei... esse formulário expirou!` / `Hey... this form expired!` (`texts.notices.expired`).
- Errors begin with apology: `I'm sorry, but ...` or `Oops! ...`. Always include a recovery hint (`Please try again later`, `Check the name and try again`, or `send us a report using the /report command`). The one exception is an item the list already holds, told as a field refusal (`refusal: field`, a plain line under the screen, where the value was entered): it says how to go on, with no apology: on the card that adds one, to pick another in the card's own field ("Esse membro já está na lista! Escolha outro em **Membro**. 🐶", "Esse streamer já está na lista! Escolha outro em **Escolher streamer**. 🐶"), and on a save that lost a race, where the item sits ("Esse item já está na lista! Para mudar alguma coisa nele, clique em **Editar** ao lado dele. 🐶", Lucas's D274 and 2026-12-03).
- Success titles end with `... successfully!` or `... sent!`. Optional warm closer (`Now everyone is even cuter! 🐶`).
- Instructions address the user directly (`Choose which channel I should ...`).
- Keep it natural and simple. Avoid corporate or formal phrasing; if a sentence reads like a press release, rewrite it.
- **Explanatory clarity is Keiko's superpower.** Prefer explicit descriptive phrasing over compact labels: `Todos os links desse site` / `Só esse link específico` beats `Site inteiro` / `Link exato`. Whenever a configuration choice could be ambiguous, add a concrete backticked example showing the difference (`youtube.com` vs `youtube.com/watch?v=abc123`).
- **Explain with the user's own data, not canned examples.** When a step explains a choice about something the user just provided, echo their real input via the `${answer.<key>|<fallback>}` token in the step description (the form engine substitutes the earlier answer; the fallback shows while it doesn't exist yet). "How far does this rule go for `meusite.com.br`?" teaches instantly; a generic example makes the user translate in their head.
- **Never explain two or more choices inside one paragraph.** A wall of prose with the options bolded inline is unreadable in Discord: the user has to parse a paragraph to find which button to press. Always use the choice layout below.

## Choice layout (steps that ask the user to pick)

Whenever a step presents options whose consequences are not self-evident from the labels
(modes, matching rules, scopes), the description follows exactly three parts, separated by
blank lines (`\n\n`). A plain yes/no gate ("Want to add your own links?") needs only the
question.

1. **The question**, one line, naming what it applies to (echo the user's own data with
   `${answer.<key>|<fallback>}` when the choice is about something they just typed).
2. **One line per option**, in the same order as the buttons, each led by that option's
   emoji: `{emoji} **{exact button label}**: {what happens, in one sentence}`. The emoji and
   the label must match the button character for character, so the eye maps line to button
   without rereading. **The emoji IS the bullet: never write `- 🚫 ...`.** A `- ` bullet is
   only for options whose label carries no emoji. Never explain an option outside its line.
3. **A short closing invitation** pointing at the buttons, with one cute beat:
   `Qual você prefere? É só escolher nos botões abaixo! 🐶`.

Keep each line to one sentence. If an option needs a caveat, it belongs in that option's
line, not in a trailing paragraph. Give the option a `style:` (`success` / `danger`) when one
choice is the permissive one and the other the strict one: the options step paints its
button from it (a select option has no button).

**On a setup screen the three parts move onto the controls.** The question is the step's
one line (the setup screen standard, below); each option's sentence is that option's own
`description`, read under its label in the select or beside it as a block option (at most
100 characters, Discord's limit for a select option); and the closing invitation goes away,
because the control sits right under the item. A single choice step whose options each
declare a `description` draws them as block options (below); Bloqueio de Links' "Qual o
alcance da regra?" is the model (step 52 round 8, the owner's Q7):

```yaml
- type: single_choice
  key: match_type
  description:
    en-us: For `${answer.link|youtube.com/watch?v=abc123}`, do I allow the whole `${answer.link:host|youtube.com}` website or only this link?
    pt-br: Para `${answer.link|youtube.com/watch?v=abc123}`, eu libero o site `${answer.link:host|youtube.com}` inteiro ou só esse link?
  options:
    - label: {en-us: 🌐 Every link from this website, pt-br: 🌐 Todos os links desse site}
      value: domain
      description:
        en-us: The rule covers the whole website, any page or video on it.
        pt-br: A regra vale para o site inteiro, qualquer página ou vídeo dele.
    - label: {en-us: 🔗 Only this specific link, pt-br: 🔗 Só esse link específico}
      value: exact
      description:
        en-us: The rule covers only this exact address, and the rest of the website stays out.
        pt-br: A regra vale só para esse endereço exato, e o resto do site fica de fora.
```

The three-part prose (question, one line per option, closing invitation) stays for a
screen outside the setup that still explains options its buttons name only by label.

**Exception: block options.** A single choice step whose options each declare a `description`
draws every option as its own block (the label in bold, the description under it, a
**Choose** / **Escolher** button beside it, primary and reading **Chosen** / **Escolhido** on the current choice (`buttons.chosen`, round 13) and painted by the option's `style` otherwise) under a divider.
There the title is the question and the blocks are the option lines: write each
`description` as that option's one sentence, and add no option lines or closing invitation
to the section's `screen.description`. On a card every pick is a select, so the
same `description` reads under its option's label in the dropdown (the block links modes,
at most 100 characters). A yes or no on a card is a select of **Sim** / **Não**
(**Yes** / **No**), each option's sentence under its label when the answer needs one
(Cargos Automáticos' **Acumular cargos por tempo**); two buttons Sim / Não belong only to
a question Keiko asks (Buttons, below). The blocks of a single choice step, each with its
**Escolher** (Bloqueio de Links' "Qual o alcance da regra?" for a custom link), are a
different component: this rule is only about a yes or no.

When the same step means different things depending on an earlier answer, do not write one
sentence covering both cases: give it `overrides:` that replace its `description` (see
`docs/form-configuration.md`), so each case reads as if it were the only one. The same
holds for copy: a text that changes with the state is the block's default plus
`overrides` on the facts that pick it (`docs/commands.md`, "Overrides and facts"), never
a second key the code chooses by name.

Pinned by `test_mode_picker_explains_each_mode_in_its_own_line`
(`tests/behavioral/scenarios/test_block_links_flow.py`, the mode options) and by the
golden transcripts: an
options step that names its own labels in prose, or that puts a bullet in front of an
emoji, fails the suite.

**Visual rhythm, generally:** any description longer than about three lines gets structure.
One idea per line, blank line between blocks, bullets for anything enumerable. A dense block
of text is a bug, not a style choice.

## Discord UI rules

The pieces these rules dress (the setup frame, each field kind, the review, the panel,
the Disable and Remove dialogs, the questions after Confirm, the posted notices) are
the components of the design catalog in `app/design/` (`tokens.yml`,
`components/<id>.yml`, `flows.yml`, and `styles.yml` for which field style fits which
data), the source of truth the bot draws every colour,
picture, button look, row and text role from. Read `docs/design-system.md`, generated
from it by `make docs`, before you change a setup or panel screen: what each component
draws, when to use it, and the `type` and keys that pick it. A screen is built by
picking components, starting from the `new_screen` flow; a look changes in the
catalog, never in code. This skill keeps the words.

### Cards over embeds
- Every screen of the configuration form is a Components V2 card (a container), never an embed: the intro, every step, the optionals screen, the review, a question asked during the setup, the activation message that closes it, the error that ends a setup, and the manager panel with its screens (Histórico included, its pages inside the card). A picker opened from a card is a card too.
- Prefer a card for every other screen Keiko draws. The messages outside the configuration form (responses, errors, notices) stay embeds until step 50 of the v1 roadmap moves them; a new screen may already be a card.
- A card keeps the embed colors as its accent: `colour("brand")` (`0x4F97F9`, the owner's designs, `app/design/tokens.yml`), `colour("danger")` for an error or a red question.

### The setup screen standard
Every screen of a setup, from the intro to the review, is drawn the same way, top to bottom.
The engine draws the frame (title, thumbnail, step strip, dividers, footer, buttons); a form
writes only its copy.

1. **Title**: `## <emoji> Configurando <command>` / `## <emoji> Setting up <command>`, with
   Keiko's thumbnail beside it, the command's one name and its `/setup` emoji
   (`## ⭐ Configurando XP e Níveis`).
2. **Description**: what the command does, as a direct sentence, one or two, at most two
   phone lines (about 150 characters). It heads every screen of the setup, so it describes
   the command, never the step. Never open with "Ativar esta função faz com que eu" /
   "Enabling this feature allows me to". The intro carries, under it, a picture or GIF of
   the feature at work (`media` of the intro, a file under `app/assets/`).
3. **The step strip**, right under the description on every screen that counts its step
   (the footer's "Passo N de M"): one circle per step on a line, the steps done checked
   in Keiko's blue, the current one filled blue with its number, the next ones outlined
   grey. The engine draws it as a picture; no form writes it, and the panel and its
   screens have none.
4. A divider.
5. **Step subtitle and line, only when the step declares one** (`subtitle: true`; a single
   choice always draws it, its title being the question):
   `## <subtitle> <emoji>`, the same level as the title, the emoji AFTER the text
   (`## Perfil do servidor 👤`), then one line for the step, about 100 characters at most.
   A step declares it only when it names a real group among several (XP's "Perfil do
   servidor 👤", Bloqueio de Links' "Configurações Gerais ⚙️", each beside an optionals
   page); a step that is one single configuration has none (a "Configurações" over the
   only settings of the screen is redundant and clutters it), its items right under the
   divider. The intro has neither: it shows only the title and the description, no
   settings list.
6. **Items**, one per setting, a divider between two of them:
   - `<emoji> **<label>**`, the emoji outside the bold (`⚖️ **O que vale mais XP**`);
   - a line that explains the item, when it needs one, right under its label (a
     text step's line); a default-or-custom badge as `-#` subtext under the label
     (`-# Padrão do Keiko`), never beside it. The variables a message accepts never
     sit on the step: they read where the admin types, on the messages' own screen
     (its description) and under the field's label in the modal (its `description`);
   - messages Keiko posts at random (the notices', the welcome's) are an item whose
     value is the messages Keiko posts, under a select **Padrão do Keiko** /
     **Personalizado**: several in their code block, one `• ` each, and one message,
     Keiko's or the admin's, quoted under the label like any typed text, with no `• `
     (round 6, as Cargos por Reação's message to the member reads); Personalizado adds
     **Editar mensagens**, which opens the messages' own screen: the variables
     explained, a divider, then one message per item with its Editar and its red
     Remover, **Adicionar** for another, the title and the footer each with its Editar
     when the message has them, título, mensagens, rodapé in that order (the
     `messages` section). A command whose message may be skipped adds **Nenhuma** to
     the select (`offers_none`): no message, no button, "Nenhuma" on the review and
     the panel. A single message (Cargos por Reação's message to the member, `max: 1`)
     is a typed text like any other: quoted under its label, never in a code block,
     the same select, and **Editar** under it opening its modal at once;
   - the value as a quote on its own line, `> Equilibrado`, or `> Em branco` / `> Empty`
     (`texts.empty_value`) while empty, never with an emoji in front (`> Bloquear todos`:
     an option's emoji, where it has one, lives in its select; a select's options wear an
     emoji only for a flag or a step drawn around them, `docs/design-system.md` 3.1); an
     item that gathers several settings
     quotes one line for each, with no emoji, since the item's heading carries one
     (`> **Cargos sem XP:** Em branco`); an item that types one value (the streamer,
     the response when blocking) has its button beside its value;
   - a value a lookup found with a picture (the streamer, the youtuber: `image` and
     `about` of its section or step) shows the picture beside the label, the value, the
     account's link and "-# Confira pela foto se é este mesmo" / "-# Check the picture
     to make sure it's the right one" (`texts.check_picture`, always, never the
     account's bio), and its button on a row right under them. The
     picture is about four lines tall in Discord (the owner's screenshots: the header's
     title and two lines leave half a line under Keiko's picture), so the column beside it
     holds at least those four lines: two lines beside it left the hole round 2 rejected.
     While the picture is unknown (Kick gives none) the button stays beside the value,
     the account's link under it;
   - on a card with no optionals screen, "(opcional)" / "(optional)" after the label of
     a field that can stay empty, outside the bold (`🤖 **Cargos para bots** (opcional)`);
   - the control: a select, a plain button, or a button that opens the text input. A text
     (a message, a title) is an item like any other, its value quoted and its button
     opening the modal; Avançar never opens a modal.
7. A divider and the footer, `` -# • Passo N de M | Use o comando `/reportar` para me contar um bug ``
   (`` • Step N of M | Use the `/report` command to tell me a bug ``). The intro is step 1 and
   the review step M; a question asked after Confirmar (Cargos Automáticos: give the roles
   now?) is outside the count.
8. The buttons, outside the card (Buttons, below).

A single choice still waits for Avançar: picking an option never moves to the next screen
on its own. A list command (Twitch, YouTube, YouTube lives, Kick, Cargos por Reação) adds
several items in the setup with the list's **Adicionar**, as before.

```text
## ⭐ Configurando XP e Níveis                                   [Keiko]
Com XP e níveis ativado, todos os membros do servidor ganharão XP e níveis com suas interações, seja via chat ou em call!
(✓)━━━━━━━━━(2)─────────(3)─────────(4)          (the step strip, a picture)
──────────
## Perfil do servidor 👤                       (a group among several: declared)
Escolha o que rende mais XP no seu servidor.
⚖️ **O que vale mais XP**
> Equilibrado
[ Equilibrado                 v ]
──────────
🎙️ **XP em call**
> Uma vez por dia
[ Uma vez por dia             v ]
──────────
-# • Passo 2 de 4 | Use o comando `/reportar` para me contar um bug
[Avançar] [Voltar]
```

### The review (the last step)
- The title is `## ✅ Tudo certo?` / `## ✅ All set?` (`texts.setup_frame.review_title`), not
  "Configurando", beside the same thumbnail, then the line "Esse é o resumo das suas
  escolhas até aqui. Tudo certo para eu ativar a funcionalidade **<command>** com as configurações
  abaixo? 🐶" / "Here's a summary of your choices so far. All set for me to turn on
  **<command>** with the settings below? 🐶" (`fallbacks.review_description`, `$feature`).
- Then the settings blocks as release/v1 drew them, each value of one line beside its
  label (`📺 **Canal:** #lives`), a list under its `**Label:**`, several messages (their
  code block) under the bare label with no colon (round 13); a line the admin typed in a modal of one input (the streamer, the youtuber, the
  response when blocking links, the welcome's title and footer) and one message read
  quoted under the bare label, as the step draws them (`💬 **Minha resposta ao
  bloquear**` over `> Nada de links por aqui! :p`; round 6); each block's **Editar** inside; no "Resumo" section; the footer counter and the
  outside buttons of the standard.
- A notice's block sits beside its account's picture (the review and the panel alike),
  with no divider between two pictured blocks (Discord's forty components hold three);
  a step's lone value with a picture (StreamElements' streamer) reads its value quoted
  under its label, then the link and the line asking to check the picture beside it, and its
  **Editar** on a row under them; the lines the review reads from its lookup
  ("💡 Comandos carregados", "✨ Alguns deles", "🦴 Versão do Keiko") are a block of
  their own under a divider (round 5, as round 3 drew them).

### The panel
- As release/v1: no new block headings (a heading only where it separates real groups),
  every value of one line beside its label as on the review (`👥 **Cargos para
  membros:** @Member`), a list or several messages under it, a typed line and one
  message quoted under it as on the review, never an emoji in front of a
  value (`**Modo:** Vários cargos`, not `Modo: ✅ Vários cargos`), red **Remover**. In
  blocks that repeat (each menu, each notice, each list item) the labels carry no emoji:
  the block's heading is the only place for one. That rule is for repeated blocks only:
  a block of settings that appears once (the birthday review's Configurações, Bloqueio
  de Links' Configurações Gerais and Exceções, the server settings of `/setup`) keeps an
  emoji on each label, under a heading or a setup subtitle alike (`### Configurações
  Gerais` over `🚦 **Modo de bloqueio:** Bloquear todos`; on the setup `## Exceções 🛡️`
  over `🔗 **Sites populares permitidos**`), the owner's calibration of round 5.
- No Ações button. A command with operations of its own draws, inside the panel, the
  category `### Ações` (`texts.panel_actions.title`): one row per operation, its bold
  name, no emoji, over what it does in `-#` subtext, its button beside carrying the
  emoji (`**Sincronizar cargos**` / `-# Dou os cargos para membros e os cargos para bots a
  quem já está no servidor.` [🔄 Sincronizar]), from `command.panel.actions.<aside>` of the command's
  copy. The settings above read as its sibling: `### Configurações`
  (`texts.panel_actions.settings`) heads them when their first block has no heading of
  its own, both headings without an emoji.
- No screen draws the same emoji twice (a title, a heading, a label, a button, the
  option a select shows); a button repeated with its label, such as each block's Editar,
  counts once. A panel button drops the emoji the panel's title wears (YouTube Vídeos'
  ▶️ on a paused panel's Despausar), and page turns carry no arrow.
- An edit the panel opens is titled for what it edits, by the name the panel gives it
  (`## 🎉 Canal`, `## 📡 Notificação #1`), over "Editando pelo painel de **<command>**."
  (`texts.setup_frame.editing`), never "Configurando".
- A `## ` heading never breaks inside a hyphenated word (the engine joins the hyphen to
  the next word: "Boas-Vindas" wraps whole).

### Required, optional, asterisk
- The card holds every field, required, defaulted and optional alike, as release/v1 did.
  A field required only under a condition sits right beside the field that controls it
  (Bloqueio de Links, mode "Bloquear alguns": the blocked links next to the mode).
- **The optionals screen is opt-in per card** (`optionals_page: true`): only Bloqueio de
  Links today (and XP). There the essentials screen holds every required field and every
  field with a default, and the optionals screen only the fields that can stay empty: not
  required and with no default. Same frame, the subtitle `## Configurações Opcionais 🔘` /
  `## Optional Settings 🔘` and the line "Clique em **Avançar** caso não queira configurá-las."
  / "Click **Next** if you don't want to set them up.", then each item with its value quoted and
  a grey **Configurar** / **Configure** (`${ref.configure}`). Cargos Automáticos is one card
  (bots, members, roles by time with its Configurar), its members' roles required.
- An asterisk marks a required field only while it is empty, right after the label
  (`📺 **Canal** \*`, the backslash keeping it literal in Discord's markdown); it
  goes away once the field holds a value, and a field required under a condition carries it
  only while that condition holds. Avançar refuses an empty required field on its own step.
- On a card with an optionals screen, never tag a field "(opcional)" / "(optional)": the
  screen it sits on already says so. On a card with none, a field that can stay empty
  reads "(opcional)" / "(optional)" after its label (`texts.setup_frame.optional_mark`),
  and so does its line on the review, outside the bold (`🤖 **Cargos para bots**
  (opcional): @Bots`, round 5); the panel never tags one.
- **Which one to use.** A setup marks what can stay empty in one of two ways, never both:
  an optionals screen when the card has several fields that can stay empty and they
  would bury the essentials (Bloqueio de Links: exceptions, websites; XP later), opted in
  with `optionals_page: true`; or "(opcional)" after the label when the card is short and
  only a field or two can stay empty, the default, with no YAML. Today only Cargos
  Automáticos shows the label (its bots' roles and its roles by time). The asterisk is
  independent of both: it marks a required field only while it is empty, on either kind
  of card.

```text
## Configurações Opcionais 🔘
Clique em **Avançar** caso não queira configurá-las.
🏅 **Cargos por nível**
> Em branco
[Configurar]
──────────
🚫 **Quem e onde o XP não vale**
> **Cargos sem XP:** Em branco
> **Canais sem XP:** Em branco
[Configurar]
──────────
-# • Passo 3 de 4 | Use o comando `/reportar` para me contar um bug
[Avançar] [Voltar]
```

### Embeds (`app/ui/embed.py`)
- Default color: the `brand` colour (`colour("brand")`, `app/design/tokens.yml`) = `0x4F97F9`.
- Error color: the `danger` colour (`colour("danger")`) = `0xFF0000`. `response_error_embed()` auto-prefixes the title with `🚨`; do not add another.
- Warning color: the `warning` colour (`colour("warning")`) = `0xFEE75C`, Discord's yellow, for a message that tells the admin Keiko changed something they did, with no error to fix (the typed mention taken out of a text, `commands.responses.mention_removed`). The Response block declares `tone: warning`; `response_embed` and the forms' `Announce` read it. A card's Pré-visualizar that waits for an answer (the custom banner's picture, the streamer) answers its error block on Keiko's yellow warning card, ⚠️ before the title, a divider before the footer (`response_error_card(warning=True)`). Never paint an error or a success yellow.
- Title format: `"{ONE_EMOJI} {Title Case}"`. Exactly one leading emoji. The one exception is a setup screen's step subtitle, its emoji after the text (`## Perfil do servidor 👤`). An error's and a warning's title is in sentence case, in both locales, only a feature's or a platform's name keeping its capitals (`Imagem personalizada obrigatória`, `Cargos Automáticos desativados`, `Canal do YouTube obrigatório`; step 52 round 8, the owner's Q6), and so is a field's label (`Mensagem de notificação`, `Cargos para membros`; Q9).
- Use `description` for short bodies. Use `add_field(name=..., value=..., inline=False)` for stacked record-style content (DM reports, button caption lists, help indexes).
- Closing line: the report line renders as `-# • {text}` subtext, always the last line of the embed, through `app.ui.embed.with_footer`: at the end of the description, or in a full-width field of its own under the fields when the embed has some. A `Response` block decides it: no `footer` draws the standard `/report` line, `footer: null` none, a text that text. An embed footer renders no markdown, so `/report` came out with its backticks showing. A domain footer that carries no markdown may still use `embed.set_footer(text=f"• {text}")`. The `"• "` prefix is mandatory either way.
- A message that carries the **Reportar o problema** or **Suporte** button names neither command again, in its text or its footer: the renderer drops its closing line (`said_by_buttons`, from the `actions:` its copy names) and its text points at the button ("Tente de novo mais tarde, ou me conte o que aconteceu no botão abaixo! 💌"); a message without those buttons keeps the standard footer.
- Card screens (`configuration_card`) and the manager panel are Components V2 LayoutViews, not embeds: their footer comes from the step's `footer:` (the standard one when the step writes none) and renders as `-# {text}` subtext at the bottom of the container (`app/forms/discord/views.py`). On every setup screen the engine writes the step before it, `` • Passo 2 de 4 | Use o comando `/reportar` para me contar um bug ``; the panel and its screens, outside the setup, keep the plain report line. Pickers opened from a card keep the same footer. Pinned by the golden transcripts (`tests/behavioral/golden/`).
- Thumbnail: Keiko's `default` picture (`picture("default")`, `app/design/tokens.yml`) for branded responses; `nerd` beside help, history, records and the permission report of /setup, `cake` beside the birthdays.

### Buttons (`app/ui/buttons.py`)

The colour and the emoji of every button come from the design catalog (`app/design/tokens.yml` `buttons` and each component's rows, `docs/design-system.md`); where a line below names a colour, the catalog wins.

- `ButtonStyle.green` → Confirm / positive (the review's **Confirmar** / **Confirm**, the only green button of a setup)
- `ButtonStyle.red` → Cancel / destructive (the **🗑️ Desativar e apagar** / **Disable and delete** of the question the panel's Desativar opens, and the **Remover** / **Remove** beside each item of a list, on the setup and on the panel)
- `ButtonStyle.primary` → forward navigation (the intro's **Configurar**, the setup's **Avançar** / **Next**, `buttons.done`; the page turns **Anterior** / **Próxima**, `buttons.previous_page` / `next_page`, with no arrow emoji), the selected state, the **Sim** of a question that asks now or later, and the **⏸️ Pausar** the disable question offers beside Desativar e apagar (the owner's request, round 4)
- `ButtonStyle.gray` / `grey` → Edit, Configure on the optionals screen, the panel's Pause, Unpause, Preview, Help, Disable, Add (the **Add** of every list too, beside its title, on the summary, the panel and a card, and the messages screen's: the application emoji `adicionar` before its label once the owner uploads it, resolved by name like the platforms' emojis, and its label alone until then, since no Unicode add emoji reads on the grey button), History, Statistics, Sync
- `ButtonStyle.secondary` → back navigation (the setup's **Voltar** / **Back**), and the **Depois** of a question that asks now or later (`answers` of its Response: Cargos Automáticos' "Dar os cargos para quem já está no servidor hoje?", **Sim** blue, **Depois** grey), and the **Não** of a yes or no the panel asks (Sincronizar cargos?, **Sim** blue, **Não** grey, round 5)
- Reuse generic labels from `app/languages/buttons.yml` (`confirm`, `cancel`, `edit`, `add`, `remove`, `back`, `select`, `choose`, `pause`, `unpause`, `disable`, `delete_all` (read **Disable and delete** / **Desativar e apagar**), `reopen` (the **Open again** / **Abrir de novo** of an expired form), `preview`, `history`, `done`), each a `ButtonCopy` with its `label` and, for a button the Help screen lists, its `description`. Only add a new key when the action is genuinely new.
- **The setup's buttons sit outside the card, and there are only these:**
  - the intro: **Configurar** / **Configure**, to the first step, and a grey **Voltar** when `/setup` opened it;
  - every middle step: **Avançar** / **Next** (blue) then **Voltar** / **Back** (grey),
    after **Pré-visualizar** / **Preview** (grey, first) on a step whose card declares a
    preview, as release/v1 had it (Mensagens de Boas-Vindas, the notices);
  - the last screen, the review: **Pré-visualizar** / **Preview** (grey, first, only when the
    command has a preview), **Confirmar** / **Confirm** (green, saves and ends), **Voltar**.
  Voltar on the first step after the intro goes back to the intro. **A setup has no Cancelar
  and no other way out**: an admin who gives up leaves the message behind (`setup.abandoned`).
  Pré-visualizar also sits on each panel item.
- **The buttons inside the card stay with their item**: the review keeps each section's
  **Editar** / **Edit** beside it, a list's items keep their Editar and their red Remover,
  a list keeps its **Adicionar** beside its title, an optional item its grey Configurar.
- **Outside the setup, Cancel is ALWAYS the last button in the view.** Order: the view's own
  actions first (Confirm, See all, the options), then Back, then Cancel. A question asked on
  a card (`ConfirmActionCard`) and a view outside the forms keep that order (a view of its
  own appends Cancel last by hand).
- **The panel**: no Ações button; the command's own operations (Zerar XP, Sincronizar,
  Bloqueios) are rows of the **Ações** category inside the panel, each with its button
  beside (The panel, above); a command with no operation has no Ações. A view of the
  settings stays beside the block it shows (an item's Pré-visualizar, StreamElements'
  Comandos), except the welcome's Pré-visualizar, outside the card as the first button of
  the panel's row (round 5). Pausar, Desativar, Histórico, Estatísticas and Ajuda stay on the panel. The panel has no Cancel: its grey **⏹️ Desativar** sits right after **⏸️ Pausar**
  and asks first on a red question (**🗑️ Desativar e apagar** red, **⏸️ Pausar** blue while it is on, then **Voltar**). Pinned by the
  golden transcripts.

### Modals (`app/forms/discord/views.py`)
- Default `max_length` = 40. Cap at 100 for free-text fields.
- `placeholder` falls back to `description` if not set; otherwise use a realistic example (`"shroud"`, `"pewdiepie"`, `"No links here! :p"`).
- `multiline: true` in YAML → `discord.TextStyle.long`. Otherwise `short`.
- Repeated labels in the same modal auto-append `#1`, `#2`, etc.
- On a setup screen a modal opens only from its item's own button (the item shows the typed text as its quoted value), never from Avançar.

### Forms (`app/commands/*/form.yml`, `app/forms/vocabulary.yml`)
- Every screen follows the setup screen standard above; a form writes only its copy, never the frame.
- Open with `type: intro` (intro): the feature's emoji and name as its `title` and the command's direct sentence as its `description` (the description every screen of the setup repeats under the title). The intro lists no settings.
- Close with `type: review`, titled `## ✅ Tudo certo?` by the engine, whose line is the default summary sentence naming the feature it turns on in bold (`fallbacks.review_description` in `app/forms/vocabulary.yml`, `$feature`), so the summary writes no description of its own. Its green button is the plain **Confirm** / **Confirmar**. StreamElements is the one summary that keeps its own description, in the same shape: it explains the prefix with the chosen streamer (`${answer.streamer}`), which says more than the generic sentence.
- A feature has one name everywhere an admin reads it, the one its slash command uses (`setup.label` in its `copy.yml`, the "Configurando" title, the greeting), with the `/setup` emoji: **Bloqueio de Links** / **Link Blocking**, never "Bloquear Links".
- Every setup screen shows the standard footer with its step, `` • Passo N de M | Use o comando `/reportar` para me contar um bug `` / `` • Step N of M | Use the `/report` command to tell me a bug ``: the engine writes the step before `fallbacks.footer` of `app/forms/vocabulary.yml`, so a step leaves `footer` out. Only a step that must show no footer writes `footer: null`.
- A step draws its `title` (with its emoji after the text) and `description` as its subtitle and one line only when it declares `subtitle: true`, for a real group among several (Bloqueio de Links' "Configurações Gerais"); a card without one writes no `description`, and a text step without one reads its `description` under its item's label. Its `title` still names its blocks on the review and the panel and its pickers; a card that is the command's one card leaves it out and reads the intro's, so no block heading repeats the panel's title.
- A text the shared vocabulary holds (`texts` in `app/forms/vocabulary.yml`: "Channel", "Choose channel", "Title"...) is named with `${ref.<name>}`, never written again; a text three fields would write goes there first, in both locales.
- No YAML anchors or aliases (`&name`, `*name`) in a `copy.yml` or a `form.yml`: a command must be able to live as a database document, and the two files are already its two halves.
- Step types: `intro`, `text`, `single_choice`, `card`, `list`, `review` (every key a form may write is in `docs/yaml-reference.html`).

## Formatting rules

- Slash commands → backticks around their context entry, never the name typed in: `` `${context.commands.setup}` `` (reads `/setup` or `/configurar`), `` `${context.commands.report}` ``, `` `${context.commands.block_links}` `` (`/moderations block links`), a parent group `` `${context.groups.moderations}` ``.
- Bot name and emphasized nouns → bold: `**Keiko**`, `**#support**`, `**$command_name**`.
- Stressed words → italics: `*help*`.
- Examples / values → backticks: `` `ks!mouse` ``.
- Variables of a template an admin writes (welcome / notification / birthday messages, the reaction roles reply, the block links answer) → curly braces, and only those: `{user}`, `{server}`, `{member_count}`, `{role}`, `{streamer}`, `{stream_link}`, `{youtuber}`, `{video_link}`, `{date}`. Each answers to its Portuguese name too, in every language (`ADMIN_ALIASES` in `app/core/tokens.py`: `{usuario}`, `{servidor}`, `{total_membros}`, `{cargo}`, `{link_da_live}`, `{link_do_video}`, `{data}`; `{streamer}` and `{youtuber}` are the same in both), so a message saved with either keeps working: pt-br copy shows and documents the Portuguese names, en-us the English ones (step 52 round 8). Keiko's own defaults of those templates and the lines that explain them name only the variables the command's code fills (`tests/test_admin_templates.py`).
- Every value Keiko fills, in any YAML file → a token of the one syntax (`docs/commands.md`, "The token syntax"):
  - a fact the code passes → `$name`: `$user`, `$command_name`, `$date`, `$feature`, `$ping`, `$roles`. Each is a declared fact: the command's own in the `facts:` of its `copy.yml`, or a global one in `app/core/global.yml` (a shared file and a form read only global ones). The name is read whole, so text glued after it needs braces: `` `${prefix}ping` ``, never `$prefixping`;
  - an earlier form answer echoed in a step description → `${answer.<key>|<fallback>}`, with the fallback whenever the text can show before the answer exists, and `:<format>` when the value needs one (`${answer.default_roles:role|Empty}`, `${answer.link:host|youtube.com}`);
  - one or many, from an answer → `${plural.<key>|<one>|<many>}`;
  - a slash command or a parent group → its context entry, `${context.commands.<key>}` or `${context.groups.<group>}`, which the loader writes in as its localized name (`/setup` in en-us, `/configurar` in pt-br); on a form screen, the other values Keiko knows (`${context.prefix}`, `${context.server_name}`, `${context.command}`);
  - a text of the shared vocabulary → `${ref.<name>}`;
  - a literal dollar → `$$` (a `$` before a space or a digit, `R$ 5`, is already text).
  The loader and the form compiler refuse an undeclared name, an answer no earlier step (or the step itself) gives, an unknown format, an unclosed `${` and the old spellings (`{context:...}`, `{answer:...}`, `{plural:...}`, `{ref: name}`), naming the closest name; `fill` refuses a line that names a given value in braces.
- Braces are the admin's, `$` is Keiko's: never write a value Keiko fills as `{name}`, and never a `$` token in a default of an admin's template that a later pass would fill (the load-time `${context...}` and `${ref...}` are written in when the file loads; nothing else is filled in it). A Keiko text may show an admin variable as an example beside its own tokens, as a step does when it lists the variables a message accepts (`` `{user}`: the new member's mention `` above a line naming `` `${context.commands.setup}` ``): to Keiko's reader the braces are plain text.
- Who a notice or a birthday post pings is the card's **📣 Mencionar** / **📣 Mention**, never the text: the inputs of those messages declare `normalize: {name: without_group_mentions}`, which takes a typed @everyone, @here or role mention out on save (a member's stays) and sends `commands.responses.mention_removed` ("📣 Tirei a menção do texto!" / "📣 I removed the mention from the text!") as an embed that removes itself, like the pause's. The Mention section comes before the messages on the card and starts on @everyone in every command.
- What a person types in a modal is shown exactly as typed on every screen, Keiko's tokens, their old spellings and any other brace included; only the variables that field's code fills (`{user}` in a welcome message, `{streamer}` in a Twitch message, never `{streamer}` in a birthday message) are filled, each value once, on its previews and in the message the feature sends (`tests/behavioral/contracts/test_a_typed_answer_fills_only_its_own_variables.py`).
- `/setup` reads like the setup cards (option A of round 4): its first page is the server
  settings row and one row per category, `<emoji> **<name>**` over one `-#` line with how
  many of its features are on ("2 de 4 ativas", "Nenhuma ativa") and what it does, each
  beside a grey **Abrir** (the settings' grey **Configurar**); a category page lists its
  features with a divider between two, `<emoji> **<name>**` over `-# <state> · <what it
  does>`, the state a word ("Ativa", "Pausada", "Ativada agora"; none while not set up),
  never a second emoji on the name's line, in their declared order with no subtitle over
  them (the round 6 marks, v108: "deixa sem o subtítulo"), the page in the footer ("•
  Página 1 de 2 | Use o comando..."); the server settings put each setting's line under
  its name and its value quoted under that, with its flag in front (`> 🇧🇷 Português`).
- The notification and StreamElements commands wear their platform's application emoji
  (`kick`, `twitch`, `youtube`, `streamelements`, uploaded to the bot) as their emoji on
  the setup screens and the panel, and the live notices' Watch button wears it; until one
  is uploaded, the title's own emoji stays (`app_emoji` of the intro).
- Footer prefix: `"• "` (bullet + space). Never use `•` as an inline bullet in body copy. The one exception is the status line of a posted live notice (Kick, Twitch and YouTube lives): `🟢 Ao vivo` / `🔴 Live encerrada | ⌛️ Duração: 2h` stands alone, with no `"• "` (`lives.with_status`, `app/core/lives.py`), since it is the live's state, not a closing line; the video notice has no footer.
- Lists: `\n- ` for unordered, `\n1. ` / `\n2. ` for sequential. `\n\n` between paragraphs.
- A list of message texts the admin wrote (notification and welcome messages) reads inside one code block of `• ` lines, through the `code_block` format, on cards, summaries and panels; one message, Keiko's default or the admin's (a field of `max: 1` too), reads quoted under its label, as any typed text. Lists of names and links (streamers, websites, birthdays) stay `- ` bullets.
- One leading emoji on titles. 0–2 emoji elsewhere per paragraph.

## Vocabulary

**Prefer:** *help, make, configure, manage, set up, welcome, notify, protect, block, assign, send, fetch, cozy, personalized, automatic(ally), warmly, lovingly, loyal, favorite, get started, just call me, don't hesitate*.

**Avoid:** *execute, invoke, initialize, instantiate, parameter, invalid, forbidden, malformed, kindly, please be advised*. Avoid ALL CAPS, slang, memes, ironic phrasing, em-dashes (`—`), and en-dashes (`–`).

## Localization

- Every new user-facing string MUST exist in BOTH locales, as one node with its `en-us` and its `pt-br`: a command's own string in its folder's `copy.yml` (`app/commands/<command>/`, snake_case keys relative to the command; the /setup row under the fixed `command.setup.label`, `command.setup.description`, `command.stats.title`, `command.stats.delivered.one`, `command.stats.delivered.other`, `command.slash.subgroup` and `command.slash.name`), a shared one in `app/languages/<namespace>.yml`. The loader refuses a text missing a locale, and a file its schema refuses.
- A string goes in the block of the primitive that draws it: under `command`, the fixed places the shared screens fill (`slash`, `setup`, `stats`, `panel`); under `ui`, what the command draws itself (`cards.<name>`, `records.<name>` for `RecordsBrowser`, `responses.<name>` for `response_embed`, `errors.<name>` for an error, `buttons.<name>`, `announcement`, and `texts` only for what no primitive draws; the table in `docs/commands.md`). `description` names a block's body (an embed's, a list's, a card's) or a caption Discord shows (a slash command's, a button's Help line), `value` the text a field shows, and an error's text keeps `message`.
- Python code must NEVER hardcode user-facing strings. Always: the primitive that reads the block (`response_embed("<command-key>.ui.responses.<name>", locale)`), or `ml("<command-key>.<path>", locale)` for a command's copy and `ml("<namespace>.<key>", locale)` for shared copy.
- pt-br tone matches en-us exactly: same warmth, same emoji, same 1st person, same `**Keiko**` bolding, same `"• "` footer prefix.

## Where these rules do NOT apply: operator surfaces

Everything above governs what a Discord **user** sees. Two surfaces are read only by whoever runs the bot, and they are a taxonomy for on-call, not Keiko talking:

- the `/admin` commands, restricted to `ADMIN_GUILD_ID` (`app/commands/admin/analytics.py`, `app/commands/admin/digest.py`);
- the admin log channels: trace and journey messages, the ticket `/report` posts in the reports channel, and the labels around them (`app/logger.py`, `app/core/journey.py`, `team_ticket`, `set_status`, `QuestionModal` and `team_answer` in `app/commands/report/service.py`). The author's own copy of that ticket, sent by DM, is user-facing.

On those two surfaces only: English only, no `ml()` and no pt-br counterpart; no personality, no 1st person, no apology-plus-recovery shape; structural punctuation such as `—` and `·` is allowed, because the line is a record, not a sentence; and `• ` opens each item of a list in the body, which is how the weekly digest and every `/admin` report are already written. Keep every other habit — one leading emoji on a title, `"• "` on a footer, `**bold**` for names — so the messages still read as one product.

Everything else stays fully under the rules above, including anything a server member can see: an error a user triggers is user-facing even when an operator also reads it, and a notification is user-facing even when it was posted by a job.

The boundary is deliberately narrow and it lives here. Do not widen it by analogy — a new surface is user-facing unless it is one of the two listed. `docs/analytics.md` explains the reasoning behind the split.

## Strict behavior rules

Every rule below is about what a user sees; on the two operator surfaces named above, the English-only, no-personality, structural-punctuation exceptions apply instead.

- ALWAYS prefix titles with exactly one leading emoji + space; a setup screen's step subtitle alone carries its emoji after the text.
- ALWAYS draw a screen of the configuration form as a card, never an embed, in the setup screen standard (the title "Configurando", the command's description, a subtitle and its line only where the step declares one, the items, the footer with its step; the review titled "✅ Tudo certo?").
- ALWAYS write a value on its own line under its label, as a quote, on a step; on the review and the panel a value of one line sits beside its label (`<emoji> **Label:** value`) and a message text (a notice's, the welcome's, a birthday's) sits as its code block on the line below its bare label, with no colon.
- ALWAYS apologize at the start of error messages and provide a recovery hint, except the field refusal of an item the list already holds, which points at the item instead.
- ALWAYS use 3rd person ("Keiko {verbs}...") in slash command `description:` fields.
- ALWAYS use 1st person elsewhere.
- ALWAYS prefix footer text with `"• "`, except a posted live notice's status line (Footer prefix, above).
- ALWAYS bold `**Keiko**` and `**$command_name**` when referenced inline.
- ALWAYS backtick slash commands, written as their context entry (`${context.commands.<key>}`).
- ALWAYS provide both `en-us` and `pt-br` for new strings.
- ALWAYS name the feature in a state change by its own name in bold (`**$feature**`, "Ativei a funcionalidade **Bloqueio de Links**"), its slash command only in backticks (`` `/$command_name` ``), and call it a **funcionalidade** / **feature** in the activation, the disable, the history and the review ("Funcionalidade ativada com sucesso!", "Funcionalidade desativada com sucesso!", "feitas na funcionalidade **Bloqueio de Links**", "ativar a funcionalidade **Bloqueio de Links**"), the owner's calibration of round 5; the disable question keeps the owner's own words ("O comando **Twitch Lives** será desativado...") and the pause its "Comando pausado".
- ALWAYS reuse `commands.responses.{enabled,paused,unpaused,disabled}` for state changes: a pause and an unpause draw the panel again (its title says "(Pausado)" and its button **Despausar**) and send their message beside it on an ephemeral note that removes itself after `ViewConstants.ACTION_NOTICE_SECONDS`; do not invent new state-change copy. The one exception is the line `/setup`'s category page says once under its description when a feature was turned on or off ("✨ Ebaa, a funcionalidade **$feature** foi ativada com sucesso!", round 7).
- ALWAYS reuse generic button keys from `app/languages/buttons.yml` when an existing label fits.
- ALWAYS place the Cancel button last in a view outside the setup (own actions, then Back, then Cancel). A setup screen has no Cancel: Configurar on the intro, and a grey Voltar there when `/setup` opened it, Avançar and Voltar on a step, Pré-visualizar, Confirmar and Voltar on the review.
- ALWAYS use the choice layout (question, one line per option led by its emoji, closing invitation) when a step asks the user to pick between options; on a setup screen the question is the step's line and each option's sentence is its own `description`.
- ALWAYS keep a setup screen within its budgets: the command's description about 150 characters (two phone lines), a step's line about 100, an option's description at most 100.
- ALWAYS keep every field on the card unless the card asks for an optionals screen (`optionals_page`); there, put a field that can stay empty (not required, no default) on the optionals screen and every other field on the essentials; mark a required field with an asterisk only while it is empty.
- NEVER stack three or more lines that each start with an emoji, and NEVER lead a label with an emoji under a heading that carries one (the heading's emoji is the block's only one); NEVER draw a heading that repeats what the screen already says.
- ALWAYS give a thing one name on every screen: the item's step, its review, its panel, its own screen and its modal read the same words (the messages' screen is headed by the card's name for them, a list's item by its card's title and its number, "Notificação #1", never the list's plural).
- NEVER put a `- ` bullet in front of an emoji: the emoji is already the bullet.
- NEVER explain two or more options inside a single paragraph.
- NEVER stack multiple emojis adjacent.
- NEVER hardcode user-facing strings in Python.
- NEVER use `•` as an inline bullet in body copy.
- NEVER use em-dashes (`—`) or en-dashes (`–`) anywhere. They sound AI-like; rewrite with commas, periods, or two sentences.
- NEVER use `...` outside async/in-progress states (loading, syncing). It is reserved for "still working" UX cues.
- NEVER write a value Keiko fills as `{var}`: `$var`, or the token of its kind (`${answer...}`, `${context...}`); braces are for the templates an admin writes.
- NEVER use ALL CAPS, slang, memes, or sarcasm.
- NEVER open a command's description with "Ativar esta função faz com que eu" / "Enabling this feature allows me to": say what the command does, directly.
- NEVER tag a field "(opcional)" / "(optional)" on a card with an optionals screen; on a card with none, a field that can stay empty carries it after its label.
- NEVER draw the same emoji twice on one screen (a title, a heading, a label, a button, the option a select shows); a button repeated with its label counts once.
- NEVER put an emoji in front of a value on a step, the review or the panel, except where the emoji is the text the admin chose for that value (`value_texts`, the emoji of each role), nor on the labels of a block that repeats (a menu, a notice, a list item).
- NEVER drop the standard form footer (`` • Passo N de M | Use o comando `/reportar` para me contar um bug `` on a setup screen, the plain report line elsewhere): leave `footer` out of a step and the engine draws it from `app/forms/vocabulary.yml`; never write it out again, and never write `footer: null` without a reason.
- IF writing an error → red (`colour("danger")`) + apology + recovery hint + use `response_error_embed("<command-key>.ui.errors.<name>", locale)` (a shared one by its bare name); when the error ends a setup, the engine draws that same block as a red card.
- IF writing a success → reuse `commands.responses.*` keys.
- IF documenting the variables of an admin template for the user → use a `-` bullet list: `\n- ` `` `{var}` ``: {meaning}". Never `•` here.
- IF the message describes an async/in-progress state → trailing `...` is allowed and expected (e.g., `🔄 Syncing roles...`).
- IF a subtle dog pun fits naturally (especially pt-br "au au" wordplay like *aujuda*) → ship it sparingly.
- IF building a multi-design selection → header `"⬇️ Select one of the designs below:"`, footer `"⬆️ Scroll up to see all options"`. Do not hardcode the count.

## Output patterns

### Slash command description (in the command's `copy.yml`)
```yaml
slash:
  name:
    en-us: {kebab-name}
    pt-br: {nome-kebab}
  description:
    en-us: Keiko {verb}s {what} {how/why}
    pt-br: Keiko {verbo} {o quê} {como/por quê}
```

### Standard response embed (in the command's `copy.yml`)
```yaml
# open: response names -> a Response
responses:
  {response_name}:
    title:
      en-us: {EMOJI} {Title}!
      pt-br: {EMOJI} {Título}!
    description:
      en-us: {1st-person sentence, $value where the code fills one}
      pt-br: {frase em 1ª pessoa, $value onde o código preenche}
    footer: ${ref.support_footer}
```
Render: `response_embed("{command-key}.responses.{response_name}", locale, image=True, facts=command_facts(...))`. Leave `footer` out for the standard `/report` line, write `footer: null` for none, or a text (here the shared `support_footer` of `app/forms/vocabulary.yml`) for another.

### Error message (in the command's `copy.yml`, or `app/languages/errors.yml` when shared)
```yaml
# open: error names -> an ErrorBlock
errors:
  {error_name}:
    title:
      en-us: {Problem name in sentence case}
      pt-br: {Nome do problema}
    message:
      en-us: I'm sorry, but {what went wrong}. {How to recover}.
      pt-br: Sinto muito, mas {o que deu errado}. {Como resolver}.
```
Render: `response_error_embed("{command-key}.errors.{error_name}", locale)`, or `response_error_embed("{error_name}", locale)` for a shared one (auto-prefixes `🚨`); a form names it by the block, `error: {command-key}.errors.{error_name}`.
An error always writes both `title` and `message`: a missing one shows on screen as its own copy key (pinned by `tests/behavioral/regressions/test_language.py`).

### Success / state-change message
Reuse `commands.responses.{enabled|paused|unpaused|disabled}`. The activation that closes a setup (`enabled`) is drawn as a card, like every screen of the configuration form. What the questions after Confirmar did ends its sentence, said once, never a line per job ("Ativei a funcionalidade **Cargos Automáticos** em ..., a pedido de @bia! Os cargos foram sincronizados também! 🚀", `$jobs_done`); only a job that failed adds a line of its own, saying how to try again. Substitute `$feature` (in bold), `$command_name` (in backticks), `$user`, `$date` only (`$date` is a Discord timestamp, so each reader sees their own date and time). A pause and an unpause draw the panel again and send their embed beside it, removed after `ViewConstants.ACTION_NOTICE_SECONDS`.

### Modal step (YAML)
```yaml
- type: text
  key: {snake_key}
  title:
    en-us: {Short Title}
    pt-br: {Título Curto}
  description:
    en-us: {1-sentence hint with example}
    pt-br: {dica em pt-br}
  label:
    en-us: {Question}
    pt-br: {Pergunta}
  placeholder:
    en-us: {realistic example}
    pt-br: {exemplo}
  max_length: {<= 100}
```

### Form intro / outro (YAML)
The steps below sit under `steps:` of the command's `form.yml`.
```yaml
- type: intro
  key: form
  title:
    en-us: "{EMOJI} {Feature Name}"
    pt-br: "{EMOJI} {Nome em pt-br}"
  description:
    en-us: "{What the command does, one direct sentence, about 150 characters at most}!"
    pt-br: "{O que o comando faz, uma frase direta, até uns 150 caracteres}!"

# ... steps, a subtitle (`subtitle: true`, its title and one-line description) only
# on a step that is one group among several, and without footer: the engine draws
# the frame and the footer with the step ...

- type: review
  key: confirm
```
A direct description reads like the owner's: "Com XP e níveis ativado, todos os membros do servidor ganharão XP e níveis com suas interações, seja via chat ou em call!", or "Eu aviso no servidor sempre que seus youtubers favoritos postam um vídeo novo!" / "I let the server know whenever your favorite youtubers post a new video!". Never "Ativar esta função faz com que eu" / "Enabling this feature allows me to".
The intro draws the "Configurando" title over that description, the picture or GIF of the feature at work under it (its `media`), and **Configurar**, with a grey **Voltar** when `/setup` opened it; nothing else. The summary writes nothing else: the frame comes from the intro, the summary's "✅ Tudo certo?" title from `texts.setup_frame.review_title`, and the standard summary sentence (`fallbacks.review_description`) and the standard footer (`fallbacks.footer`, with the step before it) from `app/forms/vocabulary.yml`.
