# Keiko UI design system

The pieces every Discord screen Keiko draws is made of, and the flows that join them.
For each one: the rule, when to use it, the options it offers, the YAML key or the
helper that draws it, and a short example. Read it before you change a setup screen,
a panel, a question or a notice Keiko posts.

What this page is not: the words on the screen follow
`.claude/skills/keiko-writing-style/SKILL.md` (voice, tone, punctuation, the token
syntax, the choice layout), and how the engine works inside is
`docs/form-configuration.md`. This page names a key and points there; it never repeats a
copy rule. Where the two disagree with the code, the golden transcripts under
`tests/behavioral/golden/` are what a screen really draws.

Where the rules come from: the owner's decisions of step 52, rounds 1 to 5, then his
later rulings; the latest one wins. A ruling the code does not draw yet is marked
**Not drawn yet** where it applies and listed again at the end.

## Contents

1. Foundations
2. The setup frame
3. Field kinds
4. Required and optional
5. The review
6. The panel
7. Dialogs
8. After Confirmar
9. Panel action questions
10. Warnings, errors and refusals
11. Emoji
12. Naming
13. Posted live notices
14. A looked-up account's picture
15. Answering every click
16. Performance
17. Field and screen catalog: what each style is for
18. How to add a new command screen
19. Open questions and rulings not drawn yet

## 1. Foundations

**Cards, not embeds.** Every screen of a setup and of a panel is a Components V2 card
(a `discord.ui.Container` in a `LayoutView`): the intro, every step, the optionals page,
the review, a question during a setup, the activation, the error that ends a setup, the
panel and every screen it opens. Embeds stay only for short notices beside a screen (a
pause, a warning on its own message) and for what Keiko posts in a server channel.

| Piece | Markdown | Where it is used |
|---|---|---|
| Title, subtitle | `## ` | the frame's title, a step's subtitle, the review's title, a question |
| Message title | `### ` | a card that tells something outside a setup and a panel (10.1) |
| Block heading | `### ` | a panel or review block (`### Notificação #1`, `### Ações`) |
| Label | `**Label**` | every setting, emoji outside the bold |
| Value | `> value` | under its label on a step |
| Secondary text | `-# text` | the footer, a badge, an operation's line, "Confira pela foto" |
| Divider | `discord.ui.Separator` | between items, before the footer |

