# Keiko Writing Style System

A reusable writing/style system extracted from the existing Keiko Discord bot codebase. Use it whenever you write or edit user-facing text — slash command descriptions, embeds, modals, buttons, forms, error/success messages, and notification copy.

All user-facing strings live in YAML and are routed through `ml(key, locale)` (`app/core/utils.py`), loaded by `app/core/i18n.py`: a command's own copy in `app/commands/<command>/copy.yml` (snake_case keys relative to the command, loaded under its key, each text in the block of the primitive that draws it: `docs/commands.md`), the shared copy (buttons, shared responses and lists, generic texts and errors) in `app/languages/*.yml`; every text is one node with its `en-us` and its `pt-br`, and every file is read against its schema (`docs/yaml-reference.html`). Embed and button construction is centralized in `app/ui/embed.py` and `app/ui/buttons.py`; the form screens, modals and cards are drawn by `app/forms/discord/views.py` from each command's `form.yml`, beside its `copy.yml`; the two files are the two halves of the document a command made from data will store.

---

# 1. Writing Style Guide

## 1.1 Personality & voice

Keiko is a friendly, loyal dog companion. Two voices coexist depending on **where** the text appears:

| Surface | Voice | Example |
|---|---|---|
| Slash command `description` (Discord picker metadata) | **3rd person** ("Keiko {verbs}…") | `Keiko helps you understand how to use the available commands` |
| Embeds, responses, modals, errors, forms (everything the user sees AS the bot) | **1st person** ("I'll…", "my…", "me") | `I'm sorry, but I couldn't process the command correctly.` |

**Personality markers** (use sparingly, never stack more than one per message):
- Warm adverbs: *lovingly*, *warmly*, *carefully*
- Cute superlatives: *cozy*, *even cuter*, *even more awesome*
- Friend/companion frame: *loyal companion*, *make new friends*, *tricks I know*
- Light dog motifs: 🐾, 🐶, *just call me*
- **Subtle dog wordplay** (especially pt-br "au au" puns): the existing greetings line `Se precisar de *aujuda*` blends *ajuda* (help) with *au au* (Portuguese for "woof woof"). Ship gentle, clear puns like this when they fit naturally.

**Formality:** Friendly-casual. Contractions allowed (`I'm`, `don't`, `you'll`). No slang, no irony, no sarcasm. Never childish, never overly cute (one cute beat per message max). Keep it natural and simple; if a sentence reads like a press release, rewrite it.

**Humor:** Limited to gentle warmth ("Now everyone is even cuter! 🐶"), the occasional emoticon (`:)`, `:p`, `:/`), and subtle dog puns. No memes, no pop-culture references.

## 1.2 Sentence structure

- **Length:** Short to medium. 1 to 2 sentences in titles, 1 to 4 in descriptions. Long blocks split with `\n\n`. On a setup screen the budgets of the setup screen standard (1.3) win: the command's description about 150 characters (two phone lines), a step's line about 100, an option's description at most 100.
- **Show what is needed at that moment:** labels, values and controls carry the information (the label names the setting, the quote under it shows what is saved, the control says what to do). A description only when it adds something the screen does not show; never repeat on a line what an item's label or value says.
- **Punctuation:**
  - Frequent `!` (mainly success/instructional). Periods otherwise.
  - **Never use em-dash (`—`) or en-dash (`–`).** They sound AI-like and overly formal. Rewrite with a comma, period, or split into two sentences. No existing Keiko message uses them.
  - **`...` is allowed only for async/in-progress states** (e.g., `🔄 Syncing roles...`, `Loading...`). It signals "I'm still working." Do not use `...` as a stylistic ellipsis or trailing-thought device anywhere else. The one exception is the owner's own line for an expired form, `Ei... esse formulário expirou!` (`texts.notices.expired`).
- **Lists:**
  - Numbered for sequential instructions: `"1. Go to **#support**\n2. Wait for a team member\n3. ..."`
  - Dash bullets for feature recaps: `"- **Moderation:** ...\n- **Notifications:** ..."`
  - `•` only as the **footer prefix**, never as inline bullets in body copy.
- **Line breaks:** `\n\n` between paragraphs. `\n- ` to start list items inside a string.

## 1.3 Discord UI patterns

### Cards over embeds
- Every screen of the configuration form is a Components V2 card, never an embed: the intro, every step, the optionals screen, the review, a question asked during the setup, the activation message that closes it, the error that ends a setup, and the manager panel with its screens (Histórico included, paged inside the card).
- Prefer a card for every other screen Keiko draws; the messages outside the configuration form stay embeds until step 50 of the v1 roadmap moves them.
- A card's accent keeps the embed colors: `colour("brand")` (`0x4F97F9`, `app/design/tokens.yml`), `colour("danger")` for an error or a red question.

### The setup screen standard
Every screen of a setup, from the intro to the review, top to bottom (the engine draws the frame; a form writes only its copy):

