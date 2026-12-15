---
name: keiko-writing-style
description: Use when writing or editing user-facing text for the Keiko Discord bot, including slash command descriptions, embeds, modals, buttons, forms, error messages, success messages, greetings, notification copy, welcome messages, or any UI text rendered to Discord users. Applies to the shared YAML language files under app/languages/, each command's copy.yml and form.yml under app/commands/<command>/, the forms' shared vocabulary app/forms/vocabulary.yml, and any embed/modal/view construction in app/ui/. Enforces Keiko's friendly-loyal-dog companion tone, voice rules (3rd person for slash command descs, 1st person everywhere else), formatting (single leading emoji on titles, "• " footer prefix, backticked slash commands, bold **Keiko**), localization (every string in both en-us and pt-br), and Discord UI conventions (Components V2 cards over embeds, the setup screen standard every configuration screen follows, button words and order, modal patterns, form structure); every colour, picture and button look comes from the design catalog.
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
- **Clean screen, short text: take out before you add.** Before adding a line, remove what is not essential: a status emoji on every line, a command in a code block beside every name, the report line repeated on each of several cards (a screen's one standard footer stays). Each repeats what the screen already says, and together they bury the line the admin came for.
- **Explaining well beats being short when the screen asks for a decision.** A question that changes the server (Cargos Automáticos: give the roles now?) explains what will happen, with the counts and the roles: there a longer text beats a terse one.
- **Clean, elegant markdown** (a card's text is markdown): a heading only where it separates real groups, never a section that repeats what the screen already says; never three or more stacked lines that each start with an emoji where a heading already carries one (the heading's emoji is the block's only one: the eye reads a column of icons, not content, so under it the lines lose theirs, `**Total de aniversários:** 1`) or in a block that repeats (each menu, each notice); a settings block of a review or a panel that appears once keeps an emoji on each label, its value beside it (The panel, below); `-#` for secondary text; quotes for values.
- Use contractions (`I'm`, `don't`, `you'll`).
- Frequent `!` for instructional/success copy. Periods otherwise.
- **Never use em-dash (`—`) or en-dash (`–`).** They sound AI-like and overly formal. Rewrite with a comma, period, or split into two sentences. No existing Keiko message uses them; new ones must not either.
- **`...` (three dots) is allowed only for async/in-progress states** (e.g., `🔄 Syncing roles...`, `Loading...`), and there it is expected. It signals "I'm still working." Do not use `...` as a stylistic ellipsis or trailing-thought device anywhere else. The one exception is the maintainer's own line for an expired form, `Ei... esse formulário expirou!` / `Hey... this form expired!` (`texts.notices.expired`).
- Errors begin with apology: `I'm sorry, but ...` or `Oops! ...`. Always include a recovery hint (`Please try again later`, `Check the name and try again`, or `send us a report using the /report command`). The one exception is an item the list already holds, told as a field refusal (`refusal: field`, a plain line under the screen, where the value was entered): it says how to go on, with no apology: on the card that adds one, to pick another in the card's own field ("Esse membro já está na lista! Escolha outro em **Membro**. 🐶"), and on a save that lost a race, where the item sits ("Esse item já está na lista! Para mudar alguma coisa nele, clique em **Editar** ao lado dele. 🐶").
- Success titles end with `... successfully!` or `... sent!`. Optional warm closer (`Now everyone is even cuter! 🐶`).
- Instructions address the user directly (`Choose which channel I should ...`).
- Keep it natural and simple. Avoid corporate or formal phrasing; if a sentence reads like a press release, rewrite it.
- **Explanatory clarity is Keiko's superpower.** Prefer explicit descriptive phrasing over compact labels: `Todos os links desse site` / `Só esse link específico` beats `Site inteiro` / `Link exato`. Whenever a configuration choice could be ambiguous, add a concrete backticked example showing the difference (`youtube.com` vs `youtube.com/watch?v=abc123`).
- **A mode's or an option's label carries its nuance, and its description explains it in first person.** The label says what the choice does (`🔗 Bloquear alguns` / `⛔ Bloquear todos`); its `description` says, as Keiko, what happens and what is left ("Eu apago todos os links, mas você ainda pode liberar alguns sites e links depois."), so the admin never guesses what a bare term means.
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
   without rereading. **The emoji IS the bullet: never put a `- ` bullet in front of an
   emoji, here or anywhere (`- 🚫 ...`).** A `- ` bullet is only for options whose label
   carries no emoji. Never explain an option outside its line.
3. **A short closing invitation** pointing at the buttons, with one cute beat:
   `Qual você prefere? É só escolher nos botões abaixo! 🐶`.

Keep each line to one sentence. If an option needs a caveat, it belongs in that option's
line, not in a trailing paragraph. Give the option a `style:` (`success` / `danger`) when one
choice is the permissive one and the other the strict one: the options step paints its
button from it (a select option has no button).

This three-part prose stays for a screen outside the setup that explains options its
buttons name only by label. **On a setup screen the three parts move onto the controls.**
The question is the step's one line (the setup screen standard, below); each option's
sentence is that option's own `description`, read under its label in the select (on a card
every pick is a select; at most 100 characters, Discord's limit for a select option); and
the closing invitation goes away, because the control sits right under the item.

**Block options.** A single choice step whose options each declare a `description` draws
every option as its own block, the label in bold over its description, with a **Choose** /
**Escolher** button that reads **Chosen** / **Escolhido** on the current choice
(`buttons.chosen`). There the title is the question and the blocks are the option lines:
write each `description` as that option's one sentence, and add no option lines or closing
invitation to the section's `screen.description`. Bloqueio de Links' "Qual o alcance da
regra?" is the model:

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

A yes or no on a card is a select of **Sim** / **Não** (**Yes** / **No**), each option's
sentence under its label when the answer needs one (Cargos Automáticos' **Acumular cargos
por tempo**); two buttons Sim / Não belong only to a question Keiko asks (Buttons, below).

When the same step means different things depending on an earlier answer, do not write one
sentence covering both cases: give it `overrides:` that replace its `description` (see
`docs/form-configuration.md`), so each case reads as if it were the only one. The same
holds for copy: a text that changes with the state is the block's default plus
`overrides` on the facts that pick it (`docs/commands.md`, "Overrides and facts"), never
a second key the code chooses by name.

Pinned by `test_mode_picker_explains_each_mode_in_its_own_line`
(`tests/behavioral/scenarios/test_block_links_flow.py`, the mode options) and by the
golden transcripts: an options step that names its own labels in prose, or that puts a
bullet in front of an emoji, fails the suite.

**Visual rhythm, generally:** any description longer than about three lines gets structure.
One idea per line, blank line between blocks, bullets for anything enumerable. A dense block
of text is a bug, not a style choice.

## Discord UI rules

The look of a button and of a screen comes from the design catalog in `app/design/`
(`tokens.yml`, `components/<id>.yml`, `flows.yml`, and `styles.yml` for which field style
fits which data): every colour, picture, button style and emoji, row, divider and text
role. Read `docs/design-system.md`, "Foundations", and each component's file
`docs/design-system/components/<id>.md` (both generated by `make docs`) before you change a
setup or panel screen: what each component draws, when to use it, and the `type` and keys
that pick it. A screen is built by picking components, starting from the `new_screen` flow; a look changes in the catalog, never in code.
This skill keeps the words and where they sit; where a line below names a look, the
catalog wins.

### Cards over embeds
- Every screen of the configuration form is a Components V2 card (a container), never an embed: the intro, every step, the optionals screen, the review, a question asked during the setup, the activation message that closes it, the error that ends a setup, and the manager panel with its screens (Histórico included, its pages inside the card). A picker opened from a card is a card too.
- Prefer a card for every other screen Keiko draws. The messages outside the configuration form (responses, errors, notices) stay embeds for now; a new screen may already be a card.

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
3. **The step strip**, on every screen that counts its step, drawn by the engine (the
   `setup_frame` component); no form writes it.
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
   - `<emoji> **<label>**`, the emoji outside the bold (`⚖️ **O que vale mais XP**`), with
     the marks of a required or optional field (Required, optional, asterisk, below);
   - a line that explains the item, when it needs one, right under its label (a
     text step's line); a default-or-custom badge as `-#` subtext under the label
     (`-# Padrão do Keiko`), never beside it. The variables a message accepts never
     sit on the step: they read where the admin types, on the messages' own screen
     (its description) and under the field's label in the modal (its `description`);
   - messages Keiko posts at random (the notices', the welcome's) are the `messages`
     component: a select **Padrão do Keiko** / **Personalizado** (and **Nenhuma** when the
     message may be skipped, `offers_none`, read "Nenhuma" on the review and the panel);
     **Personalizado** adds **Editar mensagens**, the messages' own screen, read título,
     mensagens, rodapé in that order. A single message (Cargos por Reação's message to the member, `max: 1`) is a typed text like any other: quoted under its label, never in a code block, the same select, and **Editar** under it opening its modal at once;
   - the value as a quote on its own line, `> Equilibrado`, or `> Em branco` / `> Empty`
     (`texts.empty_value`) while empty, never with an emoji in front, here, on the review
     or on the panel (`> Bloquear todos`, `**Modo:** Vários cargos`, not
     `Modo: ✅ Vários cargos`), except where the emoji is the text the admin chose for
     that value (`value_texts`, the emoji of each role). An option's emoji, where it has
     one, lives in its select; a select's options wear an emoji only for a flag or a step
     drawn around them (`docs/design-system.md`, "Field and screen catalog"). An item that
     gathers several settings quotes one line for each, with no emoji, since the item's
     heading carries one (`> **Cargos sem XP:** Em branco`);
   - a value a lookup found with a picture (the streamer, the youtuber) is the
     `looked_up_picture` component: beside its picture, the label, the value, the
     account's link and "-# Confira pela foto se é este mesmo" / "-# Check the picture to
     make sure it's the right one" (`texts.check_picture`), always that line, never the
     account's bio;
   - the control: a select, a plain button, or a button that opens the text input. A text (a message, a title) is an item like any other, its value quoted and its button opening the modal; Avançar never opens a modal.
7. A divider and the footer, `` -# • Passo N de M | Use o comando `/reportar` para me contar um bug ``
   (`` • Step N of M | Use the `/report` command to tell me a bug ``). The intro is step 1 and
   the review step M; a question asked after Confirmar (Cargos Automáticos: give the roles
   now?) is outside the count.
8. The buttons, outside the card (Buttons, below).

A single choice still waits for Avançar: picking an option never moves to the next screen
on its own. A list command (Lives da Twitch, Vídeos do YouTube, Lives do YouTube, Lives da Kick, Cargos por Reação) adds
several items in the setup with the list's **Adicionar**.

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
-# • Passo 2 de 4 | Use o comando `/reportar` para me contar um bug
[Avançar] [Voltar]
```

### The review (the last step)
- The title is `## ✅ Tudo certo?` / `## ✅ All set?` (`texts.setup_frame.review_title`), not
  "Configurando", then the line "Esse é o resumo das suas escolhas até aqui. Tudo certo
  para eu ativar a funcionalidade **<command>** com as configurações abaixo? 🐶" / "Here's a
  summary of your choices so far. All set for me to turn on **<command>** with the settings
  below? 🐶" (`fallbacks.review_description`, `$feature`).
- Then the settings blocks, each value of one line beside its label (`📺 **Canal:** #lives`),
  a list under its `**Label:**`, several messages (their code block) under the bare label
  with no colon; a line the admin typed in a modal of one input (the streamer, the
  response when blocking links, the welcome's title and footer) and one message read
  quoted under the bare label, as the step draws them (`💬 **Minha resposta ao
  bloquear**` over `> Nada de links por aqui! :p`); each block's **Editar** inside; no
  "Resumo" section. The lines a review reads from a lookup ("💡 Comandos carregados", "✨
  Alguns deles", "🦴 Versão do Keiko") are a block of their own.

### The panel
- No new block headings (a heading only where it separates real groups); the blocks read
  as the review draws them, a list's items each with its **Remover**. In blocks that
  repeat (each menu, each notice, each list item) the labels carry no emoji: the block's
  heading is the only place for one. That rule is for repeated blocks only: a block of settings that
  appears once (the birthday review's Configurações, Bloqueio de Links' Configurações
  Gerais and Exceções, the server settings of `/setup`) keeps an emoji on each label, under
  a heading or a setup subtitle alike (`### Configurações Gerais` over `🚦 **Modo de
  bloqueio:** Bloquear todos`), because there the eye finds a setting by its emoji.
- No Ações button. A command with operations of its own draws, inside the panel, the
  category `### Ações` (`texts.panel_actions.title`): one row per operation, its bold
  name, no emoji, over what it does in `-#` subtext, its button beside it
  (`**Sincronizar cargos**` / `-# Dou os cargos para membros e os cargos para bots a quem
  já está no servidor.`), from `command.panel.actions.<aside>` of the command's copy. The
  settings above then read `### Configurações` (`texts.panel_actions.settings`) when their
  first block has no heading of its own, both headings without an emoji.
- No screen draws the same emoji twice (a title, a heading, a label, a button, the
  option a select shows); a button repeated with its label, such as each block's Editar,
  counts once. A panel button drops the emoji the panel's title wears (the ▶️ of
  Vídeos do YouTube on a paused panel's Despausar), and page turns carry no arrow.
- An edit the panel opens is titled for what it edits, by the name the panel gives it (`## 🎉 Canal`, `## 📡 Notificação #1`), over "Editando pelo painel de **<command>**." (`texts.setup_frame.editing`), never "Configurando".
- A `## ` heading never breaks inside a hyphenated word (the engine joins the hyphen to
  the next word: "Boas-Vindas" wraps whole).

### Required, optional, asterisk
- The card holds every field, required, defaulted and optional alike. A field required
  only under a condition sits right beside the field that controls it (Bloqueio de Links,
  mode "Bloquear alguns": the blocked links next to the mode).
- **The optionals screen is opt-in per card** (`optionals_page: true`). There the
  essentials screen holds every required field and every field with a default, and the
  optionals screen only the fields that can stay empty: not required and with no default,
  under the subtitle `## Configurações Opcionais 🔘` / `## Optional Settings 🔘` and the
  line "Clique em **Avançar** caso não queira configurá-las." / "Click **Next** if you
  don't want to set them up.", each item with its value quoted and a **Configurar** /
  **Configure** (`${ref.configure}`).
- An asterisk marks a required field only while it is empty, right after the label
  (`📺 **Canal** \*`, the backslash keeping it literal in Discord's markdown); it
  goes away once the field holds a value, and a field required under a condition carries it
  only while that condition holds, on either kind of card. Avançar refuses an empty
  required field on its own step.
- On a card with an optionals screen, never tag a field "(opcional)" / "(optional)": the screen it sits on already says so. On a card with none, a field that can stay empty reads "(opcional)" / "(optional)" after its label (`texts.setup_frame.optional_mark`), and so does its line on the review, outside the bold (`🤖 **Cargos para bots** (opcional): @Bots`); the panel never tags one.
- **Which one to use.** A setup marks what can stay empty in one of two ways, never both:
  an optionals screen when the card has several fields that can stay empty and they
  would bury the essentials (Bloqueio de Links: exceptions, websites); or "(opcional)"
  after the label when the card is short and only a field or two can stay empty, the
  default, with no YAML (Cargos Automáticos: its bots' roles and its roles by time).

### Embeds (`app/ui/embed.py`)
- Colour, by its name in the catalog: `brand` by default; `danger` for an error, whose
  title `response_error_embed()` auto-prefixes with `🚨` (do not add another); `warning`
  for a message that tells the admin Keiko changed something they did, with no error to
  fix (the typed mention taken out of a text, `commands.responses.mention_removed`). The
  Response block declares `tone: warning`; `response_embed` and the forms' `Announce` read
  it. A card's Pré-visualizar that waits for an answer (the custom banner's picture, the
  streamer) answers its error block on the warning card
  (`response_error_card(warning=True)`). Never paint an error or a success yellow.
- Title format: `"{ONE_EMOJI} {Title Case}"`. Exactly one leading emoji and a space. The
  one exception is a setup screen's step subtitle, its emoji after the text (`## Perfil do
  servidor 👤`). An error's and a warning's title is in sentence case, in both locales,
  only a feature's or a platform's name keeping its capitals (`Imagem personalizada
  obrigatória`, `Cargos Automáticos desativados`), and so is a field's label (`Mensagem de
  notificação`, `Cargos para membros`).
- Use `description` for short bodies. Use `add_field(name=..., value=..., inline=False)` for stacked record-style content (DM reports, button caption lists, help indexes).
- Closing line: the report line renders as `-# • {text}` subtext, always the last line of the embed, through `app.ui.embed.with_footer`: at the end of the description, or in a full-width field of its own under the fields when the embed has some. A `Response` block decides it: no `footer` draws the standard `/report` line, `footer: null` none, a text that text. An embed's own footer renders no markdown (the backticks of `/report` would show), so a domain footer uses `embed.set_footer(text=f"• {text}")` only when it carries no markdown. The `"• "` prefix is mandatory either way.
- A message that carries the **Reportar o problema** or **Suporte** button names neither command again, in its text or its footer: the renderer drops its closing line (`said_by_buttons`, from the `actions:` its copy names) and its text points at the button ("Tente de novo mais tarde, ou me conte o que aconteceu no botão abaixo! 💌"); a message without those buttons keeps the standard footer.
- A card's footer (a setup screen, the panel and its screens, a picker opened from a card)
  comes from the step's `footer:`, the standard one when the step writes none: the step's
  counter before the report line on a setup screen, the plain report line on the panel and
  its screens. Pinned by the golden transcripts (`tests/behavioral/golden/`).
- Thumbnail, by its name in the catalog: `default` for branded responses; `nerd` beside
  help, history, records and the permission report of /setup, `cake` beside the birthdays.

### Buttons (`app/ui/buttons.py`)

A button's colour and emoji are its component's row in the design catalog
(`docs/design-system.md`, "Foundations", and `docs/design-system/components/<id>.md`); the
rules below give its words, where it sits and the order.

- Reuse generic labels from `app/languages/buttons.yml` (`confirm`, `cancel`, `edit`, `add`, `remove`, `back`, `select`, `choose`, `pause`, `unpause`, `disable`, `delete_all` (read **Disable and delete** / **Desativar e apagar**), `reopen` (the **Open again** / **Abrir de novo** of an expired form), `preview`, `history`, `done`), each a `ButtonCopy` with its `label` and, for a button the Help screen lists, its `description`. Only add a new key when the action is genuinely new.
- A question that asks now or later answers **Sim** / **Depois** (`answers` of its
  Response: Cargos Automáticos' "Dar os cargos para quem já está no servidor hoje?"); a
  yes or no the panel asks (Sincronizar cargos?) answers **Sim** / **Não**. The page turns
  read **Anterior** / **Próxima** (`buttons.previous_page` / `next_page`).
- **The setup's buttons sit outside the card, and there are only these:** the intro's
  **Configurar** / **Configure**, with **Voltar** when `/setup` opened it; on every middle
  step **Pré-visualizar** / **Preview** first when its card declares a preview, then
  **Avançar** / **Next** (`buttons.done`) and **Voltar** / **Back**; on the review
  **Pré-visualizar** when the command has a preview, **Confirmar** / **Confirm** (saves
  and ends) and **Voltar**. Voltar on the first step after the intro goes back to the
  intro. **A setup has no Cancelar and no other way out**: an admin who gives up leaves
  the message behind (`setup.abandoned`).
- **The buttons inside the card stay with their item**: the review keeps each section's
  **Editar** / **Edit** beside it, a list's items keep their Editar and their Remover,
  a list keeps its **Adicionar** beside its title, an optional item its Configurar.
- **Outside the setup, Cancel is ALWAYS the last button in the view.** Order: the view's own actions first (Confirm, See all, the options), then Back, then Cancel. A question asked on
  a card (`ConfirmActionCard`) and a view outside the forms keep that order (a view of its
  own appends Cancel last by hand).
- **The panel** has no Ações button and no Cancel. Its operations (Zerar XP, Sincronizar,
  Bloqueios) are rows of its **Ações** category (The panel, above); a view of the settings
  stays beside the block it shows (an item's Pré-visualizar, StreamElements' Comandos),
  except the welcome's Pré-visualizar, the first button of the panel's row; Pausar,
  Desativar, Histórico, Estatísticas and Ajuda stay on the panel, and its **Desativar**
  asks first (**Desativar e apagar**, **Pausar** while it is on, then **Voltar**). Pinned
  by the golden transcripts.

### Modals (`app/forms/discord/views.py`)
- Default `max_length` = 40. Cap at 100 for free-text fields.
- `placeholder` falls back to `description` if not set; otherwise use a realistic example (`"shroud"`, `"pewdiepie"`, `"No links here! :p"`).
- `multiline: true` in YAML → `discord.TextStyle.long`. Otherwise `short`.
- Repeated labels in the same modal auto-append `#1`, `#2`, etc.
- On a setup screen a modal opens only from its item's own button (the item shows the typed text as its quoted value), never from Avançar.

### Forms (`app/commands/*/form.yml`, `app/forms/vocabulary.yml`)
- Every screen follows the setup screen standard above; a form writes only its copy, never the frame.
- Open with `type: intro` (intro): the feature's emoji and name as its `title` and the command's direct sentence as its `description` (the description every screen of the setup repeats under the title). The intro lists no settings.
- Close with `type: review`, whose title and line the engine writes (The review, above), so the summary writes no description of its own. StreamElements is the one summary that keeps its own description, in the same shape: it explains the prefix with the chosen streamer (`${answer.streamer}`), which says more than the generic sentence.
- A feature has one name everywhere an admin reads it, the one `/configurar` lists it by (`setup.label` in its `copy.yml`, the "Configurando" title, the greeting, the `funcionalidade` option), with the `/setup` emoji: **Bloqueio de Links** / **Link Blocking**, never "Bloquear Links".
- The engine writes the step before `fallbacks.footer` of `app/forms/vocabulary.yml`, so a step leaves `footer` out and never writes it out again. Only a step that must show no footer writes `footer: null`.
- A step with `subtitle: true` draws its `title` (its emoji after the text) and its `description` as the subtitle and the line; a card without one writes no `description`, and a text step without one reads its `description` under its item's label. Its `title` still names its blocks on the review and the panel and its pickers; a card that is the command's one card leaves it out and reads the intro's, so no block heading repeats the panel's title.
- A text the shared vocabulary holds (`texts` in `app/forms/vocabulary.yml`: "Channel", "Choose channel", "Title"...) is named with `${ref.<name>}`, never written again; a text three fields would write goes there first, in both locales.
- No YAML anchors or aliases (`&name`, `*name`) in a `copy.yml` or a `form.yml`: a command must be able to live as a database document, and the two files are already its two halves.
- Step types: `intro`, `text`, `single_choice`, `card`, `list`, `review` (every key a form may write is in `docs/yaml-reference.html`).
- `items.item` names one item in English for the log channels (`Link`, `Streamer`); it is the one form key with no pt-br, read only by the operator surfaces.

## Formatting rules

- Slash commands → backticks around their context entry, never the name typed in: `` `${context.commands.setup}` `` (reads `/setup` or `/configurar`), `` `${context.commands.report}` ``, `` `${context.commands.clear_messages}` `` (`/moderation clear`), a parent group `` `${context.groups.moderations}` ``.
- Bot name and emphasized nouns → bold, whenever referenced inline: `**Keiko**`, `**#support**`, `**$command_name**`.
- Stressed words → italics: `*help*`.
- Examples / values → backticks: `` `ks!mouse` ``.
- Variables of a template an admin writes (welcome / notification / birthday messages, the reaction roles reply, the block links answer) → curly braces, and only those: `{user}`, `{server}`, `{member_count}`, `{role}`, `{streamer}`, `{stream_link}`, `{youtuber}`, `{video_link}`, `{date}`. Each answers to its Portuguese name too, in every language (`ADMIN_ALIASES` in `app/core/tokens.py`: `{usuario}`, `{servidor}`, `{total_membros}`, `{cargo}`, `{link_da_live}`, `{link_do_video}`, `{data}`; `{streamer}` and `{youtuber}` are the same in both), so a message saved with either keeps working: pt-br copy shows and documents the Portuguese names, en-us the English ones. Keiko's own defaults of those templates and the lines that explain them name only the variables the command's code fills (`tests/test_admin_templates.py`).
- Every value Keiko fills, in any YAML file → a token of the one syntax (`docs/commands.md`, "The token syntax"):
  - a fact the code passes → `$name` (`$user`, `$command_name`, `$date`, `$feature`), declared in the `facts:` of the command's `copy.yml` or in `app/core/global.yml` (a shared file and a form read only global ones). The name is read whole, so text glued after it needs braces: `` `${prefix}ping` ``, never `$prefixping`;
  - an earlier form answer → `${answer.<key>|<fallback>}`, with the fallback whenever the text can show before the answer exists, and `:<format>` when the value needs one (`${answer.link:host|youtube.com}`); one or many → `${plural.<key>|<one>|<many>}`;
  - a slash command or a parent group → `${context.commands.<key>}` or `${context.groups.<group>}`, written in as its localized name (`/setup`, `/configurar`); on a form screen, the other values Keiko knows (`${context.prefix}`, `${context.server_name}`, `${context.command}`);
  - a text of the shared vocabulary → `${ref.<name>}`; a literal dollar → `$$` (a `$` before a space or a digit, `R$ 5`, is already text).
  The loader and the form compiler refuse an undeclared name, an answer no earlier step (or the step itself) gives, an unknown format, an unclosed `${` and the old spellings (`{context:...}`, `{answer:...}`, `{plural:...}`, `{ref: name}`), naming the closest name; `fill` refuses a line that names a given value in braces.
- Braces are the admin's, `$` is Keiko's: never write a value Keiko fills as `{name}`, and never a `$` token in a default of an admin's template that a later pass would fill (the load-time `${context...}` and `${ref...}` are written in when the file loads; nothing else is filled in it). A Keiko text may show an admin variable as an example beside its own tokens, as a step does when it lists the variables a message accepts (`` `{user}`: the new member's mention `` above a line naming `` `${context.commands.setup}` ``): to Keiko's reader the braces are plain text.
- Who a notice or a birthday post pings is the card's **📣 Mencionar** / **📣 Mention**, never the text: the inputs of those messages declare `normalize: {name: without_group_mentions}`, which takes a typed @everyone, @here or role mention out on save (a member's stays) and sends `commands.responses.mention_removed` ("📣 Tirei a menção do texto!" / "📣 I removed the mention from the text!") as an embed that removes itself, like the pause's. The Mention section comes before the messages on the card and starts on @everyone in every command.
- What a person types in a modal is shown exactly as typed on every screen, Keiko's tokens, their old spellings and any other brace included; only the variables that field's code fills (`{user}` in a welcome message, `{streamer}` in a Twitch message, never `{streamer}` in a birthday message) are filled, each value once, on its previews and in the message the feature sends (`tests/behavioral/contracts/test_a_typed_answer_fills_only_its_own_variables.py`).
- `/setup` reads like the setup cards (the `setup_dashboard` component): a category row is
  `<emoji> **<name>**` over one `-#` line with how many of its features are on ("2 de 4
  ativas", "Nenhuma ativa") and what it does, beside its **Abrir**; a feature row is
  `<emoji> **<name>**` over `-# <state> · <what it does>`, the state a word ("Ativa",
  "Pausada", "Ativada agora"; none while not set up), never a second emoji on the name's
  line, with no subtitle over the features, the page counted in the footer ("• Página 1
  de 2 | Use o comando..."); the server settings put each setting's line under its name
  and its value quoted under that, with its flag in front (`> 🇧🇷 Português`).
- Footer prefix: `"• "` (bullet + space). Never use `•` as an inline bullet in body copy. The one exception is the status line of a posted live notice (Kick, Twitch and YouTube lives): `🟢 Ao vivo` / `🔴 Live encerrada | ⌛️ Duração: 2h` stands alone, with no `"• "` (`lives.with_status`, `app/core/lives.py`), since it is the live's state, not a closing line; the video notice has no footer.
- Lists: `\n- ` for unordered, `\n1. ` / `\n2. ` for sequential. `\n\n` between paragraphs.
- Several message texts (notification and welcome messages, Keiko's or the admin's) read inside one code block of `• ` lines, through the `code_block` format, on cards, summaries and panels; one message reads quoted, as any typed text (The setup screen standard, item 6). Lists of names and links (streamers, websites, birthdays) stay `- ` bullets.
- 0 to 2 emoji per paragraph besides a title's one.

## Vocabulary

**Prefer:** *help, make, configure, manage, set up, welcome, notify, protect, block, give, send, fetch, cozy, personalized, automatic(ally), warmly, lovingly, loyal, favorite, get started, just call me, don't hesitate*.

**Avoid:** *execute, invoke, initialize, instantiate, parameter, invalid, forbidden, malformed, kindly, please be advised*. Avoid ALL CAPS, slang, memes, ironic phrasing, em-dashes (`—`), and en-dashes (`–`).

### One word for one thing

The owner's naturalness round (2026-12-03) settled these pairs. New copy uses the first word, in sentences and labels alike, unless the row says otherwise.

| The thing | pt-br | en-us | Not |
| --- | --- | --- | --- |
| Handing a role to a member | dar (`dou`, `não consigo dar esse cargo`) | give | atribuir / assign |
| Picking from a menu or a list | Escolher (`Escolha um comando`) | Pick, Choose | Selecionar / Select (the design gallery's header keeps its fixed English line) |
| Pinging someone, in a sentence | marcar (`Quais cargos eu marco?`) | mention | mencionar in a sentence; the label **📣 Mencionar** / **📣 Mention** stays |
| The channels, roles and sites Keiko never blocks | permitidos | allowed | liberados / exempt (the check's verdict on one link keeps liberado / bloqueado) |
| What Keiko does for a server | funcionalidade | feature | função |
| A role given after time in the server | cargo por tempo | role by time | time role |
| The server's clock | fuso horário | time zone (label **Time zone**) | Timezone |
| A live broadcast | live | stream | live as a noun in English (`is live` and `go live` stay) |
| An account's name on a platform | nick | username | nick in English |
| Asking to retry | tente de novo | try again | tente novamente |
| Swapping a value in a settings menu | trocar (`Trocar idioma`) | change | alterar |

## Localization

- Every new user-facing string MUST exist in BOTH locales, as one node with its `en-us` and its `pt-br`: a command's own string in its folder's `copy.yml` (`app/commands/<command>/`, snake_case keys relative to the command; the /setup row under the fixed `command.setup.label`, `command.setup.description`, `command.stats.title`, `command.stats.delivered.one`, `command.stats.delivered.other`; a feature has no slash command of its own), a shared one in `app/languages/<namespace>.yml`. The loader refuses a text missing a locale, and a file its schema refuses.
- A string goes in the block of the primitive that draws it: under `command`, the fixed places the shared screens fill (`slash`, `setup`, `stats`, `panel`); under `ui`, what the command draws itself (`cards.<name>`, `records.<name>` for `RecordsBrowser`, `responses.<name>` for `response_embed`, `errors.<name>` for an error, `buttons.<name>`, `announcement`, and `texts` only for what no primitive draws; the table in `docs/commands.md`). `description` names a block's body (an embed's, a list's, a card's) or a caption Discord shows (a slash command's, a button's Help line), `value` the text a field shows, and an error's text keeps `message`.
- Python code must NEVER hardcode user-facing strings. Always: the primitive that reads the block (`response_embed("<command-key>.ui.responses.<name>", locale)`), or `ml("<command-key>.<path>", locale)` for a command's copy and `ml("<namespace>.<key>", locale)` for shared copy.
- pt-br tone matches en-us exactly: same warmth, same emoji, same 1st person, same `**Keiko**` bolding, same `"• "` footer prefix.

## Where these rules do NOT apply: operator surfaces

Everything above governs what a Discord **user** sees. Two surfaces are read only by whoever runs the bot, and they are a taxonomy for on-call, not Keiko talking:

- `/admin`, its two menus (Log Inspection, User Inspect) and every screen they open, restricted to `ADMIN_GUILD_ID` (`app/commands/admin/`);
- the admin log channels: the log cards, the journey, the ticket `/report` posts in the reports channel, and the labels around them (`app/logger.py`, `app/core/journey.py`, `app/core/log_cards.py`, the files card's lines in `app/core/logs_archive.py`, the `run_line` of `app/analytics/catalog.yml`, the names in each command's `jobs` and each list's `items.item` in its `form.yml`, `team_ticket`, `set_status`, `QuestionModal` and `team_answer` in `app/commands/report/service.py`). The author's own copy of that ticket, sent by DM, is user-facing.

On those two surfaces only: English only, no `ml()` and no pt-br counterpart; no personality, no 1st person, no apology-plus-recovery shape. No middle dot `·` anywhere: facts are separated by a line break or a short sentence (`tests/test_structure.py`, `test_no_operator_text_has_a_middle_dot`); `—` stays allowed, and only the weekly digest writes it (its title and its rows); `–` is never written. A list in the body is one item per line; `• ` stays only in footers and in the weekly digest's lists. Keep every other habit (one leading emoji on a title, `"• "` on a footer, `**bold**` for names), so the messages still read as one product.

The cards of both surfaces read the same way:

- each item is a bold title with one emoji, one or two muted lines under it (`-# `) and at most one button beside it;
- a card with sections writes each heading as `##`;
- a problem is a `> ⚠️` quote, shown only when something is wrong;
- times are UTC, said once in the header (`-# Times in UTC`).

A card in a log channel never writes a server's name. A server is its ID in code style, on the line that names who acted (`By @x in \`<id>\``, `Added by @x in \`<id>\``, `Owner @x in \`<id>\``, `In \`<id>\`, \`<id>\` and \`<id>\``), and its Inspect button opens it for the operator alone. Names appear only on the screens that inspect a server: the `/admin` screens and a server's Today and Since the start.

Everything else stays fully under the rules above, including anything a server member can see: an error a user triggers is user-facing even when an operator also reads it, and a notification is user-facing even when it was posted by a job.

The boundary is deliberately narrow and it lives here. Do not widen it by analogy: a new surface is user-facing unless it is one of the two listed. `docs/analytics.md` explains the reasoning behind the split.

## Strict behavior rules

Every rule below is about what a user sees; on the two operator surfaces named above, the English-only, no-personality exceptions of that section apply instead. Every rule of the sections above is as strict; these are the ones said only here.

- ALWAYS name the feature in a state change by its own name in bold (`**$feature**`, "Ativei a funcionalidade **Bloqueio de Links**"), where to change it only as `` `${context.commands.setup}` `` in backticks, and call it a **funcionalidade** / **feature** in the activation, the disable, the history and the review ("Funcionalidade ativada com sucesso!", "Funcionalidade desativada com sucesso!", "feitas na funcionalidade **Bloqueio de Links**", "ativar a funcionalidade **Bloqueio de Links**"), never "comando" there, because the admin turned on a feature, not a slash command; the disable question keeps its own wording ("O comando **Lives da Twitch** será desativado...") and the pause its "Comando pausado".
- ALWAYS reuse `commands.responses.{enabled,paused,unpaused,disabled}` for state changes: a pause and an unpause draw the panel again (its title says "(Pausado)" and its button **Despausar**) and send their message beside it on an ephemeral note that removes itself after `ViewConstants.ACTION_NOTICE_SECONDS`; do not invent new state-change copy. The one exception is the line `/setup`'s category page says once under its description when a feature was turned on or off ("✨ Ebaa, a funcionalidade **$feature** foi ativada com sucesso!").
- ALWAYS give a thing one name on every screen: the item's step, its review, its panel, its own screen and its modal read the same words (the messages' screen is headed by the card's name for them, a list's item by its card's title and its number, "Notificação #1", never the list's plural).
- NEVER stack multiple emojis adjacent.
- IF documenting the variables of an admin template for the user → use a `-` bullet list: `\n- ` `` `{var}` ``: {meaning}". Never `•` here.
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
Render: `response_error_embed("{command-key}.errors.{error_name}", locale)`, or `response_error_embed("{error_name}", locale)` for a shared one (`danger`, auto-prefixes `🚨`); a form names it by the block, `error: {command-key}.errors.{error_name}`, and when the error ends a setup the engine draws that same block as a card.
An error always writes both `title` and `message`: a missing one shows on screen as its own copy key (pinned by `tests/behavioral/regressions/test_language.py`).

### Success / state-change message
A success reuses `commands.responses.*` (Strict behavior rules). The activation that closes a setup (`enabled`) is drawn as a card. What the questions after Confirmar did ends its sentence, said once, never a line per job ("Ativei a funcionalidade **Cargos Automáticos** em ..., a pedido de @bia! Os cargos foram sincronizados também! 🚀", `$jobs_done`); only a job that failed adds a line of its own, saying how to try again. Substitute `$feature` (in bold), `$command_name` (in backticks), `$user`, `$date` only (`$date` is a Discord timestamp, so each reader sees their own date and time).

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
A direct description reads: "Eu aviso no servidor sempre que seus youtubers favoritos postam um vídeo novo!" / "I let the server know whenever your favorite youtubers post a new video!". Everything else on these two screens (the titles, the intro's `media` and buttons, the review's sentence, every footer) comes from the engine and `app/forms/vocabulary.yml`.