**Colours** (`Style` in `app/constants.py`, the card's accent):

| Colour | Constant | Use |
|---|---|---|
| Keiko blue `4F97F9` | `Style.BACKGROUND_COLOR` | every card by default (`card_frame()`) |
| Red `ff0000` | `Style.RED_COLOR` | an error, a red question (Desativar, Remover) |
| Yellow `FEE75C` | `Style.WARNING_COLOR` | a warning: Keiko kept or changed something, nothing to fix |
| Grey `5C5F68` | `Style.MUTED_COLOR` | the step strip's next steps |

**Keiko's picture** beside a title: the intro's `thumbnail`, one of `default`, `nerd`,
`cake` (`KeikoIcons.BY_NAME`); birthdays use `cake`.

**Helpers** (`app/ui/embed.py`): `card_frame`, `card_header` (title, intro and picture),
`card_row` (a block with its button or picture beside it, a divider above), `card_footer`
(a divider and the `-#` line), `message_card`, `response_card`, `response_error_card`.
Every screen of a form is drawn by `app/forms/discord/views.py` through them.

**Limits** the compiler and the tests hold: forty components a card
(`CV2_MAX_COMPONENTS` in `form_yaml.py`), five components a modal
(`DiscordLimits.MODAL_INPUTS`), 100 characters a select option
(`DiscordLimits.SELECT_OPTION_TEXT`), 25 options a select.

## 2. The setup frame

Every screen of a setup, from the intro to the review, sits in one frame the engine
stamps (`Form.stamped`, `in_frame` in `app/forms/form/actions/action.py`). A form never
draws the frame; it writes its intro and the engine reads everything from there.

```text
## 🎂 Configurando Lembretes de Aniversário                 [Keiko]
Eu comemoro o aniversário de cada membro no dia, com uma mensagem no canal que você escolher!
(✓)━━━━━━━(2)───────(3)                          the step strip, a picture
──────────
📺 **Canal \***
> Em branco
[ Escolher canal                v ]
──────────
-# • Passo 2 de 3 | Use o comando `/reportar` para me contar um bug
[Avançar] [Voltar]
```

### 2.1 Title

- **Rule.** `## <emoji> Configurando <feature>`, Keiko's picture beside it. The name is
  the feature's one name, the emoji its `/setup` emoji.
- **Use it for.** Every setup screen. An edit the panel opens is titled for what it
  edits instead (`## 📡 Notificação #1`, `## 🎉 Canal`).
- **Options.** The intro's `title` (emoji and name), its `thumbnail`, and its
  `app_emoji`: the name of an application emoji (a platform logo) that replaces the
  title's emoji once it is uploaded.
- **Produced by.** `setup_frame` in `actions/action.py`, `texts.setup_frame.title`
  (`Configurando $feature`), `texts.setup_frame.editing` for a panel edit
  ("Editando pelo painel de **$feature**."). A `## ` heading never breaks inside a
  hyphenated word (`whole_words` in `app/ui/embed.py`).
- **Example.**
  ```yaml
  - type: intro
    key: form
    title:
      en-us: 📡 Twitch Lives
      pt-br: 📡 Twitch Lives
    app_emoji: twitch
  ```

### 2.2 Description

- **Rule.** What the command does, a direct sentence, at most about 150 characters (two
  phone lines). It heads every screen of the setup, so it describes the command, never
  the step.
- **Use it for.** The intro's `description`; the panel reads `panel.description` of the
  intro (what the feature is doing), else the same text.
- **Produced by.** `IntroStep.description`, `IntroStep.panel.description`; the budget is
  pinned by `test_the_frame_and_each_step_line_keep_to_their_budget`
  (`tests/behavioral/contracts/test_every_setup_screen_is_the_standard_card.py`).
- **Example.** "Eu aviso no servidor sempre que seus streamers favoritos entram ao vivo
  na Twitch!"

### 2.3 Step strip

- **Rule.** Right under the description of every counted screen: one circle per step,
  done steps checked in blue, the current one filled blue with its number, the next ones
  outlined grey. The panel and its screens have none.
- **Use it for.** Nothing to declare: every screen whose footer counts its step draws it.
- **Produced by.** `strip_png(number, count)` and `strip_name` in `app/ui/step_strip.py`
  (PIL, Poppins Bold from `app/assets/fonts/`), sized by `ViewConstants.STEP_STRIP_SIZE`
  and `STEP_STRIP_SCALE`, attached as `step-<N>-of-<M>.png`.

### 2.4 Intro GIF

- **Rule.** The intro shows, under the description and the strip, a GIF of the feature
  at work in a chat, one file per locale. It shows on the intro only; Voltar from the
  first step draws it again.
- **Use it for.** Every intro. Today every form declares one.
- **Options.** `media` is a file under `app/assets/`, or the base name its locale files
  share: `intros/birthdays.gif` stands for `intros/birthdays.pt-br.gif` and
  `intros/birthdays.en-us.gif`; a locale with no file reads the Portuguese one
  (`FormConstants.MEDIA_FALLBACK_LOCALE`). The compiler refuses a name with no file.
- **Produced by.** `IntroStep.media`, `IntroStep.media_path(locale)`,
  `views.framed_pictures`. The GIFs are drawn offline; their generators stay out of the
  repo (code-style rule 9).
- **Example.** `media: intros/roles.gif`

### 2.5 Step subtitle (opt-in)

- **Rule.** A step draws `## <title> <emoji>` (emoji after the text) and one line of at
  most about 100 characters only when it declares one. A step that is one single
  configuration has none: its items sit right under the divider.
- **Use it for.** A card that is one group among several (Bloqueio de Links'
  "Configurações Gerais ⚙️"); the optionals page draws its own
  (`texts.setup_frame.optionals_title`, "Configurações Opcionais 🔘").
- **Produced by.** `subtitle: true` on a `card` or a `text` step, its `title`, `emoji`
  and `description`; `heading(title, emoji)` in `actions/action.py`. A card without it
  writes no `description`.
- **Example.**
  ```yaml
  - type: card
    key: link_settings
    title: {en-us: General Settings, pt-br: Configurações Gerais}
    description: {en-us: Choose how I treat links in your server., pt-br: Escolha como eu trato os links do seu servidor.}
    emoji: ⚙️
    subtitle: true
  ```

### 2.6 Footer counter

- **Rule.** A divider, then `-# • Passo N de M | Use o comando /reportar para me contar
  um bug`. The intro is step 1, the review step M. A question asked after Confirmar is
  outside the count. The panel and its screens keep the plain report line.
- **Options.** Leave `footer` out of a step to get the standard line; `footer: null`
  draws none (and counts no step).
- **Produced by.** `texts.setup_frame.step`, `counted_footer`, `fallbacks.footer` of
  `app/forms/vocabulary.yml`; M is `walked_steps`, N `step_of` (`app/forms/form/form.py`).

### 2.7 Buttons outside the card

- **Rule.** Only these, in this order, and never a Cancelar: an admin who gives up
  leaves the message behind (`setup.abandoned`).

| Screen | Buttons |
|---|---|
| Intro | **Configurar** blue (`buttons.configure`), plus a grey **Voltar** when `/setup` opened it |
| Middle step | grey **Pré-visualizar** first when the card declares `preview`, blue **Avançar** (`buttons.done`), grey **Voltar** (`buttons.back`) |
| Review | grey **Pré-visualizar** first when the review declares `preview: true`, green **Confirmar** (`buttons.confirm`), grey **Voltar** |
| Panel edit that saves | green **Confirmar** in place of Avançar (`Context.done_saves`) |

- **Produced by.** `setup_buttons(place, locale, *, back, preview)` and
  `card_buttons(context, previewed, back)` in `actions/action.py`. The buttons inside the
  card (an item's Editar, a list's Adicionar and Remover) stay with their item.
- Pinned by `test_the_buttons_below_a_setup_screen_are_the_ones_its_place_offers` and
  `test_no_setup_screen_offers_cancelar`.

## 3. Field kinds

Every setting is an item: `<emoji> **<label>**`, the value quoted under it (`> Em
branco` while empty, `texts.empty_value`), then its control, and a divider before the
next item. A pick on the card is a draft until Avançar. A refused value is told on an
ephemeral message below the card, never inside it.

| Field | YAML `type` (a card section) | Control on the card | Value |
|---|---|---|---|
| Select | `value_select`, `button_options` | a select of the options | the option's label, quoted |
| Multi-select | `multi_select` | a select that takes several | the labels on one quoted line |
| Yes or no | `boolean_toggle` | two buttons Sim / Não | Sim or Não |
| Channel | `channel_select` | a channel select | `> #canal` |
| Roles, channels | `selects` (`type: channels`, `roles`, `assignable_roles`) | one native select each | `> @cargo` |
| Member | `user_select` | a member select | `> @membro` |
| One typed value | `modal_input` (one input), or a `text` step | Editar beside the value | the text, quoted |
| Several typed texts | `modal_input` (several inputs), `title_content` | a button under the lines | `> **Título:** ...` per input |
| Image | `file_upload`, or a modal's `upload` | a button | `> **Imagem/GIF:** anexada` |
| Messages | `messages` | a select of the mode, Editar mensagens | the messages Keiko posts |
| List | `list` (names a `list` step) | Adicionar beside the title | the items' names |
| Group | `group` | a button that opens its screen | one quoted line per setting |
| Banner design | `design_select` | a select of the designs | the design's name and preview |
| A text per value | `value_texts` | a button that opens one modal of a field per value | each value after its text, `> 1️⃣ @Gamer` |

### 3.1 Select

- **Rule.** The option's label is short (Sim / Não, Equilibrado); the explanation is the
  option's `description`, read under the label in the open dropdown, at most 100
  characters. The value under the label never carries an emoji: an option's emoji, when
  it has one, stays in the select.
- **Emoji on an option.** Only where the emoji is the information (the birthdays'
  timezones by their flag, 🇧🇷 Brasil) or where the step is designed around it
  (Bloqueio de Links' modes, 🔗 Bloquear alguns and ⛔ Bloquear todos). Anywhere else
  the option is its word alone: Cargos por Reação's **Tipo do menu**, **Modo** and
  **Imagem lateral do menu** read "Menu de seleção", "Vários cargos", "Foto do
  servidor" (round 13). The field's label keeps its emoji either way.
- **Use it for.** One value out of a closed list (`value_select`); a list whose part-edit
  screen should draw one block per option with an Escolher button (`button_options`,
  the Bloqueio de Links modes).
- **Option blocks.** A `single_choice` step, or a `button_options` part edit, whose
  options each declare a `description` draws one block per option: the label in bold
  over its sentence, **Escolher** beside it. The chosen option's button reads
  **Escolhido** / **Chosen** and turns blue; the others keep **Escolher** in their
  `style`, grey by default (`buttons.choose`, `buttons.chosen`, `block_labels` in
  `actions/action.py`). Bloqueio de Links' "Qual o alcance da regra?" is the one such
  step today (round 13); pinned by `test_the_reach_question_marks_the_chosen_option`.
- **Options.** `options` (`label`, `value`, `description`, `style`), `placeholder`,
  `screen: {title, description}` for the part-edit screen, `dependents` (a key cleared
  when the new value makes it invalid). A label that starts with a flag or an emoji has
  it moved into the option's emoji field (`select_option` in `app/ui/select.py`), so
  Windows draws the flag as a picture and not as two letters.
- **Example.**
  ```yaml
  - type: value_select
    key: self_registration
    emoji: ✍️
    label: {en-us: Allow self sign-up, pt-br: Permitir autocadastro}
    keys: {value: self_registration}
    options:
      - label: {en-us: "Yes", pt-br: Sim}
        value: "yes"
        description:
          en-us: Each member can add their own birthday with ${context.commands.reminders_birthday.personal}
          pt-br: Cada membro pode cadastrar o próprio aniversário com ${context.commands.reminders_birthday.personal}
      - label: {en-us: "No", pt-br: Não}
        value: "no"
        description:
          en-us: Only the admins add the birthdays, on the panel
          pt-br: Só os admins cadastram os aniversários, pelo painel
  ```

### 3.2 Multi-select

- **Rule.** The card quotes the picked labels on one line (`> YouTube, Twitch`); the
  review and the panel list each saved value as a bullet.
- **Options.** `options`, `placeholder`, `format: bullet` (default) or `code` (a link in
  backticks: "- `youtube.com`").
- **Produced by.** `MultiSelectSection`, `_values_preview` in `configuration_card.py`.
- **Example.** Bloqueio de Links' "🔗 **Sites populares permitidos**" with
  "- `youtube.com`" on the review.

### 3.3 Yes or no

- **Rule.** Two buttons on the card, **Sim** and **Não**, the current one blue (primary),
  the other grey.
- **Produced by.** `boolean_toggle` (`BooleanToggleSection`). A select of Sim / Não with
  explained options (3.1) is the choice when each answer needs a sentence.

### 3.4 Channel, role and member selects

- **Rule.** A native select drawn on the card, the pick quoted under the label. A role
  Keiko cannot give is never kept: the select is reset (the role unselected) and Avançar
  still finds the field empty.
- **Options.** `channel_select` (one channel); `selects`, a section of one or more
  native `selects`, each with `type` (`channels`, `roles`, or `assignable_roles` for the
  roles Keiko must be able to give), `key`, `label`, `placeholder`, `max` (1 to 25),
  and, on `assignable_roles` only, `powerful_roles_warning` (a picked role that can
  moderate the server is kept and the text is told beside the card); `user_select`
  (one member; `avatar: true`).
- **The refused-role rule.** Keiko keeps only the roles it can give
  (`givable_role_ids` in `app/core/utils.py`). A pick of only refused roles draws the
  screen again at a new revision (`FormSession.renewed`), so Discord drops the role from
  the select, and the warning `commands.responses.roles_not_assignable` names each
  refused role: one role is a plain line, two or more a bullet list; a role above
  Keiko's adds "arraste o cargo **Keiko** para cima dele" (its override on
  `global.facts.above_keiko`). Pinned by
  `test_every_role_select_drops_a_role_keiko_cannot_give`.
- **Example.**
  ```yaml
  - type: selects
    key: default_roles
    emoji: 👥
    label: ${ref.roles_for_members}
    selects:
      - type: assignable_roles
        key: default_roles
        label: ${ref.roles_for_members}
        placeholder: {en-us: Roles for members, pt-br: Cargos para membros}
  ```

### 3.5 Single-line modal field

- **Rule.** The value is quoted under its label and its one button sits beside them (a
  section accessory), not under them. The modal opens only from that button, never from
  Avançar. On the review and the panel its value also reads quoted under the bare bold
  label (the streamer, the youtuber, the response when blocking, the welcome's title and
  footer).
- **Use it for.** One typed value: the streamer, the youtuber, the response when
  blocking, a time role's time.
- **Options.** `modal_input` with one input (`inputs`), or a `text` step; on the input:
  `label`, `placeholder`, `description` (the line under the label in the modal),
  `max_length` (40 by default, 100 at most for free text), `normalize` (`handle`,
  `lowercase`, `without_group_mentions`), the modal's `validation`; `button: {label}`.
  A modal `select` adds a select above the inputs (the time role's unit, chosen first).
- **Produced by.** `SectionView.beside`, `_card_section` in `app/forms/discord/views.py`.
- **Example.**
  ```text
  💬 **Minha resposta ao bloquear**
  > Nada de links por aqui! :p                       [Personalizar resposta]
  ```

### 3.6 Multi-line modal field

- **Rule.** Each typed text reads quoted by its input's label, in the modal's order,
  under the field's label; the same on the card, the review and the panel.
- **Use it for.** A text of several parts: Cargos por Reação's menu content (Título,
  Descrição, an optional footer and image), the birthday message's title and body.
- **Options.** `modal_input` with several `inputs` (`multiline: true` for a long one,
  `required: false` for an optional one), `title_content` for a title and body pair with
  Keiko's default (`default` names the copy block, `labels: {title, description}`).
- **Produced by.** `typed_lines` in `app/forms/form/responses/summary.py`.
- **Example.**
  ```text
  **Conteúdo do menu**
  > **Título:** Escolha seus cargos
  > **Descrição:** Clique nos botões para pegar ou largar um cargo!
  ```

### 3.7 Image upload: "Imagem/GIF"

- **Rule.** The field is called **Imagem/GIF** ("Imagem/GIF (opcional)" when it can stay
  empty). Inside a modal, the card says it as a line, `> **Imagem/GIF:** anexada`, never
  as a picture beside the typed lines (that left a hole above the button). A file Keiko
  cannot draw is refused before it is downloaded.
- **Options.** A `file_upload` section (`validation: {name: image}`, a `mode` in `keys`
  when it keeps a default), or a modal's `upload: {validation: {name: image}}`.
- **Produced by.** `texts.file_upload`, `texts.file_upload_optional`,
  `texts.file_attached`; the `image` validator checks the size, pixels and type against
  `DBConfigs.IMAGE_MAX_BYTES` and `IMAGE_MAX_PIXELS`.

### 3.8 Messages field

- **Rule.** A select of the mode under the label: **Padrão do Keiko**, **Personalizado**,
  and **Nenhuma** where the message may be skipped. Padrão shows Keiko's message;
  Personalizado adds **Editar mensagens**, which opens the Mensagens screen; Nenhuma
  draws no message and no button, and the review and the panel read "Nenhuma".
- **The Mensagens screen.** Headed by the field's name, then the variables the message
  takes (`screen.description`), a divider, each message numbered with **Editar** and a
  red **Remover** (while more than one is left), **Adicionar** beside the heading, or
  beside the messages' name when they have a title and a footer (off once `max` is
  reached), and Voltar to the card. A message with a title and a footer
  reads título, mensagens, rodapé, in that order, each part with its own Editar; the
  review keeps that order.
