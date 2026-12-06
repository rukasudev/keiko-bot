/* Keiko's design site: the design system as a chat app. Commands are channels, their setup is the
   conversation, other paths are threads, and every screen is edited where it is drawn. Served by
   `python -m scripts.keiko design serve`, "Salvar mudanças" writes the catalog and the copy through
   its edit API; opened as a file, the site edits nothing on disk. */
(function () {
  "use strict";

  const D = document;
  const ROOT = D.documentElement;
  const EDITING = ROOT.dataset.mode === "edit";
  const $ = (sel, root) => (root || D).querySelector(sel);
  const $$ = (sel, root) => Array.from((root || D).querySelectorAll(sel));
  const store = {
    get(key) { try { return localStorage.getItem(key); } catch (e) { return null; } },
    set(key, value) { try { localStorage.setItem(key, value); } catch (e) { /* storage blocked */ } },
  };
  const esc = (text) => String(text ?? "").replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;");
  const clone = (value) => (value === undefined ? undefined : JSON.parse(JSON.stringify(value)));
  const same = (a, b) => JSON.stringify(a) === JSON.stringify(b);

  /* ---------------------------------------------------------------- language */
  const DICT = window.KDS_I18N;
  let LOCALE = ROOT.dataset.locale === "en-us" ? "en-us" : "pt-br";
  function t(key, vars) {
    let node = DICT[LOCALE];
    key.split(".").forEach((part) => { node = node == null ? undefined : node[part]; });
    if (typeof node !== "string") node = key;
    return vars ? node.replace(/\{(\w+)\}/g, (m, name) => (vars[name] ?? m)) : node;
  }
  const other = (locale) => (locale === "pt-br" ? "en-us" : "pt-br");

  /* ---------------------------------------------------------------- icons (lucide, stroke 1.5) */
  const ICON = {
    hash: '<path d="M4 9h16"/><path d="M4 15h16"/><path d="M10 3 8 21"/><path d="M16 3l-2 18"/>',
    home: '<path d="M15 21v-8a1 1 0 0 0-1-1h-4a1 1 0 0 0-1 1v8"/><path d="M3 10a2 2 0 0 1 .709-1.528l7-5.999a2 2 0 0 1 2.582 0l7 5.999A2 2 0 0 1 21 10v9a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z"/>',
    book: '<path d="M2 3h6a4 4 0 0 1 4 4v14a3 3 0 0 0-3-3H2z"/><path d="M22 3h-6a4 4 0 0 0-4 4v14a3 3 0 0 1 3-3h7z"/>',
    code: '<path d="m16 18 6-6-6-6"/><path d="m8 6-6 6 6 6"/>',
    grid: '<rect width="7" height="7" x="3" y="3" rx="1"/><rect width="7" height="7" x="14" y="3" rx="1"/><rect width="7" height="7" x="14" y="14" rx="1"/><rect width="7" height="7" x="3" y="14" rx="1"/>',
    down: '<path d="m6 9 6 6 6-6"/>',
    right: '<path d="m9 18 6-6-6-6"/>',
    pencil: '<path d="M21.174 6.812a1 1 0 0 0-3.986-3.987L3.842 16.174a2 2 0 0 0-.5.83l-1.321 4.352a.5.5 0 0 0 .623.622l4.353-1.32a2 2 0 0 0 .83-.497z"/><path d="m15 5 4 4"/>',
    palette: '<circle cx="13.5" cy="6.5" r=".5" fill="currentColor"/><circle cx="17.5" cy="10.5" r=".5" fill="currentColor"/><circle cx="8.5" cy="7.5" r=".5" fill="currentColor"/><circle cx="6.5" cy="12.5" r=".5" fill="currentColor"/><path d="M12 2C6.5 2 2 6.5 2 12s4.5 10 10 10c.926 0 1.648-.746 1.648-1.688 0-.437-.18-.835-.437-1.125-.29-.289-.438-.652-.438-1.125a1.64 1.64 0 0 1 1.668-1.668h1.996c3.051 0 5.555-2.503 5.555-5.554C21.965 6.012 17.461 2 12 2z"/>',
    languages: '<path d="m5 8 6 6"/><path d="m4 14 6-6 2-3"/><path d="M2 5h12"/><path d="M7 2h1"/><path d="m22 22-5-10-5 10"/><path d="M14 18h6"/>',
    more: '<circle cx="12" cy="12" r="1"/><circle cx="19" cy="12" r="1"/><circle cx="5" cy="12" r="1"/>',
    threads: '<path d="M14 9a2 2 0 0 1-2 2H6l-4 4V4a2 2 0 0 1 2-2h8a2 2 0 0 1 2 2z"/><path d="M18 9h2a2 2 0 0 1 2 2v11l-4-4h-6a2 2 0 0 1-2-2v-1"/>',
    panel: '<rect width="18" height="18" x="3" y="3" rx="2"/><path d="M15 3v18"/>',
    history: '<path d="M3 12a9 9 0 1 0 9-9 9.75 9.75 0 0 0-6.74 2.74L3 8"/><path d="M3 3v5h5"/><path d="M12 7v5l4 2"/>',
    sun: '<circle cx="12" cy="12" r="4"/><path d="M12 2v2"/><path d="M12 20v2"/><path d="m4.93 4.93 1.41 1.41"/><path d="m17.66 17.66 1.41 1.41"/><path d="M2 12h2"/><path d="M20 12h2"/><path d="m6.34 17.66-1.41 1.41"/><path d="m19.07 4.93-1.41 1.41"/>',
    moon: '<path d="M12 3a6 6 0 0 0 9 9 9 9 0 1 1-9-9Z"/>',
    search: '<circle cx="11" cy="11" r="8"/><path d="m21 21-4.3-4.3"/>',
    x: '<path d="M18 6 6 18"/><path d="m6 6 12 12"/>',
    undo: '<path d="M9 14 4 9l5-5"/><path d="M4 9h10.5a5.5 5.5 0 0 1 5.5 5.5a5.5 5.5 0 0 1-5.5 5.5H11"/>',
    grip: '<circle cx="9" cy="12" r="1"/><circle cx="9" cy="5" r="1"/><circle cx="9" cy="19" r="1"/><circle cx="15" cy="12" r="1"/><circle cx="15" cy="5" r="1"/><circle cx="15" cy="19" r="1"/>',
    check: '<path d="M20 6 9 17l-5-5"/>',
    menu: '<path d="M4 12h16"/><path d="M4 6h16"/><path d="M4 18h16"/>',
    back: '<path d="m12 19-7-7 7-7"/><path d="M19 12H5"/>',
    copy: '<rect width="14" height="14" x="8" y="8" rx="2" ry="2"/><path d="M4 16c-1.1 0-2-.9-2-2V4c0-1.1.9-2 2-2h10c1.1 0 2 .9 2 2"/>',
    lock: '<rect width="18" height="11" x="3" y="11" rx="2" ry="2"/><path d="M7 11V7a5 5 0 0 1 10 0v4"/>',
    alert: '<path d="m21.73 18-8-14a2 2 0 0 0-3.48 0l-8 14A2 2 0 0 0 4 21h16a2 2 0 0 0 1.73-3"/><path d="M12 9v4"/><path d="M12 17h.01"/>',
    keyboard: '<path d="M10 8h.01"/><path d="M12 12h.01"/><path d="M14 8h.01"/><path d="M16 12h.01"/><path d="M18 8h.01"/><path d="M6 8h.01"/><path d="M7 16h10"/><path d="M8 12h.01"/><rect width="20" height="16" x="2" y="4" rx="2"/>',
    smile: '<circle cx="12" cy="12" r="10"/><path d="M8 14s1.5 2 4 2 4-2 4-2"/><path d="M9 9h.01"/><path d="M15 9h.01"/>',
    left: '<path d="m12 19-7-7 7-7"/><path d="M19 12H5"/>',
    rightArrow: '<path d="M5 12h14"/><path d="m12 5 7 7-7 7"/>',
    up: '<path d="m5 12 7-7 7 7"/><path d="M12 19V5"/>',
    downArrow: '<path d="M12 5v14"/><path d="m19 12-7 7-7-7"/>',
    image: '<rect width="18" height="18" x="3" y="3" rx="2" ry="2"/><circle cx="9" cy="9" r="2"/><path d="m21 15-3.086-3.086a2 2 0 0 0-2.828 0L6 21"/>',
    flow: '<rect width="8" height="8" x="3" y="3" rx="2"/><path d="M7 11v4a2 2 0 0 0 2 2h4"/><rect width="8" height="8" x="13" y="13" rx="2"/>',
    calendar: '<path d="M8 2v4"/><path d="M16 2v4"/><rect width="18" height="18" x="3" y="4" rx="2"/><path d="M3 10h18"/>',
    reload: '<path d="M3 12a9 9 0 0 1 9-9 9.75 9.75 0 0 1 6.74 2.74L21 8"/><path d="M21 3v5h-5"/><path d="M21 12a9 9 0 0 1-9 9 9.75 9.75 0 0 1-6.74-2.74L3 16"/><path d="M8 16H3v5"/>',
    play: '<polygon points="6 3 20 12 6 21 6 3"/>',
    monitor: '<rect width="20" height="14" x="2" y="3" rx="2"/><path d="M8 21h8"/><path d="M12 17v4"/>',
    phone: '<rect width="14" height="20" x="5" y="2" rx="2" ry="2"/><path d="M12 18h.01"/>',
    route: '<circle cx="6" cy="19" r="3"/><path d="M9 19h8.5a3.5 3.5 0 0 0 0-7h-11a3.5 3.5 0 0 1 0-7H15"/><circle cx="18" cy="5" r="3"/>',
    chevLeft: '<path d="m15 18-6-6 6-6"/>',
    save: '<path d="M15.2 3a2 2 0 0 1 1.4.6l3.8 3.8a2 2 0 0 1 .6 1.4V19a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2z"/><path d="M17 21v-7a1 1 0 0 0-1-1H8a1 1 0 0 0-1 1v7"/><path d="M7 3v4a1 1 0 0 0 1 1h7"/>',
    info: '<circle cx="12" cy="12" r="10"/><path d="M12 16v-4"/><path d="M12 8h.01"/>',
    exit: '<path d="M9 21H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h4"/><path d="m16 17 5-5-5-5"/><path d="M21 12H9"/>',
    restart: '<path d="M3 12a9 9 0 1 0 9-9 9.75 9.75 0 0 0-6.74 2.74L3 8"/><path d="M3 3v5h5"/>',
  };
  const ic = (name, size) => `<svg class="i" width="${size || 18}" height="${size || 18}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${ICON[name] || ""}</svg>`;

  /* ---------------------------------------------------------------- data */
  const scroll = () => $("#scroll");
  if (!window.Kit || !Kit.data || !Kit.data.screens || !Kit.data.screens.length) {
    const box = $("#scroll") || D.body;
    box.setAttribute("role", "alert");
    box.innerHTML = `<p>${esc(t("load.failed"))}</p><button class="btn2" type="button" id="reload-btn">${ic("reload", 16)}${esc(t("load.reload"))}</button>`;
    D.getElementById("reload-btn").addEventListener("click", () => location.reload());
    return;
  }
  const K = Kit.data;
  const TOK = K.catalog.tokens;
  const ITEMS = new Map();
  K.screens.forEach((item) => ITEMS.set(item.id, item));
  K.stories.forEach((item) => ITEMS.set(item.id, item));
  const COMMANDS = K.commands.filter((c) => c.setup);
  const WITH = COMMANDS.filter((c) => c.kit);
  const WITHOUT = COMMANDS.filter((c) => !c.kit);
  const BTN_HEX = { 1: "#5865f2", 2: "#424249", 3: "#00863a", 4: "#d22d39" };
  const ACCENTS = ["brand", "danger", "warning", "success", "muted"];
  const PICS = ["default", "nerd", "cake"];
  const VARIANT = {
    "pt-br": { counted: "Com contagem", editing: "Editando", subtitled: "Com subtítulo", several: "Várias", one: "Uma", with_parts: "Com partes", none_offered: "Sem sugestão", bullets: "Com marcadores", blocks: "Em blocos", collapsed: "Recolhida", searched: "Com busca", active: "Ativo", paused: "Pausado", with_actions: "Com ações", paged: "Com páginas", standard: "Padrão", described: "Com descrição", previewed: "Com prévia", looked_up: "Com foto", closing_note: "Com nota final", single: "Único", with_optionals: "Com opcionais", required: "Obrigatório", edited_by_field: "Editado pelo campo", saves: "Salva", value_select: "Valor", button_options: "Botões", multi_select: "Vários valores", channel_select: "Canal", selects: "Seletores", user_select: "Membro", modal_input: "Modal", title_content: "Título e texto", file_upload: "Arquivo", default_or_custom: "Padrão ou próprio", one_typed_value: "Valor digitado", member_picture: "Foto do membro", held: "Guardada", edited: "Editada", from_its_command: "Pelo comando", from_setup: "Pelo /setup", pictured: "Com imagem", own_picture: "Imagem própria", platform: "Plataforma", plain: "Simples", with_jobs: "Com tarefas", job_failed: "Tarefa com falha", disabled: "Desativado", on_card: "No card", gallery: "Galeria", many: "Vários", last: "O último", ends_a_setup: "Encerra o setup", beside_a_screen: "Ao lado de uma tela", warning: "Aviso", expired: "Expirado", closed: "Fechado", see_all: "Ver todos", unanswered: "Sem resposta", opens_a_screen: "Abre uma tela", beside_a_heading: "Ao lado do título", plain_lines: "Linhas simples", live: "Ao vivo", video: "Vídeo", unknown: "Desconhecida", on_review_and_panel: "Na revisão e no painel", find: "Pesquisar", state_change: "Mudança de estado", refused_roles: "Cargos recusados", part_edit: "Edição de uma parte", which_one: "Qual deles", answered: "Respondida", with_note: "Com nota", embed: "Embed", progress: "Com progresso", one_page: "Uma página", empty: "Vazio", card: "Card", field: "Campo", typed_again: "Digitado de novo", reply: "Resposta", refused: "Recusado", chosen: "Escolhida", modal: "Modal", checked: "Conferido", text: "Texto", group: "Grupo", list: "Lista", messages: "Mensagens", design_select: "Escolha de design", under_an_embed: "Embaixo de um embed", under_a_card: "Embaixo de um card", permissions: "Permissões" },
    "en-us": { counted: "Counted", editing: "Editing", subtitled: "Subtitled", several: "Several", one: "One", with_parts: "With parts", none_offered: "None offered", bullets: "Bullets", blocks: "Blocks", collapsed: "Collapsed", searched: "Searched", active: "Active", paused: "Paused", with_actions: "With actions", paged: "Paged", standard: "Standard", described: "Described", previewed: "Previewed", looked_up: "Looked up", closing_note: "Closing note", single: "Single", with_optionals: "With optionals", required: "Required", edited_by_field: "Edited by field", saves: "Saves", value_select: "Value", button_options: "Buttons", multi_select: "Several values", channel_select: "Channel", selects: "Selects", user_select: "Member", modal_input: "Modal", title_content: "Title and text", file_upload: "File", default_or_custom: "Default or custom", one_typed_value: "Typed value", member_picture: "Member picture", held: "Held", edited: "Edited", from_its_command: "From its command", from_setup: "From /setup", pictured: "Pictured", own_picture: "Own picture", platform: "Platform", plain: "Plain", with_jobs: "With jobs", job_failed: "Job failed", disabled: "Turned off", on_card: "On the card", gallery: "Gallery", many: "Many", last: "The last one", ends_a_setup: "Ends a setup", beside_a_screen: "Beside a screen", warning: "Warning", expired: "Expired", closed: "Closed", see_all: "See all", unanswered: "Unanswered", opens_a_screen: "Opens a screen", beside_a_heading: "Beside a heading", plain_lines: "Plain lines", live: "Live", video: "Video", unknown: "Unknown", on_review_and_panel: "On review and panel", find: "Find", state_change: "State change", refused_roles: "Refused roles", part_edit: "Part edit", which_one: "Which one", answered: "Answered", with_note: "With a note", embed: "Embed", progress: "With progress", one_page: "One page", empty: "Empty", card: "Card", field: "Field", typed_again: "Typed again", reply: "Reply", refused: "Refused", chosen: "Chosen", modal: "Modal", checked: "Checked", text: "Text", group: "Group", list: "List", messages: "Messages", design_select: "Design pick", under_an_embed: "Under an embed", under_a_card: "Under a card", permissions: "Permissions" },
  };
  const STATE = {
    "pt-br": { empty: "Vazio", filled: "Preenchido", intro: "Introdução", block_all: "Bloquear todos", block_some: "Bloquear alguns", card_one: "Card com uma", card_three: "Card com três", default: "Padrão", modal: "Modal", screen_empty: "Tela vazia", screen_full: "Tela cheia", screen_one: "Tela com uma", screen_two: "Tela com duas", screen: "Tela", typed: "Digitado", none: "Nenhuma", full: "Cheia", one: "Uma", two: "Duas", after_back: "Depois de Voltar", after_pause: "Depois de Pausar", panel: "Painel", pause_notice: "Aviso da pausa", question: "Pergunta", after_delete: "Depois de apagar", first: "Primeira página", next: "Próxima página", sent: "Enviado", custom: "Próprio", asked: "Perguntado", unanswered: "Sem resposta", card: "Card", found: "Encontrado", pick: "Escolha", outcome: "Resultado", refused: "Recusado", fixed: "Corrigido" },
    "en-us": { empty: "Empty", filled: "Filled", intro: "Intro", block_all: "Block all", block_some: "Block some", card_one: "Card with one", card_three: "Card with three", default: "Default", modal: "Modal", screen_empty: "Empty screen", screen_full: "Full screen", screen_one: "Screen with one", screen_two: "Screen with two", screen: "Screen", typed: "Typed", none: "None", full: "Full", one: "One", two: "Two", after_back: "After Back", after_pause: "After Pause", panel: "Panel", pause_notice: "Pause notice", question: "Question", after_delete: "After delete", first: "First page", next: "Next page", sent: "Sent", custom: "Custom", asked: "Asked", unanswered: "Unanswered", card: "Card", found: "Found", pick: "Pick", outcome: "Outcome", refused: "Refused", fixed: "Fixed" },
  };
  const low = (text) => String(text).replace(/^./, (c) => c.toLowerCase());
  const cap = (text) => String(text).replace(/^./, (c) => c.toUpperCase());
  const humanize = (id) => String(id || "").replace(/_/g, " ").replace(/^./, (c) => c.toUpperCase());
  const pathName = (path) => { const v = t("paths." + path); return v === "paths." + path ? humanize(path) : v; };
  const variantName = (id) => (VARIANT[LOCALE][id] || humanize(id));
  const stateName = (id) => (STATE[LOCALE][id] || humanize(id));
  const slug = (name) => String(name).toLowerCase().replace(/\s+/g, "-");
  const cmdName = (key) => { const c = Kit.command(key); return c ? c.name[LOCALE] || c.name["pt-br"] : key; };
  const compOf = (item) => (item.screen_component !== undefined ? item.screen_component : item.component) || "";
  const compName = (id) => { const c = Kit.component(id); return c ? Kit.t(c.name, LOCALE) : humanize(id); };
  const plainProse = (text) => Kit.t(text || "", LOCALE).replace(/\s*\([^()]*(?:\.py|\b_[a-z]|[a-z]_[a-z]|\(\))[^()]*\)/g, "").replace(/`([^`]*)`/g, "$1").replace(/\s*\(?\b[a-z_]+\(\)\)?/g, "").replace(/\s+([,.;])/g, "$1");
  function screenName(item) {
    if (item.name) return item.name[LOCALE] || item.name[item.locale] || item.name["pt-br"];
    if (item.story) return item.state ? stateName(item.state) : variantName(item.variant);
    return item.id;
  }
  function counterpart(item) {
    const swap = item.id.replace(/\.(pt-br|en-us)(#|$)/, (m, l, end) => `.${other(l)}${end}`);
    return swap !== item.id ? ITEMS.get(swap) || null : null;
  }
  function flow(command, path) {
    const own = Kit.pathsOf(command, LOCALE)[path] || [];
    if (own.length) return { list: own, fallback: false };
    const twin = other(LOCALE);
    return { list: Kit.pathsOf(command, twin)[path] || [], fallback: true, shownIn: twin };
  }
  const hasPath = (command, path) => Boolean(path && (Kit.pathsOf(command, "pt-br")[path] || Kit.pathsOf(command, "en-us")[path]));
  const mainPath = (command) => { const paths = allPaths(command); return paths.includes("setup_happy") ? "setup_happy" : paths.sort()[0]; };
  const pathKind = (p) => (p.startsWith("setup") ? "setup" : p.startsWith("member") ? "member" : "panel");
  function allPaths(command) { return [...new Set([...Object.keys(Kit.pathsOf(command, "pt-br")), ...Object.keys(Kit.pathsOf(command, "en-us"))])]; }
  function pathGroups(command) {
    const all = allPaths(command).sort();
    const main = mainPath(command);
    const of = (kind) => all.filter((p) => pathKind(p) === kind);
    const setup = of("setup").sort((a, b) => (a === main ? -1 : b === main ? 1 : 0));
    return [{ id: "setup", list: setup }, { id: "panel", list: of("panel") }, { id: "member", list: of("member") }].filter((g) => g.list.length);
  }
  const pathHref = (command, path) => (!path || path === mainPath(command) ? href("c", command) : href("c", command, path));
  const keyOf = (item) => `${item.screen}${item.label ? "+" + item.label : ""}`;
  const PLAY = window.KeikoPlay && window.KeikoPlay.commands ? window.KeikoPlay : null;
  const flag = (locale) => Kit.inline(locale === "en-us" ? "🇺🇸" : "🇧🇷", "pt-br");
  const pictureUrl = (key) => (TOK.pictures[key] || {}).url;
  function pictureSrc(url) {
    const probe = D.createElement("div");
    probe.innerHTML = Kit.html({ components: [{ type: 11, media: { url } }] }, { locale: "pt-br" });
    const img = probe.querySelector("img");
    return img ? img.getAttribute("src") : "";
  }
  const PIC_SRC = Object.fromEntries(PICS.map((k) => [k, pictureSrc(pictureUrl(k))]));

  /* ---------------------------------------------------------------- state */
  const S = {
    route: { kind: "home" },
    selected: null,
    pending: null,
    navOpen: false,
    paneOpen: false,
    paneHidden: false,
    scopeAll: false,
    changes: [],
    seq: 0,
    search: "",
    pair: new Set(),
    tasks: { text: false, colour: false, order: false },
    variant: {},
    collapsed: { without: true },
    langOpen: false,
    rulesOpen: false,
    device: store.get("kds.device") === "phone" ? "phone" : "desktop",
    play: null,
    playFrom: null,
    review: null,
    saved: null,
  };
  try { Object.assign(S.tasks, JSON.parse(store.get("kds.tasks") || "{}")); } catch (e) { /* keep defaults */ }

  /* ---------------------------------------------------------------- text helpers */
  const EMO = /(?:[\u{1F1E6}-\u{1F1FF}]{2}|[#*0-9]\uFE0F?\u20E3|\p{Extended_Pictographic}(?:\uFE0F|[\u{1F3FB}-\u{1F3FF}])?(?:\u200D\p{Extended_Pictographic}\uFE0F?)*)/gu;
  const emojisIn = (text) => (String(text || "").match(EMO) || []).map((e) => e.replace(/\uFE0F/g, ""));
  function plainOf(raw, locale) {
    const names = K.names[locale || LOCALE] || {};
    return String(raw || "")
      .split("\n").map((line) => line.replace(/^#{1,3} /, "").replace(/^-# /, "").replace(/^> ?/, "").replace(/^\s*[-*] /, "")).join(" ")
      .replace(/<@&?!?\d+>|<#\d+>/g, (m) => names[m] || m)
      .replace(/<\/([^:>]+):\d+>/g, "/$1").replace(/<t:\d+(?::\w)?>/g, "")
      .replace(/\*\*|__|~~|\|\||`/g, "").replace(/\\([*_~`|>#-])/g, "$1").replace(/\s+/g, " ").trim();
  }
  const short = (text, n) => { const s = String(text); return s.length > (n || 28) ? s.slice(0, (n || 28) - 1).trimEnd() + "…" : s; };
  /* Two texts cut to where they differ, so a change near the end still reads as a change. */
  function clipped(a, b, n) {
    const size = n || 28;
    if (short(a, size) !== short(b, size)) return [short(a, size), short(b, size)];
    let at = 0;
    while (at < a.length && a[at] === b[at]) at += 1;
    const from = Math.max(0, at - 12);
    const cut = (text) => short((from ? "…" : "") + text.slice(from).trimStart(), size + 8);
    return [cut(a), cut(b)];
  }
  const withEmoji = (text) => Kit.inline(String(text || "").replace(/[*_~`|\\]/g, (c) => "\\" + c), LOCALE);

  function walkStrings(node, path, fn) {
    if (typeof node === "string") { fn(path, node); return; }
    if (Array.isArray(node)) { node.forEach((v, i) => walkStrings(v, path ? `${path}.${i}` : String(i), fn)); return; }
    if (node && typeof node === "object") {
      Object.keys(node).forEach((key) => {
        if (["url", "custom_id", "id", "emoji", "media", "value"].includes(key) && !(key === "value" && /fields\.\d+$/.test(path))) return;
        walkStrings(node[key], path ? `${path}.${key}` : key, fn);
      });
    }
  }
  function walkObjects(node, path, fn) {
    if (Array.isArray(node)) node.forEach((v, i) => walkObjects(v, path ? `${path}.${i}` : String(i), fn));
    else if (node && typeof node === "object") {
      fn(path, node);
      Object.keys(node).forEach((key) => { if (node[key] && typeof node[key] === "object") walkObjects(node[key], path ? `${path}.${key}` : key, fn); });
    }
  }
  const rootOf = (patch) => (patch.obj === "tokens" ? TOK : ITEMS.get(patch.id).payload);
  const getAt = (patch) => Kit.at(rootOf(patch), patch.path);
  function setAt(patch, value) {
    const root = rootOf(patch);
    const keys = patch.path.split(".");
    const last = keys.pop();
    const parent = keys.reduce((node, key) => node[/^\d+$/.test(key) ? Number(key) : key], root);
    if (value === undefined) delete parent[last]; else parent[/^\d+$/.test(last) ? Number(last) : last] = clone(value);
  }

  /* ---------------------------------------------------------------- routes */
  const href = (...parts) => "#" + parts.filter((p) => p !== null && p !== undefined).map((p) => encodeURIComponent(p)).join("/");
  function readRoute() {
    const parts = location.hash.replace(/^#/, "").split("/").filter(Boolean).map((p) => { try { return decodeURIComponent(p); } catch (e) { return p; } });
    const [a, b, c] = parts;
    if (a === "c" && b && Kit.command(b)) return { kind: "channel", command: b, path: c && c !== mainPath(b) && hasPath(b, c) ? c : null };
    if (a === "fluxos") return { kind: "flows", command: b && Kit.command(b) && Kit.command(b).kit ? b : null, path: b && c && hasPath(b, c) ? c : null };
    if (a === "jogar" && b && Kit.command(b) && Kit.command(b).kit) return { kind: "play", command: b, path: hasPath(b, c) ? c : mainPath(b) };
    if (a === "componentes") return { kind: "components", comp: b && Kit.component(b) ? b : null };
    if (a === "estilo") return { kind: "style" };
    if (a === "agentes") return { kind: "agents", item: b && ITEMS.has(b) ? b : null };
    return { kind: "home" };
  }
  const go = (hash) => { if (location.hash === hash) render(); else location.hash = hash; };

  /* ---------------------------------------------------------------- shell */
  function shell() {
    $("#app").innerHTML = `
      <nav class="rail" aria-label="${esc(t("nav.channels"))}">
        <a class="rail-item tip-right" href="#inicio" data-tip="${esc(t("server.name"))}" aria-label="${esc(t("server.name"))}">
          <span class="rail-pill"></span><img src="${K.avatar}" alt=""><span class="rail-badge num" id="rail-badge" hidden></span></a>
        <div class="rail-sep"></div>
        <a class="rail-soon tip-right" href="#fluxos" id="rail-flows" data-tip="${esc(t("nav.flows"))}" aria-label="${esc(t("nav.flows"))}">${ic("flow", 20)}</a>
      </nav>
      <aside class="side" aria-label="${esc(t("nav.channels"))}">
        <div class="server"><span class="server-name">${esc(t("server.name"))}</span>
          <button class="ib side-close" type="button" id="side-close" aria-label="${esc(t("nav.close"))}">${ic("x")}</button></div>
        <div class="channels" id="channels"></div>
        <div class="me"><span class="me-face">${esc(t("server.you").slice(0, 1))}</span>
          <span class="me-text"><span class="me-name">${esc(t("server.you"))}</span><span class="me-role">${esc(t("server.role"))}</span></span></div>
      </aside>
      <div class="work" id="work">
        <header class="top" id="top"></header>
        <main class="main" id="main"><div class="mtitle" id="mtitle"></div><div class="pathbar" id="pathbar" hidden></div><div class="scroll" id="scroll" tabindex="-1"></div><div class="composer" id="composer"></div></main>
        <aside class="pane" id="pane" aria-label="${esc(t("pane.onScreen"))}"></aside>
      </div>
      <div class="nav-scrim" id="nav-scrim"></div>`;
  }

  function channelRow(o) {
    const cur = o.current ? ' aria-current="page"' : "";
    const count = o.count ? `<span class="ch-count num" aria-label="${esc(t("changes.count", { n: o.count }))}">${o.count}</span>` : "";
    return `<a class="ch${o.count ? " unread" : ""}${o.locked ? " locked" : ""}" href="${o.href}"${cur}>${ic(o.icon, 18)}<span class="ch-name">${esc(o.name)}</span>${count}</a>`;
  }
  function changesFor(command) { return S.changes.filter((c) => c.commands.includes(command)).length; }
  function buildChannels() {
    const r = S.route;
    const rows = [];
    const cat = (id, label, count, list) => {
      const open = !S.collapsed[id];
      rows.push(`<button class="cat" type="button" aria-expanded="${open}" data-cat="${id}">${ic("down", 12)}<span>${esc(label)}</span>${count !== undefined ? ` <span class="num">${count}</span>` : ""}</button>`);
      list.forEach((o) => { if (open || o.current) rows.push(channelRow(o)); });
    };
    rows.push(channelRow({ href: "#inicio", icon: "home", name: t("nav.home"), current: r.kind === "home" }));
    rows.push(channelRow({ href: "#fluxos", icon: "flow", name: t("nav.flowsChannel"), current: r.kind === "flows" && !r.command }));
    cat("commands", t("nav.commands"), undefined, WITH.map((c) => ({ href: href("c", c.key), icon: "hash", name: slug(c.name[LOCALE]), current: (r.kind === "channel" || r.kind === "play" || r.kind === "flows") && r.command === c.key, count: changesFor(c.key) })));
    if (WITHOUT.length) cat("without", t("nav.noScreens"), WITHOUT.length, WITHOUT.map((c) => ({ href: href("c", c.key), icon: "lock", name: slug(c.name[LOCALE]), current: r.kind === "channel" && r.command === c.key, locked: true })));
    cat("library", t("nav.library"), undefined, [
      { href: "#componentes", icon: "grid", name: t("nav.components"), current: r.kind === "components" },
      { href: "#estilo", icon: "book", name: t("nav.style"), current: r.kind === "style" },
    ]);
    cat("agents", t("nav.forAgents"), undefined, [{ href: "#agentes", icon: "code", name: t("nav.agents"), current: r.kind === "agents" }]);
    $("#channels").innerHTML = rows.join("");
    const badge = $("#rail-badge");
    badge.hidden = !S.changes.length;
    badge.textContent = S.changes.length;
  }

  /* ---------------------------------------------------------------- header */
  function themeNow() {
    const set = ROOT.dataset.theme;
    if (set === "light" || set === "dark") return set;
    return matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light";
  }
  function langHTML() {
    const opts = ["pt-br", "en-us"].map((l) => `<button class="lang-opt" type="button" role="option" data-lang="${l}" aria-selected="${l === LOCALE}">
      <span class="flag">${flag(l)}</span><span>${esc(t("lang." + l))}</span>${l === LOCALE ? ic("check", 16) : ""}</button>`).join("");
    return `<div class="lang" id="lang">
      <button class="lang-trigger" type="button" id="lang-trigger" aria-haspopup="listbox" aria-expanded="${S.langOpen}" aria-label="${esc(t("lang.title"))}: ${esc(t("lang." + LOCALE))}">
        <span class="flag">${flag(LOCALE)}</span><span class="lang-name">${esc(t("lang." + LOCALE))}</span>${ic("down", 16)}</button>
      <div class="lang-list" role="listbox" aria-label="${esc(t("lang.title"))}" ${S.langOpen ? "" : "hidden"}>
        <div class="lang-head">${esc(t("lang.title"))}</div>${opts}</div></div>`;
  }
  function buildTop(view) {
    const n = S.changes.length;
    const crumbs = (view.crumbs || []).map((c) => `<span class="top-crumb">${c.href ? `<a href="${c.href}">${esc(c.label)}</a>` : esc(c.label)}${ic("right", 14)}</span>`).join("");
    const topic = view.topic ? `<span class="top-topic">${esc(view.topic)}</span>` : "";
    const details = view.pane ? `<button class="ib tip-below" type="button" id="pane-btn" data-tip="${esc(t("header.details"))}" aria-label="${esc(t("header.details"))}" aria-pressed="${paneVisible()}">${ic("panel")}</button>` : "";
    const theme = themeNow() === "dark" ? "light" : "dark";
    $("#top").innerHTML = `
      <button class="ib menu-btn" type="button" id="menu-btn" aria-label="${esc(t("header.menu"))}">${ic("menu")}</button>
      <div class="top-title">${crumbs}${ic(view.icon || "hash", 20)}<span class="top-name">${esc(view.title)}</span>${topic}</div>
      <div class="top-tools">
        <div class="search" role="search">${ic("search", 16)}
          <input id="search" type="search" placeholder="${esc(t("header.search"))}" value="${esc(S.search)}" autocomplete="off" aria-label="${esc(t("search.label"))}">
          ${S.search ? `<button type="button" id="search-clear" aria-label="${esc(t("search.clear"))}">${ic("x", 16)}</button>` : ""}</div>
        ${details}
        ${saveHTML(n)}
        ${langHTML()}
        <button class="ib tip-below tip-left" type="button" id="theme-btn" data-tip="${esc(t("header." + theme))}" aria-label="${esc(t("header." + theme))}">${ic(theme === "light" ? "sun" : "moon")}</button>
      </div>`;
    const mt = $("#mtitle");
    mt.hidden = !view.title;
    const crumbText = (view.crumbs || []).map((c) => `<span class="crumb">${esc(c.label)} ›</span>`).join(" ");
    mt.innerHTML = `${ic(view.icon || "hash", 18)}${crumbText}<span>${esc(view.title)}</span>`;
  }
  function saveHTML(n) {
    const reason = n ? (n === 1 ? t("save.one") : t("save.count", { n })) : t("save.none");
    return `<button class="savebtn tip-below tip-left" type="button" id="save-btn" aria-haspopup="dialog" aria-disabled="${n ? "false" : "true"}"
      data-tip="${esc(reason)}" aria-label="${esc(t("save.label"))}: ${esc(reason)}">${ic("save", 16)}<span class="lbl">${esc(t("save.label"))}</span><span class="n num">${n || ""}</span></button>`;
  }
  const narrow = () => innerWidth < 1180;
  const phone = () => innerWidth <= 760;
  const paneVisible = () => (narrow() ? S.paneOpen : !S.paneHidden);

  /* ---------------------------------------------------------------- messages */
  function chatWidth() { const box = scroll(); return ((box && box.clientWidth) || innerWidth) - 32; }
  function pairLayout() {
    const w = chatWidth();
    const half = Math.floor((w - 12) / 2);
    if (S.device === "phone") return { side: half >= 380, width: "phone" };
    if (half >= 380) return { side: true, width: Math.min(580, half) };
    return { side: false, width: w < 600 ? "phone" : 580 };
  }
  function renderWidth(mode) {
    if (mode === "pair") return pairLayout().width;
    return S.device === "phone" || chatWidth() < 600 ? "phone" : 580;
  }
  function stageNode(item, paired) {
    const stage = D.createElement("div");
    stage.className = "stage";
    stage.dataset.id = item.id;
    stage.innerHTML = (paired ? `<div class="stage-label">${esc(t("lang." + item.locale))}</div>` : "") + '<div class="stage-r"></div>';
    Kit.render(stage.lastElementChild, item, { locale: item.locale, width: renderWidth(paired ? "pair" : ""), focus: item.story && item.about !== "away" ? true : undefined });
    markPending(stage.lastElementChild, item.id);
    return stage;
  }

  /* pending changes drawn on a render: the parts a change touched, outlined and named */
  function changedPatches(id) {
    const out = [];
    S.changes.forEach((c) => c.patches.forEach((p) => { if (p.obj !== "tokens" && p.id === id) out.push(p); }));
    return out;
  }
  function changedLines(patch) {
    if (typeof patch.before !== "string" || typeof patch.after !== "string") return null;
    const a = patch.before.split("\n");
    const b = patch.after.split("\n");
    if (a.length !== b.length) return null;
    return a.map((line, i) => (line !== b[i] ? i : -1)).filter((i) => i >= 0);
  }
  function markChanged(root, patches, cls) {
    patches.forEach((patch) => {
      let p = patch.path;
      let hits = [];
      while (p) {
        hits = $$(`[data-kit-path="${CSS.escape(p)}"]`, root);
        if (hits.length) break;
        if (!p.includes(".")) break;
        p = p.slice(0, p.lastIndexOf("."));
      }
      let lines = hits.filter((h) => h.hasAttribute("data-kit-line"));
      const which = p === patch.path ? changedLines(patch) : null;
      if (lines.length && which && which.length) {
        const only = lines.filter((h) => { const [from, to] = range(h.getAttribute("data-kit-line")); return which.some((i) => i >= from && i <= to); });
        if (only.length) lines = only;
      }
      (lines.length ? lines : hits.slice(0, 1)).forEach((h) => h.classList.add(cls));
    });
  }
  function markPending(root, id) {
    const patches = changedPatches(id);
    if (patches.length) markChanged(root, patches, "pend");
  }
  function pendingCount(id) { return S.changes.filter((c) => c.patches.some((p) => p.obj !== "tokens" && p.id === id)).length; }
  function refreshDividers() {
    $$(".divider[data-for]").forEach((d) => {
      const n = pendingCount(d.dataset.for);
      const tag = d.querySelector(".pend-tag");
      if (tag) tag.textContent = n ? (n === 1 ? t("pending.one") : t("pending.many", { n })) : "";
      if (tag) tag.hidden = !n;
    });
  }
  function canPlay(item) { return Boolean(PLAY && item && item.command && PLAY.commands[item.command]); }
  function toolsHTML(item) {
    const twin = counterpart(item);
    const open = S.pair.has(item.id);
    const toEn = item.locale === "pt-br";
    const label = !twin ? t(toEn ? "tools.noEn" : "tools.noPt") : open ? t("tools.closeOther") : t(toEn ? "tools.inEn" : "tools.inPt");
    return `<div class="tools" role="toolbar" aria-label="${esc(screenName(item))}">
      <button class="ib" type="button" data-act="edit" data-tip="${esc(t("tools.edit"))}" aria-label="${esc(t("tools.edit"))}">${ic("pencil")}</button>
      <button class="ib" type="button" data-act="colours" data-tip="${esc(t("tools.colours"))}" aria-label="${esc(t("tools.colours"))}" aria-haspopup="menu">${ic("palette")}</button>
      <button class="ib" type="button" data-act="pair" data-tip="${esc(label)}" aria-label="${esc(label)}" aria-pressed="${open}" ${twin ? "" : "disabled"}>${ic("languages")}</button>
      ${canPlay(item) ? `<button class="ib" type="button" data-act="play" data-tip="${esc(t("tools.play"))}" aria-label="${esc(t("tools.play"))}">${ic("play")}</button>` : ""}
      <button class="ib tip-left" type="button" data-act="more" data-tip="${esc(t("tools.more"))}" aria-label="${esc(t("tools.more"))}" aria-haspopup="menu">${ic("more")}</button>
    </div>`;
  }
  function messageNode(item) {
    const m = D.createElement("div");
    m.className = "m";
    m.dataset.id = item.id;
    m.tabIndex = 0;
    m.setAttribute("role", "article");
    m.setAttribute("aria-label", screenName(item));
    const twin = S.pair.has(item.id) && counterpart(item);
    const stages = D.createElement("div");
    stages.className = "stages" + (twin ? " two" : "");
    stages.appendChild(stageNode(item, Boolean(twin)));
    if (twin) {
      stages.appendChild(stageNode(twin, true));
      if (!pairLayout().side) stages.classList.add("stack");
    }
    m.appendChild(stages);
    m.insertAdjacentHTML("beforeend", toolsHTML(item));
    return m;
  }
  function refreshItems(ids) {
    const set = new Set(ids);
    if (EDITOR && set.has(EDITOR.unit.stage.dataset.id)) { EDITOR.box.remove(); EDITOR = null; }
    $$(".stage").forEach((stage) => {
      if (!set.has(stage.dataset.id)) return;
      const item = ITEMS.get(stage.dataset.id);
      const paired = Boolean(stage.querySelector(".stage-label"));
      Kit.render(stage.querySelector(".stage-r"), item, { locale: item.locale, width: renderWidth(paired ? "pair" : ""), focus: item.story && item.about !== "away" ? true : undefined });
      markPending(stage.querySelector(".stage-r"), item.id);
    });
    refreshDividers();
    placeGrips();
    buildPane();
  }
  const divider = (n, label, id) => {
    const p = id ? pendingCount(id) : 0;
    const tag = id ? `<span class="pend-tag"${p ? "" : " hidden"}>${p ? esc(p === 1 ? t("pending.one") : t("pending.many", { n: p })) : ""}</span>` : "";
    return `<div class="divider" role="separator"${id ? ` data-for="${esc(id)}"` : ""}><span><span class="num">${n}</span> · ${esc(label)}</span>${tag}</div>`;
  };

  /* ---------------------------------------------------------------- views */
  function viewHome() {
    const done = (k) => S.tasks[k];
    const task = (k, title, line, target) => `<div class="task${done(k) ? " done" : ""}"><span class="box">${done(k) ? ic("check", 14) : ""}</span>
      <span class="txt"><b>${esc(title)}</b><span>${esc(line)}</span></span>
      ${done(k) ? `<span class="muted">${esc(t("home.done"))}</span>` : `<button class="btn2" type="button" data-show="${k}" data-target="${esc(target)}">${esc(t("home.show"))}</button>`}</div>`;
    const tiles = WITH.map((c) => {
      const paths = Object.fromEntries(allPaths(c.key).map((p) => [p, flow(c.key, p).list]));
      const count = Object.values(paths).reduce((n, list) => n + list.length, 0);
      const pend = changesFor(c.key);
      const pendText = pend ? ` · ${pend === 1 ? t("home.pendingOne") : t("home.pending", { n: pend })}` : "";
      return `<a class="tile" href="${href("c", c.key)}"><div class="thumb-wrap" data-thumb="${esc(c.key)}"><div class="thumb-in"></div></div>
        <div class="tile-text"><b>#${esc(slug(c.name[LOCALE]))}</b><span>${esc(t("home.stats", { s: count, t: Object.keys(paths).length }))}${esc(pendText)}</span></div></a>`;
    }).join("");
    const without = WITHOUT.map((c) => `<a class="tlink" href="${href("c", c.key)}">${esc(c.name[LOCALE])}</a>`).join(", ");
    const html = `<div class="doc">
      <div class="doc-head"><img src="${K.avatar}" alt=""><div><h1>${esc(t("server.name"))}</h1><p>${esc(t("home.line"))}</p></div></div>
      <section class="sec"><h2>${esc(t("home.tasks"))}</h2>
        ${task("text", t("home.task1"), t("home.task1d"), "text")}${task("colour", t("home.task2"), t("home.task2d"), "colour")}${task("order", t("home.task3"), t("home.task3d"), "order")}</section>
      <section class="sec"><h2>${esc(t("home.commands"))}</h2><div class="tiles">${tiles}</div></section>
      ${WITHOUT.length ? `<section class="sec"><h2>${esc(t("home.without"))} <span class="muted num">${WITHOUT.length}</span></h2><p class="plain-list">${without}</p></section>` : ""}
      <section class="sec"><div class="soon"><span class="mark">${ic("flow", 20)}</span><span class="txt"><b>${esc(t("home.flowsTitle"))}</b><span>${esc(t("home.flowsLine"))}</span></span>
        <a class="btn2" href="#fluxos">${esc(t("home.flowsOpen"))}</a></div></section>
    </div>`;
    return {
      title: t("nav.home"), icon: "home", html, pane: false, composer: false,
      after() {
        $$("[data-thumb]").forEach((box) => {
          const intro = flow(box.dataset.thumb, mainPath(box.dataset.thumb)).list[0];
          if (intro) Kit.render(box.firstElementChild, intro, { locale: intro.locale, width: 580 });
        });
      },
    };
  }

  function viewChannel(r) {
    const cmd = Kit.command(r.command);
    const name = cmd.name[LOCALE];
    const chan = slug(name);
    const topic = Kit.copyOf(`${cmd.key}.command.setup.description`, LOCALE) || "";
    if (!cmd.kit) {
      return {
        title: chan, icon: "lock", topic, pane: false, composer: false,
        html: `<div class="welcome"><span class="welcome-mark">${ic("lock", 28)}</span><h1>${esc(name)}</h1><p>${esc(topic)}</p></div>
          <div class="empty"><p>${esc(t("channel.empty", { name }))}</p><a class="btn2" href="#inicio">${esc(t("channel.goHome"))}</a></div>`,
      };
    }
    const path = r.path || mainPath(cmd.key);
    const { list, fallback, shownIn } = flow(cmd.key, path);
    const kind = pathKind(path);
    const line = list.length === 1 ? t("channel.pathOne", { p: pathName(path) }) : t("channel.pathLine", { p: pathName(path), n: list.length });
    const head = `<div class="welcome"><span class="welcome-mark">${ic("hash", 32)}</span><h1>${esc(name)}</h1><p>${esc(topic)}</p>
      <p class="note">${esc(line)} ${esc(t("channel.explainKind." + kind))}</p>
      ${fallback && list.length ? `<p class="fallback">${ic("languages", 16)}${esc(t("channel.fallback." + shownIn))}</p>` : ""}</div>`;
    return {
      title: chan, icon: "hash", topic, pathbar: { command: cmd.key, path },
      pane: true, composer: true, html: head + '<div class="chat" id="chat"></div>',
      after() {
        const chat = $("#chat");
        list.forEach((item, i) => {
          chat.insertAdjacentHTML("beforeend", divider(i + 1, screenName(item), item.id));
          chat.appendChild(messageNode(item));
        });
      },
    };
  }

  /* ---------------------------------------------------------------- the channel's own header: path, width, flow, play */
  function pathbarHTML(command, path) {
    const groups = pathGroups(command);
    const flat = groups.flatMap((g) => g.list);
    const at = flat.indexOf(path);
    const group = groups.find((g) => g.list.includes(path)) || groups[0];
    const n = flow(command, path).list.length;
    const prev = at > 0 ? flat[at - 1] : null;
    const next = at < flat.length - 1 ? flat[at + 1] : null;
    const step = (to, icon, label) => to
      ? `<a class="ib tip-below" href="${pathHref(command, to)}" data-tip="${esc(label)}: ${esc(pathName(to))}" aria-label="${esc(label)}: ${esc(pathName(to))}">${ic(icon)}</a>`
      : `<button class="ib tip-below" type="button" aria-disabled="true" data-tip="${esc(t("paths.none"))}" aria-label="${esc(label)}">${ic(icon)}</button>`;
    const dev = (id, icon) => `<button class="tip-below" type="button" data-device="${id}" aria-pressed="${S.device === id}" aria-label="${esc(t("device." + id))}" data-tip="${esc(t("device." + id))}">${ic(icon, 16)}<span aria-hidden="true">${esc(t("device." + id))}</span></button>`;
    return `<div class="pb-paths">
        ${step(prev, "chevLeft", t("paths.prev"))}
        <button class="path-trigger" type="button" id="path-trigger" aria-haspopup="listbox" aria-expanded="false" aria-label="${esc(t("paths.label"))}: ${esc(pathName(path))}">
          ${ic("route", 16)}<span class="pt-group">${esc(t("paths.group." + group.id))}</span><span class="pt-name">${esc(pathName(path))}</span><span class="pt-n num">${esc(n === 1 ? t("channel.screen") : t("channel.screens", { n }))}</span>${ic("down", 16)}</button>
        ${step(next, "right", t("paths.next"))}
      </div>
      <span class="pb-grow"></span>
      <div class="seg pb-device" role="group" aria-label="${esc(t("device.label"))}">${dev("desktop", "monitor")}${dev("phone", "phone")}</div>
      <a class="tbtn" href="${href("fluxos", command, path)}">${ic("flow", 16)}<span class="lbl">${esc(t("pathbar.flow"))}</span></a>
      ${PLAY && PLAY.commands[command] ? `<a class="tbtn" href="${href("jogar", command, path)}" id="play-btn">${ic("play", 16)}<span class="lbl">${esc(t("pathbar.play"))}</span></a>` : ""}`;
  }
  function openPaths() {
    const r = S.route;
    const anchor = $("#path-trigger");
    if (!anchor || r.kind !== "channel") return;
    const cur = r.path || mainPath(r.command);
    const groups = pathGroups(r.command);
    const rows = groups.map((g) => `<div class="pl-head" role="presentation">${esc(t("paths.group." + g.id))}<span class="num">${g.list.length}</span></div>` + g.list.map((p) => {
      const f = flow(r.command, p);
      const only = f.fallback && f.list.length ? `<span class="pl-note">${esc(t("paths.only." + f.shownIn))}</span>` : "";
      return `<a class="pl-opt" role="option" aria-selected="${p === cur}" href="${pathHref(r.command, p)}"><span class="pl-name">${esc(pathName(p))}</span>${only}
        <span class="pl-n num">${esc(f.list.length === 1 ? t("channel.screen") : t("channel.screens", { n: f.list.length }))}</span><span class="pl-check">${p === cur ? ic("check", 16) : ""}</span></a>`;
    }).join("")).join("");
    const pop = popAt(anchor, `<div class="pop-head"><h2>${esc(t("paths.title", { c: slug(cmdName(r.command)) }))}</h2><button class="ib" type="button" data-close aria-label="${esc(t("flow.close"))}">${ic("x")}</button></div>
      <div class="pop-body" role="listbox" aria-label="${esc(t("paths.label"))}">${rows}</div>`, "paths-pop", "left");
    const f = pop.querySelector('.pl-opt[aria-selected="true"]') || pop.querySelector(".pl-opt");
    if (f) { f.focus(); f.scrollIntoView({ block: "nearest" }); }
  }

  function storyGroups(comp) {
    const out = {};
    Kit.storiesOf(comp, "pt-br").forEach((s) => { (out[s.variant] = out[s.variant] || []).push(s); });
    Object.values(out).forEach((list) => list.sort((a, b) => a.order - b.order));
    return out;
  }
  const usedOn = (comp) => K.screens.filter((s) => s.component === comp && s.locale === "pt-br").length;
  function exampleOf(comp) {
    const groups = storyGroups(comp);
    const first = Object.values(groups)[0];
    if (first) {
      const pick = first.find((s) => s.about === "screen") || first[0];
      return localised(pick);
    }
    const screen = K.screens.find((s) => s.component === comp && s.locale === LOCALE) || K.screens.find((s) => s.component === comp);
    return screen || null;
  }
  const localised = (item) => (item.locale === LOCALE ? item : counterpart(item) || item);
  function viewComponents(r) {
    const ids = Object.keys(K.catalog.components);
    if (!r.comp) {
      const shown = ids.filter((id) => exampleOf(id));
      const bare = ids.filter((id) => !exampleOf(id));
      const posts = shown.map((id) => {
        const c = Kit.component(id);
        const nv = Object.keys(c.variants || {}).length;
        const used = usedOn(id);
        return `<a class="tile post" href="${href("componentes", id)}"><div class="thumb-wrap" data-example="${esc(id)}"><div class="thumb-in"></div></div>
          <div class="tile-text"><b>${esc(compName(id))}</b><span>${esc(used ? t("forum.usedOn", { n: used }) : t("forum.unused"))} · ${esc(nv === 1 ? t("forum.variant") : t("forum.variants", { n: nv }))}</span></div></a>`;
      }).join("");
      const plain = bare.map((id) => `<a href="${href("componentes", id)}"><b>${esc(compName(id))}</b><span>${esc(short(plainProse(Kit.component(id).use_for), 90))}</span></a>`).join("");
      return {
        title: t("nav.components"), icon: "grid", pane: false, composer: false,
        html: `<div class="doc"><div class="doc-head"><div><h1>${esc(cap(t("nav.components")))}</h1><p>${esc(t("forum.line"))}</p></div></div>
          <section class="sec"><div class="posts">${posts}</div></section>
          ${bare.length ? `<section class="sec"><h2>${esc(t("forum.group"))} <span class="muted num">${bare.length}</span></h2><div class="post-plain">${plain}</div></section>` : ""}</div>`,
        after() {
          $$("[data-example]").forEach((box) => { const ex = exampleOf(box.dataset.example); if (ex) Kit.render(box.firstElementChild, ex, { locale: ex.locale, width: 580 }); });
        },
      };
    }
    const c = Kit.component(r.comp);
    const groups = storyGroups(r.comp);
    const variants = Object.keys(groups);
    const current = variants.includes(S.variant[r.comp]) ? S.variant[r.comp] : variants[0];
    let list = [];
    let pills = "";
    let variantLine = "";
    if (current) {
      list = groups[current].map(localised);
      pills = `<div class="pills" role="group" aria-label="${esc(t("forum.variants", { n: variants.length }))}">${variants.map((v) => `<button class="pillb" type="button" data-variant="${esc(v)}" aria-pressed="${v === current}">${esc(variantName(v))}</button>`).join("")}</div>`;
      variantLine = `<p class="variant-line">${esc(plainProse((c.variants[current] || {}).says || ""))}</p>`;
    } else {
      const seen = new Set();
      list = K.screens.filter((s) => s.component === r.comp && s.locale === "pt-br" && !seen.has(s.command + s.screen) && seen.add(s.command + s.screen)).slice(0, 4).map(localised);
    }
    const head = `<div class="doc" style="padding-bottom:0"><div class="doc-head"><div><h1>${esc(compName(r.comp))}</h1><p>${esc(plainProse(c.use_for))}</p></div></div>
      ${pills || variantLine ? `<section class="sec">${pills}${variantLine}</section>` : ""}</div>`;
    const empty = list.length ? "" : `<div class="empty"><p>${esc(t("forum.noExample"))}</p><a class="btn2" href="#componentes">${esc(t("forum.back"))}</a></div>`;
    return {
      title: compName(r.comp), icon: "grid", crumbs: [{ label: t("nav.components"), href: "#componentes" }], pane: list.length > 0, composer: list.length > 0,
      html: head + empty + '<div class="chat" id="chat"></div>',
      after() {
        const chat = $("#chat");
        list.forEach((item, i) => {
          const label = item.story ? stateName(item.state || "screen") : `${cmdName(item.command)} · ${screenName(item)}`;
          chat.insertAdjacentHTML("beforeend", divider(i + 1, item.story && !item.state ? variantName(item.variant) : label));
          chat.appendChild(messageNode(item));
        });
      },
    };
  }

  function colourRows(group, names = "accents") {
    return Object.entries(TOK[group]).map(([key, tok]) => {
      const used = countAccent(parseInt(tok.hex, 16));
      return `<div class="tok" data-tok="${group}.${key}"><span class="sw" style="background:#${esc(tok.hex)}"></span>
        <span class="txt"><b>${esc(t(names + "." + key))}</b><span class="hex">#${esc(tok.hex)}</span><span class="use">${esc(plainProse(tok.use))}${used ? " " + esc(t("style.usedOn", { n: used })) + "." : ""}</span>
        <span class="tok-edit" hidden></span></span>
        <button class="ib" type="button" data-edit-tok="${group}.${key}" aria-label="${esc(t("style.editColour"))}: ${esc(t(names + "." + key))}" data-tip="${esc(t("style.editColour"))}">${ic("pencil")}</button></div>`;
    }).join("");
  }
  function countAccent(value) {
    let n = 0;
    ITEMS.forEach((item) => { if (item.locale !== LOCALE) return; let hit = false; walkObjects(item.payload, "", (p, o) => { if (o.type === 17 && o.accent_color === value) hit = true; }); if (hit) n += 1; });
    return n;
  }
  function viewStyle() {
    const pics = PICS.map((k) => `<div class="tok"><img class="pic" src="${PIC_SRC[k]}" alt=""><span class="txt"><b>${esc(t("pictures." + k))}</b><span class="use">${esc(plainProse(TOK.pictures[k].use))}</span></span></div>`).join("");
    const emo = Object.entries(TOK.buttons).filter(([, b]) => b.emoji && !b.emoji.startsWith(":"));
    const emoGrid = emo.map(([key, b]) => {
      const label = Kit.copyOf(`buttons.${key}.label`, LOCALE) || humanize(key);
      return `<div>${withEmoji(b.emoji)}<span>${esc(label)}</span></div>`;
    }).join("");
    const styles = ["primary", "secondary", "success", "danger"].map((s, i) => `<div class="tok"><span class="sw" style="background:${BTN_HEX[i + 1]}"></span><span class="txt"><b>${esc(t("style.styles." + s))}</b>
      <span class="use">${esc(Object.entries(TOK.buttons).filter(([, b]) => b.style === s).map(([k]) => Kit.copyOf(`buttons.${k}.label`, LOCALE) || humanize(k)).join(", "))}</span></span></div>`).join("");
    const roles = Object.entries(TOK.text).map(([role, look]) => `<div>${esc(t("style.roles." + role))}</div><div>${esc(t("style.looks." + look))}</div>`).join("");
    const limits = Object.entries(TOK.budgets).map(([key, n]) => `<div class="tok" data-tok="budgets.${key}"><span class="txt"><b>${esc(t("style." + key).replace(/^./, (c) => c.toUpperCase()))}</b>
      <span class="hex">${esc(t("style.chars", { n }))}</span><span class="tok-edit" hidden></span></span>
      <button class="ib" type="button" data-edit-tok="budgets.${key}" aria-label="${esc(t("style.editLimit"))}" data-tip="${esc(t("style.editLimit"))}">${ic("pencil")}</button></div>`).join("");
    const signs = Object.entries(TOK.signs).map(([k, e]) => `<div>${withEmoji(e)}<span>${esc(t("style." + k))}</span></div>`).join("");
    const rules = TOK.rules.map((rule) => `<li>${esc(plainProse(rule.says))}</li>`).join("");
    return {
      title: t("nav.style"), icon: "book", pane: false, composer: false,
      html: `<div class="doc">
        <div class="doc-head"><div><h1>${esc(t("nav.style").replace(/^./, (c) => c.toUpperCase()))}</h1><p>${esc(t("style.line"))}</p></div></div>
        <section class="sec"><h2>${esc(t("style.colours"))}</h2>${colourRows("colours")}</section>
        <section class="sec"><h2>${esc(t("style.platforms"))}</h2>${colourRows("platforms")}</section>
        <section class="sec"><h2>${esc(t("style.paint"))}</h2><p>${esc(t("style.paintLine"))}</p>${colourRows("paint", "paints")}</section>
        <section class="sec"><h2>${esc(t("style.pictures"))}</h2>${pics}${standInPictures().length ? `<p class="muted note-line">${ic("info", 16)}<span>${esc(t(standInPictures().length === 1 ? "style.standInOne" : "style.standIn", { names: standInPictures().map((k) => t("pictures." + k)).join(t("style.and")) }))}</span></p>` : ""}</section>
        <section class="sec"><h2>${esc(t("style.buttons"))}</h2><p>${esc(t("style.buttonsLine"))}</p>${styles}<div class="emoji-grid" style="margin-top:16px">${emoGrid}</div></section>
        <section class="sec"><h2>${esc(t("style.signs"))}</h2><div class="emoji-grid">${signs}</div></section>
        <section class="sec"><h2>${esc(t("style.texts"))}</h2><div class="roles">${roles}</div></section>
        <section class="sec"><h2>${esc(t("style.limits"))}</h2>${limits}</section>
        <section class="sec"><h2>${esc(t("style.rules"))}</h2><ol class="rules-list">${rules}</ol></section></div>`,
    };
  }

  /* Variants the kit could not draw, with the reason the builder gave. */
  const unshownOf = (comp) => Object.entries(K.unshown || {}).filter(([k]) => k.startsWith(comp + ".")).map(([k, why]) => [k.slice(comp.length + 1), why]);
  const systemEmoji = () => (K.gaps || []).map((g) => /^no Twemoji for (\S+)/.exec(String(g))).filter(Boolean).map((m) => m[1]);
  const blankPictures = () => (K.gaps || []).filter((g) => String(g).startsWith("blank picture:")).map((g) => String(g).slice("blank picture:".length));
  /* Keiko's pictures that resolve to the default picture's file: their own files are not in the kit yet. */
  const standInPictures = () => PICS.filter((k) => k !== "default" && pictureUrl(k) !== pictureUrl("default") && PIC_SRC[k] && PIC_SRC[k] === PIC_SRC.default);
  function viewAgents(r) {
    const item = (r.item && ITEMS.get(r.item)) || ITEMS.get(S.selected) || flow(WITH[0].key, mainPath(WITH[0].key)).list[0];
    const sources = WITH.map((c) => `<option value="c:${c.key}" ${item.command === c.key ? "selected" : ""}>${esc(c.name[LOCALE])}</option>`).join("");
    const comps = Object.keys(K.catalog.components).filter((id) => Kit.storiesOf(id).length).map((id) => `<option value="s:${id}" ${item.story && item.component === id ? "selected" : ""}>${esc(compName(id))}</option>`).join("");
    const pool = item.story ? K.stories.filter((s) => s.component === item.component && s.locale === item.locale) : K.screens.filter((s) => s.command === item.command && s.locale === item.locale);
    const byGroup = {};
    pool.forEach((s) => { const g = item.story ? variantName(s.variant) : pathName(s.path); (byGroup[g] = byGroup[g] || []).push(s); });
    const screens = Object.entries(byGroup).map(([g, list]) => `<optgroup label="${esc(g)}">${list.map((s) => `<option value="${esc(s.id)}" ${s.id === item.id ? "selected" : ""}>${s.order} · ${esc(item.story ? stateName(s.state || "screen") : screenName(s))}</option>`).join("")}</optgroup>`).join("");
    const c = Kit.component(compOf(item)) || Kit.component(item.component);
    const ids = [["id", item.id], ["path", item.path], ["order", item.order], ["screen", item.screen || item.story], ["component", compOf(item)], ["frame", item.frame], ["kinds", (item.kinds || []).join(", ")], ["event", JSON.stringify(item.event)], ["locale", item.locale], ["ephemeral", String(item.ephemeral)]]
      .filter(([, v]) => v !== undefined && v !== "").map(([k, v]) => `<div><code>${esc(k)}</code></div><div><code>${esc(v)}</code></div>`).join("");
    const keys = Object.entries(item.values || {}).map(([k, v]) => `<tr><td><code>${esc(k)}</code></td><td>${esc(v["pt-br"] || "")}</td><td>${esc(v["en-us"] || "")}</td></tr>`).join("");
    let compHTML = "";
    if (c) {
      const anatomy = (c.anatomy || []).map((a) => `<tr><td><code>${esc(a.id)}</code></td><td><code>${esc(a.kind || "")}${a.role ? " / " + esc(a.role) : ""}</code></td><td>${esc((a.copy_keys || []).join(", "))}</td><td>${esc(Kit.t(a.says || "", LOCALE))}</td></tr>`).join("");
      const pinned = (c.rules || []).map((rule) => `<tr><td>${esc(Kit.t(rule.says, LOCALE))}</td><td>${(rule.pinned_by || []).map((p) => `<code>${esc(p)}</code>`).join("<br>")}</td></tr>`).join("");
      const picked = (c.picked_by || []).map((p) => `<code>${esc(p.at)}.${esc(p.type)}${p.key ? "." + esc(p.key) : ""}</code>`).join(", ");
      const arr = (v) => (Array.isArray(v) ? v : v ? [v] : []);
      const dos = [...arr(c.do).map((x) => "+ " + Kit.t(x, LOCALE)), ...arr(c.dont).map((x) => "- " + Kit.t(x, LOCALE)), ...arr(c.in_code).map((x) => "· " + Kit.t(x, LOCALE))];
      compHTML = `<section class="sec"><h2>${esc(t("agents.component"))}: ${esc(compName(compOf(item) || item.component))} <code class="muted">${esc(compOf(item) || item.component)}</code></h2>
        <div class="kv">${picked ? `<div>${esc(t("agents.yaml"))}</div><div>${picked}</div>` : ""}${c.engine ? `<div>${esc(t("agents.engine"))}</div><div>${esc(Kit.t(c.engine, LOCALE))}</div>` : ""}
        <div>${esc(t("agents.drawnBy"))}</div><div><ul class="files">${(c.drawn_by || []).map((f) => `<li><code>${esc(f)}</code></li>`).join("")}</ul></div></div></section>
        <section class="sec"><h2>${esc(t("agents.anatomy"))}</h2><table class="tbl"><thead><tr><th style="width:18%">id</th><th style="width:20%">kind / role</th><th style="width:24%">copy keys</th><th>says</th></tr></thead><tbody>${anatomy}</tbody></table></section>
        <section class="sec"><h2>${esc(t("agents.pinned"))}</h2><table class="tbl"><thead><tr><th style="width:55%">${esc(t("agents.rule"))}</th><th>${esc(t("agents.tests"))}</th></tr></thead><tbody>${pinned}</tbody></table></section>
        ${dos.length ? `<section class="sec"><h2>${esc(t("agents.doDont"))}</h2><ul class="files">${dos.map((d) => `<li>${esc(d)}</li>`).join("")}</ul></section>` : ""}
        ${arr(c.questions).length ? `<section class="sec"><h2>${esc(t("agents.questions"))}</h2><ul class="files">${arr(c.questions).map((q) => `<li>${esc(Kit.t(typeof q === "string" ? q : JSON.stringify(q), LOCALE))}</li>`).join("")}</ul></section>` : ""}
        ${unshownOf(item.story ? item.component : compOf(item) || item.component).length ? `<section class="sec"><h2>${esc(t("agents.unshown"))}</h2><ul class="files">${unshownOf(item.story ? item.component : compOf(item) || item.component).map(([v, why]) => `<li><code>${esc(v)}</code> ${esc(why)}</li>`).join("")}</ul></section>` : ""}`;
    }
    const json = JSON.stringify(item.payload, (k, v) => (typeof v === "string" && v.startsWith("data:") ? v.slice(0, 32) + "…" : v), 2);
    const twin = counterpart(item);
    const patches = S.changes.map((ch) => ({ change: ch.text, patches: ch.patches.map((p) => ({ target: p.obj === "tokens" ? "tokens" : p.id, path: p.path, before: p.before, after: p.after })) }));
    return {
      title: t("nav.agents"), icon: "code", pane: false, composer: false,
      html: `<div class="doc agents">
        <div class="doc-head"><div><h1>${esc(t("nav.forAgents"))}</h1><p>${esc(t("agents.line"))}</p></div></div>
        <div class="pick"><label>${esc(t("agents.source"))}<select id="ag-source"><optgroup label="${esc(t("agents.commandGroup"))}">${sources}</optgroup><optgroup label="${esc(t("agents.componentGroup"))}">${comps}</optgroup></select></label>
          <label>${esc(t("agents.screen"))}<select id="ag-screen">${screens}</select></label></div>
        <section class="sec"><h2>${esc(t("agents.ids"))}</h2><div class="kv">${ids}</div></section>
        <section class="sec"><h2>${esc(t("agents.keys"))}</h2><table class="tbl"><thead><tr><th style="width:36%">key</th><th>pt-br</th><th>en-us</th></tr></thead><tbody>${keys}</tbody></table></section>
        ${compHTML}
        <section class="sec"><div class="sec-head"><h2>${esc(t("agents.payload"))}</h2><button class="btn2" type="button" id="copy-json">${ic("copy", 16)}${esc(t("agents.copyJson"))}</button></div><pre class="json" id="json">${esc(json)}</pre></section>
        <section class="sec"><h2>${esc(t("agents.side"))}</h2>${twin ? '<div class="side-by" id="side-by"></div>' : `<p class="muted">${esc(t("agents.sideNone"))}</p>`}</section>
        <section class="sec"><h2>${esc(t("agents.changes"))}</h2>${patches.length ? `<pre class="json">${esc(JSON.stringify(patches, null, 2))}</pre>` : `<p class="muted">${esc(t("agents.changesNone"))}</p>`}</section>
        <section class="sec"><h2>${esc(t("agents.about"))}</h2><p class="muted">${esc(t("agents.credit"))}</p>
          ${blankPictures().length ? `<p class="muted">${esc(t("agents.blank", { n: blankPictures().length }))}</p><ul class="files">${blankPictures().map((u) => `<li><code>${esc(u)}</code></li>`).join("")}</ul>` : ""}
          ${systemEmoji().length ? `<p class="muted">${esc(t("agents.noTwemoji", { n: systemEmoji().length }))} ${systemEmoji().join(" ")}</p>` : ""}</section></div>`,
      after() {
        const box = $("#side-by");
        if (box && twin) {
          [item, twin].sort((a) => (a.locale === "pt-br" ? -1 : 1)).forEach((it) => {
            const stage = D.createElement("div");
            stage.className = "stage";
            stage.innerHTML = `<div class="stage-label">${esc(t("lang." + it.locale))}</div><div class="stage-r"></div>`;
            Kit.render(stage.lastElementChild, it, { locale: it.locale, width: phone() ? "phone" : 420 });
            box.appendChild(stage);
          });
        }
      },
    };
  }

  /* ---------------------------------------------------------------- flows: the seam to window.KeikoFlow */
  let FLOW = null;
  function pendingScreens() {
    const out = [];
    S.changes.forEach((c) => [...new Set(c.patches.filter((p) => p.obj !== "tokens").map((p) => p.id))].forEach((id) => out.push({ screen: id, says: c.text })));
    return out;
  }
  function flowCtx() {
    const r = S.route;
    return {
      command: r.command || null, path: r.path || null, locale: LOCALE, theme: themeNow(), pending: pendingScreens(),
      open: (target) => openTarget(target || {}),
      play: (target) => startPlay(target || {}),
      navigate: (target) => navigateFlows(target || {}),
    };
  }
  /* The flows module moved (overview, a command, a path): the hash follows, so the header, the
     channel list and the back button follow; render() then updates the module in place. */
  function navigateFlows(target) {
    const command = target.command && Kit.command(target.command) ? target.command : null;
    const path = command && hasPath(command, target.path) ? target.path : null;
    const next = href("fluxos", command, path);
    if (location.hash !== next) location.hash = next;
  }
  function unmountFlow() {
    if (!FLOW) return;
    const handle = FLOW;
    FLOW = null;
    try { if (handle.unmount) handle.unmount(); } catch (e) { /* the module failed to clean up; the shell replaces its element anyway */ }
  }
  function updateFlow() {
    if (!FLOW || !FLOW.update) return;
    try { FLOW.update(flowCtx()); } catch (e) { /* a failed update leaves the last drawing */ }
  }
  function resolveScreen(command, path, screen) {
    if (screen && ITEMS.has(screen)) return ITEMS.get(screen);
    const p = hasPath(command, path) ? path : mainPath(command);
    const list = flow(command, p).list;
    if (!screen) return list[0] || null;
    const hit = list.find((s) => s.screen === screen || keyOf(s) === screen);
    if (hit) return hit;
    return K.screens.find((s) => s.command === command && (s.screen === screen || keyOf(s) === screen) && s.locale === LOCALE)
      || K.screens.find((s) => s.command === command && (s.screen === screen || keyOf(s) === screen)) || null;
  }
  function openTarget(target) {
    if (!target.command || !Kit.command(target.command)) return;
    if (!target.screen) { go(pathHref(target.command, hasPath(target.command, target.path) ? target.path : null)); return; }
    const item = resolveScreen(target.command, target.path, target.screen);
    if (!item) { go(pathHref(target.command, target.path)); return; }
    const local = item.locale === LOCALE ? item : counterpart(item) || item;
    jumpTo(local);
  }
  function viewFlows(r) {
    const crumbs = r.command ? [{ label: t("nav.flows"), href: "#fluxos" }] : [];
    const title = r.command ? cmdName(r.command) : t("nav.flows");
    const base = { title, icon: "flow", crumbs, topic: r.command && r.path ? pathName(r.path) : "", pane: false, composer: false };
    if (!window.KeikoFlow || typeof window.KeikoFlow.mount !== "function") {
      const back = r.command
        ? `<a class="btn2" href="${pathHref(r.command, r.path)}">${ic("back", 16)}${esc(t("flows.back", { c: slug(cmdName(r.command)) }))}</a>`
        : `<a class="btn2" href="#inicio">${esc(t("channel.goHome"))}</a>`;
      return { ...base, html: `<div class="state"><span class="state-mark">${ic("flow", 24)}</span><p>${esc(t("flows.none"))}</p>${back}</div>` };
    }
    return {
      ...base, full: true, html: '<div class="flow-host" id="flow-host"></div>',
      after() {
        try { FLOW = window.KeikoFlow.mount($("#flow-host"), flowCtx()) || null; } catch (e) {
          FLOW = null;
          $("#flow-host").innerHTML = `<div class="state" role="alert"><span class="state-mark">${ic("alert", 24)}</span><p>${esc(t("flows.failed"))}</p><button class="btn2" type="button" id="reload-btn2">${ic("reload", 16)}${esc(t("load.reload"))}</button></div>`;
        }
      },
    };
  }

  /* ---------------------------------------------------------------- play: the screens used like the bot, only on recorded moves */
  function bookOf(command, locale) { return (PLAY && PLAY.commands[command] && PLAY.commands[command][locale]) || null; }
  function startPlay(target) {
    if (!target.command || !(bookOf(target.command, "pt-br") || bookOf(target.command, "en-us"))) return;
    const path = hasPath(target.command, target.path) ? target.path : mainPath(target.command);
    const item = target.screen ? resolveScreen(target.command, path, target.screen) : null;
    S.playFrom = item ? item.id : null;
    S.play = null;
    go(href("jogar", target.command, path));
  }
  /* A screen's key in the play map. A modal's key also names the screen that opened it
     (link~link.editing), so it is found by the screen before it in the same path. */
  function playKey(book, item) {
    if (!book || !item) return null;
    const own = keyOf(item);
    if (book.screens[own]) return own;
    const opened = Object.keys(book.screens).filter((k) => k.split("~")[0] === own);
    if (opened.length < 2) return opened[0] || null;
    const list = flow(item.command, item.path).list;
    const before = list[list.findIndex((s) => s.id === item.id) - 1];
    const exact = before && opened.find((k) => k === `${own}~${keyOf(before)}`);
    return exact || opened.find((k) => book.screens[k].id === item.id) || opened[0];
  }
  function playInit(r) {
    const from = S.playFrom && ITEMS.get(S.playFrom);
    S.playFrom = null;
    let locale = LOCALE;
    let start = null;
    if (from && from.command === r.command) {
      const local = from.locale === LOCALE ? from : counterpart(from);
      const pick = local && playKey(bookOf(r.command, local.locale), local) ? local : from;
      locale = pick.locale;
      start = playKey(bookOf(r.command, locale), pick);
    } else {
      const own = bookOf(r.command, LOCALE);
      start = own && own.starts[r.path];
      if (!start) { locale = other(LOCALE); start = (bookOf(r.command, locale) || { starts: {} }).starts[r.path]; }
    }
    const book = bookOf(r.command, locale);
    if (!book || !start || !book.screens[start]) return null;
    return { command: r.command, path: r.path, locale, book, stack: [{ shown: [{ key: start }], move: null }] };
  }
  function finalScreens(to) {
    const last = new Map();
    to.forEach((x) => last.set(x.msg || x.key, x));
    const seen = new Set();
    const out = [];
    to.forEach((x) => { const f = last.get(x.msg || x.key); if (!seen.has(f)) { seen.add(f); out.push(f); } });
    const passed = to.filter((x) => !out.includes(x) && !out.some((f) => f.key === x.key)).map((x) => x.key);
    return { shown: out.map((x) => ({ key: x.key, after: x.after })), passed: [...new Set(passed)] };
  }
  const playItem = (key) => { const P = S.play; const e = P && P.book.screens[key]; return e ? ITEMS.get(e.id) : null; };
  function playMovesFrom(shown) {
    const keys = shown.map((x) => x.key);
    return S.play.book.moves.filter((m) => keys.includes(m.from));
  }
  function controlLabel(item, control) {
    if (!item || !control) return "";
    if (control.kind === "submit") return Kit.copyOf("buttons.submit.label", item.locale) || "";
    const node = Kit.at(item.payload, control.path) || {};
    return node.label || (node.emoji && node.emoji.name) || node.placeholder || "";
  }
  /* The drawn element of a recorded control: buttons and selects by their path, a form's send button by its kind. */
  const controlPath = (el) => el.getAttribute("data-kit-path") || (el.getAttribute("data-kit-kind") === "submit" ? "modal.submit" : "");
  const quoteList = (list) => list.map((v) => `“${v}”`).join(", ");
  function describeMove(m) {
    const item = playItem(m.from);
    const label = controlLabel(item, m.control) || t("play.control");
    if (m.action.type === "submit") {
      const typed = Object.values(m.action.typed || {}).filter((v) => String(v).trim());
      return typed.length ? t("play.submit", { typed: quoteList(typed) }) : t("play.submitEmpty");
    }
    if (m.action.typed) return t("play.typed", { label, typed: quoteList(Object.values(m.action.typed)) });
    if (m.action.type === "select") return t("play.pick", { values: (m.action.values || []).join(", "), label });
    return t("play.click", { label });
  }
  function destName(m) {
    const { shown } = finalScreens(m.to);
    return shown.map((x) => { const it = playItem(x.key); return it ? screenName(it) : x.key; }).join(" + ");
  }
  function pathsText(m) {
    const names = m.paths.map(pathName);
    return names.length > 2 ? t("play.recordedMore", { a: names[0], b: names[1], n: names.length - 2 }) : t("play.recorded", { a: names.join(", ") });
  }
  function viewPlay(r) {
    const cmd = Kit.command(r.command);
    const chan = slug(cmd.name[LOCALE]);
    if (!S.play || S.play.command !== r.command || S.play.path !== r.path || S.play.uiLocale !== LOCALE) {
      const same = S.play && S.play.command === r.command && S.play.path === r.path;
      if (same && S.play.locale !== LOCALE) {
        const top = S.play.stack[S.play.stack.length - 1];
        const twin = counterpart(playItem(top.shown[0].key) || { id: "" });
        if (twin && playKey(bookOf(r.command, twin.locale), twin)) S.playFrom = twin.id;
        S.play = S.playFrom ? playInit(r) : S.play;
      } else if (!same) S.play = playInit(r);
      if (S.play) S.play.uiLocale = LOCALE;
    }
    const base = { title: t("play.title"), icon: "play", crumbs: [{ label: "#" + chan, href: pathHref(r.command, r.path) }], pane: false, composer: false };
    if (!S.play) {
      return { ...base, html: `<div class="state"><span class="state-mark">${ic("play", 24)}</span><p>${esc(t("play.noStart"))}</p><a class="btn2" href="${pathHref(r.command, r.path)}">${ic("back", 16)}${esc(t("flows.back", { c: chan }))}</a></div>` };
    }
    return { ...base, html: '<div class="play" id="play"></div>', after: drawPlay };
  }
  function drawPlay() {
    const box = $("#play");
    const P = S.play;
    if (!box || !P) return;
    const top = P.stack[P.stack.length - 1];
    const moves = playMovesFrom(top.shown);
    const trail = P.stack.map((e, i) => {
      const it = playItem(e.shown[0].key);
      const name = it ? screenName(it) : e.shown[0].key;
      const last = i === P.stack.length - 1;
      return `<li>${last ? `<span aria-current="step">${esc(name)}</span>` : `<button type="button" class="trail-step" data-trail="${i}">${esc(name)}</button>`}</li>`;
    }).join("");
    const lastMove = top.move;
    let said = "";
    if (lastMove) {
      const fin = finalScreens(lastMove.to);
      const notes = [esc(t("play.did", { what: low(describeMove(lastMove)) }))];
      if (lastMove.action.modal && !lastMove.to.some((x) => x.kind === "modal")) notes.push(esc(t("play.modal")));
      fin.passed.forEach((k) => { const it = playItem(k); if (it) notes.push(esc(t("play.passed", { s: screenName(it) }))); });
      said = `<p class="play-said">${ic("info", 16)}<span>${notes.join(" ")}</span></p>`;
    }
    const fallback = P.locale !== LOCALE ? `<p class="fallback">${ic("languages", 16)}${esc(t("channel.fallback." + P.locale))}</p>` : "";
    const groups = new Map();
    moves.forEach((m) => { const k = m.from + "|" + (m.control ? m.control.path : "?" + m.action.type + (m.action.target || "")); if (!groups.has(k)) groups.set(k, []); groups.get(k).push(m); });
    const nextRows = [...groups.values()].map((list) => list.map((m) => {
      const i = P.book.moves.indexOf(m);
      return `<li><button type="button" class="next-row" data-move="${i}"><span class="nr-what">${withEmoji(describeMove(m))}</span>
        <span class="nr-to">${ic("rightArrow", 16)}<span>${esc(destName(m))}</span></span><span class="nr-where">${esc(pathsText(m))}</span></button></li>`;
    }).join("")).join("");
    const side = moves.length
      ? `<ul class="next-list">${nextRows}</ul>`
      : `<div class="empty"><p>${esc(t("play.end"))}</p><button class="btn2" type="button" id="play-restart2">${ic("restart", 16)}${esc(t("play.restart"))}</button></div>`;
    box.innerHTML = `
      <div class="play-bar">
        <button class="btn2" type="button" id="play-back" ${P.stack.length > 1 ? "" : 'aria-disabled="true"'} data-tip="${esc(P.stack.length > 1 ? t("play.backTip") : t("play.backNone"))}">${ic("back", 16)}<span class="lbl">${esc(t("play.back"))}</span></button>
        <ol class="trail" aria-label="${esc(t("play.trail"))}">${trail}</ol>
        <span class="pb-grow"></span>
        <div class="seg pb-device" role="group" aria-label="${esc(t("device.label"))}">${["desktop", "phone"].map((id) => `<button class="tip-below" type="button" data-device="${id}" aria-pressed="${S.device === id}" aria-label="${esc(t("device." + id))}" data-tip="${esc(t("device." + id))}">${ic(id === "phone" ? "phone" : "monitor", 16)}</button>`).join("")}</div>
        <button class="btn2" type="button" id="play-edit" aria-label="${esc(t("play.edit"))}">${ic("pencil", 16)}<span class="lbl">${esc(t("play.edit"))}</span></button>
        <a class="btn2" href="${pathHref(P.command, P.path)}" id="play-exit" aria-label="${esc(t("play.exit"))}">${ic("exit", 16)}<span class="lbl">${esc(t("play.exit"))}</span></a>
      </div>
      <div class="play-body">
        <section class="play-stage" aria-label="${esc(t("play.screen"))}" aria-live="polite">${said}${fallback}<div class="play-msgs" id="play-msgs"></div></section>
        <aside class="play-side" aria-labelledby="next-title"><h2 id="next-title">${esc(t("play.next"))}<span class="num">${moves.length}</span></h2>${side}</aside>
      </div>`;
    const msgs = $("#play-msgs");
    top.shown.forEach((x) => {
      const item = playItem(x.key);
      if (!item) return;
      const wrap = D.createElement("div");
      wrap.className = "play-m";
      wrap.dataset.key = x.key;
      wrap.innerHTML = `<div class="stage"><div class="stage-r"></div></div>${x.after ? `<p class="play-after">${ic("info", 16)}${esc(t("play.after", { n: x.after }))}</p>` : ""}`;
      msgs.appendChild(wrap);
      const root = wrap.querySelector(".stage-r");
      Kit.render(root, item, { locale: item.locale, width: S.device === "phone" || chatWidth() < 600 ? "phone" : 580 });
      markPending(root, item.id);
      $$('[data-kit-kind="button"][data-kit-path], [data-kit-kind="select"][data-kit-path], [data-kit-kind="submit"]', root).forEach((el) => {
        const path = controlPath(el);
        const own = moves.filter((m) => m.from === x.key && m.control && m.control.path === path);
        el.dataset.play = own.map((m) => P.book.moves.indexOf(m)).join(" ");
        el.dataset.from = x.key;
        el.tabIndex = 0;
        el.setAttribute("role", "button");
        el.classList.add(own.length ? "play-go" : "play-dead");
        const what = el.textContent.trim() || controlLabel(item, { path });
        el.setAttribute("aria-label", own.length ? t("play.goAria", { label: what, to: own.map(destName).join(" / ") }) : t("play.deadAria", { label: what }));
      });
    });
    const trailBox = $(".trail", box);
    if (trailBox) trailBox.scrollLeft = trailBox.scrollWidth;
    const first = $(".play-go", msgs);
    if (first && S.play.focusFirst) { first.focus({ preventScroll: true }); S.play.focusFirst = false; }
  }
  function playGo(move) {
    const P = S.play;
    if (!P || !move) return;
    const { shown } = finalScreens(move.to);
    const before = P.stack[P.stack.length - 1].shown;
    const posts = move.to.every((x) => x.kind === "send" || x.kind === "channel_send")
      ? before.filter((x) => { const it = playItem(x.key); return it && it.event && it.event.kind === "channel_send" && !shown.some((y) => y.key === x.key); })
      : [];
    P.stack.push({ shown: [...posts, ...shown], move });
    P.focusFirst = true;
    drawPlay();
    scroll().scrollTop = 0;
  }
  function playBack(to) {
    const P = S.play;
    if (!P || P.stack.length < 2) { toast(t("play.backNone")); return; }
    P.stack = P.stack.slice(0, to === undefined ? P.stack.length - 1 : to + 1);
    drawPlay();
  }
  function playNote(el, text) {
    $$(".play-note").forEach((n) => n.remove());
    const host = el.closest(".play-m") || el.closest(".play");
    if (!host) return;
    const note = D.createElement("div");
    note.className = "play-note";
    note.setAttribute("role", "status");
    note.innerHTML = `${ic("info", 16)}<span>${esc(text)}</span>`;
    host.appendChild(note);
    const a = el.getBoundingClientRect();
    const b = host.getBoundingClientRect();
    note.style.left = Math.max(8, Math.min(a.left - b.left, b.width - note.offsetWidth - 8)) + "px";
    note.style.top = (a.bottom - b.top + 8) + "px";
    clearTimeout(playNote.timer);
    playNote.timer = setTimeout(() => note.remove(), 3600);
  }
  function playControl(el) {
    const P = S.play;
    const ids = (el.dataset.play || "").split(" ").filter(Boolean).map(Number);
    const own = ids.map((i) => P.book.moves[i]).filter(Boolean);
    const item = playItem(el.dataset.from);
    const isSelect = el.getAttribute("data-kit-kind") === "select";
    const node = item && el.getAttribute("data-kit-path") ? Kit.at(item.payload, el.getAttribute("data-kit-path")) || {} : {};
    if (node.disabled) { playNote(el, t("play.off")); return; }
    if (!own.length) { playNote(el, isSelect ? t("play.noneSelect") : t("play.none")); return; }
    if (own.length === 1 && !isSelect) { playGo(own[0]); return; }
    const r = el.getBoundingClientRect();
    const entries = [{ head: isSelect ? (node.placeholder || t("play.choose")) : t("play.recordedWays", { n: own.length }) }];
    if (isSelect) {
      const recorded = new Set();
      own.forEach((m) => {
        entries.push({ label: `${(m.action.values || []).join(", ")}  →  ${destName(m)}`, act: () => playGo(m) });
        (m.action.values || []).forEach((v) => recorded.add(v));
      });
      (node.options || []).filter((o) => !recorded.has(o.label)).forEach((o) => entries.push({ label: `${o.label}  ·  ${t("play.unrecorded")}`, disabled: true }));
    } else {
      own.forEach((m) => entries.push({ label: `${m.action.typed ? quoteList(Object.values(m.action.typed)) : describeMove(m)}  →  ${destName(m)}`, act: () => playGo(m) }));
    }
    openMenu(r.left, r.bottom + 4, entries, { returnFocus: el, keyboard: true });
  }
  function playEdit() {
    const P = S.play;
    if (!P) return;
    const top = P.stack[P.stack.length - 1];
    const key = top.shown[0].key;
    const inPath = flow(P.command, P.path).list.find((s) => s.locale === P.locale && (keyOf(s) === key || playKey(P.book, s) === key));
    const item = inPath || playItem(key);
    if (!item) return;
    S.play = null;
    jumpTo(item.locale === LOCALE ? item : counterpart(item) || item);
  }

  /* ---------------------------------------------------------------- render */
  let VIEW = null;
  function render() {
    closeFloating();
    if (EDITOR) { EDITOR.box.remove(); EDITOR = null; }
    const nextRoute = readRoute();
    if (FLOW && S.route.kind === "flows" && nextRoute.kind === "flows" && $("#flow-host")) {
      S.route = nextRoute;
      VIEW = viewFlows(nextRoute);
      buildChannels();
      buildTop(VIEW);
      S.navOpen = false;
      $("#app").classList.remove("nav-open");
      updateFlow();
      return;
    }
    unmountFlow();
    S.route = nextRoute;
    const r = S.route;
    if (r.kind !== "play") S.play = null;
    VIEW = r.kind === "channel" ? viewChannel(r) : r.kind === "components" ? viewComponents(r) : r.kind === "style" ? viewStyle()
      : r.kind === "agents" ? viewAgents(r) : r.kind === "flows" ? viewFlows(r) : r.kind === "play" ? viewPlay(r) : viewHome();
    buildChannels();
    buildTop(VIEW);
    const bar = $("#pathbar");
    bar.hidden = !VIEW.pathbar;
    bar.innerHTML = VIEW.pathbar ? pathbarHTML(VIEW.pathbar.command, VIEW.pathbar.path) : "";
    $("#rail-flows").classList.toggle("on", r.kind === "flows");
    const box = scroll();
    box.classList.toggle("full", Boolean(VIEW.full));
    box.innerHTML = VIEW.html;
    box.scrollTop = 0;
    const work = $("#work");
    work.classList.toggle("nopane", !VIEW.pane || (!narrow() && S.paneHidden && !S.search));
    work.classList.toggle("pane-open", narrow() && S.paneOpen && (VIEW.pane || Boolean(S.search)));
    if (S.search) work.classList.remove("nopane");
    $("#composer").innerHTML = VIEW.composer ? composerHTML() : "";
    if (VIEW.after) VIEW.after();
    const ids = $$(".m").map((m) => m.dataset.id);
    if (S.pending && ids.includes(S.pending)) { S.selected = S.pending; }
    else if (!ids.includes(S.selected)) S.selected = (VIEW.initial && ids.includes(VIEW.initial) ? VIEW.initial : ids[0]) || null;
    const pending = S.pending;
    S.pending = null;
    markSelected();
    buildPane();
    if (pending) {
      const m = $(`.m[data-id="${CSS.escape(pending)}"]`);
      if (m) { m.scrollIntoView({ block: "center" }); m.classList.add("flash"); setTimeout(() => m.classList.remove("flash"), 1300); }
    }
    S.navOpen = false;
    $("#app").classList.remove("nav-open");
    const later = S.afterRender;
    S.afterRender = null;
    if (later) later();
  }
  function composerHTML() {
    return `<div class="composer-box">${ic("pencil", 18)}<span class="txt">${esc(t("composer.dbl"))}</span><span class="sep"></span><span class="txt right">${esc(t("composer.right"))}</span>
      <button class="ib tip-left" type="button" id="keys-btn" data-tip="${esc(t("composer.keys"))}" aria-label="${esc(t("composer.keys"))}" aria-haspopup="dialog">${ic("keyboard")}</button></div>`;
  }
  function markSelected() {
    $$(".m").forEach((m) => m.classList.toggle("on", m.dataset.id === S.selected));
    placeGrips();
  }
  function select(id, opts) {
    if (S.selected === id && !(opts && opts.force)) return;
    S.selected = id;
    markSelected();
    buildPane();
    if (opts && opts.scroll) { const m = $(`.m[data-id="${CSS.escape(id)}"]`); if (m) m.scrollIntoView({ block: "nearest" }); }
  }

  /* ---------------------------------------------------------------- units: the editable parts of a drawn screen */
  const UNIT_SEL = "[data-kit-line], .btn[data-kit-path], .sel[data-kit-path], .mt[data-kit-path], .fl[data-kit-path], .embed .title[data-kit-path], .embed .author[data-kit-path], .embed .footer[data-kit-path], .fname[data-kit-path]";
  function range(attr) { const [a, b] = String(attr).split("-").map(Number); return [a, Number.isNaN(b) || b === undefined ? a : b]; }
  function unitFor(el, stage) {
    if (!el || !stage) return null;
    const item = ITEMS.get(stage.dataset.id);
    const P = item.payload;
    const keys = (el.getAttribute("data-kit-copy") || "").split(" ").filter(Boolean);
    if (el.hasAttribute("data-kit-line")) {
      const path = el.getAttribute("data-kit-path");
      const value = Kit.at(P, path);
      if (typeof value !== "string") return null;
      const [from, to] = range(el.getAttribute("data-kit-line"));
      const raw = value.split("\n").slice(from, to + 1).join("\n");
      if (!raw.trim()) return null;
      return { kind: "line", el, stage, item, path, from, to, raw, keys, tag: el.tagName };
    }
    const path = el.getAttribute("data-kit-path");
    if (el.classList.contains("btn")) {
      const b = Kit.at(P, path);
      if (!b || !b.label) return null;
      return { kind: "string", el, stage, item, path: path + ".label", raw: b.label, keys, button: path };
    }
    if (el.classList.contains("sel")) {
      const s = Kit.at(P, path) || {};
      const picked = (s.options || []).map((o, i) => (o.default ? i : -1)).filter((i) => i >= 0);
      if (picked.length === 1) return { kind: "string", el, stage, item, path: `${path}.options.${picked[0]}.label`, raw: s.options[picked[0]].label, keys };
      if (!picked.length && s.placeholder) return { kind: "string", el, stage, item, path: `${path}.placeholder`, raw: s.placeholder, keys };
      return null;
    }
    const value = Kit.at(P, path);
    if (typeof value === "string" && value.trim()) return { kind: "string", el, stage, item, path, raw: value, keys };
    return null;
  }
  const unitsOf = (stage) => $$(UNIT_SEL, stage).map((el) => unitFor(el, stage)).filter(Boolean);
  function budgetOf(unit) {
    const keys = unit.keys || [];
    if (keys.some((k) => /\.form\.steps\.form\.description$/.test(k))) return TOK.budgets.description;
    if (keys.some((k) => /\.form\.steps\.(?!form\.|confirm\.)[^.]+\.description$/.test(k))) return TOK.budgets.step_line;
    return null;
  }
  function screenEmojis(unit) {
    const found = new Set();
    walkStrings(unit.item.payload, "", (path, value) => {
      value.split("\n").forEach((line, i) => {
        if (path === unit.path && (unit.kind !== "line" || (i >= unit.from && i <= unit.to))) return;
        if (/^\s*>/.test(line) || /\.description$/.test(path) && /options/.test(path)) return;
        emojisIn(line).forEach((e) => found.add(e));
      });
    });
    walkObjects(unit.item.payload, "", (path, o) => {
      if (o.type === 2 && o.emoji && o.emoji.name && path + ".label" !== unit.path) found.add(o.emoji.name.replace(/\uFE0F/g, ""));
      if (o.type === 3) (o.options || []).filter((x) => x.default && x.emoji && x.emoji.name).forEach((x) => found.add(x.emoji.name.replace(/\uFE0F/g, "")));
    });
    return found;
  }
  function warningsFor(unit, text) {
    const out = [];
    const plain = String(text).replace(/^(#{1,3} |-# |> )/, "");
    const budget = budgetOf(unit);
    if (budget && plain.length > budget) out.push(t("warn.budget", { n: plain.length, max: budget }));
    if (/[\u2013\u2014]/.test(text)) out.push(t("warn.dash"));
    if (unit.kind === "line" && /^#{1,2} /.test(text)) {
      const list = emojisIn(plain);
      const bare = plain.trim();
      if (!list.length) out.push(t("warn.titleNone"));
      else if (list.length > 1) out.push(t("warn.titleMany", { n: list.length }));
      else {
        const first = (bare.match(EMO) || [""])[0];
        if (!bare.startsWith(first) && !bare.endsWith(first)) out.push(t("warn.titlePlace"));
      }
    }
    const others = screenEmojis(unit);
    [...new Set(emojisIn(text))].forEach((e) => { if (others.has(e)) out.push(t("warn.repeat", { e })); });
    return out;
  }

  /* ---------------------------------------------------------------- changes */
  function screensIn(ids) { return new Set(ids.filter((id) => ITEMS.has(id)).map((id) => groupKey(ITEMS.get(id)))).size; }
  function scopeText(targets, item) {
    const n = screensIn(targets.map((x) => x.id || (x.item && x.item.id)));
    return n > 1 ? t("scope.on", { n }) : t("scope.only", { screen: screenName(item) });
  }
  function commit(change) {
    if (!change.patches.length) return null;
    change.patches.forEach((p) => setAt(p, p.after));
    change.n = ++S.seq;
    change.commands = [...new Set(change.patches.filter((p) => p.obj !== "tokens").map((p) => ITEMS.get(p.id).command || ITEMS.get(p.id).form).filter(Boolean))];
    S.changes.push(change);
    if (change.task && !S.tasks[change.task]) { S.tasks[change.task] = true; store.set("kds.tasks", JSON.stringify(S.tasks)); }
    afterChange(change.patches);
    return change;
  }
  function afterChange(patches) {
    const ids = [...new Set(patches.filter((p) => p.obj !== "tokens").map((p) => p.id))];
    refreshItems(ids);
    buildChannels();
    updateChangesButton();
    updateFlow();
    if (S.route.kind === "play") drawPlay();
    if (S.route.kind === "style" || S.route.kind === "agents" || S.route.kind === "home") { const keep = Boolean($("#review")); render(); if (keep) drawReview(true); }
    else if ($("#review")) drawReview(true);
  }
  function undo(change) {
    const ok = change.patches.every((p) => same(getAt(p), p.after));
    if (!ok) { toast(t("changes.conflict")); return false; }
    change.patches.slice().reverse().forEach((p) => setAt(p, p.before));
    S.changes = S.changes.filter((c) => c !== change);
    afterChange(change.patches);
    return true;
  }
  function updateChangesButton() {
    const b = $("#save-btn");
    if (!b) return;
    b.outerHTML = saveHTML(S.changes.length);
  }

  /* text */
  function sameLineTargets(unit) {
    const out = [];
    ITEMS.forEach((it) => {
      if (it.locale !== unit.item.locale) return;
      walkStrings(it.payload, "", (path, value) => {
        const hit = unit.kind === "line" ? (unit.raw.includes("\n") ? value.includes(unit.raw) : value.split("\n").includes(unit.raw)) : value === unit.raw;
        if (hit) out.push({ id: it.id, path, value });
      });
    });
    return out;
  }
  function applyText(unit, text, all) {
    const patches = [];
    if (!all) {
      const value = Kit.at(unit.item.payload, unit.path);
      let next = text;
      if (unit.kind === "line") { const lines = value.split("\n"); lines.splice(unit.from, unit.to - unit.from + 1, ...text.split("\n")); next = lines.join("\n"); }
      patches.push({ id: unit.item.id, path: unit.path, before: value, after: next });
    } else {
      sameLineTargets(unit).forEach((x) => {
        let next;
        if (unit.kind !== "line") next = text;
        else if (unit.raw.includes("\n")) next = x.value.split(unit.raw).join(text);
        else next = x.value.split("\n").map((l) => (l === unit.raw ? text : l)).join("\n");
        patches.push({ id: x.id, path: x.path, before: x.value, after: next });
      });
    }
    const warn = warningsFor(unit, text);
    return commit({
      kind: "text", task: "text", focus: unit.item.id, warn, texts: keyEdits(unit, text), locale: unit.item.locale,
      text: (([from, to]) => t("change.text", { from, to, scope: scopeText(patches, unit.item) }))(clipped(plainOf(unit.raw, unit.item.locale), plainOf(text, unit.item.locale))),
    patches });
  }
  /* which copy keys an edited line touches, and each key's new value when the line shows that key whole */
  function keyValueAfter(value, oldRaw, newRaw) {
    const strip = (s) => String(s).replace(/^(#{1,3} |-# |> |\s*[-*] )/, "");
    const o = strip(oldRaw);
    const n = strip(newRaw);
    if (o === value) return { state: "changed", value: n };
    const at = o.indexOf(value);
    if (at >= 0) {
      const pre = o.slice(0, at);
      const post = o.slice(at + value.length);
      if (n.startsWith(pre) && n.endsWith(post) && n.length >= pre.length + post.length) {
        const mid = n.slice(pre.length, n.length - post.length);
        return mid === value ? { state: "same" } : { state: "changed", value: mid };
      }
      return n.includes(value) ? { state: "same" } : { state: "unknown" };
    }
    return { state: "unknown" };
  }
  function keyEdits(unit, next) {
    const locale = unit.item.locale;
    return (unit.keys || []).map((key) => {
      const now = Kit.copyOf(key, locale);
      const twin = Kit.copyOf(key, other(locale));
      if (typeof now !== "string") return null;
      const got = keyValueAfter(now, unit.raw, next);
      if (got.state === "same") return null;
      return { key, locale, before: { [locale]: now, [other(locale)]: twin || "" }, after: got.state === "changed" ? got.value : null };
    }).filter(Boolean);
  }

  /* buttons */
  function buttonKey(item, label) {
    const keys = Kit.match(label || "", item.locale).filter((k) => (Kit.copyOf(k, item.locale) || "").trim() === String(label || "").trim());
    return keys.find((k) => /(^|\.)buttons\./.test(k)) || keys[0] || null;
  }
  function eachButton(payload, fn) { walkObjects(payload, "", (path, o) => { if (o.type === 2) fn(path, o); }); }
  function matchButtons(item, b, field) {
    const key = buttonKey(item, b.label);
    const out = [];
    ITEMS.forEach((it) => {
      const want = key ? Kit.copyOf(key, it.locale) : it.locale === item.locale ? b.label : null;
      if (!want) return;
      eachButton(it.payload, (path, o) => {
        if ((o.label || "") !== want) return;
        if (field === "style" && o.style !== b.style) return;
        if (field === "emoji" && ((o.emoji || {}).name || "") !== ((b.emoji || {}).name || "")) return;
        out.push({ id: it.id, path });
      });
    });
    return out;
  }
  const buttonLabel = (b) => b.label || (b.emoji && b.emoji.name) || "";
  const STYLE_NAME = { 1: "primary", 2: "secondary", 3: "success", 4: "danger" };
  const stepOf = (item) => String(item.screen || "").split(".")[0] || null;
  function lookApi(item, b, change) {
    const key = buttonKey(item, b.label) || "";
    const m = key.match(/^buttons\.([\w-]+)\.label$/);
    const body = { button: m ? m[1] : null, scope: S.scopeAll ? "token" : "row", ...change };
    if (!S.scopeAll) Object.assign(body, { component: compOf(item) || null, row: null, index: null });
    return { endpoint: "/api/look", body, file: S.scopeAll && m ? `app/design/tokens.yml · buttons.${m[1]}` : null, note: m ? (S.scopeAll ? null : "row") : "button" };
  }
  function setButtonStyle(item, bpath, style) {
    const b = Kit.at(item.payload, bpath);
    if (!b || b.style === style) return;
    const targets = S.scopeAll ? matchButtons(item, b, "style") : [{ id: item.id, path: bpath }];
    const patches = targets.map((x) => ({ id: x.id, path: x.path + ".style", before: Kit.at(ITEMS.get(x.id).payload, x.path + ".style"), after: style }));
    const ch = commit({ kind: "colour", task: "colour", focus: item.id, button: bpath, api: lookApi(item, b, { style: STYLE_NAME[style] }), text: t("change.colour", { label: buttonLabel(b), from: low(t("colours." + b.style)), to: low(t("colours." + style)), scope: scopeText(patches, item) }), patches });
    if (ch) toastChange(ch);
  }
  function setButtonEmoji(item, bpath, emoji) {
    const b = Kit.at(item.payload, bpath);
    const from = (b.emoji || {}).name || "";
    if (from === emoji) return;
    const targets = S.scopeAll ? matchButtons(item, b, "emoji") : [{ id: item.id, path: bpath }];
    const patches = targets.map((x) => ({ id: x.id, path: x.path + ".emoji", before: clone(Kit.at(ITEMS.get(x.id).payload, x.path + ".emoji")), after: emoji ? { id: null, name: emoji } : undefined }));
    const unit = { kind: "string", item, path: bpath + ".label", raw: "" };
    const warn = emoji && screenEmojis(unit).has(emoji.replace(/\uFE0F/g, "")) ? [t("warn.repeat", { e: emoji })] : [];
    const ch = commit({ kind: "emoji", focus: item.id, button: bpath, warn, api: lookApi(item, b, { emoji: emoji || "" }), text: t("change.emoji", { label: b.label || from, from: from || t("change.none"), to: emoji || t("change.none"), scope: scopeText(patches, item) }), patches });
    if (ch) toastChange(ch);
  }
  function rowSignature(item, row) { return (row.components || []).map((o) => (o.type === 2 ? buttonKey(item, o.label) || "@" + (o.label || (o.emoji || {}).name || "") : "#" + o.type)).join("|"); }
  function reorderRow(item, rowPath, from, to, how) {
    const row = Kit.at(item.payload, rowPath);
    if (!row || from === to || to < 0 || to >= row.components.length) return;
    const sig = rowSignature(item, row);
    const targets = [];
    if (S.scopeAll) {
      ITEMS.forEach((it) => walkObjects(it.payload, "", (path, o) => { if (o.type === 1 && (o.components || []).length === row.components.length && rowSignature(it, o) === sig) targets.push({ id: it.id, path }); }));
    } else targets.push({ id: item.id, path: rowPath });
    const patches = targets.map((x) => {
      const list = clone(Kit.at(ITEMS.get(x.id).payload, x.path + ".components"));
      const next = list.slice();
      const [moved] = next.splice(from, 1);
      next.splice(to, 0, moved);
      return { id: x.id, path: x.path + ".components", before: list, after: next };
    });
    const label = buttonLabel(row.components[from]);
    const scope = scopeText(patches, item);
    const text = how === "left" ? t("change.moveLeft", { label, scope }) : how === "right" ? t("change.moveRight", { label, scope }) : t("change.position", { label, from: from + 1, to: to + 1, scope });
    const ch = commit({ kind: "order", task: "order", focus: item.id, row: rowPath, from, to, text, patches, api: { endpoint: "/api/row", body: { component: compOf(item) || null, row: null, from, to }, note: "row" } });
    if (ch) toastChange(ch);
  }

  /* cards: accent, picture, sections */
  function containerOf(el, stage) {
    const ctr = el.closest(".ctr[data-kit-path]") || $(".ctr[data-kit-path]", stage);
    return ctr ? ctr.getAttribute("data-kit-path") : null;
  }
  function accentKey(value) {
    if (value == null) return "none";
    const hex = Number(value).toString(16).padStart(6, "0").toUpperCase();
    for (const group of ["colours", "platforms"]) for (const [k, tok] of Object.entries(TOK[group])) if (tok.hex.toUpperCase() === hex) return k;
    return "#" + hex;
  }
  const accentName = (value) => { const k = accentKey(value); return k.startsWith("#") ? k : t("accents." + k); };
  function sameComponent(item, test) {
    const out = [];
    const comp = compOf(item);
    ITEMS.forEach((it) => { if (compOf(it) !== comp) return; walkObjects(it.payload, "", (path, o) => { if (test(o)) out.push({ id: it.id, path }); }); });
    return out;
  }
  function setAccent(item, cpath, value) {
    const ctr = Kit.at(item.payload, cpath);
    const from = ctr.accent_color;
    if (from === value) return;
    const targets = S.scopeAll ? sameComponent(item, (o) => o.type === 17 && o.accent_color === from) : [{ id: item.id, path: cpath }];
    const patches = targets.map((x) => ({ id: x.id, path: x.path + ".accent_color", before: Kit.at(ITEMS.get(x.id).payload, x.path + ".accent_color"), after: value }));
    const ch = commit({ kind: "accent", task: "colour", focus: item.id, api: { endpoint: "/api/accent", body: { component: compOf(item) || null, accent: accentKey(value) } }, text: t("change.accent", { from: low(accentName(from)), to: low(accentName(value)), scope: scopeText(patches, item) }), patches });
    if (ch) toastChange(ch);
  }
  const picKey = (url) => PICS.find((k) => pictureUrl(k) === url) || "other";
  function setPicture(item, tpath, key) {
    const th = Kit.at(item.payload, tpath);
    const from = (th.media || {}).url;
    const url = pictureUrl(key);
    if (from === url) return;
    const targets = S.scopeAll ? sameComponent(item, (o) => o.type === 11 && (o.media || {}).url === from) : [{ id: item.id, path: tpath }];
    const patches = targets.map((x) => { const before = clone(Kit.at(ITEMS.get(x.id).payload, x.path + ".media")); return { id: x.id, path: x.path + ".media", before, after: { ...before, url } }; });
    const ch = commit({ kind: "picture", task: "colour", focus: item.id, picture: key, api: { endpoint: "/api/edit", body: { file: `component:${compOf(item)}`, op: "set", path: ["picture"], value: key } }, text: t("change.picture", { from: low(t("pictures." + picKey(from))), to: low(t("pictures." + key)), scope: scopeText(patches, item) }), patches });
    if (ch) toastChange(ch);
  }
  function sectionsOf(list) {
    const tokens = [];
    let cur = [];
    (list || []).forEach((c, i) => {
      if (c.type === 14 && c.divider !== false) { if (cur.length) tokens.push(cur); cur = []; } else cur.push(i);
    });
    if (cur.length) tokens.push(cur);
    if (tokens.length < 3) return [];
    const last = tokens[tokens.length - 1];
    const lastFirst = list[last[0]];
    const footer = lastFirst && lastFirst.type === 10 && /^-# /.test(lastFirst.content || "");
    const movable = tokens.slice(1, footer ? -1 : undefined);
    return movable.length >= 2 ? movable : [];
  }
  function sectionLabel(list, group) {
    for (const i of group) {
      const c = list[i];
      const text = c.type === 10 ? c.content : c.type === 9 ? ((c.components || [])[0] || {}).content : null;
      if (text) return short(plainOf(text.split("\n")[0]), 24);
    }
    return "";
  }
  function moveSection(item, cpath, index, dir) {
    const list = Kit.at(item.payload, cpath + ".components");
    const groups = sectionsOf(list);
    const to = index + dir;
    if (!groups[index] || to < 0 || to >= groups.length) return null;
    const label = sectionLabel(list, groups[index]);
    const targets = [];
    if (S.scopeAll && item.screen) {
      ITEMS.forEach((it) => { if (it.command === item.command && it.screen === item.screen) walkObjects(it.payload, "", (path, o) => { if (o.type === 17 && sectionsOf(o.components).length === groups.length) targets.push({ id: it.id, path }); }); });
    } else targets.push({ id: item.id, path: cpath });
    const patches = targets.map((x) => {
      const before = clone(Kit.at(ITEMS.get(x.id).payload, x.path + ".components"));
      return { id: x.id, path: x.path + ".components", before, after: permuteSections(before, index, to) };
    });
    const ch = commit({ kind: "section", task: "order", focus: item.id, cpath, from: index, to, api: { endpoint: "/api/sections", body: { form: item.command, step: stepOf(item), from: index, to } }, text: t("change.section", { label, dir: t(dir < 0 ? "change.up" : "change.down"), scope: scopeText(patches, item) }), patches });
    if (ch) toastChange(ch);
    return ch;
  }
  function permuteSections(list, from, to) {
    const groups = sectionsOf(list);
    const order = groups.map((g, i) => i);
    const [moved] = order.splice(from, 1);
    order.splice(to, 0, moved);
    const out = [];
    list.forEach((c, i) => {
      const g = groups.findIndex((gr) => gr.includes(i));
      if (g === -1) { out.push(c); return; }
      if (groups[g][0] !== i) return;
      groups[order[g]].forEach((j) => out.push(list[j]));
    });
    return clone(out);
  }

  /* tokens */
  function setToken(path, value) {
    const [group, key] = path.split(".");
    if (group === "budgets") {
      const before = TOK.budgets[key];
      if (before === value) return;
      commit({ kind: "token", api: { endpoint: "/api/edit", body: { file: "tokens", op: "set", path: ["budgets", key], value } }, text: t("change.budget", { label: t("style." + key), from: before, to: value }), patches: [{ obj: "tokens", path, before, after: value }] });
      return;
    }
    const tok = TOK[group][key];
    const before = tok.hex;
    if (before.toUpperCase() === value.toUpperCase()) return;
    const from = parseInt(before, 16);
    const to = parseInt(value, 16);
    const patches = [{ obj: "tokens", path: `${group}.${key}.hex`, before, after: value.toUpperCase() }];
    const seen = new Set();
    ITEMS.forEach((it) => walkObjects(it.payload, "", (p, o) => {
      if (o.type === 17 && o.accent_color === from) { patches.push({ id: it.id, path: p + ".accent_color", before: from, after: to }); seen.add(it.id); }
      if (o.color === from && o.description !== undefined) { patches.push({ id: it.id, path: p + ".color", before: from, after: to }); seen.add(it.id); }
    }));
    commit({ kind: "token", task: "colour", api: { endpoint: "/api/edit", body: { file: "tokens", op: "set", path: [group, key, "hex"], value: value.toUpperCase() } }, text: t("change.token", { label: t("accents." + key), from: before, to: value.toUpperCase(), n: seen.size }), patches });
  }

  /* ---------------------------------------------------------------- inline editor */
  let EDITOR = null;
  function openEditor(unit) {
    closeEditor();
    closeFloating();
    if (!unit) return;
    const host = unit.stage.closest(".m");
    if (host) select(host.dataset.id);
    const pop = unit.kind !== "line" && (unit.el.closest(".btn, .sel, .modal") !== null);
    const targets = sameLineTargets(unit);
    const reach = screensIn(targets.map((x) => x.id));
    const budget = budgetOf(unit);
    const box = D.createElement("div");
    box.className = "ed" + (pop ? " ed-pop" : "");
    box.setAttribute("role", "group");
    box.setAttribute("aria-label", t("editor.label"));
    const scope = reach > 1 ? `<div class="ed-scope"><span>${esc(t("editor.scope"))}</span>
      <label><input type="radio" name="ed-scope" value="here" ${S.scopeAll ? "" : "checked"}>${esc(t("editor.here"))}</label>
      <label><input type="radio" name="ed-scope" value="all" ${S.scopeAll ? "checked" : ""}>${esc(t("editor.all", { n: reach }))}</label></div>` : "";
    box.innerHTML = `<textarea class="ed-in" rows="1" spellcheck="false" aria-label="${esc(t("editor.label"))}"></textarea>
      <div class="ed-warn" aria-live="polite"></div>${scope}
      <div class="ed-foot"><span>${esc(t("editor.keys"))}</span><span class="ed-count"></span><span class="grow"></span>
        <span class="ed-reason">${esc(t("editor.unchanged"))}</span>
        <button class="btn2" type="button" data-ed="cancel">${esc(t("editor.cancel"))}</button>
        <button class="btn1" type="button" data-ed="save" disabled>${esc(t("editor.save"))}</button></div>`;
    const input = box.querySelector("textarea");
    const mark = unit.kind === "line" && !unit.raw.includes("\n") ? (unit.raw.match(/^(#{1,3} |-# |> |\s*[-*] |\s*\d+\. )/) || [""])[0] : "";
    const full = () => mark + input.value;
    input.value = unit.raw.slice(mark.length);
    if (pop) {
      D.body.appendChild(box);
      const r = unit.el.getBoundingClientRect();
      const w = Math.min(340, innerWidth - 32);
      box.style.left = Math.max(16, Math.min(r.left, innerWidth - w - 16)) + "px";
      box.style.top = Math.min(r.bottom + 8, innerHeight - 240) + "px";
    } else {
      unit.el.hidden = true;
      unit.el.after(box);
    }
    const grow = () => { input.style.height = "auto"; input.style.height = input.scrollHeight + 2 + "px"; };
    const check = () => {
      const dirty = full() !== unit.raw;
      box.querySelector('[data-ed="save"]').disabled = !dirty;
      box.querySelector(".ed-reason").hidden = dirty;
      const warns = warningsFor(unit, full());
      box.querySelector(".ed-warn").innerHTML = warns.map((w) => `<div>${ic("alert", 16)}<span>${esc(w)}</span></div>`).join("");
      const count = box.querySelector(".ed-count");
      if (budget) {
        const n = input.value.length;
        count.textContent = t("editor.count", { n, max: budget });
        count.classList.toggle("over", n > budget);
      }
      grow();
    };
    input.addEventListener("input", check);
    input.addEventListener("keydown", (e) => {
      if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); closeEditor(true); }
      if (e.key === "Enter" && !e.shiftKey && !e.isComposing) { e.preventDefault(); save(); }
    });
    const save = () => {
      const text = full();
      if (text === unit.raw) return;
      if (!input.value.trim()) {
        let err = box.querySelector(".ed-err");
        if (!err) { err = D.createElement("div"); err.className = "ed-err"; err.setAttribute("role", "alert"); box.insertBefore(err, box.querySelector(".ed-foot")); }
        err.innerHTML = `${ic("alert", 16)}<span>${esc(t("editor.empty"))}</span>`;
        input.focus();
        return;
      }
      const all = Boolean(box.querySelector('input[name="ed-scope"][value="all"]:checked'));
      const where = { id: unit.item.id, path: unit.path, from: unit.from };
      EDITOR = null;
      box.remove();
      const ch = applyText(unit, text, all);
      showSaved(where);
      const back = $(`.m[data-id="${CSS.escape(S.selected || "")}"]`);
      if (back) back.focus({ preventScroll: true });
      if (ch && ch.warn && ch.warn.length) toastChange(ch);
    };
    box.addEventListener("click", (e) => {
      const b = e.target.closest("[data-ed]");
      if (!b) return;
      if (b.dataset.ed === "cancel") closeEditor(true);
      if (b.dataset.ed === "save") save();
    });
    box.addEventListener("change", (e) => { if (e.target.name === "ed-scope") S.scopeAll = e.target.value === "all"; });
    EDITOR = { unit, box };
    check();
    input.focus({ preventScroll: true });
    box.scrollIntoView({ block: "nearest" });
    input.setSelectionRange(input.value.length, input.value.length);
  }
  function closeEditor(refocus) {
    if (!EDITOR) return;
    const { unit, box } = EDITOR;
    EDITOR = null;
    box.remove();
    unit.el.hidden = false;
    if (refocus) { const m = unit.stage.closest(".m"); if (m) m.focus({ preventScroll: true }); }
  }
  function showSaved(where) {
    const stage = $(`.stage[data-id="${CSS.escape(where.id)}"]`);
    if (!stage) return;
    let el = $(`[data-kit-path="${CSS.escape(where.path)}"]${where.from !== undefined ? `[data-kit-line^="${where.from}"]` : ""}`, stage);
    if (!el && /\.label$/.test(where.path)) el = $(`[data-kit-path="${CSS.escape(where.path.replace(/\.label$/, ""))}"]`, stage);
    if (!el) el = $(`[data-kit-path^="${CSS.escape(where.path)}"]`, stage);
    if (!el) return;
    const range2 = D.createRange();
    range2.selectNodeContents(el);
    const rects = range2.getClientRects();
    const last = rects[rects.length - 1] || el.getBoundingClientRect();
    const base = stage.getBoundingClientRect();
    const tag = D.createElement("span");
    tag.className = "saved";
    tag.setAttribute("role", "status");
    tag.innerHTML = `${ic("check", 14)}${esc(t("editor.saved"))}`;
    stage.appendChild(tag);
    const left = Math.min(last.right - base.left + 8, base.width - 80);
    tag.style.left = Math.max(8, left) + "px";
    tag.style.top = Math.max(0, last.top - base.top) + "px";
    setTimeout(() => tag.remove(), 2100);
  }

  /* ---------------------------------------------------------------- menus */
  let MENU = null;
  function closeMenu() {
    if (!MENU) return;
    MENU.nodes.forEach((n) => n.remove());
    const back = MENU.returnFocus;
    MENU = null;
    if (back && D.body.contains(back)) back.focus({ preventScroll: true });
  }
  function menuNode(entries, level) {
    const box = D.createElement("div");
    box.className = "menu";
    box.setAttribute("role", "menu");
    box.dataset.level = level;
    entries.filter(Boolean).forEach((e, i) => {
      if (e === "-") { box.insertAdjacentHTML("beforeend", '<div class="menu-sep" role="separator"></div>'); return; }
      if (e.head) { box.insertAdjacentHTML("beforeend", `<div class="menu-head">${esc(e.head)}</div>`); return; }
      const b = D.createElement("button");
      b.type = "button";
      b.className = "mi";
      b.setAttribute("role", e.radio ? "menuitemradio" : "menuitem");
      if (e.radio) b.setAttribute("aria-checked", String(Boolean(e.on)));
      if (e.disabled) b.disabled = true;
      if (e.sub) { b.setAttribute("aria-haspopup", "menu"); b.setAttribute("aria-expanded", "false"); }
      const lead = e.radio ? `<span class="radio${e.on ? " on" : ""}"></span>` : e.swatch ? `<span class="sw" style="background:${e.swatch}"></span>` : e.pic ? `<img class="pic" src="${e.pic}" alt="">` : e.emo !== undefined ? (e.emo ? `<span class="emo">${withEmoji(e.emo)}</span>` : ic("x", 18)) : e.icon ? ic(e.icon) : "";
      const end = e.sub ? ic("right", 16) : e.check ? ic("check", 16) : "";
      b.innerHTML = `${lead}<span class="lbl">${esc(e.label)}</span>${end ? `<span class="end">${end}</span>` : ""}`;
      b._entry = e;
      b.dataset.i = i;
      box.appendChild(b);
    });
    return box;
  }
  function placeBox(box, x, y, anchor) {
    D.body.appendChild(box);
    const r = box.getBoundingClientRect();
    let left = x;
    let top = y;
    if (anchor) { left = anchor.right + 4; top = anchor.top - 4; if (left + r.width > innerWidth - 8) left = Math.max(8, anchor.left - r.width - 4); }
    if (left + r.width > innerWidth - 8) left = innerWidth - r.width - 8;
    if (top + r.height > innerHeight - 8) top = Math.max(8, innerHeight - r.height - 8);
    box.style.left = Math.max(8, left) + "px";
    box.style.top = Math.max(8, top) + "px";
  }
  function openMenu(x, y, entries, opts) {
    closeMenu();
    closeFloating(true);
    const root = menuNode(entries, 0);
    MENU = { nodes: [root], entries, returnFocus: (opts && opts.returnFocus) || D.activeElement, rebuild: opts && opts.rebuild };
    placeBox(root, x, y);
    const first = root.querySelector(".mi:not([disabled])");
    if (opts && opts.openSub) {
      const target = $$(".mi", root).find((b) => b._entry.id === opts.openSub);
      if (target) { openSub(target); return; }
    }
    if (first && opts && opts.keyboard) { first.focus(); first.classList.add("kb"); }
    else if (first) first.focus({ preventScroll: true });
  }
  function openSub(item) {
    const level = Number(item.closest(".menu").dataset.level);
    MENU.nodes.slice(level + 1).forEach((n) => n.remove());
    MENU.nodes = MENU.nodes.slice(0, level + 1);
    $$(".mi[aria-expanded]", item.closest(".menu")).forEach((b) => b.setAttribute("aria-expanded", "false"));
    item.setAttribute("aria-expanded", "true");
    const box = menuNode(item._entry.sub, level + 1);
    MENU.nodes.push(box);
    placeBox(box, 0, 0, item.getBoundingClientRect());
    const first = box.querySelector(".mi:not([disabled])");
    if (first) first.focus();
  }
  function runEntry(btn) {
    const e = btn._entry;
    if (!e || e.disabled) return;
    if (e.sub) { openSub(btn); return; }
    if (e.keep) {
      e.act();
      if (MENU && MENU.rebuild) {
        const r = MENU.nodes[0].getBoundingClientRect();
        const rebuild = MENU.rebuild;
        const back = MENU.returnFocus;
        const at = Number(btn.dataset.i);
        const fresh = rebuild();
        MENU.returnFocus = null;
        openMenu(r.left, r.top, fresh, { rebuild: fresh.rebuild || rebuild, returnFocus: back });
        const again = $(`.menu .mi[data-i="${at}"]`);
        if (again) { again.focus(); again.classList.add("kb"); }
      }
      return;
    }
    closeMenu();
    e.act();
  }
  D.addEventListener("click", (e) => {
    const mi = e.target.closest(".mi");
    if (mi && MENU) { e.preventDefault(); runEntry(mi); return; }
    if (MENU && !e.target.closest(".menu")) closeMenu();
  });
  D.addEventListener("mouseover", (e) => {
    const mi = e.target.closest(".menu .mi");
    if (!mi || !MENU) return;
    if (mi._entry && mi._entry.sub && mi.getAttribute("aria-expanded") !== "true") openSub(mi);
    else if (!mi._entry.sub) {
      const level = Number(mi.closest(".menu").dataset.level);
      if (MENU.nodes.length > level + 1) { MENU.nodes.slice(level + 1).forEach((n) => n.remove()); MENU.nodes = MENU.nodes.slice(0, level + 1); $$(".mi[aria-expanded]", mi.closest(".menu")).forEach((b) => b.setAttribute("aria-expanded", "false")); }
    }
  });
  function menuKeys(e) {
    if (!MENU) return false;
    const box = (D.activeElement && D.activeElement.closest(".menu")) || MENU.nodes[MENU.nodes.length - 1];
    const items = $$(".mi:not([disabled])", box);
    const at = items.indexOf(D.activeElement);
    const focus = (i) => { items.forEach((b) => b.classList.remove("kb")); const b = items[(i + items.length) % items.length]; if (b) { b.focus(); b.classList.add("kb"); } };
    if (e.key === "ArrowDown") { e.preventDefault(); focus(at + 1); return true; }
    if (e.key === "ArrowUp") { e.preventDefault(); focus(at - 1); return true; }
    if (e.key === "ArrowRight" && D.activeElement._entry && D.activeElement._entry.sub) { e.preventDefault(); openSub(D.activeElement); return true; }
    if ((e.key === "ArrowLeft" || e.key === "Escape") && Number(box.dataset.level) > 0) {
      e.preventDefault();
      const level = Number(box.dataset.level);
      MENU.nodes.slice(level).forEach((n) => n.remove());
      MENU.nodes = MENU.nodes.slice(0, level);
      const parent = $('.mi[aria-expanded="true"]', MENU.nodes[level - 1]);
      if (parent) { parent.setAttribute("aria-expanded", "false"); parent.focus(); }
      return true;
    }
    if (e.key === "Escape" || e.key === "Tab") { e.preventDefault(); closeMenu(); return true; }
    if ((e.key === "Enter" || e.key === " ") && D.activeElement.classList.contains("mi")) { e.preventDefault(); runEntry(D.activeElement); return true; }
    return false;
  }

  function scopeEntries(n) {
    return [
      { head: t("menu.scope") },
      { radio: true, on: !S.scopeAll, label: t("menu.here"), keep: true, act: () => { S.scopeAll = false; } },
      { radio: true, on: S.scopeAll, label: t("menu.all", { n }), keep: true, disabled: n < 2, act: () => { S.scopeAll = true; } },
      "-",
    ];
  }
  function commonEntries(stage, unit) {
    const item = ITEMS.get(stage.dataset.id);
    const m = stage.closest(".m");
    const main = m ? ITEMS.get(m.dataset.id) : item;
    const twin = counterpart(main);
    const toEn = main.locale === "pt-br";
    return [
      "-",
      twin && { icon: "languages", label: S.pair.has(main.id) ? t("tools.closeOther") : t(toEn ? "tools.inEn" : "tools.inPt"), act: () => togglePair(main.id) },
      unit && { icon: "copy", label: t("menu.copy"), act: () => copyText(plainOf(unit.raw, item.locale)) },
      { icon: "code", label: t("menu.agents"), act: () => go(href("agentes", item.id)) },
    ];
  }
  function buttonEntries(stage, btnEl) {
    const item = ITEMS.get(stage.dataset.id);
    const bpath = btnEl.getAttribute("data-kit-path");
    const b = Kit.at(item.payload, bpath);
    const rowPath = bpath.replace(/\.components\.\d+$/, "");
    const row = rowPath !== bpath ? Kit.at(item.payload, rowPath) : null;
    const inRow = row && row.type === 1;
    const idx = Number(bpath.split(".").pop());
    const reach = screensIn(matchButtons(item, b, "style").map((x) => x.id));
    const emojis = [...new Set(Object.values(TOK.buttons).map((x) => x.emoji).filter((x) => x && !x.startsWith(":")))];
    const unit = unitFor(btnEl, stage);
    const list = [
      ...scopeEntries(reach),
      unit && { icon: "pencil", label: t("menu.editText"), act: () => openEditor(unitFor($(`[data-kit-path="${CSS.escape(bpath)}"]`, stage), stage)) },
      b.style <= 4 && { icon: "palette", label: t("menu.colour"), id: "colour", sub: [1, 2, 3, 4].map((st) => ({ swatch: BTN_HEX[st], label: t("colours." + st), check: b.style === st, act: () => setButtonStyle(item, bpath, st) })) },
      { icon: "smile", label: t("menu.emoji"), id: "emoji", sub: [{ emo: "", label: t("menu.noEmoji"), check: !(b.emoji && b.emoji.name), act: () => setButtonEmoji(item, bpath, "") }, ...emojis.map((e) => ({ emo: e, label: e, check: (b.emoji || {}).name === e, act: () => setButtonEmoji(item, bpath, e) }))] },
      inRow && { icon: "left", label: t("menu.left"), disabled: idx === 0, act: () => reorderRow(item, rowPath, idx, idx - 1, "left") },
      inRow && { icon: "rightArrow", label: t("menu.right"), disabled: idx === row.components.length - 1, act: () => reorderRow(item, rowPath, idx, idx + 1, "right") },
      ...commonEntries(stage, unit),
    ];
    list.rebuild = () => buttonEntries(stage, $(`[data-kit-path="${CSS.escape(bpath)}"]`, stage));
    return list;
  }
  function cardEntries(stage, target, unit) {
    const item = ITEMS.get(stage.dataset.id);
    const cpath = containerOf(target, stage);
    const ctr = cpath ? Kit.at(item.payload, cpath) : null;
    const entries = [];
    if (ctr) {
      const reach = screensIn(sameComponent(item, (o) => o.type === 17 && o.accent_color === ctr.accent_color).map((x) => x.id));
      entries.push(...scopeEntries(reach));
    }
    if (unit) entries.push({ icon: "pencil", label: t("menu.editText"), act: () => openEditor(unitFor(unit.el, stage)) });
    if (ctr) {
      entries.push({ icon: "palette", label: t("menu.accent"), id: "accent", sub: ACCENTS.map((k) => { const v = parseInt(TOK.colours[k].hex, 16); return { swatch: "#" + TOK.colours[k].hex, label: t("accents." + k), check: ctr.accent_color === v, act: () => setAccent(item, cpath, v) }; }) });
      const thumbEl = $(`[data-kit-kind="thumbnail"][data-kit-path^="${CSS.escape(cpath)}."]`, stage);
      if (thumbEl) {
        const tpath = thumbEl.getAttribute("data-kit-path");
        const url = ((Kit.at(item.payload, tpath) || {}).media || {}).url;
        entries.push({ icon: "image", label: t("menu.picture"), id: "picture", sub: PICS.map((k) => ({ pic: PIC_SRC[k], label: t("pictures." + k), check: url === pictureUrl(k), act: () => setPicture(item, tpath, k) })) });
      }
      const groups = sectionsOf(ctr.components);
      const own = target.closest("[data-kit-path]");
      const p = own ? own.getAttribute("data-kit-path") : "";
      const prefix = cpath + ".components.";
      if (groups.length && p.startsWith(prefix)) {
        const idx = Number(p.slice(prefix.length).split(".")[0]);
        const g = groups.findIndex((gr) => gr.includes(idx));
        if (g >= 0) {
          entries.push({ icon: "up", label: t("menu.up"), disabled: g === 0, act: () => moveSection(item, cpath, g, -1) });
          entries.push({ icon: "downArrow", label: t("menu.down"), disabled: g === groups.length - 1, act: () => moveSection(item, cpath, g, 1) });
        }
      }
    }
    entries.push(...commonEntries(stage, unit));
    entries.rebuild = () => cardEntries(stage, D.body.contains(target) ? target : stage, unit && D.body.contains(unit.el) ? unit : null);
    return entries;
  }
  function entriesAt(target) {
    const stage = target.closest(".stage");
    if (!stage) return null;
    const btn = target.closest(".btn[data-kit-path]");
    if (btn) return buttonEntries(stage, btn);
    const unitEl = target.closest(UNIT_SEL);
    return cardEntries(stage, target, unitEl ? unitFor(unitEl, stage) : null);
  }

  /* ---------------------------------------------------------------- right pane */
  function buildPane() {
    const pane = $("#pane");
    if (!pane) return;
    if (S.search) { pane.innerHTML = searchHTML(); return; }
    if (!VIEW || !VIEW.pane) { pane.innerHTML = ""; return; }
    const close = `<button class="ib pane-close" type="button" id="pane-close" aria-label="${esc(t("pane.close"))}">${ic("x")}</button>`;
    const searchBox = `<div class="search pane-search" role="search">${ic("search", 16)}<input id="search2" type="search" placeholder="${esc(t("header.search"))}" value="" aria-label="${esc(t("search.label"))}"></div>`;
    const m = S.selected && $(`.m[data-id="${CSS.escape(S.selected)}"]`);
    if (!m) {
      pane.innerHTML = `<div class="pane-in">${searchBox}<div class="pane-head"><h2>${esc(t("pane.onScreen"))}</h2>${close}</div><div class="empty"><p>${esc(t("pane.pick"))}</p><button class="btn2" type="button" id="pick-first">${esc(t("pane.pickFirst"))}</button></div></div>`;
      return;
    }
    const item = ITEMS.get(S.selected);
    const stage = $(".stage", m);
    const units = unitsOf(stage).filter((u) => !u.el.closest(".btn"));
    const texts = units.map((u, i) => {
      const warns = warningsFor(u, u.raw);
      const shown = withEmoji(plainOf(u.raw, item.locale));
      return `<div class="row-ed"><span class="txt">${shown}</span>${warns.length ? `<span class="warn tip-left" data-tip="${esc(warns[0])}" aria-label="${esc(warns.join(" "))}" tabindex="0">${ic("alert", 16)}</span>` : ""}
        <button class="ib" type="button" data-unit="${i}" aria-label="${esc(t("pane.editAria", { t: short(plainOf(u.raw, item.locale), 40) }))}">${ic("pencil", 16)}</button></div>`;
    }).join("");
    const btns = $$(".btn[data-kit-path]", stage).map((el) => {
      const b = Kit.at(item.payload, el.getAttribute("data-kit-path"));
      if (!b) return "";
      const label = b.label || (b.emoji || {}).name || "";
      return `<div class="row-ed"><span class="sw" style="background:${BTN_HEX[b.style] || "#424249"}"></span><span class="txt">${withEmoji(((b.emoji || {}).name ? b.emoji.name + " " : "") + (b.label || ""))}</span>
        <span class="meta">${esc(t("colours." + b.style))}</span>
        <button class="ib" type="button" data-btn="${esc(el.getAttribute("data-kit-path"))}" aria-haspopup="menu" aria-label="${esc(t("pane.colourAria", { t: label }))}">${ic("palette", 16)}</button></div>`;
    }).join("");
    let card = "";
    const ctrEl = $(".ctr[data-kit-path]", stage);
    if (ctrEl) {
      const ctr = Kit.at(item.payload, ctrEl.getAttribute("data-kit-path"));
      const thumbEl = $(`[data-kit-kind="thumbnail"]`, ctrEl);
      const url = thumbEl ? ((Kit.at(item.payload, thumbEl.getAttribute("data-kit-path")) || {}).media || {}).url : null;
      const hex = ctr.accent_color != null ? "#" + Number(ctr.accent_color).toString(16).padStart(6, "0") : "transparent";
      card = `<div class="grp"><h3>${esc(t("pane.card"))}</h3>
        <div class="row-ed"><span class="sw" style="background:${hex}"></span><span class="txt">${esc(t("pane.accent"))}</span><span class="meta">${esc(accentName(ctr.accent_color))}</span>
          <button class="ib" type="button" data-card="accent" aria-haspopup="menu" aria-label="${esc(t("menu.accent"))}">${ic("pencil", 16)}</button></div>
        ${thumbEl ? `<div class="row-ed"><img class="pic" src="${thumbEl.getAttribute("src")}" alt=""><span class="txt">${esc(t("pane.picture"))}</span><span class="meta">${esc(t("pictures." + picKey(url)))}</span>
          <button class="ib" type="button" data-card="picture" aria-haspopup="menu" aria-label="${esc(t("menu.picture"))}">${ic("pencil", 16)}</button></div>` : ""}</div>`;
    }
    const compId = compOf(item) || item.component;
    const comp = Kit.component(compId);
    const parts = [];
    const seenPart = new Set();
    const addPart = (id, label) => { if (!Kit.component(id) || seenPart.has(label)) return; seenPart.add(label); parts.push({ id, label }); };
    if (comp) addPart(compId, compName(compId));
    if (item.frame) addPart(item.frame, compName(item.frame));
    (item.kinds || []).forEach((k) => addPart("field", `${compName("field")}: ${variantName(k)}`));
    const partsHTML = parts.map((p) => `<a class="row-ed link" href="${href("componentes", p.id)}"><span class="txt">${esc(p.label)}</span><span class="meta">${ic("right", 16)}</span></a>`).join("");
    const where = item.command ? `${cmdName(item.command)} · ${pathName(item.path)}` : compName(item.component);
    const rules = comp ? (comp.rules || []).map((r) => plainProse(r.says)) : [];
    const shownRules = S.rulesOpen ? rules : rules.slice(0, 2);
    const more = rules.length > 2 ? `<button class="linkbtn" type="button" id="rules-more">${esc(S.rulesOpen ? t("pane.fewer") : t("pane.seeAll", { n: rules.length }))}</button>` : "";
    const blank = $("img.blank", stage) ? `<p class="muted note-line">${ic("image", 16)}<span>${esc(t("pane.blank"))}</span></p>` : "";
    pane.innerHTML = `<div class="pane-in">${searchBox}
      <div class="pane-head"><h2>${esc(screenName(item))}<span class="sub">${esc(where)}</span></h2>${close}</div>${blank}
      ${partsHTML ? `<div class="grp"><h3>${esc(t("pane.components"))}<span class="num">${parts.length}</span></h3>${partsHTML}</div>` : ""}
      ${card}
      ${texts ? `<div class="grp"><h3>${esc(t("pane.texts"))}<span class="num">${units.length}</span></h3>${texts}</div>` : ""}
      ${btns ? `<div class="grp"><h3>${esc(t("pane.buttons"))}<span class="num">${$$(".btn[data-kit-path]", stage).length}</span></h3>${btns}</div>` : ""}
      ${rules.length ? `<div class="grp${S.rulesOpen ? " rules-open" : ""}"><h3>${esc(t("pane.rules"))}</h3>${shownRules.map((r) => `<div class="rule">${esc(r)}</div>`).join("")}${more}
</div>` : ""}</div>`;
    pane._units = units;
  }

  /* ---------------------------------------------------------------- search */
  let INDEX = null;
  let LAST_HITS = [];
  let INDEX_LOCALE = null;
  const fold = (s) => String(s).normalize("NFD").replace(/[\u0300-\u036f]/g, "").toLowerCase();
  function buildIndex() {
    INDEX = [];
    INDEX_LOCALE = LOCALE;
    const seen = new Map();
    WITH.forEach((c) => {
      allPaths(c.key).forEach((path) => {
        flow(c.key, path).list.forEach((item) => {
          const add = (text) => {
            const plain = plainOf(text, item.locale);
            if (!plain || plain.length < 2) return;
            const key = c.key + "\u0001" + plain;
            if (seen.has(key)) { seen.get(key).more += 1; return; }
            const entry = { item, plain, folded: fold(plain), more: 0 };
            seen.set(key, entry);
            INDEX.push(entry);
          };
          walkStrings(item.payload, "", (p, v) => v.split("\n").forEach(add));
        });
      });
    });
  }
  function searchHTML() {
    if (!INDEX || INDEX_LOCALE !== LOCALE) buildIndex();
    const q = fold(S.search.trim());
    const hits = q ? INDEX.filter((e) => e.folded.includes(q)).slice(0, 40) : [];
    const close = `<button class="ib" type="button" id="search-close" aria-label="${esc(t("search.clear"))}">${ic("x")}</button>`;
    const box = `<div class="search pane-search" role="search">${ic("search", 16)}<input id="search2" type="search" placeholder="${esc(t("header.search"))}" value="${esc(S.search)}" aria-label="${esc(t("search.label"))}"></div>`;
    if (!hits.length) {
      return `<div class="pane-in">${box}<div class="pane-head"><h2>${esc(t("search.results", { q: S.search.trim() }))}</h2>${close}</div>
        <div class="empty" role="status"><p>${esc(t("search.none", { q: S.search.trim() }))}</p><button class="btn2" type="button" id="search-clear2">${esc(t("search.clear"))}</button></div></div>`;
    }
    const rows = hits.map((e, i) => {
      const at = e.folded.indexOf(q);
      const text = e.plain.slice(0, at) + "\u0002" + e.plain.slice(at, at + q.length) + "\u0003" + e.plain.slice(at + q.length);
      const marked = esc(short(text, 120)).replace("\u0002", "<mark>").replace("\u0003", "</mark>");
      const where = `${cmdName(e.item.command)} › ${e.item.path === mainPath(e.item.command) ? screenName(e.item) : pathName(e.item.path) + " › " + screenName(e.item)}`;
      const more = e.more ? " · " + (e.more === 1 ? t("search.one") : t("search.more", { n: e.more })) : "";
      return `<button class="res" type="button" data-hit="${i}">${marked}<span class="where">${esc(where)}${esc(more)}</span></button>`;
    }).join("");
    LAST_HITS = hits;
    return `<div class="pane-in">${box}<div class="pane-head"><h2 role="status">${esc(t("search.results", { q: S.search.trim() }))}</h2>${close}</div><div class="grp">${rows}</div></div>`;
  }
  function setSearch(value, keepFocus) {
    S.search = value;
    const work = $("#work");
    if (value) { work.classList.remove("nopane"); if (narrow()) { S.paneOpen = true; work.classList.add("pane-open"); } }
    else {
      work.classList.toggle("nopane", !VIEW.pane || (!narrow() && S.paneHidden));
      if (narrow()) { S.paneOpen = false; work.classList.remove("pane-open"); }
    }
    buildPane();
    const clear = $("#search-clear");
    const top = $("#search");
    if (top && top.value !== value) top.value = value;
    if (top) {
      const label = top.closest(".search");
      if (value && !clear) label.insertAdjacentHTML("beforeend", `<button type="button" id="search-clear" aria-label="${esc(t("search.clear"))}">${ic("x", 16)}</button>`);
      if (!value && clear) clear.remove();
    }
    if (keepFocus) { const f = $(keepFocus); if (f) { f.focus(); f.setSelectionRange(f.value.length, f.value.length); } }
  }

  /* ---------------------------------------------------------------- popovers */
  function closeFloating(keepMenu) {
    $$(".pop, .dialog, .scrim").forEach((n) => n.remove());
    $$('[aria-expanded="true"]').forEach((b) => { if (b.id === "keys-btn" || b.id === "path-trigger") b.setAttribute("aria-expanded", "false"); });
    if (!keepMenu) closeMenu();
  }
  function popAt(anchor, html, id, align) {
    closeFloating();
    const pop = D.createElement("div");
    pop.className = "pop";
    pop.id = id;
    pop.setAttribute("role", "dialog");
    pop.innerHTML = html;
    D.body.appendChild(pop);
    const r = anchor.getBoundingClientRect();
    const w = pop.getBoundingClientRect().width;
    pop.style.top = Math.min(r.bottom + 8, innerHeight - 120) + "px";
    const left = align === "left" ? r.left : r.right - w;
    pop.style.left = Math.max(16, Math.min(left, innerWidth - w - 16)) + "px";
    anchor.setAttribute("aria-expanded", "true");
    pop._anchor = anchor;
    return pop;
  }

  /* ---------------------------------------------------------------- save review: pending changes by screen, with their diffs */
  function groupKey(item) { return item.story ? "story:" + item.id : `${item.command}|${item.locale}|${keyOf(item)}`; }
  function reviewGroups() {
    const groups = new Map();
    S.changes.forEach((c) => {
      const ids = [...new Set(c.patches.filter((p) => p.obj !== "tokens").map((p) => p.id))];
      if (!ids.length) {
        if (!groups.has("style")) groups.set("style", { key: "style", ids: [], changes: [] });
        groups.get("style").changes.push(c);
        return;
      }
      ids.forEach((id) => {
        const item = ITEMS.get(id);
        const k = groupKey(item);
        if (!groups.has(k)) groups.set(k, { key: k, ids: [], changes: [] });
        const g = groups.get(k);
        if (!g.ids.includes(id)) g.ids.push(id);
        if (!g.changes.includes(c)) g.changes.push(c);
      });
    });
    const first = (g) => (g.ids.includes(S.selected) ? 0 : g.changes.some((c) => g.ids.includes(c.focus)) ? 1 : 2);
    return [...groups.values()].sort((a, b) => first(a) - first(b));
  }
  function setIn(root, path, value) {
    const keys = path.split(".");
    const last = keys.pop();
    const parent = keys.reduce((node, key) => (node == null ? node : node[/^\d+$/.test(key) ? Number(key) : key]), root);
    if (parent == null) return;
    if (value === undefined) delete parent[last]; else parent[/^\d+$/.test(last) ? Number(last) : last] = clone(value);
  }
  function beforePayload(id) {
    const out = clone(ITEMS.get(id).payload);
    S.changes.slice().reverse().forEach((c) => c.patches.slice().reverse().forEach((p) => { if (p.obj !== "tokens" && p.id === id) setIn(out, p.path, p.before); }));
    return out;
  }
  /* What the edit API is asked for each change: the request "Salvar mudanças" sends, shown for agents. */
  function textBody(row, story) {
    return { key: row.key, values: { [row.locale]: row.after, [other(row.locale)]: row.before[other(row.locale)] }, story };
  }
  function textRowsHTML(c) {
    if (!c.texts || !c.texts.length) return `<p class="rv-muted">${esc(t("review.noKey"))}</p>`;
    return c.texts.map((row) => {
      const mine = row.locale;
      const twin = other(mine);
      const lang = (l) => esc(t("lang." + l));
      const now = row.after === null
        ? `<span class="rv-muted">${esc(t("review.joined"))}</span>`
        : `<del>${withEmoji(row.before[mine])}</del><span class="rv-arrow" aria-hidden="true">→</span><ins>${withEmoji(row.after)}</ins>`;
      return `<div class="rv-text">
        <div class="rv-loc"><span class="rv-l">${lang(mine)}</span><span class="rv-v">${now}</span></div>
        <div class="rv-loc"><span class="rv-l">${lang(twin)}</span><span class="rv-v"><span class="rv-muted">${esc(t("review.same"))}</span> ${withEmoji(row.before[twin] || "")}</span></div></div>`;
    }).join("");
  }
  function warningsOf(c) {
    const out = (c.warn || []).map((w) => w);
    if (c.kind === "text" && c.texts && c.texts.some((r) => r.after !== null)) out.push(t(c.locale === "en-us" ? "review.unchangedEn" : "review.unchangedPt"));
    if (WHOLE_COMPONENT.includes(c.kind) || (c.api && c.api.body && c.api.body.scope === "row")) out.push(t("review.component", { c: compName(compOf(ITEMS.get(c.focus) || {}) || "") }));
    if (c.failed) out.push(c.failed);
    return out;
  }
  const WHOLE_COMPONENT = ["accent", "picture", "order"];
  function agentsHTML(g) {
    const blocks = [];
    g.changes.forEach((c) => {
      if (c.kind === "text") {
        if (!(c.texts || []).length || c.texts.some((row) => row.after === null)) {
          const unit = c.patches.find((p) => p.obj !== "tokens" && g.ids.includes(p.id)) || c.patches[0];
          const body = { story: g.ids[0], locale: c.locale, text: plainOf(String(unit.after || ""), c.locale).slice(0, 120) };
          blocks.push(`<div class="rv-api"><p>${esc(t("review.apiFind"))}</p><pre class="json">POST /api/text/find\n${esc(JSON.stringify(body, null, 2))}</pre></div>`);
        }
        (c.texts || []).filter((row) => row.after !== null).forEach((row) => {
          const body = textBody(row, g.ids[0]);
          const check = EDITING
            ? `<pre class="json diff" data-check="${esc(JSON.stringify(body))}">${esc(t("review.checking"))}</pre>`
            : `<p class="rv-muted">${esc(t("review.serveToCheck"))}</p>`;
          blocks.push(`<div class="rv-api"><p>${esc(t("review.apiText"))}</p><pre class="json">POST /api/text/save\n${esc(JSON.stringify(body, null, 2))}</pre>${check}</div>`);
        });
        return;
      }
      const api = c.api || {};
      blocks.push(`<div class="rv-api"><pre class="json">POST ${esc(api.endpoint)}\n${esc(JSON.stringify(api.body, null, 2))}</pre>
        ${api.note ? `<p class="rv-muted">${esc(t("review.fill." + api.note))}</p>` : ""}</div>`);
    });
    return `<details class="rv-agents"><summary>${ic("code", 16)}${esc(t("review.agents"))}</summary>${blocks.join("")}
      <p class="rv-muted">${esc(t("review.answer"))}</p></details>`;
  }
  /* In `design serve`, each text's check is asked when its details open: the file's diff and the standard's warnings. */
  function fillChecks(details) {
    if (!EDITING) return;
    $$("[data-check]", details).forEach((pre) => {
      if (pre.dataset.asked) return;
      pre.dataset.asked = "1";
      let body = {};
      try { body = JSON.parse(pre.dataset.check); } catch (e) { return; }
      api("/api/text/check", body).then((r) => {
        const said = r.ok
          ? [r.data.diff || t("review.sameFile"), ...(r.data.warnings || []).map((w) => `! ${(w.says && w.says[LOCALE]) || w.rule || ""}`)].join("\n")
          : (r.data.says && r.data.says[LOCALE]) || r.data.error || t("save.offline");
        pre.textContent = said;
      });
    });
  }

  /* ---------------------------------------------------------------- saving: the edit API of `design serve` */
  async function api(path, body) {
    try {
      const answer = await fetch(path, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body || {}) });
      let data = {};
      try { data = await answer.json(); } catch (e) { data = { error: String(answer.status) }; }
      return { ok: answer.ok, status: answer.status, data };
    } catch (e) {
      return { ok: false, status: 0, data: { error: t("save.offline") } };
    }
  }
  const SCREENS = new Map();
  function screenInfo(item) {
    if (!item) return Promise.resolve(null);
    if (!SCREENS.has(item.id)) SCREENS.set(item.id, api("/api/screen", { story: item.id, locale: item.locale }).then((r) => (r.ok ? r.data : null)));
    return SCREENS.get(item.id);
  }
  /* The requests one pending change becomes, or why it cannot be saved. */
  async function editsOf(c) {
    const item = c.focus ? ITEMS.get(c.focus) : null;
    const own = c.patches.find((p) => p.obj !== "tokens" && p.id === c.focus) || c.patches[0];
    if (c.kind === "text") {
      if (!(c.texts || []).length) return { why: t("review.noKey") };
      if (c.texts.some((row) => row.after === null)) return { why: t("review.joined") };
      return { texts: c.texts };
    }
    if (c.kind === "colour" || c.kind === "emoji") {
      const body = { ...c.api.body };
      if (!body.button) return { why: t("review.fill.button") };
      if (body.scope === "row") {
        const info = await screenInfo(item);
        const found = info && info.buttons.find((b) => b.path === c.button);
        if (!found || !found.row) return { why: t("save.noRow") };
        Object.assign(body, { component: info.component, row: found.row, index: found.index });
      }
      return { edits: [{ endpoint: "/api/look", body }] };
    }
    if (c.kind === "order") {
      const info = await screenInfo(item);
      const label = (i) => buttonLabel((own.before || [])[i] || {});
      const at = (i) => info && info.buttons.find((b) => b.path.startsWith(`${c.row}.components.`) && b.label === label(i) && b.row);
      const moved = at(c.from);
      const target = at(c.to);
      if (!moved || !target || moved.row !== target.row) return { why: t("save.noRow") };
      return { edits: [{ endpoint: "/api/row", body: { component: info.component, row: moved.row, from: moved.index, to: target.index } }] };
    }
    if (c.kind === "accent") {
      const body = c.api.body;
      if (!body.component) return { why: t("save.noComponent") };
      if (String(body.accent).startsWith("#")) return { why: t("save.noColour") };
      return { edits: [{ endpoint: "/api/accent", body: { component: body.component, accent: body.accent === "none" ? null : body.accent } }] };
    }
    if (c.kind === "picture") {
      if (!compOf(item || {})) return { why: t("save.noComponent") };
      return { edits: [{ endpoint: "/api/edit", body: c.api.body }] };
    }
    if (c.kind === "section") {
      const info = await screenInfo(item);
      const groups = sectionsOf(own.before);
      const prefix = `${c.cpath}.components.`;
      const drawnIn = (x, g) => x.at && String(x.at).startsWith(prefix) && (groups[g] || []).includes(Number(String(x.at).slice(prefix.length).split(".")[0]));
      const from = info ? info.sections.findIndex((x) => drawnIn(x, c.from)) : -1;
      const to = info ? info.sections.findIndex((x) => drawnIn(x, c.to)) : -1;
      if (!info || !info.step || from < 0 || to < 0) return { why: t("save.noSection") };
      return { edits: [{ endpoint: "/api/sections", body: { form: info.form, step: info.step, from: info.sections[from].key, to } }] };
    }
    if (c.kind === "token") return { edits: [{ endpoint: "/api/edit", body: c.api.body }] };
    return { why: t("save.unknown") };
  }
  /* Every pending change sent in one batch: the files are written in order and the screens are drawn
     again once. A change that cannot be sent, or that the files refuse, stays pending with its reason. */
  async function saveAll() {
    if (!EDITING) { S.review = "static"; drawReview(true); focusHonest(); return; }
    S.review = "saving";
    drawReview(true);
    SCREENS.clear();
    const plan = [];
    const failed = new Map();
    const texts = new Map();
    for (const c of S.changes) {
      const got = await editsOf(c);
      if (got.why) { failed.set(c, got.why); continue; }
      if (got.texts) {
        got.texts.forEach((row) => {
          const entry = texts.get(row.key) || { values: { ...row.before }, story: c.focus, changes: [] };
          entry.values[row.locale] = row.after;
          if (!entry.changes.includes(c)) entry.changes.push(c);
          texts.set(row.key, entry);
        });
        continue;
      }
      plan.push({ changes: [c], edits: got.edits });
    }
    texts.forEach((entry, key) => plan.push({ changes: entry.changes, edits: [{ endpoint: "/api/text/save", body: { key, values: entry.values, story: entry.story } }] }));
    let saved = [];
    let moved = 0;
    if (plan.length) {
      const answer = await api("/api/batch", { edits: plan.flatMap((p) => p.edits) });
      const results = answer.ok ? answer.data.results || [] : [];
      let at = 0;
      plan.forEach((p) => {
        const mine = answer.ok ? results.slice(at, at + p.edits.length) : [];
        at += p.edits.length;
        const bad = answer.ok ? mine.find((r) => r.status !== 200) : { answer: answer.data };
        if (bad) p.changes.forEach((c) => failed.set(c, (bad.answer.says && bad.answer.says[LOCALE]) || bad.answer.error || t("save.offline")));
      });
      if (answer.ok) { saved = answer.data.changes || []; moved = answer.data.moved || 0; }
    }
    const kept = S.changes.filter((c) => failed.has(c));
    kept.forEach((c) => { c.failed = failed.get(c); });
    S.saved = { changes: [...((S.saved && S.saved.changes) || []), ...saved], moved, count: S.changes.length - kept.length };
    S.changes = kept;
    S.review = "saved";
    buildChannels();
    updateChangesButton();
    updateFlow();
    drawReview(true);
    focusHonest();
  }
  function focusHonest() { const h = $(".rv-honest"); if (h) { h.setAttribute("tabindex", "-1"); h.focus(); } }
  function savedHTML() {
    const list = (S.saved && S.saved.changes) || [];
    if (!list.length) return "";
    const rows = list.map((c) => `<li class="rv-saved-row"><div class="rv-saved-line"><span class="rv-say">${withEmoji((c.says && c.says[LOCALE]) || "")}</span>
      <button class="btn2" type="button" data-unsave="${c.id}">${ic("undo", 16)}${esc(t("save.undo"))}</button></div>
      <details class="rv-agents rv-diff"><summary>${ic("code", 16)}${esc(t("review.agents"))}</summary>
        ${c.files.map((f) => `<span class="rv-file">${esc(f)}</span>`).join("")}${c.diff ? `<pre class="json diff">${esc(c.diff)}</pre>` : ""}</details></li>`).join("");
    return `<section class="rv-group rv-saved" aria-labelledby="rv-saved-title"><h3 class="rv-name" id="rv-saved-title">${esc(t("save.savedTitle"))}</h3><ul class="rv-changes">${rows}</ul></section>`;
  }
  async function unsave(id) {
    const answer = await api("/api/undo", { id });
    if (!answer.ok) { toast((answer.data.says && answer.data.says[LOCALE]) || answer.data.error || t("save.offline")); return; }
    S.saved.changes = S.saved.changes.filter((c) => c.id !== id);
    drawReview(true);
    toast(t("save.undone"));
  }
  function groupHTML(g, i) {
    const n = g.changes.length;
    const count = n === 1 ? t("review.oneChange") : t("review.changes", { n });
    if (g.key === "style") {
      return `<details class="rv-group" data-g="${i}" open><summary><span class="rv-name">${esc(t("nav.style").replace(/^./, (ch) => ch.toUpperCase()))}</span><span class="rv-n">${esc(count)}</span></summary>
        <ul class="rv-changes">${g.changes.map((c) => `<li><span>${withEmoji(c.text)}</span><button class="btn2" type="button" data-undo="${c.n}">${ic("undo", 16)}${esc(t("changes.undo"))}</button></li>`).join("")}</ul>
        ${agentsHTML(g)}</details>`;
    }
    const item = ITEMS.get(g.ids[0]);
    const order = item.command ? pathGroups(item.command).flatMap((x) => x.list) : [];
    const paths = [...new Set(g.ids.map((id) => ITEMS.get(id).path).filter(Boolean))].sort((a, b) => order.indexOf(a) - order.indexOf(b));
    const where = item.command
      ? `${cmdName(item.command)} › ${pathName(paths[0])}${paths.length > 1 ? " " + (paths.length === 2 ? t("review.morePath") : t("review.morePaths", { n: paths.length - 1 })) : ""}${item.locale !== LOCALE ? " · " + t("lang." + item.locale) : ""}`
      : compName(item.component);
    const changes = g.changes.map((c) => {
      const many = new Set(c.patches.filter((p) => p.obj !== "tokens").map((p) => groupKey(ITEMS.get(p.id)))).size;
      const warns = warningsOf(c).map((w) => `<span class="rv-warn">${ic("alert", 14)}${esc(w)}</span>`).join("");
      return `<li><span class="rv-say">${withEmoji(c.text)}${many > 1 ? `<span class="rv-muted"> · ${esc(many === 2 ? t("review.alsoOnOne") : t("review.alsoOn", { n: many - 1 }))}</span>` : ""}${warns}</span>
        <button class="btn2" type="button" data-undo="${c.n}">${ic("undo", 16)}${esc(t("changes.undo"))}</button></li>`;
    }).join("");
    const texts = g.changes.filter((c) => c.kind === "text");
    return `<details class="rv-group" data-g="${i}" ${i < 3 ? "open" : ""}>
      <summary><span class="rv-name">${esc(screenName(item))}</span><span class="rv-where">${esc(where)}</span><span class="rv-n">${esc(count)}</span></summary>
      <ul class="rv-changes">${changes}</ul>
      <div class="rv-pair"><figure><figcaption>${esc(t("review.before"))}</figcaption><div class="stage"><div class="stage-r" data-before="${esc(g.ids[0])}"></div></div></figure>
        <figure><figcaption>${esc(t("review.after"))}</figcaption><div class="stage"><div class="stage-r" data-after="${esc(g.ids[0])}"></div></div></figure></div>
      ${texts.length ? `<div class="rv-texts"><h3>${esc(t("review.texts"))}</h3>${texts.map(textRowsHTML).join("")}</div>` : ""}
      ${agentsHTML(g)}</details>`;
  }
  function drawGroupRenders(details) {
    $$("[data-before], [data-after]", details).forEach((el) => {
      if (el.childElementCount) return;
      const id = el.dataset.before || el.dataset.after;
      const item = ITEMS.get(id);
      const after = Boolean(el.dataset.after);
      const what = after ? item : { ...item, payload: beforePayload(id) };
      const width = innerWidth < 980 || S.device === "phone" ? "phone" : 420;
      Kit.render(el, what, { locale: item.locale, width, focus: item.story && item.about !== "away" ? true : undefined });
      markChanged(el, changedPatches(id), after ? "mark-after" : "mark-before");
    });
  }
  function openReview() {
    if (!S.changes.length && !(S.saved && S.saved.changes.length)) { toast(t("save.none")); return; }
    if (TOAST) { TOAST.remove(); TOAST = null; }
    S.review = S.changes.length ? "review" : "saved";
    drawReview(false);
  }
  function reviewFoot(n) {
    const close = `<button class="btn2" type="button" data-close>${esc(t("review.close"))}</button>`;
    if (S.review === "saving") {
      return `<div class="rv-honest" role="status">${ic("save", 18)}<div><b>${esc(t("save.saving"))}</b><span>${esc(t("save.savingLine"))}</span></div></div>`;
    }
    if (S.review === "static") {
      return `<div class="rv-honest" role="status">${ic("info", 18)}<div><b>${esc(t("review.nothing"))}</b><span>${esc(n === 1 ? t("review.keptOne") : t("review.kept", { n }))}</span></div></div>
        <div class="rv-actions">${close}</div>`;
    }
    if (S.review === "saved") {
      const done = S.saved || { count: 0, moved: 0 };
      const line = n ? (n === 1 ? t("save.leftOne") : t("save.left", { n })) : t("save.reload");
      return `<div class="rv-honest" role="status">${ic("check", 18)}<div><b>${esc(done.count === 1 ? t("save.doneOne") : t("save.done", { n: done.count }))}</b><span>${esc(line)}</span></div></div>
        <div class="rv-actions">${n ? `<button class="btn2" type="button" id="rv-again">${esc(t("save.again"))}</button>` : ""}<span class="pb-grow"></span>${close}
          <button class="btn1" type="button" id="rv-reload">${ic("reload", 16)}${esc(t("save.reloadButton"))}</button></div>`;
    }
    if (!n) return `<div class="rv-actions">${close}</div>`;
    return `<div class="rv-actions"><button class="linkbtn" type="button" id="undo-all">${esc(t("changes.undoAll"))}</button><span class="pb-grow"></span>
      <button class="btn2" type="button" data-close>${esc(t("review.cancel"))}</button>
      <button class="btn1" type="button" id="rv-save">${ic("save", 16)}${esc(n === 1 ? t("review.saveOne") : t("review.save", { n }))}</button></div>`;
  }
  function drawReview(keep) {
    const old = $("#review");
    const top = keep && old ? old.querySelector(".rv-body").scrollTop : 0;
    const openSet = keep && old ? new Set($$(".rv-group[open]", old).map((d) => d.dataset.g)) : null;
    closeFloating();
    const groups = reviewGroups();
    const n = S.changes.length;
    const screens = groups.filter((g) => g.key !== "style").length;
    const head = n
      ? `${n === 1 ? t("review.oneChange") : t("review.changes", { n })} ${screens === 1 ? t("review.inOne") : screens ? t("review.inMany", { s: screens }) : t("review.inStyle")}. ${t(EDITING ? "review.check" : "review.checkStatic")}`
      : S.review === "saved" ? t("save.savedHead") : t("review.empty");
    const saved = S.review === "saved" ? savedHTML() : "";
    const body = n ? groups.map(groupHTML).join("") : saved ? "" : `<div class="empty"><p>${esc(t("changes.empty"))}</p></div>`;
    D.body.insertAdjacentHTML("beforeend", `<div class="scrim" data-close></div>
      <div class="dialog review" id="review" role="dialog" aria-modal="true" aria-labelledby="rv-title" aria-busy="${S.review === "saving"}">
        <div class="rv-head"><div><h2 id="rv-title">${esc(t("review.title"))}</h2><p>${esc(head)}</p></div>
          <button class="ib" type="button" data-close aria-label="${esc(t("review.close"))}">${ic("x")}</button></div>
        <div class="rv-body">${saved}${body}</div>
        <div class="rv-foot">${reviewFoot(n)}</div></div>`);
    const box = $("#review");
    if (openSet) $$(".rv-group[data-g]", box).forEach((d) => { d.open = openSet.has(d.dataset.g); });
    $$(".rv-group[open]", box).forEach(drawGroupRenders);
    box.addEventListener("toggle", (e) => {
      if (!e.target.classList || !e.target.open) return;
      if (e.target.classList.contains("rv-group")) drawGroupRenders(e.target);
      if (e.target.classList.contains("rv-agents")) fillChecks(e.target);
    }, true);
    box.querySelector(".rv-body").scrollTop = top;
    if (!keep) { const f = box.querySelector("#rv-save") || box.querySelector("#rv-reload") || box.querySelector("[data-close]"); if (f) f.focus(); }
    if (keep && S.review !== "review") { const f = box.querySelector(".rv-honest"); if (f) f.scrollIntoView({ block: "nearest" }); }
  }
  function openKeys() {
    const rows = ["dbl", "right", "drag", "enter", "esc", "menu"].map((k) => `<span>${esc(t("shortcuts." + k))}</span><kbd>${esc(t("shortcuts." + k + "Key"))}</kbd>`).join("");
    const pop = popAt($("#keys-btn"), `<div class="pop-head"><h2>${esc(t("shortcuts.title"))}</h2><button class="ib" type="button" data-close aria-label="${esc(t("flow.close"))}">${ic("x")}</button></div><div class="keys">${rows}</div>`, "keys-pop");
    const r = $("#keys-btn").getBoundingClientRect();
    pop.style.top = Math.max(16, r.top - pop.getBoundingClientRect().height - 8) + "px";
    pop.querySelector("[data-close]").focus();
  }
  function confirmUndoAll() {
    const box = $("#review");
    if (!box || box.querySelector(".confirm")) return;
    const n = S.changes.length;
    box.querySelector(".rv-foot").insertAdjacentHTML("afterbegin", `<div class="confirm" role="alertdialog" aria-label="${esc(t("changes.undoAll"))}"><p style="margin:0">${esc(t("changes.ask", { n }))}</p>
      <div class="row"><button class="btn2" type="button" id="undo-all-yes">${esc(t("changes.confirmAll", { n }))}</button><button class="btn2" type="button" id="undo-all-no">${esc(t("changes.keep"))}</button></div></div>`);
    $("#undo-all-no").focus();
  }

  /* ---------------------------------------------------------------- toast */
  let TOAST = null;
  function toast(text, undoChange) {
    if (TOAST) TOAST.remove();
    const box = D.createElement("div");
    box.className = "toast";
    box.setAttribute("role", "status");
    box.innerHTML = `<span class="msg">${withEmoji(text)}</span>${undoChange ? `<button class="btn2" type="button">${ic("undo", 16)}${esc(t("toast.undo"))}</button>` : ""}`;
    if (undoChange) box.querySelector("button").addEventListener("click", () => { if (undo(undoChange)) toast(t("changes.undone")); });
    D.body.appendChild(box);
    TOAST = box;
    clearTimeout(toast.timer);
    toast.timer = setTimeout(() => { box.remove(); if (TOAST === box) TOAST = null; }, 5200);
  }
  function toastChange(ch) { toast(ch.warn && ch.warn.length ? `${ch.text}. ${ch.warn[0]}` : ch.text, ch); }
  function copyText(text) {
    const done = () => toast(t("toast.copied"));
    try { navigator.clipboard.writeText(text).then(done, done); } catch (e) { done(); }
  }

  /* ---------------------------------------------------------------- pairing */
  function togglePair(id) {
    if (S.pair.has(id)) S.pair.delete(id); else S.pair.add(id);
    const m = $(`.m[data-id="${CSS.escape(id)}"]`);
    if (m) { const fresh = messageNode(ITEMS.get(id)); m.replaceWith(fresh); markSelected(); buildPane(); }
  }

  /* ---------------------------------------------------------------- drag: buttons in a row, sections in a card */
  let DRAG = null;
  function placeGrips() {
    $$(".grip").forEach((g) => g.remove());
    const m = S.selected && $(`.m.on[data-id="${CSS.escape(S.selected)}"]`);
    if (!m) return;
    const stage = $(".stage", m);
    const item = ITEMS.get(stage.dataset.id);
    const base = m.getBoundingClientRect();
    $$(".ctr[data-kit-path]", stage).forEach((ctrEl) => {
      const cpath = ctrEl.getAttribute("data-kit-path");
      const list = Kit.at(item.payload, cpath + ".components");
      const groups = sectionsOf(list);
      const cr = ctrEl.getBoundingClientRect();
      groups.forEach((g, i) => {
        const el = $(`[data-kit-path="${CSS.escape(cpath + ".components." + g[0])}"]`, ctrEl);
        if (!el) return;
        const r = el.getBoundingClientRect();
        const b = D.createElement("button");
        b.type = "button";
        b.className = "grip tip-right";
        b.dataset.cpath = cpath;
        b.dataset.g = i;
        b.dataset.stage = stage.dataset.id;
        b.setAttribute("aria-label", `${t("tools.grip")}: ${sectionLabel(list, g)}`);
        b.setAttribute("data-tip", t("tools.grip"));
        b.innerHTML = ic("grip", 16);
        b.style.left = Math.max(2, cr.left - base.left - 30) + "px";
        b.style.top = (r.top - base.top) + "px";
        m.appendChild(b);
      });
    });
  }
  function dropLine(x, y, w, h) {
    let line = $(".drop-line");
    if (!line) { line = D.createElement("div"); line.className = "drop-line"; D.body.appendChild(line); }
    Object.assign(line.style, { left: x + "px", top: y + "px", width: w + "px", height: h + "px" });
  }
  function endDrag() {
    $$(".drop-line, .ghost").forEach((n) => n.remove());
    if (DRAG && DRAG.src) DRAG.src.classList.remove("dragging");
    D.body.style.userSelect = "";
    DRAG = null;
  }
  function onPointerDown(e) {
    if (e.button !== 0) return;
    const grip = e.target.closest(".grip");
    if (grip) {
      e.preventDefault();
      const stage = $(`.stage[data-id="${CSS.escape(grip.dataset.stage)}"]`);
      const item = ITEMS.get(grip.dataset.stage);
      const cpath = grip.dataset.cpath;
      const list = Kit.at(item.payload, cpath + ".components");
      const groups = sectionsOf(list);
      const ctrEl = $(`.ctr[data-kit-path="${CSS.escape(cpath)}"]`, stage);
      const rects = groups.map((g) => {
        const first = $(`[data-kit-path="${CSS.escape(cpath + ".components." + g[0])}"]`, ctrEl).getBoundingClientRect();
        const last = $(`[data-kit-path="${CSS.escape(cpath + ".components." + g[g.length - 1])}"]`, ctrEl).getBoundingClientRect();
        return { top: first.top, bottom: last.bottom };
      });
      DRAG = { kind: "section", item, cpath, from: Number(grip.dataset.g), rects, ctr: ctrEl.getBoundingClientRect(), x0: e.clientX, y0: e.clientY, started: false, to: Number(grip.dataset.g) };
      grip.setPointerCapture(e.pointerId);
      return;
    }
    const btn = e.target.closest(".m .stage .row > .btn[data-kit-path]");
    if (btn) {
      const stage = btn.closest(".stage");
      DRAG = { kind: "button", src: btn, stage, item: ITEMS.get(stage.dataset.id), x0: e.clientX, y0: e.clientY, started: false };
    }
  }
  function onPointerMove(e) {
    if (!DRAG) return;
    const dx = e.clientX - DRAG.x0;
    const dy = e.clientY - DRAG.y0;
    if (!DRAG.started) {
      if (Math.hypot(dx, dy) < 6) return;
      DRAG.started = true;
      D.body.style.userSelect = "none";
      if (DRAG.kind === "button") {
        const host = DRAG.src.closest(".m");
        if (host && host.dataset.id !== S.selected) select(host.dataset.id);
        DRAG.src.classList.add("dragging");
        const r = DRAG.src.getBoundingClientRect();
        const ghost = D.createElement("div");
        ghost.className = "ghost kit-discord";
        ghost.appendChild(DRAG.src.cloneNode(true));
        ghost.firstChild.classList.remove("dragging");
        D.body.appendChild(ghost);
        DRAG.ghost = ghost;
        DRAG.dx = DRAG.x0 - r.left;
        DRAG.dy = DRAG.y0 - r.top;
      }
    }
    if (DRAG.kind === "button") {
      DRAG.ghost.style.left = e.clientX - DRAG.dx + "px";
      DRAG.ghost.style.top = e.clientY - DRAG.dy + "px";
      const sibs = $$(":scope > .btn", DRAG.src.parentElement);
      const from = sibs.indexOf(DRAG.src);
      let to = sibs.length;
      for (let i = 0; i < sibs.length; i += 1) { const r = sibs[i].getBoundingClientRect(); if (e.clientX < r.left + r.width / 2 && e.clientY < r.bottom + 4) { to = i; break; } }
      const ref = sibs[Math.min(to, sibs.length - 1)].getBoundingClientRect();
      const x = to >= sibs.length ? ref.right + 3 : ref.left - 5;
      dropLine(x, ref.top - 2, 2, ref.height + 4);
      DRAG.to = to > from ? to - 1 : to;
      DRAG.from = from;
    } else {
      let to = DRAG.rects.length - 1;
      for (let i = 0; i < DRAG.rects.length; i += 1) { const r = DRAG.rects[i]; if (e.clientY < (r.top + r.bottom) / 2) { to = i; break; } }
      const target = to > DRAG.from ? DRAG.rects[to].bottom + 2 : DRAG.rects[to].top - 4;
      dropLine(DRAG.ctr.left + 8, target, DRAG.ctr.width - 16, 2);
      DRAG.to = to;
    }
  }
  function onPointerUp() {
    if (!DRAG) return;
    const d = DRAG;
    endDrag();
    if (!d.started) return;
    S.justDragged = true;
    setTimeout(() => { S.justDragged = false; }, 50);
    if (d.kind === "button" && d.to !== d.from) {
      const bpath = d.src.getAttribute("data-kit-path");
      reorderRow(d.item, bpath.replace(/\.components\.\d+$/, ""), d.from, d.to);
    }
    if (d.kind === "section" && d.to !== d.from) moveSectionTo(d.item, d.cpath, d.from, d.to);
  }
  function moveSectionTo(item, cpath, from, to) {
    if (from === to) return;
    const list = Kit.at(item.payload, cpath + ".components");
    const groups = sectionsOf(list);
    const label = sectionLabel(list, groups[from]);
    const targets = [];
    if (S.scopeAll && item.screen) ITEMS.forEach((it) => { if (it.command === item.command && it.screen === item.screen) walkObjects(it.payload, "", (path, o) => { if (o.type === 17 && sectionsOf(o.components).length === groups.length) targets.push({ id: it.id, path }); }); });
    else targets.push({ id: item.id, path: cpath });
    const patches = targets.map((x) => { const before = clone(Kit.at(ITEMS.get(x.id).payload, x.path + ".components")); return { id: x.id, path: x.path + ".components", before, after: permuteSections(before, from, to) }; });
    const ch = commit({ kind: "section", task: "order", focus: item.id, cpath, from, to, api: { endpoint: "/api/sections", body: { form: item.command, step: stepOf(item), from, to } }, text: t("change.section", { label, dir: t(to < from ? "change.up" : "change.down"), scope: scopeText(patches, item) }), patches });
    if (ch) toastChange(ch);
  }

  /* ---------------------------------------------------------------- style tokens editor */
  function editToken(path) {
    const row = $(`.tok[data-tok="${CSS.escape(path)}"]`);
    if (!row) return;
    const box = $(".tok-edit", row);
    const [group, key] = path.split(".");
    const isBudget = group === "budgets";
    const current = isBudget ? String(TOK.budgets[key]) : TOK[group][key].hex;
    const digits = isBudget ? 3 : current.length;
    box.hidden = false;
    box.innerHTML = `<input type="text" value="${esc(current)}" aria-label="${esc(isBudget ? t("style.editLimit") : t("style.editColour"))}" inputmode="${isBudget ? "numeric" : "text"}" maxlength="${digits}">
      <span class="ed-reason muted">${esc(t("editor.unchanged"))}</span>
      <button class="btn2" type="button" data-tk="cancel">${esc(t("editor.cancel"))}</button><button class="btn1" type="button" data-tk="save" disabled>${esc(t("editor.save"))}</button>`;
    const input = box.querySelector("input");
    const saveBtn = box.querySelector('[data-tk="save"]');
    const valid = (v) => (isBudget ? /^\d{2,3}$/.test(v) && Number(v) >= 20 && Number(v) <= 400 : new RegExp(`^[0-9a-fA-F]{${digits}}$`).test(v));
    input.addEventListener("input", () => { const dirty = input.value !== current; saveBtn.disabled = !dirty; box.querySelector(".ed-reason").hidden = dirty; });
    const close = () => { box.hidden = true; box.innerHTML = ""; row.querySelector("[data-edit-tok]").focus(); };
    const save = () => {
      const v = input.value.trim();
      if (!valid(v)) {
        let err = box.querySelector(".err");
        if (!err) { err = D.createElement("span"); err.className = "err"; err.setAttribute("role", "alert"); box.appendChild(err); }
        err.innerHTML = `${ic("alert", 16)}${esc(isBudget ? t("style.numBad") : t(digits === 8 ? "style.hexBadOver" : "style.hexBad"))}`;
        input.focus();
        return;
      }
      setToken(path, isBudget ? Number(v) : v);
    };
    input.addEventListener("keydown", (e) => { if (e.key === "Enter") { e.preventDefault(); save(); } if (e.key === "Escape") { e.preventDefault(); close(); } });
    box.addEventListener("click", (e) => { const b = e.target.closest("[data-tk]"); if (!b) return; if (b.dataset.tk === "cancel") close(); else save(); });
    input.focus();
    input.select();
  }

  /* ---------------------------------------------------------------- width of the renders */
  function setDevice(next) {
    if (next !== "phone" && next !== "desktop") return;
    S.device = next;
    store.set("kds.device", next);
    $$("[data-device]").forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.device === next)));
    if (S.route.kind === "play") { drawPlay(); return; }
    const top = scroll().scrollTop;
    const sel = S.selected;
    $$(".m").forEach((m) => { const fresh = messageNode(ITEMS.get(m.dataset.id)); m.replaceWith(fresh); });
    S.selected = sel;
    markSelected();
    buildPane();
    scroll().scrollTop = top;
  }

  /* ---------------------------------------------------------------- language and theme */
  function setLocale(next) {
    if (next === LOCALE) return;
    const sel = S.selected && ITEMS.get(S.selected);
    LOCALE = next;
    store.set("kds.locale", next);
    ROOT.lang = next === "en-us" ? "en" : "pt-BR";
    ROOT.dataset.locale = next;
    if (sel) { const twin = sel.locale !== next ? counterpart(sel) : null; S.pending = twin ? twin.id : sel.id; }
    S.pair.clear();
    S.langOpen = false;
    const keepScroll = scroll().scrollTop;
    shell();
    render();
    if (!S.pending) scroll().scrollTop = keepScroll;
    $("#lang-trigger").focus();
  }
  function toggleLang(open) {
    S.langOpen = open === undefined ? !S.langOpen : open;
    const list = $(".lang-list");
    const trig = $("#lang-trigger");
    if (!list) return;
    list.hidden = !S.langOpen;
    trig.setAttribute("aria-expanded", String(S.langOpen));
    if (S.langOpen) { const cur = $('.lang-opt[aria-selected="true"]', list); cur.classList.add("kb"); cur.focus(); }
  }
  function toggleTheme() {
    const next = themeNow() === "dark" ? "light" : "dark";
    ROOT.dataset.theme = next;
    store.set("kds.theme", next);
    buildTop(VIEW);
    updateFlow();
    $("#theme-btn").focus();
  }

  /* ---------------------------------------------------------------- events */
  function bind() {
    D.addEventListener("click", (e) => {
      if (S.justDragged) { e.preventDefault(); e.stopPropagation(); return; }
      const t0 = e.target;
      if (t0.closest(".menu")) return;
      if (t0.closest("[data-close]")) {
        const pop = t0.closest(".pop");
        const back = (pop && pop._anchor) || ($("#review") ? $("#save-btn") : null);
        closeFloating();
        if (back) back.focus();
        return;
      }
      if (S.langOpen && !t0.closest("#lang")) toggleLang(false);
      if (!t0.closest(".pop") && !t0.closest("#keys-btn, #path-trigger") && $(".pop")) closeFloating(true);
      const lang = t0.closest(".lang-opt");
      if (lang) { setLocale(lang.dataset.lang); return; }
      if (t0.closest("#lang-trigger")) { toggleLang(); return; }
      if (t0.closest("#theme-btn")) { toggleTheme(); return; }
      if (t0.closest("#menu-btn")) { S.navOpen = true; $("#app").classList.add("nav-open"); const cur = $('.ch[aria-current="page"]'); if (cur) cur.focus(); return; }
      if (t0.closest("#side-close")) { S.navOpen = false; $("#app").classList.remove("nav-open"); $("#menu-btn").focus(); return; }
      if (t0.closest("#pane-btn")) {
        if (narrow()) { S.paneOpen = !S.paneOpen; $("#work").classList.toggle("pane-open", S.paneOpen); }
        else { S.paneHidden = !S.paneHidden; $("#work").classList.toggle("nopane", S.paneHidden); placeGrips(); }
        t0.closest("#pane-btn").setAttribute("aria-pressed", String(paneVisible()));
        return;
      }
      if (t0.closest("#nav-scrim")) { S.navOpen = false; $("#app").classList.remove("nav-open"); S.paneOpen = false; $("#work").classList.remove("pane-open"); return; }
      if (t0.closest("#pane-close")) { S.paneOpen = false; $("#work").classList.remove("pane-open"); const pb = $("#pane-btn"); if (pb) { pb.setAttribute("aria-pressed", "false"); pb.focus(); } return; }
      if (t0.closest("#save-btn")) { openReview(); return; }
      if (t0.closest("#rv-save")) { if (S.review !== "saving") saveAll(); return; }
      if (t0.closest("#rv-reload")) { location.reload(); return; }
      if (t0.closest("#rv-again")) { S.review = "review"; drawReview(false); return; }
      const unsaveB = t0.closest("[data-unsave]");
      if (unsaveB) { unsave(Number(unsaveB.dataset.unsave)); return; }
      if (t0.closest("#path-trigger")) { if ($("#paths-pop")) closeFloating(); else openPaths(); return; }
      const dev = t0.closest("[data-device]");
      if (dev) { setDevice(dev.dataset.device); return; }
      if (t0.closest("#keys-btn")) { if ($("#keys-pop")) closeFloating(); else openKeys(); return; }
      if (t0.closest("#reload-btn2")) { location.reload(); return; }
      if (t0.closest("#play-back")) { playBack(); const b = $("#play-back"); if (b) b.focus(); return; }
      const trailStep = t0.closest("[data-trail]");
      if (trailStep) { playBack(Number(trailStep.dataset.trail)); return; }
      if (t0.closest("#play-edit")) { playEdit(); return; }
      if (t0.closest("#play-restart2")) { playBack(0); return; }
      const nextRow = t0.closest("[data-move]");
      if (nextRow && S.play) { playGo(S.play.book.moves[Number(nextRow.dataset.move)]); return; }
      const playEl = t0.closest(".play-m [data-play]");
      if (playEl && S.play) { e.preventDefault(); playControl(playEl); return; }
      if (t0.closest("#undo-all")) { confirmUndoAll(); return; }
      if (t0.closest("#undo-all-no")) { $(".confirm").remove(); $("#undo-all").focus(); return; }
      if (t0.closest("#undo-all-yes")) {
        const all = S.changes.slice().reverse();
        all.forEach((c) => { c.patches.slice().reverse().forEach((p) => setAt(p, p.before)); });
        S.changes = [];
        afterChange(all.flatMap((c) => c.patches));
        toast(t("changes.undone"));
        return;
      }
      const undoB = t0.closest("[data-undo]");
      if (undoB) { const c = S.changes.find((x) => x.n === Number(undoB.dataset.undo)); if (c && undo(c)) toast(t("changes.undone")); return; }
      const jump = t0.closest("[data-jump]");
      if (jump) {
        const c = S.changes.find((x) => x.n === Number(jump.dataset.jump));
        if (c && c.focus) jumpTo(ITEMS.get(c.focus));
        return;
      }
      const cat = t0.closest(".cat");
      if (cat) { const id = cat.dataset.cat; S.collapsed[id] = !S.collapsed[id]; buildChannels(); $(`.cat[data-cat="${id}"]`).focus(); return; }
      const show = t0.closest("[data-show]");
      if (show) { showMe(show.dataset.show); return; }
      if (t0.closest("#search-clear, #search-clear2, #search-close")) { setSearch("", "#search"); return; }
      if (t0.closest("#pick-first")) { const m = $(".m"); if (m) select(m.dataset.id, { scroll: true }); return; }
      if (t0.closest("#rules-more")) { S.rulesOpen = !S.rulesOpen; buildPane(); $("#rules-more").focus(); return; }
      const hit = t0.closest("[data-hit]");
      if (hit) { const h = LAST_HITS[Number(hit.dataset.hit)]; if (h) { setSearch(""); jumpTo(h.item); } return; }
      const variant = t0.closest("[data-variant]");
      if (variant) { S.variant[S.route.comp] = variant.dataset.variant; S.selected = null; render(); $(`[data-variant="${CSS.escape(variant.dataset.variant)}"]`).focus(); return; }
      const editTok = t0.closest("[data-edit-tok]");
      if (editTok) { editToken(editTok.dataset.editTok); return; }
      if (t0.closest("#copy-json")) { copyText($("#json").textContent); return; }
      const unitB = t0.closest("[data-unit]");
      if (unitB) {
        const u = ($("#pane")._units || [])[Number(unitB.dataset.unit)];
        if (u) { if (narrow()) { S.paneOpen = false; $("#work").classList.remove("pane-open"); } u.el.scrollIntoView({ block: "center" }); openEditor(unitFor(u.el, u.stage)); }
        return;
      }
      const btnB = t0.closest("[data-btn]");
      if (btnB) {
        const m = $(`.m[data-id="${CSS.escape(S.selected)}"]`);
        const stage = m && $(".stage", m);
        const el = stage && $(`[data-kit-path="${CSS.escape(btnB.dataset.btn)}"]`, stage);
        if (el) { const r = btnB.getBoundingClientRect(); openMenu(Math.max(8, r.left - 230), r.bottom + 4, buttonEntries(stage, el), { openSub: "colour", returnFocus: btnB, rebuild: () => buttonEntries(stage, $(`[data-kit-path="${CSS.escape(btnB.dataset.btn)}"]`, stage)) }); }
        return;
      }
      const cardB = t0.closest("[data-card]");
      if (cardB) {
        const stage = $(`.m[data-id="${CSS.escape(S.selected)}"] .stage`);
        const ctr = stage && $(".ctr", stage);
        if (ctr) { const r = cardB.getBoundingClientRect(); const list = cardEntries(stage, ctr, null); openMenu(Math.max(8, r.left - 230), r.bottom + 4, list, { openSub: cardB.dataset.card, returnFocus: cardB, rebuild: list.rebuild }); }
        return;
      }
      const tool = t0.closest(".tools [data-act]");
      if (tool) { toolAction(tool); return; }
      const m = t0.closest(".m");
      if (m && !t0.closest(".ed")) select(m.dataset.id);
    });

    D.addEventListener("dblclick", (e) => {
      const stage = e.target.closest(".stage");
      if (!stage || e.target.closest(".ed")) return;
      const el = e.target.closest(UNIT_SEL);
      const unit = el && unitFor(el, stage);
      if (!unit) return;
      e.preventDefault();
      const sel = window.getSelection && window.getSelection();
      if (sel) sel.removeAllRanges();
      const m = stage.closest(".m");
      if (m) select(m.dataset.id);
      openEditor(unitFor($(`[data-kit-path="${CSS.escape(el.getAttribute("data-kit-path"))}"]${el.hasAttribute("data-kit-line") ? `[data-kit-line="${el.getAttribute("data-kit-line")}"]` : ""}`, stage) || el, stage));
    });
    D.addEventListener("mousedown", (e) => { if (e.detail > 1 && e.target.closest(".stage")) e.preventDefault(); });
    D.addEventListener("contextmenu", (e) => {
      const stage = e.target.closest(".stage");
      if (!stage || e.target.closest(".ed")) return;
      e.preventDefault();
      const m = stage.closest(".m");
      if (m) select(m.dataset.id);
      const entries = entriesAt(e.target);
      if (entries) openMenu(e.clientX, e.clientY, entries, { rebuild: entries.rebuild, returnFocus: m });
    });
    D.addEventListener("pointerdown", onPointerDown);
    D.addEventListener("pointermove", onPointerMove);
    D.addEventListener("pointerup", onPointerUp);
    D.addEventListener("pointercancel", endDrag);
    D.addEventListener("input", (e) => {
      if (e.target.id === "search" || e.target.id === "search2") setSearch(e.target.value, "#" + e.target.id);
    });
    D.addEventListener("change", (e) => {
      if (e.target.id === "ag-source") {
        const [kind, key] = e.target.value.split(":");
        const first = kind === "c" ? flow(key, mainPath(key)).list[0] : (Kit.storiesOf(key, LOCALE)[0] || Kit.storiesOf(key)[0]);
        if (first) go(href("agentes", first.id));
      }
      if (e.target.id === "ag-screen") go(href("agentes", e.target.value));
    });
    D.addEventListener("keydown", (e) => {
      if (menuKeys(e)) return;
      if (DRAG && e.key === "Escape") { endDrag(); return; }
      const pc = e.target.closest && e.target.closest(".play-m [data-play]");
      if (pc && (e.key === "Enter" || e.key === " ")) { e.preventDefault(); playControl(pc); return; }
      const opt = e.target.closest && e.target.closest("#paths-pop .pl-opt");
      if (opt && (e.key === "ArrowDown" || e.key === "ArrowUp")) {
        e.preventDefault();
        const all = $$("#paths-pop .pl-opt");
        const n = all[(all.indexOf(opt) + (e.key === "ArrowDown" ? 1 : -1) + all.length) % all.length];
        if (n) n.focus();
        return;
      }
      if (e.target.id === "path-trigger" && (e.key === "ArrowDown" || e.key === "ArrowUp")) { e.preventDefault(); openPaths(); return; }
      if (S.langOpen && $(".lang-list") && !$(".lang-list").hidden) {
        const opts = $$(".lang-opt");
        const at = opts.indexOf(D.activeElement);
        if (e.key === "ArrowDown" || e.key === "ArrowUp") { e.preventDefault(); const n = opts[(at + (e.key === "ArrowDown" ? 1 : -1) + opts.length) % opts.length]; opts.forEach((o) => o.classList.remove("kb")); n.classList.add("kb"); n.focus(); return; }
        if (e.key === "Escape") { e.preventDefault(); toggleLang(false); $("#lang-trigger").focus(); return; }
      }
      if (e.target.id === "lang-trigger" && (e.key === "ArrowDown" || e.key === "ArrowUp")) { e.preventDefault(); toggleLang(true); return; }
      const grip = e.target.closest && e.target.closest(".grip");
      if (grip && (e.key === "ArrowUp" || e.key === "ArrowDown")) {
        e.preventDefault();
        const item = ITEMS.get(grip.dataset.stage);
        const g = Number(grip.dataset.g);
        const dir = e.key === "ArrowUp" ? -1 : 1;
        if (moveSection(item, grip.dataset.cpath, g, dir)) { const next = $(`.grip[data-g="${g + dir}"]`); if (next) next.focus(); }
        return;
      }
      if (e.key === "Escape") {
        if ($(".dialog")) { const review = Boolean($("#review")); closeFloating(); if (review && $("#save-btn")) $("#save-btn").focus(); return; }
        if ($(".pop")) { const back = $(".pop")._anchor; closeFloating(); if (back) back.focus(); return; }
        if (S.navOpen) { S.navOpen = false; $("#app").classList.remove("nav-open"); $("#menu-btn").focus(); return; }
        if (narrow() && S.paneOpen) { S.paneOpen = false; $("#work").classList.remove("pane-open"); return; }
        if (S.search && (e.target.id === "search" || e.target.id === "search2")) { setSearch("", "#search"); return; }
      }
      const m = e.target.classList && e.target.classList.contains("m") ? e.target : null;
      if (m && (e.key === "Enter" || e.key === " ")) { e.preventDefault(); select(m.dataset.id); const first = $(".tools .ib", m); if (first) first.focus(); return; }
      if (m && (e.key === "ContextMenu" || (e.shiftKey && e.key === "F10"))) {
        e.preventDefault();
        select(m.dataset.id);
        const stage = $(".stage", m);
        const r = m.getBoundingClientRect();
        const list = cardEntries(stage, $(".ctr", stage) || stage, null);
        openMenu(r.left + 64, r.top + 24, list, { keyboard: true, returnFocus: m, rebuild: list.rebuild });
      }
    });
    addEventListener("hashchange", () => { S.selected = S.pending || null; S.paneOpen = false; render(); });
    let resizeTimer = null;
    addEventListener("resize", () => {
      clearTimeout(resizeTimer);
      resizeTimer = setTimeout(() => { const top = scroll().scrollTop; const sel = S.selected; S.pending = null; render(); S.selected = sel; markSelected(); buildPane(); scroll().scrollTop = top; }, 200);
    });
    D.addEventListener("scroll", (e) => { if (MENU && e.target && e.target.id === "scroll") closeMenu(); }, { passive: true, capture: true });
  }
  function toolAction(btn) {
    const m = btn.closest(".m");
    const id = m.dataset.id;
    select(id);
    const stage = $(".stage", m);
    const r = btn.getBoundingClientRect();
    const act = btn.dataset.act;
    if (act === "edit") { const units = unitsOf(stage).filter((u) => !u.el.closest(".btn")); if (units[0]) openEditor(units[0]); return; }
    if (act === "pair") { togglePair(id); const again = $(`.m[data-id="${CSS.escape(id)}"] [data-act="pair"]`); if (again) again.focus(); return; }
    if (act === "play") { const item = ITEMS.get(id); startPlay({ command: item.command, path: item.path, screen: item.id }); return; }
    const target = $(".ctr", stage) || stage;
    const list = cardEntries(stage, target, null);
    openMenu(Math.max(8, r.right - 240), r.bottom + 4, list, { openSub: act === "colours" ? "accent" : null, returnFocus: btn, rebuild: list.rebuild });
  }
  function jumpTo(item) {
    if (!item) return;
    const command = item.command;
    if (!command) { S.variant[item.component] = item.variant; S.pending = item.id; go(href("componentes", item.component)); return; }
    const path = item.path === mainPath(command) ? null : item.path;
    S.pending = item.id;
    const target = path ? href("c", command, path) : href("c", command);
    if (location.hash === target) render(); else location.hash = target;
  }
  function showMe(task) {
    const key = WITH[0].key;
    const list = flow(key, mainPath(key)).list;
    const pick = list[1] || list[0];
    S.pending = pick.id;
    S.afterRender = () => {
      const m = $(`.m[data-id="${CSS.escape(pick.id)}"]`);
      if (!m) return;
      const stage = $(".stage", m);
      if (task === "text") { const unit = unitsOf(stage).find((u) => u.tag === "H2") || unitsOf(stage)[0]; if (unit) openEditor(unit); return; }
      const btn = $(".row > .btn[data-kit-path]", stage) || $(".btn[data-kit-path]", stage);
      if (!btn) return;
      btn.scrollIntoView({ block: "center" });
      if (task === "colour") {
        const r = btn.getBoundingClientRect();
        const entries = buttonEntries(stage, btn);
        openMenu(r.left, r.bottom + 4, entries, { openSub: "colour", rebuild: entries.rebuild, returnFocus: m });
      }
      if (task === "order") {
        const row = btn.parentElement;
        row.classList.add("hint");
        setTimeout(() => row.classList.remove("hint"), 2400);
        toast(t("home.task3d"));
      }
    };
    go(href("c", key));
  }

  /* ---------------------------------------------------------------- boot */
  ROOT.lang = LOCALE === "en-us" ? "en" : "pt-BR";
  shell();
  bind();
  render();
  matchMedia("(prefers-color-scheme: dark)").addEventListener("change", () => { if (!ROOT.dataset.theme) buildTop(VIEW); });
})();
