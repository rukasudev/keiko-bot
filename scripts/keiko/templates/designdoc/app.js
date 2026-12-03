/* Keiko Design System: the page around the renders. Everything it shows comes from the
   embedded catalog (#catalog), built by make docs from app/design/, the stories of
   every variant and the golden screens. window.KeikoPage lets the edit mode of
   `design serve` hook in. */
(function () {
  "use strict";

  const CAT = JSON.parse(document.getElementById("catalog").textContent);
  const unshared = (node) => {
    if (Array.isArray(node)) return node.map(unshared);
    if (node && typeof node === "object") {
      if (Object.keys(node).length === 1 && typeof node.$s === "number") return CAT.strings[node.$s];
      const out = {};
      Object.entries(node).forEach(([key, value]) => { out[key] = unshared(value); });
      return out;
    }
    return node;
  };
  CAT.payloads = CAT.payloads.map(unshared);
  const R = window.KeikoRender;
  const esc = R.esc;
  const LOCALES = CAT.locales;
  const STYLE = { primary: 1, secondary: 2, success: 3, danger: 4 };
  const BLANK = "data:image/svg+xml;base64," + btoa('<svg xmlns="http://www.w3.org/2000/svg" width="8" height="8"><rect width="8" height="8" fill="#4e5058"/></svg>');
  const TYPES = { 1: "action row", 2: "button", 3: "string select", 4: "text input", 5: "user select", 6: "role select",
    7: "mentionable select", 8: "channel select", 9: "section", 10: "text display", 11: "thumbnail", 12: "media gallery",
    13: "file", 14: "separator", 17: "container", 18: "label", 19: "file upload" };
  const FOUNDATIONS = [
    ["colours", "Colours"], ["pictures", "Pictures"], ["text", "Text roles"], ["buttons", "Buttons"],
    ["signs", "Signs and budgets"], ["rules", "Rules"],
  ];
  const ABOUT = [["questions", "Open questions"], ["gaps", "What the page cannot draw"]];
  const LOCALE_PAGES = ["text", "buttons"];
  const COMPONENT_TABS = [["docs", "Docs"], ["controls", "Controls"], ["payload", "Payload"], ["yaml", "YAML"]];
  const SCREEN_TABS = [["controls", "Controls"], ["payload", "Payload"]];
  const FEATURE_BUTTONS = "the feature's own buttons";
  const PANEL_KEY = "keiko-ds-panel";
  const THEME_KEY = "keiko-ds-theme";
  const NOTES = {
    part: "The outlined part of the screen is this component.",
    screen: "The whole screen is this component.",
    frame: "This component is the frame around the whole screen: its title, its step strip and its footer.",
    message: "The whole message is this component; Keiko sends it apart from any screen.",
    modal: "The modal is this component's.",
  };

  const firstComponent = CAT.components.find((c) => c.stories.length) || CAT.components[0];
  const state = { kind: "c", comp: firstComponent ? firstComponent.id : "", story: "", variant: "", st: null, fid: "colours",
    flow: "", locale: "pt-br", vp: window.innerWidth < 700 ? "phone" : "desktop", tab: "docs", pl: "pt-br", query: "" };
  const open = new Set();
  const hooks = [];

  const $ = (selector, root) => (root || document).querySelector(selector);
  const asset = (key) => CAT.assets[key];
  const comp = () => CAT.components.find((c) => c.id === state.comp);
  const story = (id) => CAT.stories[id];
  const saysOf = (s) => ((CAT.components.find((c) => c.id === s.component) || { variants: [] }).variants
    .find((v) => v.name === s.variant) || {}).says || "";
  const command = (form, locale) => ((CAT.commands[form] || {})[locale || shownLocale()] || form);
  const shownLocale = () => (state.locale === "both" ? LOCALES[0] : state.locale);
  const pageLocales = () => (state.locale === "both" ? LOCALES : [state.locale]);

  function ctx(locale) {
    const emoji = {};
    Object.entries(CAT.emoji).forEach(([char, key]) => { emoji[char] = asset(key); });
    const appEmoji = {};
    Object.entries(CAT.app_emoji).forEach(([name, key]) => { appEmoji[name] = asset(key); });
    return { locale, names: CAT.names[locale] || {}, emoji, appEmoji, asset, avatar: asset(CAT.avatar), blank: BLANK,
      time: CAT.time };
  }
  const contexts = {};
  const context = (locale) => (contexts[locale] = contexts[locale] || ctx(locale));

  function record(index) {
    const found = CAT.payloads[index];
    return { payload: found.payload, ephemeral: found.ephemeral, media: { ...CAT.media, ...(found.media || {}) } };
  }

  /* ---------------------------------------------------------------- words */

  /* The catalog's prose writes Discord markdown inside quotes and code in backticks.
     Everything is escaped first; then a backtick span is code, a quoted line that
     starts with a Discord marker is drawn as what it means, ** is bold, \* a plain
     star, and a name that reads like code is set as code. */
  const MARKS = { "## ": "h2", "### ": "h3", "> ": "quote", "-# ": "sub", "- ": "dash" };
  const CODE_NAME = new RegExp("(^|[\\s(“'])((?:[\\w.-]+/)*[\\w-]+(?:\\.[\\w-]+)*\\.(?:py|yml|md|html|js|css|json)|(?:[\\w.-]+/){2,}|" +
    "[A-Za-z_]\\w*(?:\\.[A-Za-z_]\\w*)+(?:\\(\\))?|[a-z][a-z0-9]*(?:_[a-z0-9]+)+(?:\\(\\))?|" +
    "[A-Z][A-Z0-9]*(?:_[A-Z0-9]+)+)(?=$|[\\s,;:.)”'!?])", "g");

  function inlineMarks(html) {
    return html.replace(/\\\*/g, "&#42;").replace(/\\_/g, "&#95;").replace(/\*\*([^*]+?)\*\*/g, "<strong>$1</strong>");
  }

  function prose(t, coded) {
    const kept = [];
    const keep = (html) => `\u0000${kept.push(html) - 1}\u0000`;
    let out = String(t || "");
    out = out.replace(/`([^`]+)`/g, (m, body) => keep(`<span class="inline-code">${esc(body)}</span>`));
    out = out.replace(/\$\{[^}\s]+\}|\$[a-z_]+\b/g, (m) => keep(`<code class="tok">${esc(m)}</code>`));
    out = out.replace(/"(#{2,3} |> |-# |- )([^"\n]+)"/g, (m, mark, body) =>
      keep(`“<span class="said ${MARKS[mark]}">${inlineMarks(esc(body))}</span>”`));
    out = inlineMarks(esc(out));
    if (coded) {
      out = out.replace(/[^\u0000]+|\u0000\d+\u0000/g, (part) => (part.startsWith("\u0000") ? part :
        part.replace(CODE_NAME, (m, before, name) => (/[_A-Z/]|\(\)|\.(py|yml|md|html|js|css|json)$/.test(name) ?
          `${before}${keep(`<span class="inline-code">${name}</span>`)}` : m))));
    }
    while (out.indexOf("\u0000") >= 0) out = out.replace(/\u0000(\d+)\u0000/g, (m, i) => kept[Number(i)]);
    return R.withEmoji(out, { emoji: context(LOCALES[0]).emoji });
  }

  function text(t) {
    return prose(t, true);
  }

  function copyText(value) {
    return String(value || "").split("\n").map((line) => {
      const named = line.match(/^([\w.-]+): (.*)$/);
      const body = named ? named[2] : line;
      const mark = Object.keys(MARKS).find((m) => body.startsWith(m));
      const drawn = mark ? `<span class="said ${MARKS[mark]}">${prose(body.slice(mark.length), false)}</span>` : prose(body, false);
      return (named ? `<span class="cname">${esc(named[1])}:</span> ` : "") + drawn;
    }).join("<br>");
  }

  function human(id) {
    const words = String(id || "").replace(/[_$]+/g, " ").replace(/\s+/g, " ").trim();
    return words ? words.charAt(0).toUpperCase() + words.slice(1) : "";
  }

  function stateName(label) {
    if (!label || label === "base") return "As first drawn";
    const [head, ...where] = String(label).split("@");
    const cut = head.indexOf("=");
    const action = cut < 0 ? head : head.slice(0, cut);
    let said = human(action.replace(/:_?/g, ": "));
    if (cut >= 0) said += ` set to ${head.slice(cut + 1).replace(/_/g, " ")}`;
    return where.length ? `${said} (${human(where.join("@").replace(/#/g, " ")).toLowerCase()})` : said;
  }

  function screenName(id) {
    const parts = String(id || "").split(".");
    const kept = parts.length > 1 && parts[0] === "form" ? parts.slice(1) : parts;
    return kept.map((p, i) => (i ? human(p).toLowerCase() : human(p))).join(" · ");
  }

  const storyName = (s) => (s.variant ? human(s.variant) : screenName(s.screen));
  const stateOf = (s, st) => (s.variant ? human(st.label) : stateName(st.label));
  const breaks = (id) => esc(id).replace(/([._/])/g, "$1<wbr>");

  /* ---------------------------------------------------------------- what is shown */

  function shownStories() {
    if (state.kind === "c") {
      const c = comp();
      return c ? c.stories.map((s) => ({ id: s.story, lead: s.lead, states: s.states })) : [];
    }
    if (state.kind === "s") {
      const s = story(state.story);
      return s ? [{ id: s.id, lead: 0, states: s.states.map((x, i) => ({ state: i, focus: {}, about: "screen" })) }] : [];
    }
    return [];
  }

  function current() {
    if (state.kind === "c" && state.variant) return null;
    const list = shownStories();
    const picked = list.find((s) => s.id === state.story) || list[0];
    if (!picked) return null;
    const index = Math.min(state.st === null ? picked.lead || 0 : state.st, picked.states.length - 1);
    const shown = picked.states[index];
    const s = story(picked.id);
    const st = s.states[shown.state];
    const recorded = LOCALES.filter((l) => st.locales[l] !== undefined);
    return { list, picked, index, story: s, state: st, focus: shown.focus || {}, about: shown.about, why: shown.why || "",
      recorded };
  }

  function localesOf(now) {
    if (now.recorded.length === 1) return now.recorded;
    return pageLocales().filter((l) => now.recorded.includes(l));
  }

  function heading(now) {
    const name = storyName(now.story);
    const one = now.picked.states.length === 1 || stateOf(now.story, now.state) === name;
    return one ? name : `${name} · ${stateOf(now.story, now.state)}`;
  }

  /* ---------------------------------------------------------------- hash */

  function readHash() {
    const [path, query] = location.hash.replace(/^#\/?/, "").split("?");
    const parts = (path || "").split("/").filter(Boolean).map(decodeURIComponent);
    const params = new URLSearchParams(query || "");
    if (parts[0] === "f" && [...FOUNDATIONS, ...ABOUT].some((f) => f[0] === parts[1])) {
      state.kind = "f"; state.fid = parts[1];
    } else if (parts[0] === "c" && CAT.components.some((c) => c.id === parts[1])) {
      state.kind = "c"; state.comp = parts[1]; open.add(`c:${parts[1]}`);
      state.story = params.get("s") || ""; state.variant = params.get("u") || "";
    } else if (parts[0] === "flow" && CAT.flows.some((f) => f.id === parts[1])) {
      state.kind = "flow"; state.flow = parts[1];
    } else if (parts[0] === "s" && story(`${parts[1]}/${parts[2]}`)) {
      state.kind = "s"; state.story = `${parts[1]}/${parts[2]}`; open.add(`s:${parts[1]}`);
    }
    state.st = params.has("st") ? Math.max(0, parseInt(params.get("st"), 10) || 0) : null;
    if ([...LOCALES, "both"].includes(params.get("l"))) state.locale = params.get("l");
    if (["desktop", "phone"].includes(params.get("v"))) state.vp = params.get("v");
    if ([...COMPONENT_TABS, ...SCREEN_TABS].some((t) => t[0] === params.get("t"))) state.tab = params.get("t");
    if (LOCALES.includes(params.get("pl"))) state.pl = params.get("pl");
  }

  function writeHash() {
    const params = new URLSearchParams({ l: state.locale, v: state.vp });
    let path;
    if (state.kind === "f") path = `/f/${state.fid}`;
    else if (state.kind === "flow") path = `/flow/${state.flow}`;
    else {
      const now = current();
      if (state.kind === "c") {
        path = `/c/${state.comp}`;
        if (now) params.set("s", now.picked.id);
        else if (state.variant) params.set("u", state.variant);
      } else path = `/s/${state.story}`;
      if (now) params.set("st", String(now.index));
      params.set("t", state.tab);
    }
    const next = `#${path}?${params}`;
    if (location.hash !== next) history.replaceState(null, "", next);
  }

  /* ---------------------------------------------------------------- sidebar */

  const CARET = '<svg class="caret" viewBox="0 0 12 12" aria-hidden="true"><path d="M4 2.5 7.5 6 4 9.5" fill="none" stroke="currentColor" stroke-width="1.4" stroke-linecap="round" stroke-linejoin="round"/></svg>';

  function matches(text) {
    return !state.query || text.toLowerCase().includes(state.query);
  }

  function leaves(group, items) {
    const shown = items.filter((item) => matches(item.text));
    if (!shown.length) return [];
    return [`<div class="grp">${esc(group)}</div>`, ...shown.map((item) =>
      `<button class="leaf${item.on ? " on" : ""}" ${item.data} title="${esc(item.text)}">${esc(item.text)}</button>`)];
  }

  function node(key, title, sub, children) {
    const expanded = open.has(key) || (state.query && children.length > 0);
    return `<button class="node" aria-expanded="${Boolean(expanded)}" data-node="${esc(key)}">${CARET}` +
      `<span class="nm"><span>${esc(title)}</span><span class="pt">${esc(sub)}</span></span></button>` +
      `<div class="stories"${expanded ? "" : " hidden"}>${children.join("")}</div>`;
  }

  function storyLeaf(data, label, id, on, cls) {
    return `<button class="leaf story${cls || ""}${on ? " on" : ""}" ${data} title="${esc(id)}"><span class="dot"></span>${esc(label)}</button>`;
  }

  function renderTree() {
    const out = [];
    out.push(...leaves("Foundations", FOUNDATIONS.map(([id, name]) => ({
      text: name, data: `data-f="${id}"`, on: state.kind === "f" && state.fid === id }))));
    const comps = [];
    const now = state.kind === "c" ? current() : null;
    const picked = now ? now.picked.id : "";
    CAT.components.forEach((c) => {
      const self = matches(`${c.name} ${c.id} ${c.summary}`);
      const children = c.variants.filter((v) => self || matches(`${v.name} ${human(v.name)} ${v.says}`)).map((v) => {
        if (v.story) {
          const on = state.kind === "c" && state.comp === c.id && picked === v.story;
          return storyLeaf(`data-c="${esc(c.id)}" data-s="${esc(v.story)}"`, human(v.name), v.name, on);
        }
        const on = state.kind === "c" && state.comp === c.id && state.variant === v.name;
        return storyLeaf(`data-c="${esc(c.id)}" data-s="" data-v="${esc(v.name)}"`, human(v.name),
          `${v.name}: no story, ${v.unshown}`, on, " unshown");
      });
      if (!self && !children.length) return;
      comps.push(node(`c:${c.id}`, c.name, c.id, children.length ? children :
        [storyLeaf(`data-c="${esc(c.id)}" data-s=""`, "Docs", c.id, state.kind === "c" && state.comp === c.id)]));
    });
    if (comps.length) out.push('<div class="grp">Components</div>', ...comps);
    out.push(...leaves("Flows", CAT.flows.map((f) => ({
      text: f.name, data: `data-flow="${esc(f.id)}"`, on: state.kind === "flow" && state.flow === f.id }))));
    const screens = [];
    CAT.screens.forEach((group) => {
      const name = command(group.form);
      const self = matches(`${name} ${group.form}`);
      const children = group.stories.filter((id) => self || matches(`${story(id).screen} ${screenName(story(id).screen)}`))
        .map((id) => storyLeaf(`data-screen="${esc(id)}"`, screenName(story(id).screen), story(id).screen,
          state.kind === "s" && state.story === id));
      if (children.length) screens.push(node(`s:${group.form}`, name, group.form, children));
    });
    if (screens.length) out.push('<div class="grp">Screens</div>', ...screens);
    out.push(...leaves("About", ABOUT.map(([id, name]) => ({
      text: name, data: `data-f="${id}"`, on: state.kind === "f" && state.fid === id }))));
    if (!out.length) out.push(`<div class="empty-search">Nothing matches “${esc(state.query)}”.</div>`);
    $("#tree").innerHTML = out.join("");
  }

  function revealLeaf() {
    const tree = $("#tree");
    const on = tree.querySelector(".leaf.on");
    if (!on) return;
    const box = on.getBoundingClientRect();
    const frame = tree.getBoundingClientRect();
    if (box.top < frame.top || box.bottom > frame.bottom) tree.scrollTop += box.top - frame.top - frame.height / 3;
  }

  /* ---------------------------------------------------------------- top bar */

  function renderTop() {
    let crumb;
    let hide = "";
    let recorded = LOCALES;
    if (state.kind === "f") {
      const name = [...FOUNDATIONS, ...ABOUT].find((f) => f[0] === state.fid)[1];
      crumb = `${FOUNDATIONS.some((f) => f[0] === state.fid) ? "Foundations" : "About"}<i>/</i><b>${esc(name)}</b>`;
      hide = LOCALE_PAGES.includes(state.fid) ? "vp" : "locale vp";
    } else if (state.kind === "flow") {
      crumb = `Flows<i>/</i><b>${esc(CAT.flows.find((f) => f.id === state.flow).name)}</b>`;
    } else {
      const now = current();
      const said = now && now.recorded.length === 1 ? now.recorded[0] : undefined;
      const head = state.kind === "c" ? `Components<i>/</i>${esc(comp().name)}` : `Screens<i>/</i>${esc(command(story(state.story).form, said))}`;
      crumb = now ? `${head}<i>/</i><b>${esc(heading(now))}</b>` :
        state.kind === "c" && state.variant ? `${head}<i>/</i><b>${esc(human(state.variant))}</b>` : `${head}`;
      if (now) recorded = now.recorded;
    }
    $("#crumb").innerHTML = crumb;
    $(".tools").dataset.hide = hide;
    const only = recorded.length === 1 ? `Recorded in ${recorded[0]} only` : "";
    document.querySelectorAll("[data-locale]").forEach((b) => {
      const off = Boolean(only) && b.dataset.locale !== recorded[0];
      b.disabled = off;
      b.title = off ? only : "";
      b.setAttribute("aria-pressed", String(only ? b.dataset.locale === recorded[0] : b.dataset.locale === state.locale));
    });
    document.querySelectorAll("[data-vp]").forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.vp === state.vp)));
  }

  /* ---------------------------------------------------------------- canvas */

  function drawn(index, locale, focus) {
    const html = R.messages([record(index)], context(locale));
    return `<div class="dc${state.vp === "phone" ? " phone" : ""}" data-focus="${focus ? focus.join(",") : ""}">${html}</div>`;
  }

  function frameLabel(form, screen, locale, only) {
    return `<div class="frame-label"><span class="lc">${locale}</span><span class="cm">${esc(command(form, locale))}</span>` +
      `<span class="sc">${esc(screen)}</span>${only ? `<span class="only">recorded in ${locale} only</span>` : ""}</div>`;
  }

  function frame(now, locale) {
    return `<div class="frame">${frameLabel(now.story.form, now.state.screen, locale, now.recorded.length === 1)}` +
      `${drawn(now.state.locales[locale], locale, now.focus[locale])}</div>`;
  }

  function renderCanvas() {
    const now = current();
    if (!now) {
      const v = state.kind === "c" && state.variant ? comp().variants.find((x) => x.name === state.variant) : null;
      if (v) {
        return `<div class="frames"><div class="unshown-card"><div class="hint">No story draws this variant</div>` +
          `<h3>${esc(human(v.name))} <code>${esc(v.name)}</code></h3><p>${text(v.says)}</p>` +
          `<p class="why">Why none: ${text(v.unshown)}.</p></div></div>`;
      }
      return '<div class="frames"><div class="unshown-card"><p>No story draws this component yet; its docs are below.</p></div></div>';
    }
    return `<div class="frames">${localesOf(now).map((l) => frame(now, l)).join("")}</div>`;
  }

  function mark(root) {
    let first = null;
    root.querySelectorAll(".dc[data-focus]").forEach((dc) => {
      const place = dc.dataset.focus.split(",").filter(Boolean).map(Number);
      if (place.length !== 1 && place.length !== 3) return;
      const [box, start, end] = place;
      const parts = [];
      if (place.length === 1) {
        const found = dc.querySelector(`[data-m="0"] [data-k="${box}"]`);
        if (found) parts.push(found);
      }
      for (let child = start; place.length === 3 && child <= end; child += 1) {
        const found = dc.querySelector(`[data-m="0"] [data-k="${box}.${child}"]`);
        if (found) parts.push(found);
      }
      if (!parts.length) return;
      const wrap = document.createElement("div");
      wrap.className = "focus";
      parts[0].before(wrap);
      parts.forEach((part) => wrap.appendChild(part));
      first = first || wrap;
    });
    if (!first) return;
    const canvas = $("#canvas");
    const box = first.getBoundingClientRect();
    if (canvas.scrollHeight > canvas.clientHeight + 1 && getComputedStyle(canvas).overflowY !== "visible") {
      const room = canvas.clientHeight;
      const top = box.top - canvas.getBoundingClientRect().top + canvas.scrollTop;
      canvas.scrollTop = Math.max(0, box.height + 64 < room ? top - (room - box.height) / 2 : top - 32);
    } else if (box.bottom > window.innerHeight || box.top < 0) {
      const room = window.innerHeight;
      window.scrollTo(0, Math.max(0, window.scrollY + box.top - (box.height + 64 < room ? (room - box.height) / 2 : 120)));
    }
  }

  /* ---------------------------------------------------------------- shared bits */

  function look(button, locale) {
    const label = (button.label || {})[locale] || button.name;
    const item = { type: 2, style: STYLE[button.style] || 2, label };
    const emoji = button.emoji || "";
    if (emoji.startsWith(":") && emoji.endsWith(":")) item.emoji = { id: "0", name: emoji.slice(1, -1) };
    else if (emoji) item.emoji = { name: emoji };
    return item;
  }

  function emojiName(emoji) {
    if (!emoji) return "";
    if (emoji.startsWith(":") && emoji.endsWith(":")) return `app emoji <span class="inline-code">${esc(emoji.slice(1, -1))}</span>`;
    return text(emoji);
  }

  function buttonsDrawn(items, locale) {
    const ctx = context(locale);
    const drawn = items.map((b) => (b.feature ? `<span class="slot">${esc(FEATURE_BUTTONS)}</span>` : R.button(look(b, locale), ctx)));
    return `<div class="dc snippet"><div class="row">${drawn.join("")}</div></div>`;
  }

  function rowEntry(b) {
    if (b.feature) return `<i>${esc(FEATURE_BUTTONS)}</i>${b.says ? ` · ${text(b.says)}` : ""}`;
    return `<code>${esc(b.name)}</code> ${esc(b.style)}${b.emoji ? ` ${emojiName(b.emoji)}` : ""}` +
      `${b.own ? ' <span class="tag">own look here</span>' : ""}${b.says ? ` · ${text(b.says)}` : ""}`;
  }

  function radios(name, options, current, off) {
    return '<div class="radios" role="radiogroup">' + options.map(([value, label]) => {
      const disabled = off && off.includes(String(value));
      return `<label${disabled ? ' class="off"' : ""}><input type="radio" name="${name}" value="${esc(value)}"` +
        `${String(value) === String(current) ? " checked" : ""}${disabled ? " disabled" : ""}>${esc(label)}</label>`;
    }).join("") + "</div>";
  }

  function defaultText(value) {
    if (value === null || value === undefined) return "";
    return value;
  }

  function section(title, body) {
    return body ? `<h3>${esc(title)}</h3>${body}` : "";
  }

  function list(items, cls) {
    return items.length ? `<ul class="${cls || "plain"}">${items.map((x) => `<li>${x}</li>`).join("")}</ul>` : "";
  }

  function rules(items, owner) {
    if (!items.length) return "";
    const loose = items.map((r, i) => (r.pinned_by.length ? 0 : i + 1)).filter(Boolean);
    const pins = (r) => (r.pinned_by.length ? `<div class="pins">${r.pinned_by.map((t) => `<code>${breaks(t)}</code>`).join("")}</div>` : "");
    const note = loose.length === items.length ? "No test pins these rules yet." :
      loose.length ? `Not pinned by a test yet: rule${loose.length > 1 ? "s" : ""} ${loose.join(", ")}.` : "";
    return '<ol class="rulelist">' + items.map((r, i) =>
      `<li data-edit-rule="${esc(owner)}:${i}"><div class="says">${text(r.says)}</div>${pins(r)}</li>`).join("") + "</ol>" +
      (note ? `<p class="pins none">${note}</p>` : "");
  }

  function storyLink(id) {
    const s = story(id);
    return s.variant ? `#/c/${encodeURIComponent(s.component)}?s=${encodeURIComponent(id)}` :
      `#/s/${id.split("/").map(encodeURIComponent).join("/")}`;
  }

  /* ---------------------------------------------------------------- tabs */

  function controlsTab() {
    const now = current();
    if (!now) return '<p class="hint">No story draws this yet.</p>';
    const variant = now.story.variant;
    const options = now.list.map((s) => {
      const st = story(s.id);
      return `<option value="${esc(s.id)}"${s.id === now.picked.id ? " selected" : ""}>${esc(storyName(st))}</option>`;
    }).join("");
    const states = now.picked.states.map((x, i) => [i, stateOf(now.story, now.story.states[x.state])]);
    const only = now.recorded.length === 1;
    const rows = [
      [variant ? "Variant" : "Screen", `<select data-ctl="story">${options}</select>`, variant ? text(saysOf(now.story)) :
        "A screen a golden path draws: the bot's real payload."],
      ["State", states.length > 1 ? radios("st", states, now.index) : `<span class="ctl-one">${esc(states[0][1])}</span>`,
        states.length > 1 ? "The screens the walk stops on, in the order it reaches them." : "This story is one screen."],
      ["Locale", radios("locale", [...LOCALES.map((l) => [l, l]), ["both", "Both"]], only ? now.recorded[0] : state.locale,
        only ? [...LOCALES, "both"].filter((l) => l !== now.recorded[0]) : null),
        only ? `Recorded in ${esc(now.recorded[0])} only: its golden path runs in that locale alone.` :
          "Both draws the two locales side by side, from the same walk."],
      ["Viewport", radios("vp", [["desktop", "Desktop · 580 px"], ["phone", "Phone · 360 px"]], state.vp),
        "The width of the message column the render is drawn in."],
    ];
    const kinds = now.state.kinds.length ? now.state.kinds.map((k) => `<span class="inline-code">${esc(k)}</span>`).join(" ") : "";
    const facts = [
      ["Command", `${esc(command(now.story.form, "en-us"))} <span class="inline-code">${esc(now.story.form)}</span>`],
      [variant ? "Story" : "Screen", `<span class="inline-code">${breaks(now.state.screen)}</span>`],
      ["Walked by", `<span class="inline-code">${breaks(now.state.path)}</span>`],
      ["Drawn by", now.state.component ? `<span class="inline-code">${esc(now.state.component)}</span>` :
        '<span class="hint">a message of its own, with no screen behind it</span>'],
      ...(kinds ? [["Sections, top to bottom", kinds]] : []),
    ];
    return '<table class="ctl"><colgroup><col class="n"><col class="c"><col></colgroup>' +
      "<thead><tr><th>Name</th><th>Control</th><th>Description</th></tr></thead><tbody>" +
      rows.map((r) => `<tr><td>${r[0]}</td><td>${r[1]}</td><td>${r[2]}</td></tr>`).join("") + "</tbody></table>" +
      '<dl class="facts">' + facts.map((f) => `<dt>${f[0]}</dt><dd>${f[1]}</dd>`).join("") + "</dl>";
  }

  function anatomy(c) {
    if (!c.anatomy.length) return "";
    return '<table class="keys anat"><thead><tr><th>Part</th><th>Kind</th><th>Says</th></tr></thead><tbody>' +
      c.anatomy.map((slot) => `<tr><td>${esc(slot.id)}</td><td class="type">${esc(slot.kind)}${slot.role ? ` · ${esc(slot.role)}` : ""}</td>` +
        `<td class="desc">${text(slot.says)}${slot.copy_keys.length ? `<div class="pins">${slot.copy_keys.map((k) => `<code>${breaks(k)}</code>`).join("")}</div>` : ""}</td></tr>`).join("") +
      "</tbody></table>";
  }

  function variants(c) {
    if (!c.variants.length) return "";
    return '<table class="keys vars"><thead><tr><th>Variant</th><th>How a screen comes to draw it</th><th>Picked by</th></tr></thead><tbody>' +
      c.variants.map((v) => {
        const picks = [...v.keys.map((k) => `<code title="${esc(k.says)}">${esc(k.key)}</code>`),
          ...v.facts.map((f) => `<code title="${esc(f.says)}">${breaks(f.fact)}</code>`)];
        const label = `${esc(human(v.name))}<code class="id">${esc(v.name)}</code>`;
        const name = v.story ? `<a href="#/c/${esc(c.id)}?s=${encodeURIComponent(v.story)}">${label}</a>` : label;
        const unshown = v.unshown ? `<div class="pins none">No story: ${text(v.unshown)}.</div>` : "";
        return `<tr><td>${name}</td><td class="desc" data-edit-variant="${esc(v.name)}"><div class="says">${text(v.says)}</div>${unshown}</td><td class="desc">${picks.join(" ") || '<span class="hint">the engine</span>'}</td></tr>`;
      }).join("") + "</tbody></table>";
  }

  function screensOf(c) {
    if (!c.screens.length) return "";
    const forms = {};
    c.screens.forEach((s) => { const st = story(s.story); (forms[st.form] = forms[st.form] || []).push(st); });
    return '<ul class="plain">' + Object.entries(forms).map(([form, items]) => `<li><b>${esc(command(form))}</b>: ` +
      items.map((st) => `<a href="${storyLink(st.id)}" title="${esc(st.screen)}">${esc(screenName(st.screen))}</a>`).join(", ") + "</li>").join("") + "</ul>";
  }

  function rows(c) {
    if (!c.rows.length) return "";
    const locale = shownLocale();
    return '<div class="rowlist">' + c.rows.map((row) =>
      `<div class="rowitem" data-edit-row="${esc(c.id)}:${esc(row.name)}"><div class="rowname"><code>${esc(row.name)}</code></div>` +
      `<div class="rowdraw">${buttonsDrawn(row.buttons, locale)}</div>` +
      `<ul class="rowsays">${row.buttons.map((b) => `<li>${rowEntry(b)}</li>`).join("")}</ul></div>`
    ).join("") + "</div>";
  }

  function options(c) {
    if (!c.options.length) return "";
    const out = ['<table class="keys"><thead><tr><th>Key</th><th class="type">Type</th><th class="def">Default</th><th>What it does</th></tr></thead><tbody>'];
    c.options.forEach((m) => {
      out.push(`<tr class="model"><td colspan="4"><span class="inline-code">${esc(m.model)}</span> · ${text(m.doc)}</td></tr>`);
      m.fields.forEach((f) => out.push(`<tr><td>${esc(f.key)}</td><td class="type">${esc(f.type)}</td>` +
        `<td class="def${f.required ? " req" : ""}">${f.required ? "required" : esc(defaultText(f.default))}</td><td class="desc">${text(f.says)}</td></tr>`));
    });
    out.push("</tbody></table>");
    return out.join("");
  }

  function copyTable(c) {
    if (!c.copy.length) return "";
    return `<table class="copy"><thead><tr><th>Key</th>${LOCALES.map((l) => `<th>${l}</th>`).join("")}</tr></thead><tbody>` +
      c.copy.map((k) => `<tr><td>${breaks(k.key)}</td>${LOCALES.map((l) => `<td class="loc">${k.values ? copyText(k.values[l] || "") : '<span class="hint">no such key</span>'}</td>`).join("")}</tr>`).join("") +
      "</tbody></table>";
  }

  function swatch(name) {
    if (!name) return '<span class="hint">the code picks</span>';
    const colour = CAT.foundations.colours.find((x) => x.name === name);
    return colour ? `<span class="chip-s" style="background:#${esc(colour.hex)}"></span><code>${esc(name)}</code>` : esc(name);
  }

  function storyNote(c, now) {
    const says = text(saysOf(now.story));
    const note = now.about === "away" ? `This component is not on this screen: ${text(now.why || "the walk passes it on its way")}.` :
      NOTES[now.about] || "";
    return `<div class="story-note"><b>${esc(heading(now))}</b>: ${says} <span class="about">${note}</span></div>`;
  }

  function docsTab() {
    const c = comp();
    const now = current();
    const out = [`<div class="doc"><h2>${esc(c.name)}</h2><div class="sub"><code>${esc(c.id)}</code> · accent ${swatch(c.accent)}` +
      `${c.picture ? ` · picture <code>${esc(c.picture)}</code>` : ""}</div>`, `<div data-edit-prose="summary"><p>${text(c.summary)}</p></div>`];
    if (now) out.push(storyNote(c, now));
    else if (state.variant) {
      const v = c.variants.find((x) => x.name === state.variant);
      if (v) out.push(`<div class="story-note"><b>${esc(human(v.name))}</b>: ${text(v.says)} No story shows it: ${text(v.unshown)}.</div>`);
    }
    if (c.questions.length) {
      out.push('<div class="questions"><h4>Questions for the owner</h4>' + list(c.questions.map(text)) + "</div>");
    }
    out.push(section("When to use it", `<div data-edit-prose="use_for"><p>${text(c.use_for)}</p></div>`));
    const picks = c.picked_by.map((p) => text(p.says));
    if (c.engine) picks.push(`Drawn unasked: ${text(c.engine)}`);
    out.push(section("How a form picks it", list(picks)));
    out.push(section("Anatomy", anatomy(c)));
    out.push(section("Variants", variants(c)));
    out.push(section("On the golden screens", screensOf(c)));
    out.push(section("Button rows", rows(c)));
    out.push(section("Options", options(c)));
    out.push(section("Rules", rules(c.rules, `component:${c.id}`)));
    if (c.do.length || c.dont.length) {
      out.push('<h3>Do and don\'t</h3><div class="dodont"><div class="do"><h4>Do</h4><ul>' +
        c.do.map((x, i) => `<li data-edit-do="${esc(c.id)}:${i}"><div class="says">${text(x)}</div></li>`).join("") +
        '</ul></div><div class="dont"><h4>Don\'t</h4><ul>' +
        c.dont.map((x, i) => `<li data-edit-dont="${esc(c.id)}:${i}"><div class="says">${text(x)}</div></li>`).join("") + "</ul></div></div>");
    }
    out.push(section("Copy keys", copyTable(c)));
    out.push(section("In code", `<div data-edit-prose="in_code"><p>${text(c.in_code)}</p></div>` + list(c.drawn_by.map((x) => `<span class="inline-code">${breaks(x)}</span>`), "refs")));
    out.push("</div>");
    return out.join("");
  }

  function prim(value) {
    if (typeof value === "string") return `<span class="s">${esc(JSON.stringify(value))}</span>`;
    if (typeof value === "number" || typeof value === "boolean") return `<span class="n">${value}</span>`;
    return '<span class="d">null</span>';
  }

  function tree(value, key, depth, parentIsArray) {
    const label = key === undefined ? "" : parentIsArray ? `<span class="d">${key}</span>: ` : `<span class="k">${esc(JSON.stringify(key))}</span>: `;
    if (value === null || typeof value !== "object") {
      const note = key === "type" && typeof value === "number" && TYPES[value] ? ` <span class="cm">// ${TYPES[value]}</span>` : "";
      return `<div class="ln">${label}${prim(value)}${note}</div>`;
    }
    const isList = Array.isArray(value);
    const entries = isList ? value.map((x, i) => [i, x]) : Object.entries(value);
    const [lb, rb] = isList ? ["[", "]"] : ["{", "}"];
    if (!entries.length) return `<div class="ln">${label}<span class="d">${lb}${rb}</span></div>`;
    const kind = !isList && typeof value.type === "number" && TYPES[value.type] ? ` ${TYPES[value.type]}` : "";
    const count = isList ? `${entries.length} item${entries.length > 1 ? "s" : ""}` : `${entries.length} key${entries.length > 1 ? "s" : ""}`;
    return `<details${depth < 3 ? " open" : ""}><summary>${label}<span class="d">${lb}</span>` +
      `<span class="hc d"> … ${rb} <span class="cm">// ${count}${kind}</span></span></summary>` +
      entries.map(([k, x]) => tree(x, k, depth + 1, isList)).join("") + `<div class="d">${rb}</div></details>`;
  }

  function payloadTab() {
    const now = current();
    if (!now) return '<p class="hint">No story draws this yet.</p>';
    const locales = localesOf(now);
    const shown = locales.includes(state.pl) ? state.pl : locales[0];
    const index = now.state.locales[shown];
    const bar = ['<div class="bar">'];
    if (locales.length > 1) bar.push(`<div class="seg">${locales.map((l) => `<button data-pl="${l}" aria-pressed="${l === shown}">${l}</button>`).join("")}</div>`);
    bar.push('<button class="icon-btn" data-json="open">Expand all</button><button class="icon-btn" data-json="close">Collapse all</button>' +
      '<button class="icon-btn" data-json="copy">Copy JSON</button><span class="grow"></span>' +
      `<span class="hint">the body Discord gets, custom ids left out${index !== undefined && CAT.payloads[index].ephemeral ? " · ephemeral" : ""}</span></div>`);
    const body = index === undefined ? '<p class="hint">Not drawn in this locale.</p>' : `<div class="json">${tree(CAT.payloads[index].payload, undefined, 0, false)}</div>`;
    return bar.join("") + body;
  }

  function yamlLine(line) {
    let html = esc(line);
    const comment = html.indexOf(" #");
    let tail = "";
    if (/^\s*#/.test(html)) return `<span class="c">${html}</span>`;
    if (comment >= 0 && !/["']/.test(html.slice(0, comment))) { tail = `<span class="c">${html.slice(comment)}</span>`; html = html.slice(0, comment); }
    html = html.replace(/^(\s*(?:-\s+)?)([\w$.{}\-]+)(:)(?=\s|$)/, '$1<span class="k">$2</span>$3');
    html = html.replace(/(:\s+)(.+)$/, (m, sep, rest) => `${sep}<span class="lit">${rest}</span>`);
    return html + tail;
  }

  function yamlBlock(file, start, body, note) {
    const lines = body.split("\n");
    return `<div class="yb"><div class="bar"><span class="inline-code">${esc(file)}</span><span class="hint">from line ${start}</span><span class="grow"></span>` +
      '<button class="icon-btn" data-copy="yaml">Copy</button></div>' + (note ? `<p class="hint">${text(note)}</p>` : "") +
      '<div class="yaml">' + lines.map((l, i) => `<div class="l"><span class="no">${start + i}</span><span class="tx">${yamlLine(l)}</span></div>`).join("") + "</div></div>";
  }

  function yamlTab() {
    const c = comp();
    const out = ['<div class="doc">'];
    if (c.examples.length) {
      out.push("<h3>How the forms pick it</h3>");
      c.examples.forEach((e) => out.push(yamlBlock(e.file, e.line, e.snippet)));
    } else {
      out.push(`<h3>How the forms pick it</h3><p class="hint">No form writes it: ${c.engine ? text(c.engine) : "the engine draws it unasked."}</p>`);
    }
    if (c.source) {
      const link = c.source.startsWith("/") ? esc(c.source) : `../${esc(c.source)}`;
      out.push("<h3>Its catalog file</h3>", `<p><a class="file-link" href="${link}">${esc(c.source)}</a>: ` +
        `${text("edit it in the repository, or on this page with `python -m scripts.keiko design serve`.")}</p>`);
    }
    out.push("</div>");
    return out.join("");
  }

  function tabsOf() {
    return state.kind === "c" ? COMPONENT_TABS : SCREEN_TABS;
  }

  function renderTabs() {
    const tabs = tabsOf();
    if (!tabs.some((t) => t[0] === state.tab)) state.tab = tabs[0][0];
    $("#tabs").innerHTML = tabs.map(([id, name]) =>
      `<button role="tab" data-tab="${id}" aria-selected="${state.tab === id}">${name}</button>`).join("");
    const body = { controls: controlsTab, docs: docsTab, payload: payloadTab, yaml: yamlTab }[state.tab]();
    $("#tab-body").innerHTML = body;
    emit("tabs");
  }

  /* ---------------------------------------------------------------- foundations */

  function snippet(line, locale) {
    return line ? `<div class="dc snippet"><div class="content">${R.markdown(line, context(locale))}</div></div>` :
      '<span class="hint">No golden screen writes this role.</span>';
  }

  function foundationPage() {
    const F = CAT.foundations;
    const locales = pageLocales();
    if (state.fid === "colours") {
      const card = (c, edit) => `<div class="swatch"${edit ? ` data-edit-colour="${esc(c.name)}"` : ""}><div class="chip" style="background:#${esc(c.hex)}"></div><div class="meta">` +
        `<b>${esc(c.name)}</b><code>#${esc(c.hex)}</code><span>${text(c.use)}</span></div></div>`;
      return '<h1>Colours</h1><p class="lead">The accent of every card Keiko draws, and the colours of the step strip. ' +
        `From <span class="inline-code">${esc(CAT.sources.tokens)}</span>.</p><div class="swatches">` +
        F.colours.map((c) => card(c, true)).join("") + "</div>" +
        (F.platforms.length ? '<h1 class="sub-h">Platforms</h1><p class="lead">The colour of each platform\'s live notice.</p>' +
          `<div class="swatches">${F.platforms.map((c) => card(c, false)).join("")}</div>` : "");
    }
    if (state.fid === "pictures") {
      const gaps = F.pictures.filter((p) => !p.local);
      return '<h1>Pictures</h1><p class="lead">Keiko\'s pictures, drawn beside a card\'s title. Discord loads them from its CDN; ' +
        "the page draws the local copies the repository holds.</p><div class=\"swatches\">" +
        F.pictures.map((p) => `<div class="swatch"><div class="pic">${p.asset ? `<img alt="" src="${asset(p.asset)}">` :
          `<span class="nopic">${esc(p.name)}<br>no local copy</span>`}</div><div class="meta">` +
          `<b>${esc(p.name)}</b><code>${esc(p.file)}</code><span>${text(p.use)}</span>` +
          `${p.local ? "" : '<span class="gap">No local file: the renders draw the default corgi in its place.</span>'}</div></div>`).join("") + "</div>" +
        (gaps.length ? `<p class="lead gapnote">${gaps.length} of ${F.pictures.length} pictures have no local file yet; ` +
          "the renders draw the default corgi for them until the repository holds a copy.</p>" : "");
    }
    if (state.fid === "text") {
      const heads = locales.map((l) => `<th>Sample${locales.length > 1 ? ` · ${l}` : ""}</th>`).join("");
      const rowsHtml = F.text.map((r) => `<tr data-edit-role="${esc(r.role)}"><td><b>${esc(r.role)}</b></td><td><span class="inline-code">${esc(r.markdown)}</span></td>` +
        `<td class="where"><span class="inline-code">${esc(r.syntax)}</span></td>` +
        locales.map((l) => `<td class="sample" data-label="${l}">${snippet(r.samples[l], l)}</td>`).join("") + "</tr>").join("");
      return `<h1>Text roles</h1><p class="lead">Every text on a card takes one role, written in one markdown. ` +
        "Each sample is the first line a golden screen writes in that role, picked by the copy its parts name, " +
        "from one screen drawn in both locales when one is.</p>" +
        `<table class="roles${locales.length > 1 ? " two" : ""}"><thead><tr><th>Role</th><th>Markdown</th><th class="where">Syntax</th>${heads}</tr></thead><tbody>${rowsHtml}</tbody></table>`;
    }
    if (state.fid === "buttons") {
      const drawnIn = (items) => locales.map((l) => buttonsDrawn(items, l)).join("");
      return `<h1>Buttons</h1><p class="lead">Each button of <span class="inline-code">app/languages/buttons.yml</span> and how it looks ` +
        "wherever no row says otherwise, the rows that give it a look of their own, and every look the golden screens draw, with how often.</p>" +
        '<table class="btns"><thead><tr><th>Button</th><th>Default look</th><th>Own look in a row</th><th>Drawn by the goldens</th></tr></thead><tbody>' +
        F.buttons.map((b) => `<tr data-edit-button="${esc(b.name)}"><td><code>${esc(b.name)}</code><div class="hint">${esc(b.style)}${b.emoji ? ` · ${emojiName(b.emoji)}` : ""}</div></td>` +
          `<td data-label="Default look">${drawnIn([b])}</td>` +
          `<td data-label="Own look in a row">${b.overrides.map((o) => `<div class="ov">${drawnIn([{ ...b, style: o.style, emoji: o.emoji }])}<span class="hint"><code>${esc(o.component)}</code> · <code>${esc(o.row)}</code></span></div>`).join("") || '<span class="hint">none</span>'}</td>` +
          `<td data-label="Drawn by the goldens">${b.drawn.map((d) => `<div class="ov">${drawnIn([{ ...b, style: d.style, emoji: d.emoji }])}<span class="hint">${d.count}×</span></div>`).join("") || '<span class="hint">not drawn</span>'}</td></tr>`).join("") +
        "</tbody></table>";
    }
    if (state.fid === "signs") {
      return '<h1>Signs and budgets</h1><p class="lead">The emoji before an error\'s and a warning\'s title, and the lengths a text keeps to.</p>' +
        '<table class="keys sb"><thead><tr><th>Sign</th><th>Emoji</th><th>Where</th></tr></thead><tbody>' +
        F.signs.map((s) => `<tr><td>${esc(s.name)}</td><td class="desc">${text(s.emoji)}</td><td class="desc">Before the title of ${esc(s.name === "error" ? "an error" : "a warning")}</td></tr>`).join("") +
        '</tbody></table><table class="keys sb"><thead><tr><th>Budget</th><th>Characters at most</th></tr></thead><tbody>' +
        F.budgets.map((b) => `<tr><td>${esc(b.name)}</td><td class="desc">${esc(String(b.value))}</td></tr>`).join("") + "</tbody></table>";
    }
    if (state.fid === "rules") {
      return `<h1>Rules</h1><p class="lead">What every screen keeps, each with the tests that pin it. A component's own rules are on its Docs tab.</p>${rules(F.rules, "tokens")}`;
    }
    if (state.fid === "questions") {
      const asked = CAT.components.filter((c) => c.questions.length);
      return '<h1>Open questions</h1><p class="lead">Questions for the owner: where the code and the design system disagree ' +
        "today, or where a story needs the owner's call. They stay questions until the owner answers; nothing on this page acts on them.</p>" +
        (asked.length ? asked.map((c) => `<h2 class="qh"><a href="#/c/${esc(c.id)}">${esc(c.name)}</a> <code>${esc(c.id)}</code></h2>` +
          list(c.questions.map(text), "rulelist gaps")).join("") : '<p class="hint">None open.</p>');
    }
    return `<h1>What the page cannot draw</h1><p class="lead">Where the page draws something other than what Discord shows, and why.</p>` +
      (CAT.gaps.length ? list(CAT.gaps.map(text), "rulelist gaps") : '<p class="hint">Nothing: every picture and file is drawn as sent.</p>');
  }

  function flowPage() {
    const flow = CAT.flows.find((f) => f.id === state.flow);
    const steps = flow.steps.map((step, i) => {
      const owner = CAT.components.find((c) => c.id === step.component);
      const name = owner ? owner.name : step.component;
      let body;
      let also = "";
      if (step.story === null) {
        body = `<div class="missing">No story draws ${esc(name)}${step.why ? `: ${text(step.why)}` : " yet"}.</div>`;
      } else {
        const s = story(step.story);
        const shown = s.states[step.state];
        const recorded = LOCALES.filter((l) => shown.locales[l] !== undefined);
        const wanted = pageLocales().filter((l) => recorded.includes(l));
        const locales = wanted.length ? wanted : recorded.slice(0, 1);
        body = locales.map((l) => `<div class="frame">${frameLabel(s.form, shown.screen, l, recorded.length === 1)}` +
          `${drawn(shown.locales[l], l, null)}</div>`).join("");
        const others = owner ? owner.stories.map((x) => x.story).filter((id) => id !== step.story) : [];
        if (others.length) {
          also = `<div class="also">Its other stories: ${others.map((id) => `<a href="${storyLink(id)}">${esc(storyName(story(id)))}</a>`).join(", ")}</div>`;
        }
      }
      const link = `<a href="#/c/${esc(step.component)}">${esc(name)}</a>` + (step.story === null ? "" :
        ` · <a href="${storyLink(step.story)}">${esc(storyName(story(step.story)))}</a>`);
      return `<li class="step"><div class="stephead"><span class="num">${i + 1}</span><span>${link} · ${text(step.says)}</span></div>` +
        `<div class="stepdraw">${body}</div>${also}</li>`;
    }).join("");
    const rulesHtml = flow.rules.length ? `<h1 class="sub-h">Rules</h1>${rules(flow.rules, `flow:${flow.id}`)}` : "";
    return `<h1>${esc(flow.name)}</h1><p class="lead">${text(flow.summary)}</p>` +
      `<ol class="flow">${steps}</ol>${rulesHtml}`;
  }

  /* ---------------------------------------------------------------- main */

  function emit(what) {
    hooks.forEach((hook) => { try { hook(what, state); } catch (error) { console.error(error); } });
  }

  function render() {
    if (state.kind === "c") open.add(`c:${state.comp}`);
    if (state.kind === "s" && story(state.story)) open.add(`s:${story(state.story).form}`);
    renderTop();
    renderTree();
    revealLeaf();
    const main = $("#main");
    if (state.kind === "f" || state.kind === "flow") {
      main.className = "main page";
      main.innerHTML = `<div class="fpage">${state.kind === "f" ? foundationPage() : flowPage()}</div>`;
      emit("page");
    } else {
      main.className = "main";
      if (!$("#canvas")) {
        main.innerHTML = '<section class="canvas" id="canvas" aria-label="Render"></section>' +
          '<section class="addons" aria-label="Add-ons"><div class="grip" id="grip" role="separator" aria-orientation="horizontal" ' +
          'aria-label="Resize the panel" tabindex="0"></div><div class="tabs" id="tabs" role="tablist"></div>' +
          '<div class="tab-body" id="tab-body"></div></section>';
      }
      $("#canvas").innerHTML = renderCanvas();
      $("#canvas").scrollTop = 0;
      window.scrollTo(0, 0);
      renderTabs();
      mark($("#canvas"));
    }
    writeHash();
  }

  /* ---------------------------------------------------------------- events */

  function closeDrawer() {
    $("#side").classList.remove("open");
    const scrim = $(".scrim");
    if (scrim) scrim.remove();
  }

  document.addEventListener("click", (event) => {
    const target = event.target.closest("button, [data-json]");
    if (!target) return;
    const d = target.dataset;
    if (d.node) {
      open.has(d.node) ? open.delete(d.node) : open.add(d.node);
      renderTree();
      return;
    }
    if (d.c !== undefined) {
      state.kind = "c"; state.comp = d.c; state.story = d.s || ""; state.variant = d.v || ""; state.st = null; open.add(`c:${d.c}`);
      closeDrawer(); render(); return;
    }
    if (d.screen) { state.kind = "s"; state.story = d.screen; state.st = null; closeDrawer(); render(); return; }
    if (d.f) { state.kind = "f"; state.fid = d.f; closeDrawer(); render(); return; }
    if (d.flow) { state.kind = "flow"; state.flow = d.flow; closeDrawer(); render(); return; }
    if (d.locale) { state.locale = d.locale; render(); return; }
    if (d.vp) { state.vp = d.vp; render(); return; }
    if (d.tab) { state.tab = d.tab; renderTabs(); writeHash(); return; }
    if (d.pl) { state.pl = d.pl; renderTabs(); return; }
    if (d.json === "open" || d.json === "close") {
      document.querySelectorAll("#tab-body details").forEach((x) => { x.open = d.json === "open"; });
      return;
    }
    if (d.json === "copy") {
      const now = current();
      const locales = localesOf(now);
      const locale = locales.includes(state.pl) ? state.pl : locales[0];
      copy(JSON.stringify(CAT.payloads[now.state.locales[locale]].payload, null, 2), target);
      return;
    }
    if (d.copy === "yaml") {
      copy(Array.from(target.closest(".yb").querySelectorAll(".tx")).map((x) => x.textContent).join("\n"), target);
      return;
    }
    if (target.id === "menu") {
      $("#side").classList.add("open");
      const scrim = document.createElement("div");
      scrim.className = "scrim";
      scrim.addEventListener("click", closeDrawer);
      document.body.appendChild(scrim);
      revealLeaf();
      return;
    }
    if (target.id === "theme") cycleTheme();
  });

  document.addEventListener("change", (event) => {
    const el = event.target;
    if (el.dataset.ctl === "story") { state.story = el.value; state.variant = ""; state.st = null; render(); return; }
    if (el.name === "st") { state.st = Number(el.value); render(); return; }
    if (el.name === "locale") { state.locale = el.value; render(); return; }
    if (el.name === "vp") { state.vp = el.value; render(); }
  });

  $("#search").addEventListener("input", (event) => {
    state.query = event.target.value.trim().toLowerCase();
    renderTree();
  });

  document.addEventListener("keydown", (event) => {
    if (event.key === "/" && !/INPUT|TEXTAREA|SELECT/.test(document.activeElement.tagName)) { event.preventDefault(); $("#search").focus(); }
    if (event.key === "Escape") closeDrawer();
    if (event.target.id === "grip" && (event.key === "ArrowUp" || event.key === "ArrowDown")) {
      event.preventDefault();
      const height = $(".addons").getBoundingClientRect().height + (event.key === "ArrowUp" ? 24 : -24);
      setPanel(height, true);
    }
  });

  function copy(value, button) {
    const done = () => { const old = button.textContent; button.textContent = "Copied"; setTimeout(() => { button.textContent = old; }, 1200); };
    if (navigator.clipboard) navigator.clipboard.writeText(value).then(done, () => {});
  }

  function remember(key, value) {
    try { localStorage.setItem(key, value); } catch (error) { /* storage may be off */ }
  }

  function recall(key) {
    try { return localStorage.getItem(key); } catch (error) { return null; }
  }

  const THEMES = ["auto", "light", "dark"];
  function applyTheme(theme) {
    if (theme === "auto") document.documentElement.removeAttribute("data-theme");
    else document.documentElement.setAttribute("data-theme", theme);
    $("#theme").textContent = `Theme: ${theme[0].toUpperCase()}${theme.slice(1)}`;
  }
  function cycleTheme() {
    const now = document.documentElement.getAttribute("data-theme") || "auto";
    const next = THEMES[(THEMES.indexOf(now) + 1) % THEMES.length];
    applyTheme(next);
    remember(THEME_KEY, next);
  }

  function setPanel(height, keep) {
    const clamped = Math.round(Math.max(120, Math.min(window.innerHeight - 160, height)));
    document.documentElement.style.setProperty("--panel-h", `${clamped}px`);
    if (keep) remember(PANEL_KEY, String(clamped));
  }

  let drag = null;
  document.addEventListener("pointerdown", (event) => {
    if (event.target.id !== "grip") return;
    drag = { y: event.clientY, h: $(".addons").getBoundingClientRect().height };
    event.target.setPointerCapture(event.pointerId);
    document.body.classList.add("dragging");
  });
  document.addEventListener("pointermove", (event) => {
    if (drag) setPanel(drag.h + drag.y - event.clientY, false);
  });
  document.addEventListener("pointerup", () => {
    if (!drag) return;
    drag = null;
    document.body.classList.remove("dragging");
    setPanel($(".addons").getBoundingClientRect().height, true);
  });
  document.addEventListener("dblclick", (event) => {
    if (event.target.id !== "grip") return;
    document.documentElement.style.removeProperty("--panel-h");
    try { localStorage.removeItem(PANEL_KEY); } catch (error) { /* storage may be off */ }
  });
  window.addEventListener("hashchange", () => { readHash(); render(); });

  const savedPanel = Number(recall(PANEL_KEY));
  if (savedPanel) setPanel(savedPanel, false);
  const savedTheme = recall(THEME_KEY) || "auto";
  applyTheme(THEMES.includes(savedTheme) ? savedTheme : "auto");
  window.KeikoPage = { CAT, state, render, context, record, buttonsDrawn, text, comp, FEATURE_BUTTONS, onRender: (hook) => hooks.push(hook) };
  readHash();
  render();
})();