- **One message** (`max: 1`, no `title` or `footer`): a typed text like any other,
  quoted, its button opening the modal at once, no screen of its own (Cargos por
  Reação's "Mensagem para o membro").
- **One or several.** A messages field holding one message (Padrão do Keiko, or a
  Personalizado with one) shows it quoted on the step, the review and the panel; two or
  more show as one code block of `• ` lines (the `code_block` style in `styles.py`).
- **Options.** `keys: {value, mode}`, `default` (the copy text Keiko posts), `max` (the
  notices take 3), `offers_none`, `button: {label}` (`${ref.edit_messages}`),
  `screen: {description}`, `modal: {title, input}` (the input's `max_length` is 100 on
  every notice), `title` and `footer` (each a `MessagePart`).
- **Produced by.** `MessagesSection`, `_messages_screen`, `_mode_select`;
  `texts.badges.default`, `custom`, `none`.
- **Example.**
  ```yaml
  - type: messages
    key: reply
    emoji: 💌
    label: {en-us: Message to the member, pt-br: Mensagem para o membro}
    keys: {value: reply, mode: reply_mode}
    default: reaction_roles.ui.announcement.message
    max: 1
    offers_none: true
  ```

### 3.9 Lists

- **Rule.** A list's title carries its counter, "🔔 **Notificações:** 2 de 3", with a
  grey **Adicionar** beside it (off once full); an empty list reads "Em branco", never
  "0 de 3". Items read as bullets of their names, or as one block per item headed
  "### Notificação #1" (the item's first step title and its number, never the list's
  plural). A red **🗑️ Remover** removes; each item block has **Editar**, and
  **Pré-visualizar** when its card previews.
- **Adicionar** is grey and wears the application emoji named `adicionar` once the owner
  uploads it (`Emojis.ADD_EMOJI`, `":adicionar:"`), resolved by name like the platform
  emojis, and its label alone until then. Every Add of every screen uses it (`list_adder`
  in `summary.py`, the Mensagens screen, the panel row); pinned by
  `test_every_add_wears_the_uploaded_add_emoji`.
- **Options.** On the `list` step: `items: {max, min, unique, name, label}` (`min: 1`
  for a list the feature needs), `counter: ${ref.counter}`, `edit: item` (one block per
  item), `remove: item` (a red Remover per item on the panel, `remove_this`),
  `last_item_warning` (required with `min: 1` and `remove: item`), `search` (a list
  keyed by a member: 🔎 Pesquisar), `group`. On a card, a `list` section draws the list
  inside the card (`appears_in: setup` when an edit of the card must not add to it).
- **A list on a collapsed group's screen** (Cargos Automáticos' time roles): the group's
  other settings first ("**Acumular cargos por tempo**" over its own Sim / Não select),
  a divider, then the subtitle "**Cargos (1 de 5)**" with **Adicionar** on its right,
  then each time role with its Editar and red Remover; with none yet, "**Cargos (0 de
  5)**" with Adicionar beside it and "Em branco" under it. `items.label` names the items
  together; `list_subtitle` in `summary.py`. A setting that qualifies the list shows
  only once the list holds an item (round 7: the stacking choice declares `when: {key:
  role_ladder, count: {min: 1}}`, a section's rule reading a list its card draws), on
  the card, the group's screen, the review and the panel; with none, the block reads
  only "Em branco". On the review and the panel the settings under a group's list read
  quoted, as the card quotes them (`> **Acumular cargos por tempo:** Não`,
  `PanelRow.beneath`).
- **Produced by.** `list_adder`, `list_bullets`, `list_remover`, `list_count`,
  `item_heading`, `item_actions` in `summary.py`.
- **Example.**
  ```text
  🔔 **Notificações:** 1 de 3                                   [Adicionar]
  ### Notificação #1
  **Canal:** #lives
  **Streamer:** gaules
  [✏️ Editar] [👁️ Pré-visualizar] [🗑️ Remover]
  ```

### 3.10 Groups

- **Rule.** A group gathers settings behind one button: on the card its heading, its
  line and one quoted `> **label:** value` per setting it holds (no emoji, the heading
  carries the block's one; a text of several parts reads each part by its own label,
  `> **Título:** ...`, and an uploaded image reads `anexada`), and its button opens a
  screen of its own; every pick there is a draft of the card, and Voltar returns to the
  card. Cargos por Reação's **Conteúdo do menu** (step 52 round 9) holds the menu's
  text and its **Imagem lateral do menu**; on the review and the panel the image reads
  inside that block too, under the text, as the card draws it (round 10, t02).
- **Options.** On a card, a `group` section: `sections`, `button`, `screen`,
  `collapsed: true` (only one line per setting beside the button, no heading). In the
  root `groups` of a form (how the review and the panel group rows): `title`, `emoji`,
  `screen: {description}`, `overrides`, `opens` (`inline`, `screen`, or `button` with
  `button: {label, beside}`), `collapsed`, `order`, `plain_lines` (rows with no emoji
  under an emoji heading, the birthdays' "📋 Resumo").
- **Example.** Bloqueio de Links' Exceções; the birthdays panel's **Configurações**
  button beside "### 📋 Resumo" (`button.beside: summary`).

### 3.11 A text per value: the emoji of each role

- **Rule.** One block lists each value another field picked, quoted after the text it
  wears (`> 1️⃣ @Gamer`), with one button under the lines that opens one modal holding
  a field per value. Each field's label leads with the value's text now and names the
  value in plain text, a role after an `@` ("1️⃣ Emoji do cargo @Valorant": a modal
  label cannot mention, and a server emoji reads `:valorant:` there), cut with an
  ellipsis at Discord's 45 characters; its line says what it takes; it opens on that
  text. A modal holds five components, a line of text among them, so a card of more
  values than five gets a button per modal, "Escolher emojis (1 a 5)" and "(6 a 10)",
  and a line the modal offers on top (the server's emojis, by a real name of one Keiko
  can use, only while the server has one) moves into the first field's line when the
  modal is full, so no value loses its field. A refused text saves nothing: one
  warning card under the card names the value and why, and the button opens again on
  everything typed (round 11, Lucas's idea 3 with idea 1's modal). The review and the
  panel read the block the same way: the bare bold label, no colon, as a quoted text
  reads ("**Emoji de cada cargo**"), then one value per line in a quote, the next
  setting's line starting outside it, since a Discord quote ends at the first line
  without its `> ` (round 12, Lucas's mock b, "Na vertical, em citação").
- **Use it for.** Cargos por Reação's **✨ Emoji de cada cargo**, on a menu of reactions
  only: a pasted emoji, or a server emoji by `:name:`, `name` or `<:name:id>` that Keiko
  can use; empty keeps the role's number; no emoji twice in one menu.
- **Options.** A `value_texts` section: `values_of` (the select whose values get a
  text), `blank: keycap` (a value with no text wears the number of its place, never one
  a value already wears), `unique: {error, normalize}`, `button: {label}`, and its
  `modal`: `title`, `note` (the line on top, `$server_emoji`), `input` (`label` with
  `$picked`, `description`, `placeholder`, `max_length`, `required: false`) and
  `validation` (`emoji`, whose `error` param names the command's error blocks).
- **Produced by.** `ValueTextsSection` in `form_yaml.py`; `_texts_buttons`,
  `_texts_modal`, `_texts_change` in `configuration_card.py`; `worn_lines` in
  `summary.py`, which the review and the panel read too, in the `quote` style
  (`_worn_read`, `panel_rows`); `found_emoji`, `worn_emojis` in `app/core/emoji.py`.

## 4. Required and optional

### 4.1 Asterisk

- **Rule.** A required field reads `<emoji> **<label>** \*` only while it is empty; the
  mark goes once it holds a value. Avançar refuses an empty required field on its own
  step. A field required under a condition carries it only while the condition holds and
  sits right beside the field that controls it.
- **Produced by.** The card's `required: {all, any, overrides}`; `_required_mark` in
  `configuration_card.py`, `texts.setup_frame.required_mark`.
- **Example.** Bloqueio de Links in "Bloquear alguns":
  `required: {all: [mode], overrides: [{when: {key: mode, is: allow_all}, all: [mode, custom_links]}]}`
  draws "🔒 **Links bloqueados** \*" next to the mode.

### 4.2 Two ways to mark what can stay empty

A field can stay empty when it is not required and has no default
(`can_stay_empty` in `form_yaml.py`). A setup marks such fields in one of two ways,
never both on one card.

| Pattern | When | How it looks | Key |
|---|---|---|---|
| Optionals page | several such fields would bury the essentials | after Avançar, a page "## Configurações Opcionais 🔘" with "Clique em **Avançar** caso não queira configurá-las.", each item with its value and a grey **Configurar** | `optionals_page: true` on the card (Bloqueio de Links today, XP later) |
| "(opcional)" | a short card with one or two such fields | "🤖 **Cargos para bots** (opcional)", outside the bold | nothing to write: the default of a card without the page (Cargos Automáticos) |

- **On the review** a field the card marked "(opcional)" keeps the mark on its line
  (`🤖 **Cargos para bots** (opcional): Em branco`); the panel never marks one.
- **Produced by.** `optional_sections`, `marked_optional`, `marked_optional_keys` in
  `form_yaml.py`; `texts.setup_frame.optional_mark`, `optionals_title`,
  `optionals_description`; `PanelRow.mark`. Pinned by
  `test_the_review_marks_optional_what_the_card_marks` and
  `test_the_panel_marks_nothing_optional`.

## 5. The review

- **Rule.** The last step heads the frame with `## ✅ Tudo certo?` and the sentence that
  names the feature in bold ("... ativar a funcionalidade **Bloqueio de Links** com as
  configurações abaixo? 🐶"); no subtitle. Then the settings blocks in the same order
  and the same grouping as the cards drew them, each block's **Editar** inside, then the
  footer counter and the outside buttons (2.7).
- **Values.** A value of one line sits beside its label, `<emoji> **Label:** value`. A
  list keeps its bullets under `**Label:**`; a single-line typed value and a single
  message read quoted under the bare bold label, and two or more messages their code
  block under the bare bold label too, with no colon, as the welcome's Título and
  Rodapé beside them (3.6, 3.8; round 13, `valued` in `summary.py`). A value never
  starts with an emoji.
- **Emoji.** A block that appears once keeps an emoji on each label (the birthdays'
  Configurações, Bloqueio de Links' blocks); a block that repeats (each notice, each
  menu) has none on its labels, its heading being its one place for an emoji.
- **Options.** On the `review` step: `description` only to say something the standard
  sentence does not (StreamElements explains its prefix); `preview: true`; `lines` (each
  `emoji`, `label`, `answer`: what a lookup found, as StreamElements' "💡 Comandos
  carregados", drawn as a block of their own under a divider); `info` and its
  `overrides` (a closing note above the footer); `required: {all, any}`. On a card,
  `edit: field` gives each line its own Editar.
- **Produced by.** `resume.py` in `app/forms/form/actions/`, `panel_rows` and
  `panel_groups` in `summary.py` (the panel's blocks), `texts.setup_frame.review_title`,
  `fallbacks.review_description`. The order is `CardStep.drawn_keys`.
- **Example** (golden `review` of `default_roles`):
  ```text
  ## ✅ Tudo certo?
  Esse é o resumo das suas escolhas até aqui. Tudo certo para eu ativar a funcionalidade **Cargos Automáticos** com as configurações abaixo? 🐶
  👥 **Cargos para membros:** @Membro                                     [Editar]
  🤖 **Cargos para bots** (opcional): Em branco                           [Editar]
  ⏳ **Cargos por tempo no servidor** (opcional): Em branco             [Editar]
  -# • Passo 3 de 3 | Use o comando `/reportar` para me contar um bug
  [Confirmar] [Voltar]
  ```

## 6. The panel

What the slash command opens once the feature is set up.

- **Title and intro.** The intro's title (its application emoji once uploaded),
  "(Pausado)" after it while paused (`texts.paused_suffix`), Keiko's picture, and
  `panel.description` of the intro.
- **Blocks.** As the review draws them (section 5), with no "(opcional)" and no block
  heading the release did not have; a heading only where it separates real groups.
- **Ações category.** A feature with operations of its own draws, inside the panel, a
  `### Ações` category: one row per operation, its bold name (no emoji) over what it does
  in `-#` subtext, its button beside carrying the emoji. The settings above it are then
  headed `### Configurações`, in the same style, unless their first block has a heading
  of its own. There is no Ações button. A view of the settings (an item's
  Pré-visualizar, StreamElements' Comandos) stays beside the block it shows.
  - Declared by the feature: `panel_asides = {"sync": "🔄"}` on its `FEATURE`
    (`app/commands/<command>/service.py`), the row's name and line in
    `command.panel.actions.<aside>` of its `copy.yml`, its button in
    `ui.buttons.<aside>`; drawn by `_operations` and `_titled_settings` in
    `app/forms/form/manager.py`, `texts.panel_actions.title` and `settings`.
- **The bottom row**, outside the card, every button grey, in this order:

| Order | Button | When |
|---|---|---|
| 1 | the feature's views of the settings (`PanelExtras.extra_buttons`) | welcome's 👁️ **Pré-visualizar**, first |
| 2 | 📝 **Editar** | only while some setting has no Editar of its own |
| 3 | ⏸️ **Pausar** or ▶️ **Despausar** | always |
| 4 | ⏹️ **Desativar** | always |
| 5 | **Adicionar**, 🗑️ **Remover** | only for a list the card does not draw |
| 6 | 📜 **Histórico**, 📊 **Estatísticas**, 🙋 **Ajuda** | always |
| 7 | **Voltar** (`buttons.back`), no emoji | only on a panel `/setup`'s Gerenciar drew over its category page: it closes the panel and draws that page again (step 52 round 8) |

  A button that would wear the emoji of the panel's title drops it (YouTube Vídeos'
  ▶️ on Despausar). Drawn by `panel_buttons` and `_without_its_emoji` in `manager.py`;
  Voltar by `Manager.panel_screen` while `Context.back_to_opener` holds, last, since a
  view's own actions come before Back and the panel has no Cancel.
- **Lists and pages.** One block per item with Editar, Pré-visualizar and a red Remover
  (`remove: item`); a long list turns pages with **Anterior** / **Próxima**, no arrow
  (`PanelExtras.pages`); a list keyed by a member gets 🔎 **Pesquisar** (`search`).
- **Histórico** is a card turned a page at a time by the same grey **Anterior** /
  **Próxima**, the one leading nowhere turned off, none on a history of one page
  (`CardPages` in `app/ui/pagination.py`; step 52 round 9, in place of the four
  arrows).
- **Edits from the panel** are titled for what they edit and draw no strip or counter
  (2.1). The panel drawn right after an edit is saved says once, under its description
  and a blank line, "✨ Alterei **<setting>** com sucesso! Para ver todas as alterações,
  clique em **Histórico**!" (`texts.panel_saved`), naming the settings that changed as
  the panel names them, without their emoji; any later drawing drops it. An edit sends
  no message of its own (step 52 round 7).
- **Example** (golden `form.panel` of `default_roles`):
  ```text
  ## 👩‍🎓 Cargos Automáticos
  Dou estes cargos automaticamente para quem entra no servidor, e cada cargo por tempo ...
  ### Configurações
  👥 **Cargos para membros:** @Membro                                     [Editar]
  🤖 **Cargos para bots:** @Bots                                          [Editar]
  ⏳ **Cargos por tempo no servidor:** Em branco                          [Editar]
  ### Ações
  **Sincronizar cargos**
  -# Dou os cargos para membros e os cargos para bots a quem já está no servidor.   [🔄 Sincronizar]
  -# • Use o comando `/reportar` para me contar um bug
  [Pausar] [Desativar] [Histórico] [Estatísticas] [Ajuda]
  ```

## 7. Dialogs

Every dialog of a form is a red card drawn over the screen that asked (`_card` with
`Style.RED_COLOR` in `form.py`).

### 7.1 Deactivate

- **Rule.** The panel's grey ⏹️ Desativar asks first. Title "🚨 Apagar as configurações
  desse comando?", the text "O comando **<feature>** será desativado e **tudo que está
  configurado agora será apagado**.", then, while the feature is on, the pause it could
  take instead. Buttons: red **🗑️ Desativar e apagar**, blue **⏸️ Pausar**, grey
  **Voltar**.
- **Paused variant.** A paused feature's question keeps only the first paragraph and
  drops Pausar (the override on `global.facts.feature_state`, `is: paused`).
- **After.** Desativar e apagar draws "🚫 Funcionalidade desativada com sucesso!" over
  the question (`commands.responses.disabled`); Pausar pauses and draws the panel again;
  Voltar draws the panel again.
- **Produced by.** `delete_screen` in `form.py`, `commands.responses.delete`,
  `buttons.delete_all`, `buttons.pause`, `buttons.back`; pinned by
  `test_every_panels_disable_question_offers_the_pause_while_it_is_on`.

### 7.2 Remove an item

- **Rule.** "🗑️ Remover este item?" ("Remover estes itens?" for several) over the
  bullets of their names, then a red **Remover** (no emoji: the title carries the bin)
  and **Voltar**. The only item of a list that must keep one asks to wait first: "⚠️ Ei,
  espere! Leia abaixo primeiro" with the list's `last_item_warning`, which says the
  feature turns off with it.
- **Produced by.** `removal_screen` and `confirm_removal` in `form.py`,
  `commands.responses.remove` (overrides on `global.facts.removing`: `many`, `last`).

### 7.3 Pause and unpause

- **Rule.** No question: the panel is drawn again with "(Pausado)" and **Despausar**,
  and "⏸️ Comando pausado com sucesso!" is said beside it on an embed that removes itself
  after `ViewConstants.ACTION_NOTICE_SECONDS`.
- **Produced by.** `commands.responses.paused` and `unpaused`, the `Announce` effect.

## 8. After Confirmar

The setup ends on its own message, edited in place, from the review to the end.

1. **Questions, one message.** A save that leaves questions (`CommitResult.asks`, each a
   `FollowUp`) asks them one after the other over the review's own message, each a card
   with a blue **Sim** and a grey **Depois**, outside the step count. Cargos Automáticos
   asks "🔄 Dar os cargos para quem já está no servidor hoje?" (with the members, bots
   and roles counted), then "⏳ Dar os cargos por tempo agora?" (each role with its rule,
   "@Veterano: mais de 2 anos").
2. **The activation.** Once the last question is answered (or waited past
   `ViewConstants.SHORT_TIMEOUT_SECONDS`), the same message becomes the activation card:
   "🎉 Funcionalidade ativada com sucesso!" over "Ativei a funcionalidade **<feature>**
   em <date>, a pedido de @pessoa! 🚀".
3. **Job clauses.** Only then does each Sim run its job, and the activation's sentence
   ends with what each did, said once: "... a pedido de @bia! Os cargos foram
   sincronizados também! 🚀". A job that failed adds a line of its own above the footer
   saying how to try again. No "Dei os cargos..." line per job.
4. **One control.** A grey **Abrir painel do comando** when the feature's own slash
   command opened the setup. No panel is sent by itself.
5. **Opened from `/setup`.** The setup hands the message back to the category page it
   was opened from, which says once, under its description and a blank line, "✨ Ebaa, a
   funcionalidade **<feature>** foi ativada com sucesso!", and sends the activation card
   to the chat on an ephemeral message of its own, where each job's clause is told, with
   no control: the page it handed back already opens the panel (step 52 round 8, the
   same `ending` that hands the message back decides it); Voltar on the intro returns to
   that page. The panel `/setup`'s Gerenciar opens is
   drawn over the category page too, the admin keeping one message, with a grey Voltar
   last in its row back to that page (step 52 round 8); its Desativar e apagar turns the
   message back into the category page, which says once "A funcionalidade **<feature>**
   foi desativada com sucesso!", and sends the deactivation card the same way (step 52
   round 7). The panel a feature's own command opens keeps its own message and has no
   Voltar. Any later drawing of the page drops
   the line (`setup.facts.change`, the overrides of `setup.ui.cards.category`).

- **Produced by.** `FollowUp`, `CommitResult.asks`, `AsideAction.job`, `JobDone`
  (`clause`, `failure`) in `app/forms/features/feature.py`; `Runtime._ask_next`,
  `Runtime._settle`, `transitions.draw_over`, `transitions.tell_done`, `Closing`; the
  question's Response block with `card: true` and `answers: {now, later}`;
  `commands.responses.enabled` and its override on `global.facts.jobs_done`
  (`$jobs_done`); `buttons.open_panel`, `views.panel_button`; `open_feature(...,
  ending=, back=)`. Pinned by
  `tests/behavioral/contracts/test_a_setup_ends_with_the_activation_and_its_panel.py` and
  `tests/behavioral/contracts/test_an_opener_can_end_a_setup.py`.
- **Example** (the copy a job adds, in the command's `copy.yml`):
  ```yaml
  ui:
    texts:
      done:
        synced:
          en-us: The roles were synced too!
          pt-br: Os cargos foram sincronizados também!
  ```

## 9. Panel action questions

- **Rule.** An operation that changes the server asks first, on a card that explains
  what will happen with the real counts. **Sim** blue, **Não** grey. Não takes the
  question's message away; Sim draws the result over the question, as a card, in place
  (a progress card, then the outcome); nothing else is sent.
- **Options.** The question is a Response block with `card: true`, its `answers: {now,
  later}` (Sim / Não; Sim / Depois for a question that asks now or later), an optional
  `info` closing note; a `FollowUp.see_all` adds a grey **🔎 Ver todos** before the
  answer that declines.
- **Produced by.** `ConfirmActionCard`, `answer_with` and `take_away` in
  `app/ui/confirm_action.py`, `response_card` in `app/ui/embed.py`; pinned by
  `test_a_card_question_of_the_panel_answers_over_itself`.
- **Example.** "🔄 Sincronizar cargos?" → Sim → "🔄 Sincronizando cargos..." → "✨ Cargos
  sincronizados com sucesso!", all on the question's message
  (`default_roles.ui.responses.sync_confirm`, `syncing`, `synced`).

## 10. Warnings, errors and refusals

| Kind | Looks like | Use it for | Produced by |
|---|---|---|---|
| Warning card | yellow, `⚠️ <title>`, the message, a divider, the report line | a Pré-visualizar that waits for an answer ("⚠️ Imagem personalizada obrigatória") | `response_error_card(warning=True)`; a card's `preview: {required, error}` |
| Warning embed | yellow embed of a Response with `tone: warning` | Keiko kept or changed something: roles it cannot give, powerful roles, a mention taken out, a setting kept | the `Warn` and `Announce` effects, `commands.responses.roles_not_assignable`, `powerful_roles`, `mention_removed`, `keep_one_field` |
| Error | red, `🚨` added before the title | something failed; apology and how to recover (the skill) | `response_error_embed`; a red card when it ends a setup (`response_error_card`) |
| Refusal card | red, `🚨` added before the title, the message, a divider, the report line | a member's command Keiko will not run (`/aniversário` with self sign-up off, "🚨 Autocadastro desativado") | `response_error_card(...)`, the block in `ui.errors` |
| Field refusal | an ephemeral plain line under the card that removes itself: the message alone, no title, no red, no `🚨`, no report line | a step or a value refused (Avançar with a required field empty, "Ops! Ainda preciso que você configure..."; the modal reopens with what was typed); an item the list already holds, which points at the item and does not apologize ("Esse item já está na lista! Para mudar alguma coisa nele, clique em **Editar** ao lado dele. 🐶", and the same of a streamer or a youtuber, Lucas's D274) | the error block's `refusal: field`, which the adapter reads for every refusal (`ShowError`, `Form.refuse`, `Manager.refuse_change`); a block without it is the red error embed |

Every card's footer comes after a divider (`card_footer`). Never paint an error or a
success yellow.

### 10.1 One title size for every message

- **Rule.** A message Keiko tells outside the screens of a setup and of a panel (a
  success, an error, a warning, a notice, the activation and the deactivation cards)
  stays a card when it is one and wears the smaller `### ` title, the size an embed's
  title has ("⚠️ Cargos que não consigo dar"); an embed keeps its own title. A screen
  the admin works on or answers (every setup screen, the panel and its screens, a
  question, the disable question) keeps its `## ` title. Step 52 round 7, Lucas: "erros
  de warning devem ser padronizados".
- **Produced by.** One rule in the shared builders of `app/ui/embed.py`: `message_card`
  (the activation and deactivation cards, `Closing`, and every `response_error_card`,
  red or yellow) draws its title through `card_header(..., small=True)`, and
  `response_card` does the same unless its Response block asks a question (`card:
  true`). No copy writes the heading.
- **What changed size** (from `## ` to `### `): "🎉 Funcionalidade ativada com
  sucesso!", "🚫 Funcionalidade desativada com sucesso!", the error cards a setup or a
  panel ends on ("🚨 Erro ao processar comando", "🚨 Item já configurado"), the preview
  warning cards ("⚠️ Imagem personalizada obrigatória", "⚠️ Streamer obrigatório",
  "⚠️ Streamer da Kick obrigatório", "⚠️ Youtuber obrigatório", "⚠️ Canal do YouTube
  obrigatório"), Cargos Automáticos' "🔄 Sincronizando cargos...", "✨ Cargos
  sincronizados com sucesso!", "⏳ Dando os cargos por tempo...", "✨ Cargos por tempo
  entregues com sucesso!" and "🚨 Cargos Automáticos desativados", and Lembretes de
  Aniversário's "🚨 Autocadastro desativado" when self sign-up is off.
- **Casing.** Every error and warning title is in sentence case in both locales; only a
  feature's or a platform's name keeps its capitals ("Lembretes de Aniversário não
  configurados", "Canal do YouTube obrigatório"). Step 52 round 8, the owner's Q6.

## 11. Emoji

- **Titles** carry one leading emoji; a step subtitle carries its emoji after the text.
- **Single blocks keep label emojis; repeated blocks drop them.** A block that appears
  once (the birthday review's Configurações, Bloqueio de Links' Configurações Gerais and
  Exceções, `/setup`'s server settings) keeps one emoji on each label. A block that
  repeats (each notice, each menu, each list item) draws its labels with none; its
  heading is the only place for one (`item_lines` in `summary.py`). Under a heading with
  an emoji of its own, a group declares `plain_lines: true`.
- **No emoji before a value.** An option's emoji lives in the select, not in the value
  (`> Bloquear todos`, never `> ⛔ Bloquear todos`).
- **Emoji on a select's options only where it is the information or the design.** A
  flag says which country (the birthdays' timezones), and Bloqueio de Links' modes are
  a step drawn around their two emojis; every other select reads its options as words
  (Cargos por Reação's three selects, round 13). See 3.1.
- **No emoji twice on a screen**: a title, a heading, a label, a button and the option a
  select shows count; values and the preview of a message the server will post do not; a
  button repeated with its label (each block's Editar) counts once. Pinned by
  `test_no_screen_draws_an_emoji_twice`.
- **No shortcode on screen** (`:busts_in_silhouette:` shows as typed); pinned by
  `test_no_screen_draws_an_emoji_shortcode`.
- **Application emojis by name.** A button written `:name:` is the bot's application
  emoji uploaded under that name, none until it is uploaded (`application_emoji` in
  `app/forms/discord/views.py`, `app_emojis.named` in `app/core/app_emojis.py`):
  `adicionar` on every Add, `kick`, `twitch`, `youtube`, `streamelements` for the
  platforms (the intro's `app_emoji`, the notice's Watch button).
- **Emojis the engine puts on buttons**: ✏️ Editar, 👁️ Pré-visualizar, 🗑️ Remover,
  📝 the panel's Editar, ⏸️ Pausar, ▶️ Despausar, ⏹️ Desativar, 📜 Histórico,
  📊 Estatísticas, 🙋 Ajuda, 🔎 Pesquisar. Do not repeat one of them in a label.

## 12. Naming

- **One name per feature**, the one its slash command uses (`command.setup.label`, the
  intro's title without its emoji), in bold where a sentence names it: `**$feature**`.
  "Bloqueio de Links", never "Bloquear Links".
- **"funcionalidade" / "feature"** in the activation ("Funcionalidade ativada com
  sucesso!"), the deactivation ("Funcionalidade desativada com sucesso!"), the history
  ("feitas na funcionalidade **Bloqueio de Links**") and the review's sentence. The
  disable question keeps the owner's "O comando **<feature>** será desativado", and the
  pause its "Comando pausado".
- **One name per thing on every screen**: an item's step, its review, its panel block,
  its own screen and its modal read the same words; an item is its card's title and its
  number ("Notificação #1"); the Mensagens screen is headed by the field's name.
- Pinned by `test_every_change_names_the_feature_by_its_name`.

## 13. Posted live notices

What Kick, Twitch and YouTube lives post in the server channel: an embed, outside the
forms.

- **The embed.** The account above the title with the platform's real logo beside it
  (`platform_logo`, `app/assets/platforms/<platform>.png`, sent as a file), the live's
  title linking to it, the account's picture as the thumbnail, the stream's picture, the
  fields of `ui.announcement.fields` (Twitch's Categoria), the platform's colour.
- **The message above it.** One of the notice's messages, picked at random, its
  variables filled, the mention before it (`one_message`, `mention.before`).
- **Status footer.** `🟢 Ao vivo` while live, `🔴 Live encerrada | ⌛️ Duração: 2h` once
  over, alone, with no `• ` (the one exception to the footer rule); the video notice has
  no footer.
- **The Watch button.** A link button "Assistir na Twitch" with the platform's
  application emoji; it leaves when the live ends and comes back if the live restarts
  within the hour.
- **Produced by.** `announcement_embed` and `PlatformLink` (`button`, `view`, `logo`,
  `post`) in `app/ui/embed.py`; `lives.with_status`, `stream_status`, `show_status` in
  `app/core/lives.py`; `commands.live_notice` (the footer and its overrides on
  `global.facts.live_status` and `duration`); `<key>.ui.buttons.watch.label`.

### 13.1 A posted role menu

- **The card.** Cargos por Reação's menu, in its channel: the title beside the image the
  admin picked on **Imagem lateral do menu**, inside **Conteúdo do menu** (the server's
  picture, the default; an image they uploaded, the welcome's upload and checks; or
  none, which a menu saved with no choice keeps: `chosen_picture` in `app/ui/embed.py`), the
  text, then, on a menu of only one, "-# Você pode ter um cargo deste menu por vez."
  (`reaction_roles.ui.texts.only_one`), what its kind adds, its image and footer. A
  button is the same for everyone, so it never shows one member's choice (round 8).
- **Two kinds** (**Tipo do menu**, step 52 round 9; round 10 dropped Botões com painel,
  Lucas: "os tipos de menu vao ser só o select e o reacao"), each its own class in the
  command's `service.py` (`kind_of`), so a kind can go with its option alone:
  - **Menu de seleção** (the default): one grey button, **Escolher meus cargos**, opens
    a select only the member sees, the menu's roles with theirs already picked (one at
    most on a menu of only one). Closing it gives and takes the difference and draws
    the same message again: the menu's message when it gave a role (its `{role}` names
    every role given), then "Agora você tem: ..." or "Agora você não tem nenhum cargo
    deste menu."
  - **Reações**: no control; the card lists each role after its emoji, one line per
    role, `🎮 @Gamer`, with no bullet and no `=` (round 12, Lucas's mock 3), the one the
    admin chose in **✨ Emoji de cada cargo** (3.11) or the number of the role's place
    (1️⃣ to 🔟), never one emoji on two roles (`menu_emojis`, which the legend, Keiko's
    reactions and the reaction a member adds all read; a server's emoji the server no
    longer has, or Keiko can no longer use, falls back to the number), and says "-#
    Reaja com o emoji de um cargo para pegar ele, e tire a reação para largar.", and
    Keiko reacts with every emoji. A member's reaction gives its role, taking it back
    takes the role (raw events, the `guild_reactions` intent), a server's emoji told by
    its id whatever it is called now; on a menu of only one Keiko takes the member's
    other reaction back, which needs **Gerenciar mensagens** in the channel (without it
    the role still swaps, the old reaction stays, and the refusal counts in the
    statistics). A new emoji on a posted menu is drawn in its legend and Keiko swaps its
    reaction; the replaced emoji leaves the menu, every member's reaction on it too
    where Keiko has **Gerenciar mensagens** (Keiko's own either way), and a member keeps
    the role they hold: Keiko never takes a role the member did not ask to drop, and
    they drop it with the new emoji (round 11). A reaction has no private answer, so the
    card offers no message to the member.
- **The default text follows the kind** (round 10): Menu de seleção's "Clique em
  Escolher meus cargos para pegar ou largar um cargo!", Reações' "Reaja com o emoji do
  cargo que você quer!" (the card's `default_overrides`); a text the admin wrote stays
  whatever the kind.
- **Menus saved before the kind** (none in production: v0.9 has no reaction roles)
  read as menus of a select with no side image, and a role with no emoji wears its
  number; no migration writes those defaults (round 11 dropped the unreleased
  data/0016, the redraw once Keiko is ready and the old role buttons' route).
- **The message to the member** (a menu of a select): the menu's message, its `{user}`
  and `{role}` filled with the roles just taken, and one line of Keiko's, the menu's
  roles the member holds now; with no message (Nenhuma), only that line. The member's
  select is edited in place while Discord keeps the first click's token
  (`ViewConstants.KEPT_REPLY_SECONDS`, 14 minutes); after that, or when the edit fails, a
  new one is sent and kept.
- **Produced by.** `menu_view`, `SelectKind`, `ReactionsKind`, `menu_emojis`,
  `reaction_changed`, `picked_text` in
  `app/commands/reaction_roles/service.py`; `reply_in_place`, `edit_in_place` in
  `app/core/replies.py` (`ViewConstants.REDIS_KEPT_REPLY`); `reaction_roles.ui.texts.*`,
  `reaction_roles.ui.buttons.pick_roles`.

## 14. A looked-up account's picture

- **Rule.** A value a lookup found with a picture (the streamer, the youtuber) shows the
  picture beside at least four lines: the label, the value, the account's page as a `-#`
  link, and "-# Confira pela foto se é este mesmo"; the button on a row right under them.
  Never the account's bio. Two lines beside the picture left the hole the owner rejected,
  so the column holds at least the header's height.
- **On the review and the panel** each notice's block sits beside its account's picture,
  with no divider between two pictured blocks; a step's lone value (StreamElements'
  streamer) keeps its value beside its label, then the link and the check line, its
  Editar under them.
- **While the picture is unknown** (Kick's lookup gives none, a lookup that failed) the
  plain layout stays: the button beside the value, the page link under it.
- **Options.** `image` (the `lookup_answers` key or state key holding the picture) and
  `about: {link}` on a card section or a `text` step; the compiler refuses `about`
  without `image`.
- **Produced by.** `app/forms/form/profiles.py` (`pictured_groups`, `unpictured_page`),
  `SectionView.thumbnail`, `SectionView.about`, `PanelGroup.thumbnail`,
  `texts.check_picture`; pinned by
  `tests/behavioral/contracts/test_a_looked_up_value_shows_its_picture.py`.
- **Example.**
  ```yaml
  - type: modal_input
    key: streamer
    emoji: 🎮
    label: ${ref.streamer}
    keys: {value: streamer}
    image: streamer_avatar
    about: {link: streamer_link}
    lookup_answers:
      streamer_avatar: twitch.profile_image
      streamer_link: twitch.link
  ```

## 15. Answering every click

**Rule.** A click never ends in Discord's "Esta interação falhou" / "This interaction
failed". Every interaction gets a first answer within Discord's three seconds.

- **Late-answer clock.** When nothing answered a click after
  `ViewConstants.DEFER_AFTER_SECONDS`, the adapter defers it (`Answering.start_clock` in
  `app/forms/discord/transitions.py`); every first answer goes through `Answering.first`,
  so none is sent twice.
- **Held while loading.** A click that waits (a lookup, previews, an upload) disables
  the message's controls first (`transitions.hold`) and the next screen replaces them
  (`release` gives them back when nothing is drawn over).
- **A modal with a file** is answered before the file is kept (`PendingUpload`).
- **An old click** (an older revision) gets the current screen drawn again; a click
  after the form expired or after a restart edits its own message to the expired
  notice with **Abrir de novo** (`views.LateComponent`, `ReopenButton`).
- **A click that changes nothing** is acknowledged (the `Ack` effect).
- **Bounded calls.** Every effect's call to Discord ends after
  `ViewConstants.DISCORD_CALL_SECONDS`.
- A view outside the forms answers every button too: a question answered twice defers
  the second click (`ConfirmActionCard._answer`).

## 16. Performance

- **Static pictures are uploaded once, at startup, and drawn by link.** Every intro GIF
  in both locales, every step strip a form can reach and every file a feature's screens
  draw (`FeatureModule.pictures`, welcome's example GIF) go up in the background when
  the bot is ready, ten to a message (`Events.keep_setup_pictures`,
  `keep_setup_pictures` in `callbacks.py`, `images.shelve_all`,
  `DiscordLimits.FILES_PER_MESSAGE`, `UPLOAD_BYTES`). A screen draws them from the shelf
  (`images.shelved`); a picture with no link yet is sent with the message once and
  uploaded for the next screen (`images.shelve_later`). Links are signed again before
  they die (`refresh_attachment_url`).
- **One link per picture, across restarts.** Discord resolves a picture drawn by link
  the first time it sees that link, after the card itself: a link it has seen is drawn
  with the card (Keiko's thumbnail, the same link since 2024), a new one a moment
  later. So each link is kept in Redis by the picture's content, for as long as it
  stays good to draw (`DBConfigs.CACHE_PICTURE_KEY`, `cache.kept_links`,
  `cache.keep_links`), and a restart draws the same links with no upload; a
  picture painted or drawn again has another digest and goes up again (step 52
  round 8, item 6).
- **No re-upload without a change.** An edit passes `attachments` only when the screen
  draws other files than the message carries (`Surface.files`); a click on the same step
  sends none. The strip is painted once per step and count per process
  (`functools.cache`). A refused file is never re-uploaded to the dump channel.
- **One edit per screen.** A click draws its next screen in one edit of the message it
  came from (`Render`); a closing card is drawn over the screen it closes; the questions
  after Confirmar and the activation reuse the review's message; a panel question
  answers over itself. The first send reads its message from Discord's answer to the
  send (its `resource`), with no extra request.
- **Lookups run together.** A screen's member pictures and saved accounts are looked up
  at once (`pictures_for`, `Runtime._accounts`, kept
  `DBConfigs.ACCOUNT_LOOKUP_SECONDS` per server); welcome draws its banner previews only after
  its first screen went out.

## 17. Field and screen catalog: what each style is for

Keiko draws a value the way its data reads best, so two fields of one command may look
different on purpose: a mention reads on one line, an admin's message in a quote, a list
under its counter. This catalog keeps the idea behind each style in use today, so a new
command picks the style that fits the data it configures instead of forcing one, and
mixes the ideas that suit it (Lucas, step 52 round 13). It describes the code as it is;
where a command drifts from its style, the drift is listed in 17.4, not fixed here. The
keys are in section 3 and in `docs/yaml-reference.html`.

### 17.1 Field kinds

| Data | Step | Review and panel | Why this style | Proven by | Use it in a new command when |
|---|---|---|---|---|---|
| A channel, a role, a member | a native select, the pick quoted under the label (`> #lives`) | one line beside the label, `📺 **Canal:** #lives`; several roles comma separated | a mention is short and Discord draws it as a pill, so one line reads it as a fact | `welcome/form.yml` `channel`; `roles/form.yml` `default_roles`; `reaction_roles/form.yml` `roles` | the value is something the server already has (3.4) |
| Yes or no, or one of a few options | a select, each option's sentence under its label in the dropdown; the value quoted with no emoji | one line, `**Modo:** Vários cargos` | the choice is made in the dropdown, where each option explains itself; once made, the word alone says it | `birthdays/form.yml` `self_registration`, `timezone`; `reaction_roles/form.yml` `kind`, `mode`, `picture`; `roles/form.yml` `ladder_accumulate` | a closed list of short answers; emoji on the options only for a flag or a step drawn around them (3.1) |
| A choice each option of which needs a sentence | its own screen of option blocks: the label in bold over its sentence, **Escolher** beside it, **Escolhido** and blue on the chosen one | the item reads its typed value alone (the link); the reach is not drawn | the question echoes what the admin just typed, and a button beside each sentence maps the line to the answer | `block_links/form.yml` `match_type` (`single_choice`); `mode` (`button_options`, its part edit) | the answer changes how an earlier value is read (3.1, "Option blocks") |
| One typed value | quoted under the label, its button beside it | quoted under the bare bold label, `💬 **Minha resposta ao bloquear**` over `> Nada de links aqui! :p` | free text may be long and carry markdown; a quote keeps the admin's words apart from Keiko's | `block_links/form.yml` `answer`; `twitch/form.yml` `streamer`; `roles/form.yml` `time` | a name, a short reply, a number (3.5) |
| A text of several parts | one quoted line per part, `> **Título:** ...` | the same lines | each part keeps its own label, so a title is never read as the body | `reaction_roles/form.yml` `message`; `birthdays/form.yml` `default_message` | a title and a body, or parts with an optional footer (3.6) |
| A list of names | `**Label:** N de M` with **Adicionar** beside it, a bullet per item, `Em branco` while empty | bullets under `**Label:**`, a link in backticks | the counter tells the room left; bullets read names one under another | `block_links/form.yml` `custom_links`, `allowed_links`; `birthdays/form.yml` `reminders_birthday` | each item is one value (3.9) |
| Items of several settings | one block per item, `### Notificação #1`, labels with no emoji; Editar, Pré-visualizar and a red Remover per item | the same blocks | an emoji on each label of a repeated block makes a column of icons; the heading and its number say which item | `twitch/form.yml` `notifications` (`edit: item`); `reaction_roles/form.yml` `menus` | an item is a small card of its own (a notice, a menu) (3.9) |
| One message | the mode select (Padrão do Keiko, Personalizado, Nenhuma), the message quoted under the label | quoted under the bare bold label | a message is the admin's text the server will read, shown whole like any typed text | `reaction_roles/form.yml` `reply` (`max: 1`); a notice with one message | Keiko posts one text the admin may rewrite (3.8) |
| Several messages | the mode select and **Editar mensagens**; one code block of `• ` lines | the code block under the bare bold label, no colon (round 13) | a code block shows each message whole, one per line, its `{variables}` and mentions as typed | `welcome/form.yml` `messages` (with its title and footer); `twitch/form.yml` `messages` | Keiko picks one of several texts at random (3.8) |
| A looked-up account | its picture beside four lines: the label, the value, the account's link, "Confira pela foto se é este mesmo"; the button under them | each notice's block beside its picture; StreamElements' value quoted with its link and check line | a name can match the wrong account; the photo lets the admin confirm it at a glance | `twitch/form.yml` `streamer`; `youtube/form.yml` `youtuber`; `stream_elements/form.yml` `streamer` (Kick's lookup gives no photo) | a lookup finds the value and returns a picture (14) |
| A group of related settings | its heading, one quoted `> **label:** value` per setting, a button to its own screen | the same quoted lines inside its block | settings that read as one thing and change rarely stay visible without crowding the card | `reaction_roles/form.yml` `content`; `roles/form.yml` `ladder_screen`; `block_links/form.yml` `exceptions` | three or more settings belong to one idea (3.10) |
| A text for each picked value | the bare label, then `> 🎮 @Gamer` per line, one button opening a modal of a field per value | the same lines in a quote | each value pairs with its own text; one pair per line keeps them readable | `reaction_roles/form.yml` `emojis` (`value_texts`) | each picked value takes a short text of its own (3.11) |
| Fields that can stay empty | an optionals page after the essentials, each with **Configurar**; or "(opcional)" after the label | "(opcional)" on the review only | several such fields would bury the essentials; one or two need only a mark | `block_links/form.yml` `link_settings` (`optionals_page: true`); `roles/form.yml` `default_roles_bot` | 4.2 |

**Colons.** A value that fits the line sits beside its label after a colon
(`**Canal:** #lives`). A value that goes below reads under the bare bold label when it is
a quote or a code block (a typed text, one or several messages, the emoji of each role),
and under `**Label:**` when it is a list of bullets. The round 12 audit proposed the bare
label over lists too; not decided.

### 17.2 Review patterns

| Pattern | What it draws | Why | Commands |
|---|---|---|---|
| A. One block, an emoji on each label | each value of one line beside its label, a heading only where the block is one group among several, one Editar per block | the block appears once, so each label carries its own emoji and the eye finds a setting by it | `birthdays` (`birthday_config`), `block_links` (Configurações Gerais and Exceções) |
| B. One line per field, each with its Editar | the same lines, each with its own Editar opening that field alone (`edit: field`); a value is often a mention | each field has an edit screen of its own, so the button sits on the line it changes | `welcome`, `roles` |
| C. Repeated items, no emoji on the labels | `📋 **Menus:** 1 de 3` with Adicionar, then `### Menu #1` per item, its labels plain | a repeated block keeps one emoji, on the list's counter; the heading names the item by its number | `kick`, `twitch`, `youtube_live`, `youtube`, `reaction_roles` |
| D. A looked-up value with its photo | the value quoted under its label, the link and the check line, the picture beside them, Editar under them; then the lines the lookup found, under a divider | the admin confirms the account by its photo before Keiko starts using it | `stream_elements` |

**The panel draws its review's blocks** (section 6): the same blocks, in the same order,
with the same words, without "(opcional)", adding only Remover, the Ações category and
the lists the card does not draw.

### 17.3 Screens that differ by design

- **Optionals page or "(opcional)"** (4.2): Bloqueio de Links has many fields that can
  stay empty, Cargos Automáticos two. Both are intended.
- **Removing from a list**: one Remover for the whole list that opens a select of the
  items (a short list of names, `block_links`), a red Remover on each item (a list of
  blocks, the notices, `reaction_roles`, the time roles), and Pesquisar then the
  member's own screen (a long list keyed by a member, `birthdays`).

### 17.4 Known drifts

What the code draws today against the styles above, recorded by the round 12 audit and
left for a later round:

- **Lembretes de Aniversário.** The review heads its only block "Configurações"; the
  birthday message shows its mode's name ("Padrão do Keiko") instead of the message,
  behind a "Padrão do Keiko" badge and **Personalizar mensagem** rather than the
  messages field's mode select (3.8); the panel swaps the review's block for "📋 Resumo"
  (the total and the next birthdays) and a Configurações button, whose screen names the
  channel "Canal de aniversário" (`command.panel.rows.channel`) and leaves out Permitir
  autocadastro (`birthday_settings_rows` in `app/commands/birthdays/service.py`).
- **Comandos do StreamElements.** The panel drops the streamer's picture, link and the
  lookup's lines that the review draws.
- **Bloqueio de Links.** Sites populares is a block of its own on the review, its bare
  label beside Adicionar, and a line inside Exceções on the panel, `**Label:**` over
  its bullets.
- **Editing one field from the panel.** Mensagens de Boas-Vindas and Cargos
  Automáticos open a question as the subtitle and the bare control, with no quoted value
  and no Confirmar; the other commands open the standard card. The welcome's banner
  design edit paints the card Discord's blurple, not Keiko's blue.
- **Removing a menu.** The question names it "Menus #2", the list's plural, where
  section 12 asks for "Menu #2".

## 18. How to add a new command screen

1. Read `docs/commands.md` (the folder), `docs/form-configuration.md` §3 (the keys) and
   the writing-style skill (the words). Every key is in `docs/yaml-reference.html`.
2. Start the form with an `intro`: `title` (emoji and name, the name `/setup` uses),
   `description` (about 150 characters, what the command does), `media` (its GIF, one
   file per locale under `app/assets/intros/`), `thumbnail` if not `default`,
   `app_emoji` for a platform, `panel.description`.
3. Compose the steps from the field kinds of section 3, each picked for its data by the
   catalog of section 17. Prefer what exists; a new kind
   is a new reusable primitive (CLAUDE.md, the decision order).
4. Give a step a `subtitle` only when it is one group among several.
5. Decide what is required (`required`, the asterisk) and how what can stay empty is
   marked: `optionals_page: true` for several such fields, nothing for "(opcional)".
6. Use short option labels and put the explanation in each option's `description`.
7. Leave `footer` out and the review's `title` and `description` to the defaults; add
   `preview` where the command posts something.
8. Check the emoji rules (section 11): one per title, none on a value, none twice, none
   on the labels of a repeated block.
9. For a panel operation, declare `panel_asides` on the `FEATURE` and its copy under
   `command.panel.actions` and `ui.buttons`; ask with a `card: true` Response.
10. Write every text in `en-us` and `pt-br`; run `make docs` after a YAML change.
11. Add a scenario under `tests/behavioral/scenarios/` and a golden path under
    `tests/behavioral/golden/paths/`; run `pytest tests/behavioral/contracts -q`
    (the standard card, limits, emoji and Add contracts) and `make test-fast`.
12. Render the screens and look at them before showing anyone; a visible change gets a
    row in `docs/ux-changes.md` before the goldens are recorded again.

## 19. Open questions and rulings not drawn yet

**Not decided:**

- The intro GIFs' source as HTML/CSS scenes (roadmap step 55): today they are drawn by
  PIL scripts kept outside the repo, in the prints tooling (`docs/keiko-v1-prints/intro-gifs/`
  on the owner's machine), which regenerate the committed GIFs byte for byte.
- YouTube Vídeos' notice keeps the video link in its message for now; the owner is not
  sure it is needed (round 4, A7).
- The platform application emojis (`kick`, `twitch`, `youtube`, `streamelements`) and
  `adicionar` wait on the owner's upload; until then the title keeps its own emoji and
  Adicionar its label alone.
- XP's optionals page and its "Perfil do servidor 👤" subtitle are decided for XP, which
  is not on this branch yet.