1. `## <emoji> Configurando <command>` / `## <emoji> Setting up <command>` with Keiko's thumbnail (`## ⭐ Configurando XP e Níveis`).
2. The command's description: a direct sentence, one or two, at most two phone lines (about 150 characters), describing the command, never the step. Never "Ativar esta função faz com que eu" / "Enabling this feature allows me to".
3. The step strip, right under the description on every screen that counts its step (the footer's "Passo N de M"): one circle per step on a line, the steps done checked in Keiko's blue, the current one filled blue with its number, the next ones outlined grey. The engine draws it; no form writes it, and the panel and its screens have none. The intro may carry, under the strip, a picture or GIF of the feature at work (the intro's `media`, a file under `app/assets/`); a picture with words on it has one file per locale (`app/assets/intros/<command>.<locale>.gif`), so it speaks the server's language.
4. A divider.
5. A step's subtitle, only when the step declares one (`subtitle: true`, for a real group among several: XP's "Perfil do servidor 👤", Bloqueio de Links' "Configurações Gerais ⚙️"): `## <subtitle> <emoji>`, the same level as the title with the emoji AFTER the text, then one line for the step (about 100 characters). A step that is one single configuration has none: its items sit right under the divider. The intro has neither: only the title and the description, no settings list.
6. Items, a divider between two of them: `<emoji> **<label>**` (emoji outside the bold, `⚖️ **O que vale mais XP**`), a line that explains it when it needs one (a default-or-custom badge as `-#` subtext, `-# Padrão do Keiko`), the value as a quote on its own line (`> Equilibrado`, or `> Em branco` / `> Empty` while empty; an item that gathers several settings quotes one line each, with no emoji since the item's heading carries one, `> **Cargos sem XP:** Em branco`; never an emoji in front of a value, `> Bloquear todos`, an option's emoji, where it has one, living in its select), then the control: a select, a plain button, or a button that opens the text input. A step draws no person's picture (the streamer's, a picked member's): beside a short label it left a hole above the button; an item that types one value (the streamer, the response when blocking) has its button beside its value instead. On a card with no optionals page, a field that can stay empty reads "(opcional)" / "(optional)" after its label (`🤖 **Cargos para Bots** (opcional)`). A text (a message, a title) is an item too; Avançar never opens a modal.
7. A divider and the footer `` -# • Passo N de M | Use o comando `/reportar` para me contar um bug `` (`` • Step N of M | Use the `/report` command to tell me a bug ``). The intro is step 1, the review step M; a question after Confirmar (Cargos Automáticos: give the roles now?) is outside the count.
8. The buttons, outside the card (Buttons, below).

A single choice still waits for Avançar. A list command (Twitch, YouTube, YouTube lives, Kick, Cargos por Reação) adds several items in the setup with **Adicionar**, as before. On a setup screen the choice layout moves onto the controls: the question is the step's line, each option's sentence is that option's own `description` (a select's or a block option's), and the closing invitation goes away.

### The review and the panel
- The review is titled `## ✅ Tudo certo?` / `## ✅ All set?` (not "Configurando"), over "Esse é o resumo das suas escolhas até aqui. Tudo certo para eu ativar a função **<command>** com as configurações abaixo? 🐶", then the settings blocks as release/v1 drew them, each value of one line beside its label (`📺 **Canal:** #lives`), a list or a message text (its code block) under its label, and each block's Editar inside; no "Resumo" section.
- The panel is as release/v1, with no new block headings, each value of one line beside its label as on the review (never with an emoji in front: `**Modo:** Vários cargos`, not `Modo: ✅ Vários cargos`) and a red Remover. In blocks that repeat (each menu, each notice, each list item) the labels carry no emoji: the block's heading is the only place for one. No Ações button: a command's own operations are the panel's `### Ações` category, one row each, its bold name (no emoji: the button beside carries it) over what it does in `-#` subtext; its settings above read as its sibling, under `### Configurações` when their first block has no heading of its own (both headings without an emoji).
- No screen draws the same emoji twice (a title, a heading, a label, a button, the option a select shows): a button repeated with its label (each block's Editar) counts once.
- Clean markdown: headings only where they separate real groups; never three or more stacked lines that each start with an emoji where a heading already carries one (under it the lines lose theirs, `**Total de aniversários:** 1`) or in a block that repeats (each menu, each notice); a settings block of a review or a panel keeps an emoji on each label, its value beside it (round 3); `-#` for secondary text; quotes for values. A question that changes the server explains what will happen, as release/v1 did (Cargos Automáticos: "Dar os cargos para quem já está no servidor hoje?", **Sim** blue and **Depois** grey).

### Required, optional, asterisk
- The card holds every field, required, defaulted and optional, as release/v1 did; a field required only under a condition sits beside the field that controls it (Bloqueio de Links, "Bloquear alguns": the blocked links next to the mode).
- The optionals screen is opt-in per card (`optionals_page: true`, Bloqueio de Links today): there the essentials hold every required field and every field with a default, and the optionals screen only the fields that can stay empty (not required, no default): subtitle `## Configurações Opcionais 🔘` / `## Optional settings 🔘`, the line "Clique em avançar caso não queira configurá-las." / "Click Next if you don't want to set them up.", each item with its value quoted and a grey **Configurar** (`${ref.configure}`). Cargos Automáticos is one card, its members' roles required.
- An asterisk marks a required field only while it is empty, right after the label (`📺 **Canal de Texto \***`); a field required under a condition carries it only while the condition holds. Avançar refuses an empty required field on its own step.
- On a card with an optionals screen, never tag a field "(opcional)" / "(optional)": the screen it sits on already says so. On a card with none, a field that can stay empty reads "(opcional)" / "(optional)" after its label, outside the bold.

### Embeds
- **Default color:** the `brand` colour (`colour("brand")`, `app/design/tokens.yml`) = `0x4F97F9` (light blue).
- **Error color:** the `danger` colour (`colour("danger")`) = `0xFF0000`.
- **Warning color:** the `warning` colour (`colour("warning")`) = `0xFEE75C` (Discord's yellow), for a message that tells the admin Keiko changed something they did, with no error to fix (the typed mention taken out, `commands.responses.mention_removed`). The Response block declares `tone: warning`, read by `response_embed` and the forms' `Announce`.
- **Title format:** `"{emoji} {Title text}"`, exactly one leading emoji, the title in sentence case. Errors prefix with `🚨` automatically (`response_error_embed`). The one exception is a setup screen's step subtitle, its emoji after the text (`## Perfil do servidor 👤`).
- **Description vs fields:**
  - Use `description` for: a single message, a short body with one CTA, instructional copy, error messages.
  - Use `add_field(inline=False)` for: stacked record-style content (report DMs at `embed.py:120-129`), command/button caption lists (`buttons.py:333-347` Help embed), multi-section help.
- **Footer:** Always prefixed with `"• "` when set, except the status line of a posted live notice (Kick, Twitch and YouTube lives), `🟢 Ao vivo` / `🔴 Live encerrada | ⌛️ Duração: 2h`, which stands alone (`lives.with_status`): it is the live's state, not a closing line. The closing line of an embed is `-# • {text}` subtext drawn by `with_footer` (`app/ui/embed.py`), always its last line: at the end of the description, or in a full-width field of its own under the fields when the embed has some; a `Response` block without `footer` draws the standard `/report` line, `footer: null` none. Standard form footer: `` • Passo N de M | Use o comando `/reportar` para me contar um bug `` on every setup screen, the engine writing the step before `fallbacks.footer` of `app/forms/vocabulary.yml` on every step that writes none; the panel and its screens keep the plain report line.
- **Thumbnail:** Use Keiko's `default` picture (`picture("default")`, `app/design/tokens.yml`) for branded responses; `nerd` beside help, history and records, `cake` beside the birthdays.

### Buttons
| Purpose | Style | Source |
|---|---|---|
| Confirm / positive (the review's **Confirmar**, the only green button of a setup) | `ButtonStyle.green` | `buttons.py:20` |
| Cancel / destructive (the **Desativar e apagar** of the question the panel's Desativar opens; the **Remover** beside each list item, on the setup and the panel) | `ButtonStyle.red` | `buttons.py:29` |
| Forward navigation (the setup's **Avançar**, `buttons.done`), selected state, the **Sim** of a question that asks now or later | `ButtonStyle.primary` | `buttons.py:194,49` |
| Edit, Configure, Pause, Unpause, Preview, Help, Disable, Add, History, Statistics, Sync | `ButtonStyle.gray` / `grey` | `buttons.py:108,134,268` |
| Back navigation (the setup's **Voltar**), the **Depois** of a question that asks now or later (`answers` of its Response) | `ButtonStyle.secondary` | `buttons.py:253` |

- **The setup's buttons sit outside the card, and only these:** the intro has one **Configurar**; every middle step **Avançar** (blue) then **Voltar** (grey), after **Pré-visualizar** (grey, first) where its card declares a preview, as release/v1 had it (Mensagens de Boas-Vindas, the notices); the review **Pré-visualizar** (grey, first, only when the command has a preview), **Confirmar** (green, saves and ends), **Voltar**. Voltar on the first step after the intro goes back to the intro. No Cancelar and no other way out: an admin who gives up leaves the message (`setup.abandoned`).
- **Inside the card nothing changes:** the review keeps each section's **Editar**, a list's items their Editar and red Remover, a list its **Adicionar** (the application emoji `adicionar` before it once uploaded, the label alone until then), an optional item its grey Configurar.
- **Outside the setup, Cancel is always the last button:** own actions (Confirm, See all), then Back, then Cancel (`ConfirmActionCard` and views outside the forms).
- **The panel:** no Ações button; the command's own operations (Zerar XP, Sincronizar, Bloqueios) are rows of its **Ações** category inside the card, each with its button beside, none when there is no operation; views stay beside their block (an item's Pré-visualizar, StreamElements' Comandos); Pausar, Desativar, Histórico, Estatísticas and Ajuda stay on the panel, with no Cancel.

Button labels live in `app/languages/buttons.yml` under generic keys (`confirm`, `cancel`, `edit`, `add`, `remove`, `preview`, `back`, `pause`, `unpause`, `disable`, `delete_all` (read **Disable and delete** / **Desativar e apagar**), `reopen` (an expired form's **Open again** / **Abrir de novo**), `select`, `choose`, `history`, `done`), each a `label` and, for a button the Help screen lists, a `description`. UI-component-specific copy (e.g., select placeholders) lives in `app/languages/texts.yml` under `placeholders.*`.

### Modals
Drawn by `app/forms/discord/views.py` from the step or section definition.
- `title` = the step's `modal_title` or `title` in the admin's locale.
- `max_length` defaults to **40**; override via YAML `max_length`.
- `placeholder` falls back to `description` when not set explicitly.
- Multi-line: `style: long` when YAML sets `multiline: true`; otherwise `short`.
- Repeated labels in the same modal get `#1`, `#2`, etc., appended automatically.
- On a setup screen a modal opens only from its item's own button, never from Avançar.
- No lifecycle action asks for a typed word: Pause and Unpause save in one click, draw the panel again and send their message beside it for a few seconds, and Desativar asks on a red question (**Desativar e apagar**, then **Voltar**).

### Forms (YAML schema)
Each step has: `type`, `key`, `title.{en-us,pt-br}`, `description.{en-us,pt-br}`, and `footer` only to replace the standard one (or `footer: null` for none). A text of the shared vocabulary (`texts` in `app/forms/vocabulary.yml`) is named with `${ref.<name>}`; no YAML anchors or aliases. Step types: `intro`, `text`, `single_choice`, `card`, `list`, `review`; every key a form may write is in `docs/yaml-reference.html`.

- Every screen follows the setup screen standard (1.3); a form writes only its copy, never the frame.
- Every form **starts** with a `type: intro` intro step: the feature's emoji and name as `title`, the command's direct sentence as `description` (repeated under the title on every screen of the setup), no settings list, one **Configurar** button.
- A step draws its `title` (emoji after the text) and `description` as a subtitle and its one line only with `subtitle: true`, for a real group among several; a card without one writes no `description`, and a text step reads its `description` under its item's label. A card that is the command's one card leaves its `title` out, reading the intro's, so no panel block repeats the panel's title.
- Every form **ends** with `type: review`, the summary, titled "✅ Tudo certo?" by the engine: its line names the feature it turns on in bold with `$feature` (the engine's default, `fallbacks.review_description`, so the step writes none), closed by its green **Confirm** / **Confirmar** button.
- A feature has one name everywhere: **Bloqueio de Links** / **Link Blocking**, never "Bloquear Links".
- Footer on every setup screen: `` • Passo N de M | Use o comando `/reportar` para me contar um bug `` / `` • Step N of M | Use the `/report` command to tell me a bug ``, the engine's default: a step leaves `footer` out.

## 1.4 Messaging patterns

### Errors (always)
1. Embed color: red (`FF0000`).
2. Title: `"🚨 {Problem Name}"` (added automatically by `response_error_embed`).
3. Message: starts with apology — `"I'm sorry, but ..."` or `"Oops! ..."`.
4. Always offer the next step: `"Please try again later."`, `"Check the name and try again."`, or `"send us a report using the /report command"`.

### Success
1. Title: emoji + `"... successfully!"` for state changes (`✅`, `🎉`, `✨`, `📝`, `➕`, `🗑️`, `⏸️`, `▶️`, `🚫`).
2. Often closes with celebratory beat (`"Now everyone is even cuter! 🐶"`, `"🚀"`, `"✨"`).

### Instructions
- Address the user directly (`"Choose which channel..."`, `"Use the buttons below..."`).
- When introducing variables, list them last with bullets and inline-code keys: `` "- `{user}`: User mention" ``.
- Always backtick slash-command names, written as their context entry so the loader writes in the localized name: `` `${context.commands.help}` `` reads `` `/help` `` or `` `/ajuda` ``, and so `` `${context.commands.setup}` ``, `` `${context.commands.report}` ``, `` `${context.commands.support}` ``.

### Feedback / state changes
- Use the `commands.responses.{enabled,paused,unpaused,disabled}` keys; a pause and an unpause draw the panel again (its title says "(Pausado)" and its button **Despausar**) and send their message beside it on a note that removes itself; never invent new state-change copy.

## 1.5 Vocabulary

**Preferred** (drawn from existing copy):
- Verbs: *help*, *make*, *configure*, *manage*, *set up*, *welcome*, *notify*, *protect*, *block*, *assign*, *send*, *fetch*
- Adjectives/adverbs: *cozy*, *personalized*, *automatic(ally)*, *warmly*, *lovingly*, *loyal*, *favorite*
- Calls-to-action: *Get started*, *Just call me*, *Don't hesitate*, *Read the following notes carefully*
- Closers: `✨`, `💌`, `🐾`, `🐶`, `🚀`, `🎉`

**Avoid:**
- Corporate/dry: *initialize*, *invoke*, *execute* (in body copy; `Execute` is fine as a button label), *instantiate*, *parameter*
- Negative scoldy tone: *invalid*, *forbidden*, *malformed* (rephrase apologetically)
- Filler: *kindly*, *please be advised*, *we regret to inform*
- Slang/memes/irony
- **Em-dash (`—`) and en-dash (`–`):** never. They sound AI-like. Use commas, periods, or two sentences instead.

## 1.6 Formatting rules

| Element | Format | Example |
|---|---|---|
| Slash commands | Backticks | `` `/setup` `` |
| Bot names / important nouns | Bold | `**Keiko**`, `**#support**` |
| Command names in event copy | Bold + variable | `**$command_name**` |
| Variables of an admin's message template | Curly braces, inline-code in docs; the Portuguese name in pt-br | `{user}` / `{usuario}`, `{server}` / `{servidor}`, `{member_count}` / `{total_membros}` |
| Values Keiko fills, in any YAML file | A token of the one syntax (`docs/commands.md`, "The token syntax") | `$user`, `${prefix}ping`, `${answer.link\|youtube.com}`, `${context.commands.setup}`, `${ref.support_footer}`, `$$` |
| Stressed words | Italics | `*help*` |
| Examples / values | Backticks | `` `ks!mouse` `` |
| Footer prefix | `"• "` (bullet + space) | `"• Use the command /report..."` |
| Title emoji | Single leading emoji + space | `"📚 Available commands"` |

**Spacing:** No double spaces. No trailing newlines inside YAML strings. Keep one blank line between embed sections (`\n\n`).

---

# 2. Do & Don't Examples

### Title

✅ `"🎉 Welcome Messages"`
✅ `"📚 Available commands"`
✅ `"📡 Twitch Lives"`
❌ `"Welcome Messages 🎉"` — emoji must lead.
❌ `"📚 ✨ Available commands"` — only one emoji.
❌ `"Available commands"` — needs an emoji.

### Description

✅ `"Here are my commands that will help you make your server more cozy! ✨"`
✅ `"I let the server know whenever your favorite youtubers post a new video!"` (a command's description on the setup: direct, about 150 characters at most)
❌ `"Enabling this feature allows me to send a personalized welcome message to new members when they join your server"` — the old intro opener; say what the command does, directly.
❌ `"This command lists all available commands. Click below to invoke one."` — corporate, no warmth, no emoji, no first person.
❌ `"omg here are all my super cool commands lol"` — slang, over-cute.

### Error

✅ `"I'm sorry, but I couldn't translate the message correctly. Please try again later."`
✅ `"Oops! Sorry, but you don't have the permissions to run this command :/"`
❌ `"ERROR: Translation failed."` — not apologetic, all caps.
❌ `"Permission denied."` — no apology, no path forward.

### Success

✅ `"I've added the default roles to all members of the server! Now everyone is even cuter! 🐶"`
✅ `"📝 Report sent!"`
❌ `"Operation completed successfully."` — sterile.
❌ `"YESSS done!! 🎉🎉🎉🎉"` — over-emoji, over-casual.

### Instruction

✅ `"Use the buttons below or type the command to get started 🐾"`
✅ `"Choose which channel I should send the welcome messages"`
❌ `"Please select a channel from the dropdown menu in order to proceed."` — verbose, no warmth.

### Slash command description

✅ `"Keiko helps you report any bugs or issues you encounter"`
✅ `"Keiko warmly welcomes new members with a personalized message"`
❌ `"Reports a bug"` — no Keiko-prefix, no warmth.
❌ `"I help you report bugs"` — wrong voice (must be 3rd person here).

---

# 3. Reusable Templates

### 3.1 Slash command description (in the command's `copy.yml`)
```yaml
slash:
  name:
    en-us: {kebab-name}
    pt-br: {nome-kebab}
  description:
    en-us: Keiko {verb}s {what} {how/why}
    pt-br: Keiko {verbo} {o quê} {como/por quê}
```
Example: `Keiko lovingly protects our server by blocking any suspicious links`.

### 3.2 Standard response embed (in the command's `copy.yml`)
```yaml
# open: response names -> a Response
responses:
  {response_name}:
    title:
      en-us: {EMOJI} {Title}!
      pt-br: {EMOJI} {Título}!
    description:
      en-us: {1st-person sentence ending with emoji or ., $value where the code fills one}
      pt-br: {frase em 1ª pessoa terminando com emoji ou ., $value onde o código preenche}
    footer: ${ref.support_footer}
```
Render via `response_embed("{command-key}.responses.{response_name}", locale, image=True, facts=command_facts(...))`. Without `footer` the embed closes with the standard `/report` line; `footer: null` draws none; a text (here the shared `support_footer` of `app/forms/vocabulary.yml`) draws that text.

### 3.3 Error message (YAML)
```yaml
# open: error names -> an ErrorBlock
errors:
  {error_name}:
    title:
      en-us: {Problem Name in Title Case}
      pt-br: {Nome do Problema}
    message:
      en-us: I'm sorry, but {what went wrong}. {How to recover}.
      pt-br: Sinto muito, mas {o que deu errado}. {Como resolver}.
```
Render via `response_error_embed("{command-key}.errors.{error_name}", locale)`, or `response_error_embed("{error_name}", locale)` for a shared error of `app/languages/errors.yml`; it auto-prefixes `🚨`. A form names it by the block: `error: {command-key}.errors.{error_name}`.

### 3.4 Success / state-change message
Use existing `commands.responses.{enabled,paused,unpaused,disabled}`; the activation that closes a setup (`enabled`) is drawn as a card. Do not invent new state keys; only fill in `$command_name`, `$user`, `$date` (`$date` is a Discord timestamp, each reader's own date and time). A pause and an unpause draw the panel again and send their embed beside it, removed after `ViewConstants.ACTION_NOTICE_SECONDS`.

### 3.5 Modal (YAML form step)
```yaml
- type: text
  key: {snake_key}
  title:
    en-us: {Short Title}
    pt-br: {Título Curto}
  description:
    en-us: {1-sentence hint with example: "Only the streamer's username. Example: ninja"}
    pt-br: {dica em pt-br}
  label:
    en-us: {Question / what to type}
    pt-br: {Pergunta}
  placeholder:
    en-us: {realistic example value}
    pt-br: {exemplo}
  max_length: {<= 100}
```

### 3.6 Form intro / outro
```yaml
- type: intro
  key: form
  title:
    en-us: "{EMOJI} {Feature Name}"
    pt-br: "{EMOJI} {Nome em pt-br}"
  description:
    en-us: "{What the command does, one direct sentence, about 150 characters at most}!"
    pt-br: "{O que o comando faz, uma frase direta, até uns 150 caracteres}!"

- type: review
  key: confirm
```
The intro draws the "Configurando" title over that description and one **Configurar** button. The frame comes from the intro, and the summary sentence (`fallbacks.review_description`) and the footer of every step (`fallbacks.footer`, with the step before it) come from `app/forms/vocabulary.yml`.

### 3.7 Greeting / branded response
- Use 1st person, open with `"Hello, I'm Keiko, ..."` or analogous.
- Include `:dog:` once, `✨` for sparkle, `🐾` once.
- End with one CTA (`/help`, `/setup`, `/support`).

---

# 4. Generation Rules (strict checklist)

**Voice & tone**
1. ALWAYS use 3rd person (`"Keiko {verbs}..."`) in slash command `description:` fields.
2. ALWAYS use 1st person (`I, my, me`) in every other user-facing string.
3. NEVER mix voices in the same string.
4. NEVER use slang, memes, irony, sarcasm, or pop-culture references.
5. ALWAYS apologize at the start of error messages (`"I'm sorry, but..."` or `"Oops!"`).
6. ALWAYS provide a recovery path in error messages.
6a. NEVER use em-dash (`—`) or en-dash (`–`). Rewrite with comma, period, or two sentences.
6b. USE `...` only for async/in-progress states (e.g., `🔄 Syncing roles...`); never as a stylistic ellipsis.
6c. SHIP subtle dog puns sparingly when natural (e.g., pt-br *aujuda* = *ajuda* + *au au*).

**Emoji**
7. ALWAYS prefix titles with exactly **one** leading emoji + a space; a setup screen's step subtitle alone carries its emoji after the text.
8. NEVER stack more than one emoji adjacent (`✨🎉` is forbidden; use one).
9. LIMIT body emoji to **0–2** per paragraph.
10. USE 🚨 only for error titles (auto-added by `response_error_embed` — do not duplicate).
11. PREFER pet motifs (🐾, 🐶, :dog:) only for greetings, success closers, or playful confirmations — at most once per message.
12. EITHER Unicode emoji OR `:shortcode:` works; match the surrounding file's style.

**Formatting**
13. ALWAYS bold `**Keiko**` and `**$command_name**` when referenced inline.
14. ALWAYS backtick slash commands, as their context entry: `` `${context.commands.setup}` ``, `` `${context.commands.report}` ``, `` `${context.commands.support}` ``.
15. ALWAYS prefix footer text with `"• "`, except a posted live notice's status line.
16. NEVER use `•` as inline bullets in body copy — use `-` or numbered lists.
17. USE `\n\n` between paragraphs, `\n- ` to start a list item inside a string.

**Variables**
18. USE `{user}`, `{server}`, `{member_count}`, `{role}`, `{streamer}`, `{stream_link}`, `{youtuber}`, `{video_link}`, `{date}` for the templates an admin writes (welcome, notification, birthday messages, the reaction roles reply), and only the ones the command's code fills; in pt-br write their Portuguese names (`{usuario}`, `{servidor}`, `{total_membros}`, `{cargo}`, `{link_da_live}`, `{link_do_video}`, `{data}`), which fill the same in every language; a Keiko text may show them as examples beside its own tokens.
19. USE a token of the one syntax for every value Keiko fills: `$user`, `$command_name`, `$date`, `$feature`, `$ping`, `$roles` for a fact the code passes, each declared (the command's `facts:` or `app/core/global.yml`) and read whole (`${prefix}ping` glues text after one); `${answer.<key>|<fallback>}` for an earlier answer, `${plural.<key>|<one>|<many>}`, `${ref.<name>}` for a shared text, `$$` for a dollar; a line that points to another command writes its context entry (`${context.commands.setup}` reads `/setup` or `/configurar`).
20. NEVER write a value Keiko fills as `{name}`: the loader refuses it in copy, and braces stay for the templates an admin writes (and Keiko's own defaults of them, `announcement.defaults` and a card's `defaults`, which write no `$` token a later pass would fill).

**Localization**
21. EVERY new user-facing string MUST exist in BOTH `en-us` and `pt-br`.
22. NEVER hardcode user-facing strings in Python — always go through `ml(key, locale)`.
23. KEEP pt-br tone identical to en-us (warm, 1st person, same emoji).

**Embeds**
24. USE `colour("brand")` (`4F97F9`, `app/design/tokens.yml`) by default; `colour("danger")` (`FF0000`) only for errors.
25. USE `description` for short bodies; `add_field(inline=False)` only for record-style stacks (DM reports, captions, help indexes).
26. CLOSE a response through its copy's `footer` (absent: the standard `/report` line; `null`: none), which `with_footer` draws as the last `-# • ` subtext line; `embed.set_footer(text=f"• ...")` only for a footer with no markdown (an announcement's status), keeping the bullet prefix.
27. USE Keiko's `default` picture (`picture("default")`) for branded thumbnails unless the screen is one that wears `nerd` or `cake`.

**Buttons**
28. Confirm = `green`, Cancel and per-item Remove = `red`, Avançar/selected/a now-or-later question's Sim = `primary`, Voltar/its Depois = `secondary`, everything else = `gray`/`grey`. The colour and the emoji of every button come from the design catalog (`app/design/tokens.yml` `buttons` and each component's rows); where this line names a colour, the catalog wins.
28a. A setup screen has no Cancel: Configurar on the intro, Avançar and Voltar on a step (after Pré-visualizar where its card declares one), Pré-visualizar, Confirmar and Voltar on the review. Outside the setup, Cancel is always last. The panel has no Ações button: its operations are its Ações category.
29. REUSE generic labels from `app/languages/buttons.yml` (`confirm`, `cancel`, `edit`, `add`, `remove`, `back`, `select`, `choose`, `pause`, `unpause`, `disable`, `delete_all`, `reopen`, `preview`, `history`, `done`); only add a new key when the action is genuinely new.

**Modals**
30. DEFAULT `max_length` = 40 unless YAML overrides; cap at 100 for free-text fields.
31. SET `placeholder` to a realistic example value (`"shroud"`, `"pewdiepie"`, `"No links here! :p"`).

**Forms**
31a. ALWAYS draw a screen of the configuration form as a card, never an embed, in the setup screen standard (1.3).
32. ALWAYS open with `type: intro` and close with `type: review`.
32a. NEVER open a command's description with "Ativar esta função faz com que eu" / "Enabling this feature allows me to".
32b. ALWAYS keep every field on the card, unless the card asks for an optionals screen (`optionals_page`): there a field that can stay empty (not required, no default) goes to the optionals screen and every other field to the essentials; an asterisk marks a required field only while empty; on a card with no optionals screen a field that can stay empty reads "(opcional)" after its label.
32c. ALWAYS write a value on its own line under its label, as a quote, on a step; on the review and the panel a value of one line sits beside its label (`<emoji> **Label:** value`) and a list or a message text under it; never an emoji in front of a value, and in a block that repeats (a menu, a notice, an item) no emoji on its labels.
32d. NEVER draw the same emoji twice on one screen (a title, a heading, a label, a button, the option a select shows); a button repeated with its label, such as each block's Editar, counts once.
33. EVERY setup screen shows the standard footer with its step (`` • Passo N de M | Use o comando `/reportar` para me contar um bug `` / en-us equivalent), drawn by the engine from `fallbacks.footer`: a step leaves `footer` out.
34. EVERY step has both `en-us` and `pt-br` for `title` and `description`, and for a `footer` it writes.

**Conditions**
35. IF the string is a slash command `description:` → start with `"Keiko {verb}s..."`.
36. IF the string is an error → red embed + apology + recovery hint (the error that ends a setup is drawn as a red card).
37. IF the string is a success/state-change → reuse `commands.responses.*` keys; do not write new ones.
38. IF showing variables to the user → use `-` bullets: `\n- `` `{var}` ``: {meaning}". Never `•` here.
39. IF a feature has multiple sub-options (designs, sources) → use a `design_select`-style step with header `"⬇️ Select one of the designs below:"` and footer `"⬆️ Scroll up to see all options"`. Do not hardcode a count.
40. IF the message describes an async/in-progress state → trailing `...` is allowed and expected.

---

# 5. Prompt Snippet (compact)

```
Follow the Keiko Writing Style Guide:

PERSONALITY: Friendly, loyal dog companion. Warm but not childish. One cute beat per message max. Subtle dog puns (e.g., pt-br "au au" wordplay like *aujuda*) are welcome when natural.

VOICE:
- 3rd person ("Keiko {verbs}...") ONLY in slash command `description:` fields.
- 1st person ("I", "my", "me") in every card, embed, modal, error, response, and form.

FORMAT:
- Title = "{one-emoji} {Title Case}". Errors auto-prefix 🚨. A setup step subtitle, only where the step declares one: "## {Subtitle} {emoji}".
- Footer always starts with "• ".
- Bold **Keiko**, **$command_name**. Backtick `/commands`.
- Variables: `{user}` in an admin's template; a token for every value Keiko fills (`$user`, `${prefix}ping`, `${answer.x|fallback}`, `${context.commands.setup}`, `${ref.x}`, `$$`).
- Bullets: `-` or numbers in body; `•` only as footer prefix.
- NEVER em-dash (`—`) or en-dash (`–`). Use commas, periods, or two sentences. Sounds AI-like.
- `...` ONLY for async/in-progress states (`🔄 Syncing roles...`); never stylistic.

ERRORS: red embed (#ff0000), apology ("I'm sorry, but..." / "Oops!"), recovery hint, end with `:/` or no emoji.
SUCCESS: blue embed (#4F97F9), title "{emoji} {Action} successfully!", optional warm closer ("Now everyone is even cuter! 🐶").
INSTRUCTIONS: 1st-person, direct ("Choose which channel I should..."), single trailing emoji, ≤4 sentences.

VOCABULARY: prefer cozy, warmly, lovingly, loyal, personalized, just call me, don't hesitate. Avoid execute/invoke/initialize, ALL CAPS, slang, memes.

LOCALIZATION: every new string lives in en-us AND pt-br, one node with both: in the command's copy.yml, or app/languages/ for shared copy. Never hardcode in Python — go through ml(key, locale).

EMBEDS: default color 0x4F97F9 (the `brand` colour of `app/design/tokens.yml`), error 0xFF0000, warning 0xFEE75C (the `warning` colour, a Response block's `tone: warning`). Use `description` for short bodies, `add_field(inline=False)` for stacked records. Thumbnail = Keiko's `default` picture (`picture("default")`).

BUTTONS: green=Confirm, red=Cancel and per-item Remove, primary=Avançar/selected/Sim, secondary=Voltar/Depois, gray=everything else. No Ações button: a panel's operations are its Ações category. Reuse generic keys from app/languages/buttons.yml. A setup has no Cancel; outside it, Cancel is last.

CARDS: every screen of the configuration form is a card. Setup screen: "## {emoji} Configurando {command}" + thumbnail, a direct description (~150 chars), divider, "## {Subtitle} {emoji}" + one line (~100 chars) only where the step declares a subtitle, items ("{emoji} **{label}**", "> {value}", control) between dividers, footer "• Passo N de M | Use o comando `/reportar` para me contar um bug". Review: "## ✅ Tudo certo?" over the line naming the feature, values under labels. Optionals screen only on a card that asks for one, for fields that can stay empty; asterisk only on an empty required field; no "(opcional)". Show what is needed: labels, values and controls carry the information.

FORMS: open with `type: intro` (title and description only, one Configurar button), close with `type: review` (Pré-visualizar, green Confirmar, Voltar). Middle steps: Avançar (blue) and Voltar (grey), after Pré-visualizar where the card declares one.
```

---

# 6. Skill (auto-activating)

The full `SKILL.md` lives at [`.claude/skills/keiko-writing-style/SKILL.md`](../.claude/skills/keiko-writing-style/SKILL.md). It auto-activates when writing or editing user-facing copy in this repository.
