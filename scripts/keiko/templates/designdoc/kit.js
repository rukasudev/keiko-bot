/* Keiko kit: draws a Discord payload as Discord shows it, and reads the site's data
   (window.KIT_DATA, from docs/design-system/kit.js, written by make docs). No dependency.
   It draws, scoped under .kit-discord (kit.css), every part of the payload with:
     data-kit-kind  text | button | select | card | separator | section | thumbnail
                    (also message, row, gallery, image, embed, field, modal, input, file;
                    a modal's send button is "submit", with no path: it is Discord's, not the payload's)
     data-kit-path  its JSON path in the payload, dotted: "components.0.components.3.content"
     data-kit-line  on a text drawn from one line of a string: the line, or "from-to"
     data-kit-copy  on texts, buttons and selects: the copy keys whose value matches the
                    line, tokens ($name, ${name}, {name}) read as wildcards; the screen's
                    own keys first, then any key of the kit when none of those matches
   Kit.render(element, payloadOrScreen, {locale, width}) draws; Kit.screensOf,
   Kit.storiesOf, Kit.t read the data. */
(function (root) {
  "use strict";

  /* ---------------------------------------------------------------- the renderer */

  const EMOJI_RE = new RegExp(
    "(?:[\\u{1F1E6}-\\u{1F1FF}]{2}" +
    "|[#*0-9]\\uFE0F?\\u20E3" +
    "|[\\u00A9\\u00AE\\u2122\\u203C\\u2049]\\uFE0F" +
    "|[\\u{1F000}-\\u{1FAFF}\\u2600-\\u27BF\\u2B00-\\u2BFF\\u2300-\\u23FF\\u3030\\u303D\\u3297\\u3299" +
    "\\u2934\\u2935\\u2139\\u24C2\\u25AA\\u25AB\\u25B6\\u25C0\\u25FB-\\u25FE\\u2194-\\u2199\\u21A9\\u21AA]" +
    "(?:\\uFE0F|[\\u{1F3FB}-\\u{1F3FF}])?" +
    "(?:\\u200D[\\u{1F000}-\\u{1FAFF}\\u2600-\\u27BF](?:\\uFE0F)?)*)", "gu");

  const WORDS = {
    "pt-br": { today: "Hoje às", eph: "Só você pode ver esta mensagem", dismiss: "Ignorar mensagem",
      cancel: "Cancelar", submit: "Enviar", pick: "Faça uma seleção", user: "@usuário", role: "@cargo",
      channel: "#canal", drop: "Arraste e solte ou", browse: "procure", file: "um arquivo", recent: "agora mesmo" },
    "en-us": { today: "Today at", eph: "Only you can see this", dismiss: "Dismiss message",
      cancel: "Cancel", submit: "Submit", pick: "Make a selection", user: "@unknown-user", role: "@unknown-role",
      channel: "#unknown", drop: "Drag and drop or", browse: "browse", file: "for a file", recent: "just now" },
  };
  const STYLES = { 1: "s1", 2: "s2", 3: "s3", 4: "s4", 5: "s2", 6: "s1" };
  const ZONE = "America/Sao_Paulo";
  const BLANK = "data:image/svg+xml;base64," + btoa('<svg xmlns="http://www.w3.org/2000/svg" width="8" height="8"><rect width="8" height="8" fill="#4e5058"/></svg>');

  const SVG = {
    eye: '<svg width="16" height="16" viewBox="0 0 24 24"><path fill="currentColor" d="M12 5C5.6 5 2 12 2 12s3.6 7 10 7 10-7 10-7-3.6-7-10-7Zm0 11a4 4 0 1 1 0-8 4 4 0 0 1 0 8Zm0-2a2 2 0 1 0 0-4 2 2 0 0 0 0 4Z"/></svg>',
    chev: '<svg class="chev" width="24" height="24" viewBox="0 0 24 24"><path fill="currentColor" d="M5.3 9.3a1 1 0 0 1 1.4 0L12 14.58l5.3-5.3a1 1 0 1 1 1.4 1.42l-6 6a1 1 0 0 1-1.4 0l-6-6a1 1 0 0 1 0-1.42Z"/></svg>',
    link: '<svg width="16" height="16" viewBox="0 0 24 24" style="margin-left:6px"><path fill="currentColor" d="M15 2a1 1 0 1 0 0 2h3.6l-7.3 7.3a1 1 0 0 0 1.4 1.4L20 5.4V9a1 1 0 1 0 2 0V3a1 1 0 0 0-1-1h-6ZM5 4a3 3 0 0 0-3 3v12a3 3 0 0 0 3 3h12a3 3 0 0 0 3-3v-5a1 1 0 1 0-2 0v5a1 1 0 0 1-1 1H5a1 1 0 0 1-1-1V7a1 1 0 0 1 1-1h5a1 1 0 1 0 0-2H5Z"/></svg>',
    up: '<svg viewBox="0 0 24 24" fill="none" stroke="#b5bac1" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M12 16V4"/><path d="M7 9l5-5 5 5"/><path d="M4 16v3a1 1 0 0 0 1 1h14a1 1 0 0 0 1-1v-3"/></svg>',
  };

  function esc(text) {
    return String(text).replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;");
  }

  function words(ctx) { return WORDS[ctx.locale] || WORDS["pt-br"]; }

  function tag(kind, path) {
    return ` data-kit-kind="${kind}"` + (path === undefined || path === null ? "" : ` data-kit-path="${esc(path)}"`);
  }

  function copyTag(raws, ctx) {
    const keys = [];
    (Array.isArray(raws) ? raws : [raws]).forEach((raw) => matchCopy(raw, ctx).forEach((k) => { if (!keys.includes(k)) keys.push(k); }));
    return keys.length ? ` data-kit-copy="${esc(keys.join(" "))}"` : "";
  }

  function textTag(path, from, to, raw, ctx) {
    if (path === undefined || path === null) return "";
    return tag("text", path) + ` data-kit-line="${from === to ? from : `${from}-${to}`}"` + copyTag(raw, ctx);
  }

  function emojiImg(found, ctx) {
    const src = ctx.emoji && (ctx.emoji[found] || ctx.emoji[found.replace(/️/g, "")]);
    if (src) return `<img class="emoji" alt="${found}" draggable="false" src="${src}">`;
    return `<span class="e">${found}</span>`;
  }

  function withEmoji(text, ctx) {
    return text.replace(EMOJI_RE, (found) => emojiImg(found, ctx));
  }

  function pill(raw, fallback, ctx) {
    const shown = (ctx.names && ctx.names[raw]) || fallback;
    return `<span class="mention">${withEmoji(esc(shown), ctx)}</span>`;
  }

  function stamp(seconds, style, ctx) {
    const moment = new Date(Number(seconds) * 1000);
    const lang = ctx.locale === "en-us" ? "en-US" : "pt-BR";
    const date = (opts) => new Intl.DateTimeFormat(lang, { timeZone: ZONE, ...opts }).format(moment);
    const time = date({ hour: "numeric", minute: "2-digit" });
    switch (style) {
      case "t": return time;
      case "T": return date({ hour: "numeric", minute: "2-digit", second: "2-digit" });
      case "d": return date({ day: "2-digit", month: "2-digit", year: "numeric" });
      case "D": return date({ day: "numeric", month: "long", year: "numeric" });
      case "R": return words(ctx).recent;
      case "F": return `${date({ weekday: "long", day: "numeric", month: "long", year: "numeric" })} ${time}`;
      default: return `${date({ day: "numeric", month: "long", year: "numeric" })} ${time}`;
    }
  }

  function inline(text, ctx) {
    const kept = [];
    const keep = (fragment) => { kept.push(fragment); return `\u0000${kept.length - 1}\u0000`; };
    const w = words(ctx);
    let out = String(text || "");
    out = out.replace(/\\([*_~`|>#\-\\\[\]()])/g, (m, c) => keep(esc(c)));
    out = out.replace(/(`+)(.+?)\1/g, (m, t, body) => keep(`<code>${esc(body)}</code>`));
    out = out.replace(/<@!?(\d+)>/g, (m, id) => keep(pill(`<@${id}>`, w.user, ctx)));
    out = out.replace(/<@&(\d+)>/g, (m, id) => keep(pill(`<@&${id}>`, w.role, ctx)));
    out = out.replace(/<#(\d+)>/g, (m, id) => keep(pill(`<#${id}>`, w.channel, ctx)));
    out = out.replace(/<\/([^:>]+):\d+>/g, (m, name) => keep(pill("", "/" + name, ctx)));
    out = out.replace(/<t:(\d+)(?::([tTdDfFR]))?>/g, (m, s, st) => keep(esc(stamp(s, st || "f", ctx))));
    out = out.replace(/<a?:(\w+):(\d+)>/g, (m, name) => keep(appEmoji(name, ctx) || esc(`:${name}:`)));
    out = out.replace(/\[([^\]]+)\]\((https?:\/\/[^)\s]+)\)/g, (m, label) => keep(`<a>${withEmoji(esc(label), ctx)}</a>`));
    out = out.replace(/https?:\/\/\S+/g, (m) => keep(`<a>${esc(m)}</a>`));
    out = out.replace(/(^|[^\w>])@(everyone|here)\b/g, (m, before, who) => before + keep(`<span class="mention">@${who}</span>`));
    out = esc(out).replace(EMOJI_RE, (found) => keep(emojiImg(found, ctx)));
    out = out.replace(/\*\*(.+?)\*\*/g, "<strong>$1</strong>");
    out = out.replace(/__(.+?)__/g, "<u>$1</u>");
    out = out.replace(/(?<![\w*])\*(?!\s)(.+?)(?<!\s)\*(?![\w*])/g, "<em>$1</em>");
    out = out.replace(/(?<![\w])_(?!\s)(.+?)(?<!\s)_(?![\w])/g, "<em>$1</em>");
    out = out.replace(/~~(.+?)~~/g, "<s>$1</s>");
    out = out.replace(/\|\|(.+?)\|\|/g, '<span class="spoiler">$1</span>');
    while (out.indexOf("\u0000") >= 0) {
      out = out.replace(/\u0000(\d+)\u0000/g, (m, i) => kept[Number(i)]);
    }
    return out;
  }

  /* `path` is the JSON path of the string and `offset` the index of its first line, so
     every block drawn names the lines of the string it shows. */
  function markdown(text, ctx, path, offset) {
    const base = offset || 0;
    const lines = String(text || "").split("\n");
    const blocks = [], paragraph = [], items = [], quote = [];
    let quoteAt = 0;
    function flush() {
      if (paragraph.length) {
        blocks.push('<div class="p">' + paragraph.map((p) => (p.raw ? `<span${textTag(path, p.at, p.at, p.raw, ctx)}>${p.html}</span>` : p.html)).join("<br>") + "</div>");
        paragraph.length = 0;
      }
      if (items.length) {
        const kind = items[0][0];
        blocks.push(`<${kind}>` + items.map((i) => `<li${textTag(path, i[2], i[2], i[3], ctx)}>${i[1]}</li>`).join("") + `</${kind}>`);
        items.length = 0;
      }
      if (quote.length) { blocks.push("<blockquote>" + markdown(quote.join("\n"), ctx, path, quoteAt) + "</blockquote>"); quote.length = 0; }
    }
    let index = 0;
    while (index < lines.length) {
      const line = lines[index];
      if (line.startsWith("```")) {
        flush();
        const from = base + index;
        const rest = line.slice(3);
        let body = [];
        if (rest.endsWith("```") && rest.length >= 3) {
          body = [rest.slice(0, -3)];
          index += 1;
        } else {
          body = rest.trim() && rest.trim().includes(" ") ? [rest] : [];
          index += 1;
          while (index < lines.length && !lines[index].trimEnd().endsWith("```")) { body.push(lines[index]); index += 1; }
          if (index < lines.length) {
            const last = lines[index].trimEnd().slice(0, -3);
            if (last) body.push(last);
            index += 1;
          }
        }
        blocks.push(`<pre class="codeblock"${textTag(path, from, base + index - 1, body, ctx)}>` + withEmoji(esc(body.join("\n")), ctx) + "</pre>");
        continue;
      }
      const quoted = line.match(/^>\s?(.*)$/);
      if (quoted && !line.startsWith(">>>")) {
        if (paragraph.length || items.length) { const saved = quote.splice(0); flush(); quote.push(...saved); }
        if (!quote.length) quoteAt = base + index;
        quote.push(quoted[1]);
        index += 1;
        continue;
      }
      if (quote.length) flush();
      const at = base + index;
      const heading = line.match(/^(#{1,3}) (.+)$/);
      const sub = line.match(/^-# (.+)$/);
      const bullet = line.match(/^\s*[-*] (.+)$/);
      const numbered = line.match(/^\s*\d+\. (.+)$/);
      if (heading) {
        flush();
        const level = heading[1].length;
        blocks.push(`<h${level}${textTag(path, at, at, line, ctx)}>${inline(heading[2], ctx)}</h${level}>`);
      } else if (sub) {
        flush();
        blocks.push(`<div class="sub"${textTag(path, at, at, line, ctx)}>${inline(sub[1], ctx)}</div>`);
      } else if (bullet || numbered) {
        if (paragraph.length) { const saved = items.splice(0); flush(); items.push(...saved); }
        items.push([bullet ? "ul" : "ol", inline((bullet || numbered)[1], ctx), at, line]);
      } else {
        if (items.length) flush();
        paragraph.push(line ? { html: inline(line, ctx), at, raw: line } : { html: "", at, raw: "" });
      }
      index += 1;
    }
    flush();
    return blocks.join("");
  }

  function picture(url, ctx) {
    if (typeof url !== "string") return ctx.blank;
    const id = ctx.media && ctx.media[url];
    return (id && ctx.asset(id)) || ctx.blank;
  }

  function img(cls, url, ctx, at) {
    const src = picture(url, ctx);
    const kind = [cls, src === ctx.blank ? "blank" : ""].filter(Boolean).join(" ");
    return `<img${kind ? ` class="${kind}"` : ""} alt=""${at || ""} src="${src}">`;
  }

  function appEmoji(name, ctx) {
    const src = ctx.appEmoji && ctx.appEmoji[name];
    return src ? `<img class="emoji" alt=":${esc(name)}:" src="${src}">` : "";
  }

  function button(item, ctx, path) {
    const emoji = item.emoji || {};
    const label = item.label || "";
    const style = STYLES[item.style || 2] || "s2";
    let inner = "";
    if (emoji.id) inner += appEmoji(emoji.name, ctx);
    else if (emoji.name) inner += withEmoji(esc(emoji.name), ctx);
    inner += label ? `<span class="bl">${inline(label, ctx)}</span>` : "";
    if (item.style === 5) inner += SVG.link;
    const off = item.disabled ? " off" : "";
    return `<span class="btn ${style}${off}"${tag("button", path)}${label ? copyTag(label, ctx) : ""}>${inner}</span>`;
  }

  function chosen(item, ctx) {
    if (item.type === 3) {
      const picked = (item.options || []).filter((o) => o.default);
      if (picked.length) {
        return picked.map((o) => {
          const emoji = (o.emoji || {}).name;
          return (emoji ? withEmoji(esc(emoji), ctx) + " " : "") + inline(o.label || "", ctx);
        }).join(", ");
      }
    }
    const values = item.default_values || [];
    if (values.length) {
      const shape = { role: (id) => `<@&${id}>`, user: (id) => `<@${id}>`, channel: (id) => `<#${id}>` };
      return values.map((v) => inline((shape[v.type] || shape.user)(v.id), ctx)).join(" ");
    }
    return null;
  }

  function select(item, ctx, path) {
    const picked = chosen(item, ctx);
    const text = picked || inline(item.placeholder || words(ctx).pick, ctx);
    const off = item.disabled ? " off" : "";
    const said = picked ? (item.options || []).filter((o) => o.default).map((o) => o.label || "") : [item.placeholder || ""];
    return `<div class="sel${off}"${tag("select", path)}${copyTag(said, ctx)}><span class="ph${picked ? " chosen" : ""}">${text}</span>${SVG.chev}</div>`;
  }

  function row(item, ctx, key) {
    const children = item.components || [];
    const parts = children.map((child, i) => (child.type === 2 ? button(child, ctx, `${key}.components.${i}`) : select(child, ctx, `${key}.components.${i}`)));
    const picks = children.some((child) => child.type !== 2) ? " picks" : "";
    return `<div class="row${picks}"${tag("row", key)}>` + parts.join("") + "</div>";
  }

  function contents(item) {
    return String(item.content || "").split("\n");
  }

  function component(item, ctx, key) {
    const kind = item.type;
    if (kind === 17) {
      const accent = item.accent_color;
      const style = accent != null ? ` style="--ctr-accent:#${Number(accent).toString(16).padStart(6, "0")}"` : "";
      const inner = (item.components || []).map((c, index) => component(c, ctx, `${key}.components.${index}`)).join("");
      return `<div class="ctr"${style}${tag("card", key)}>${inner}</div>`;
    }
    if (kind === 10) return `<div class="content"${tag("text", key)}${copyTag(contents(item), ctx)}>${markdown(item.content || "", ctx, `${key}.content`)}</div>`;
    if (kind === 9) {
      const texts = (item.components || []).map((c, i) => component(c, ctx, `${key}.components.${i}`)).join("");
      const side = item.accessory ? component(item.accessory, ctx, `${key}.accessory`) : "";
      return `<div class="section"${tag("section", key)}><div class="texts">${texts}</div><div class="acc">${side}</div></div>`;
    }
    if (kind === 11) return img("thumb", (item.media || {}).url, ctx, tag("thumbnail", key));
    if (kind === 12) {
      const pics = (item.items || []).map((e, i) => img("", (e.media || {}).url, ctx, tag("image", `${key}.items.${i}`))).join("");
      return `<div class="gallery"${tag("gallery", key)}>${pics}</div>`;
    }
    if (kind === 14) {
      const size = item.spacing === 2 ? "s2" : "s1";
      const divider = item.divider === false ? "" : " div";
      return `<div class="sep ${size}${divider}"${tag("separator", key)}></div>`;
    }
    if (kind === 1) return row(item, ctx, key);
    if (kind === 2) return button(item, ctx, key);
    if ([3, 5, 6, 7, 8].includes(kind)) return select(item, ctx, key);
    if (kind === 13) return `<div class="file"${tag("file", key)}>${esc(((item.file || {}).url || "").replace("attachment://", ""))}</div>`;
    return "";
  }

  function embed(data, ctx, key) {
    const colour = data.color;
    const style = colour != null ? ` style="border-left-color:#${Number(colour).toString(16).padStart(6, "0")}"` : "";
    const main = [];
    const author = data.author || {};
    if (author.name) {
      const icon = author.icon_url ? img("", author.icon_url, ctx) : "";
      main.push(`<div class="author"${tag("text", `${key}.author.name`)}${copyTag(author.name, ctx)}>${icon}${inline(author.name, ctx)}</div>`);
    }
    if (data.title) main.push(`<div class="title"${data.url ? ' style="color:#00a8fc"' : ""}${tag("text", `${key}.title`)}${copyTag(data.title, ctx)}>${inline(data.title, ctx)}</div>`);
    if (data.description) main.push(`<div class="desc"${tag("text", `${key}.description`)}>${markdown(data.description, ctx, `${key}.description`)}</div>`);
    const fields = data.fields || [];
    if (fields.length) {
      main.push('<div class="fields">' + fields.map((f, i) =>
        `<div class="field${f.inline ? " inl" : ""}"${tag("field", `${key}.fields.${i}`)}><div class="fname"${tag("text", `${key}.fields.${i}.name`)}${copyTag(f.name || "", ctx)}>${inline(f.name || "", ctx)}</div>` +
        `<div${tag("text", `${key}.fields.${i}.value`)}>${markdown(f.value || "", ctx, `${key}.fields.${i}.value`)}</div></div>`).join("") + "</div>");
    }
    const parts = [`<div class="main">${main.join("")}</div>`];
    const thumb = (data.thumbnail || {}).url;
    parts.push(thumb ? img("thumbnail", thumb, ctx, tag("thumbnail", `${key}.thumbnail`)) : "<div></div>");
    const image = (data.image || {}).url;
    if (image) parts.push(img("image", image, ctx, tag("image", `${key}.image`)));
    const footer = data.footer || {};
    if (footer.text) {
      const icon = footer.icon_url ? img("", footer.icon_url, ctx) : "";
      parts.push(`<div class="footer"${tag("text", `${key}.footer.text`)}${copyTag(footer.text, ctx)}>${icon}<span>${inline(footer.text, ctx)}</span></div>`);
    }
    return `<div class="embed"${style}${tag("embed", key)}>${parts.join("")}</div>`;
  }

  function header(ctx) {
    const w = words(ctx);
    const time = ctx.time ? stamp(ctx.time, "t", ctx) : "";
    return `<div class="head"><span class="name">Keiko</span><span class="bot">APP</span>` +
      `<span class="time">${esc(w.today)} ${esc(time)}</span></div>`;
  }

  function message(record, ctx, grouped, index) {
    const payload = record.payload || {};
    const local = { ...ctx, media: { ...ctx.media, ...(record.media || {}) } };
    const parts = [];
    if (payload.content) parts.push(`<div class="content"${tag("text", "content")}${copyTag(contents(payload), local)}>${markdown(payload.content, local, "content")}</div>`);
    (payload.embeds || []).forEach((e, at) => parts.push(embed(e, local, `embeds.${at}`)));
    (payload.components || []).forEach((c, at) => parts.push(component(c, local, `components.${at}`)));
    if (record.ephemeral) {
      const w = words(ctx);
      parts.push(`<div class="eph">${SVG.eye}<span>${esc(w.eph)} · <a>${esc(w.dismiss)}</a></span></div>`);
    }
    const avatar = grouped ? '<div class="gutter"></div>' : `<div><img class="avatar" alt="" src="${ctx.avatar}"></div>`;
    return `<div class="msg${grouped ? " grouped" : ""}" data-kit-kind="message" data-kit-index="${index}">${avatar}<div>${grouped ? "" : header(ctx)}` +
      `<div class="body">${parts.join("")}</div></div></div>`;
  }

  function modal(record, ctx, index) {
    const data = record.payload.modal;
    const local = { ...ctx, media: { ...ctx.media, ...(record.media || {}) } };
    const w = words(ctx);
    const fields = [];
    (data.components || []).forEach((item, i) => {
      const key = `modal.components.${i}`;
      let inner, label, description, innerKey, labelKey;
      if (item.type === 10) { fields.push(`<div class="fd"${tag("text", key)}${copyTag(contents(item), local)}>${markdown(item.content || "", local, `${key}.content`)}</div>`); return; }
      if (item.type === 18) {
        inner = item.component || {}; label = item.label || ""; description = item.description || "";
        innerKey = `${key}.component`; labelKey = `${key}.label`;
      } else if (item.type === 1 && (item.components || []).length) {
        inner = item.components[0]; label = inner.label || ""; description = "";
        innerKey = `${key}.components.0`; labelKey = `${innerKey}.label`;
      } else return;
      const required = inner.required === undefined ? inner.type === 4 : inner.required;
      let head = `<div class="fl"${tag("text", labelKey)}${copyTag(label, local)}>${inline(label, local)}${required ? ' <span class="req">*</span>' : ""}</div>`;
      if (description) head += `<div class="fd"${tag("text", `${key}.description`)}${copyTag(description, local)}>${inline(description, local)}</div>`;
      let box;
      if (inner.type === 4) {
        const value = inner.value || "";
        const shown = esc(value || inner.placeholder || "");
        const cls = "in" + (inner.style === 2 ? " para" : "") + (value ? "" : " ph");
        box = `<div class="${cls}"${tag("input", innerKey)}${copyTag(value || inner.placeholder || "", local)}>${withEmoji(shown, local)}</div>`;
        if (inner.max_length && value) box += `<div class="count">${value.length}/${inner.max_length}</div>`;
      } else if (inner.type === 19) {
        box = `<div class="drop"${tag("input", innerKey)}>${SVG.up}<div>${esc(w.drop)} <span class="browse">${esc(w.browse)}</span> ${esc(w.file)}</div></div>`;
      } else {
        box = select(inner, local, innerKey);
      }
      fields.push(`<div class="fld"${tag("field", key)}>${head}${box}</div>`);
    });
    return `<div class="modal"${tag("modal", "modal")} data-kit-index="${index}"><div class="mh"><div class="mt"${tag("text", "modal.title")}${copyTag(data.title || "", local)}>${inline(data.title || "", local)}</div><div class="x">×</div></div>` +
      `<div class="mb">${fields.join("")}</div><div class="mf"><span class="cancel">${esc(w.cancel)}</span>` +
      `<span class="btn s1" data-kit-kind="submit">${esc(w.submit)}</span></div></div>`;
  }

  function messages(records, ctx) {
    const out = [];
    let previous = null;
    records.forEach((record, index) => {
      if (record.payload && record.payload.modal) { out.push(modal(record, ctx, index)); previous = null; return; }
      out.push(message(record, ctx, previous !== null, index));
      previous = record;
    });
    return `<div class="chat">${out.join("")}</div>`;
  }

  /* ---------------------------------------------------------------- copy keys */

  const TOKEN = /\$\{[^}]*\}|\$\w+|\{\w+\}/g;
  const LEADING = new RegExp(`^(?:${EMOJI_RE.source}|\\s)+`, "u");
  const indexes = new Map();

  function escapeRe(text) {
    return text.replace(/[.*+?^${}()|[\]\\/]/g, "\\$&");
  }

  function patterns(value) {
    const out = [];
    String(value || "").split("\n").forEach((line) => {
      const text = line.trim().replace(/^(?:#{1,3} |-# |> |- )/, "").replace(LEADING, "").trim();
      if (!text) return;
      const pieces = text.split(TOKEN);
      if (pieces.join("").replace(/\s+/g, "").length < 3) return;
      out.push(pieces.map(escapeRe).join("([\\s\\S]*?)"));
    });
    return out;
  }

  function copyIndex(keys, locale) {
    const name = `${locale}\u0001${keys.join(" ")}`;
    if (indexes.has(name)) return indexes.get(name);
    const made = [];
    keys.forEach((key) => {
      const value = ((DATA.copy[key] || {})[locale]);
      if (!value) return;
      const bodies = patterns(value);
      if (!bodies.length) return;
      const wrap = (body, flags) => new RegExp(`(?<![\\p{L}\\p{N}_])(?:${body})(?![\\p{L}\\p{N}_])`, flags);
      made.push({ key, exact: bodies.map((b) => wrap(b, "du")), loose: bodies.map((b) => wrap(b, "diu")) });
    });
    indexes.set(name, made);
    return made;
  }

  /* Where a key's value sits in the line, and the stretches of it that are the value's
     own words (a token's stretch is what the code filled in). */
  function hit(entry, list, line) {
    for (const re of list) {
      const found = re.exec(line);
      if (!found) continue;
      const [start, end] = found.indices[0];
      const literal = [];
      let at = start;
      found.indices.slice(1).filter(Boolean).forEach(([from, to]) => { if (from > at) literal.push([at, from]); at = Math.max(at, to); });
      if (end > at) literal.push([at, end]);
      return { key: entry.key, start, end, literal };
    }
    return null;
  }

  function hits(index, kind, line) {
    return index.map((entry) => hit(entry, entry[kind], line)).filter(Boolean);
  }

  /* A key whose words sit inside the words of a longer key is that key's, not its own. */
  function pruned(found) {
    return found.filter((b) => !found.some((a) => a !== b && a.end - a.start > b.end - b.start &&
      a.literal.some(([from, to]) => from <= b.start && b.end <= to)));
  }

  function matchCopy(raw, ctx) {
    const index = ctx.copyIndex;
    if (!index || !index.length) return [];
    const lines = (Array.isArray(raw) ? raw : [raw]).map((x) => String(x || "")).filter((x) => x.trim());
    const found = [];
    lines.forEach((line) => {
      let got = hits(index, "exact", line);
      if (!got.length) got = hits(index, "loose", line);
      if (!got.length && ctx.wideIndex) got = hits(ctx.wideIndex, "exact", line);
      pruned(got).forEach((entry) => { if (!found.includes(entry.key)) found.push(entry.key); });
    });
    return found;
  }

  /* ---------------------------------------------------------------- the data */

  const RAW = root.KIT_DATA || {};
  const TABLES = RAW.tables || null;
  const unpacked = (item) => {
    if (!TABLES) return item;
    const out = { ...item };
    ["copy", "kinds", "event", "name"].forEach((field) => {
      if (typeof out[field] === "number") out[field] = JSON.parse(JSON.stringify(TABLES[field][out[field]]));
    });
    return out;
  };
  if (TABLES) {
    RAW.screens = (RAW.screens || []).map(unpacked);
    RAW.stories = (RAW.stories || []).map(unpacked);
    delete RAW.tables;
  }
  const images = RAW.images || {};
  const uri = (id) => images[id];
  const unshared = (node) => {
    if (Array.isArray(node)) return node.map(unshared);
    if (node && typeof node === "object") {
      if (Object.keys(node).length === 1 && typeof node.$s === "number") return RAW.strings[node.$s];
      const out = {};
      Object.entries(node).forEach(([key, value]) => { out[key] = unshared(value); });
      return out;
    }
    return node;
  };
  const records = (RAW.payloads || []).map(unshared);
  const clone = (value) => JSON.parse(JSON.stringify(value));
  const mapped = (table) => Object.fromEntries(Object.entries(table || {}).map(([k, id]) => [k, uri(id)]));
  const MEDIA = mapped(RAW.media);
  const EMOJI = mapped(RAW.emoji);
  const APP_EMOJI = mapped(RAW.app_emoji);

  function hydrate(item) {
    const record = records[item.payload] || { payload: {}, ephemeral: false };
    const values = {};
    (item.copy || []).forEach((key) => { if (RAW.copy[key]) values[key] = RAW.copy[key]; });
    return { ...item, payload: clone(record.payload), ephemeral: Boolean(record.ephemeral), media: mapped(item.media), values };
  }

  const DATA = {
    built: RAW.built,
    locales: RAW.locales || ["pt-br", "en-us"],
    time: RAW.time,
    catalog: RAW.catalog || { tokens: {}, components: {}, flows: {}, pt: {} },
    commands: RAW.commands || [],
    copy: RAW.copy || {},
    names: RAW.names || {},
    screens: (RAW.screens || []).map(hydrate),
    stories: (RAW.stories || []).map(hydrate),
    images,
    avatar: uri(RAW.avatar),
    gaps: RAW.gaps || [],
    unshown: RAW.unshown || {},
  };

  /* ---------------------------------------------------------------- the API */

  function context(locale, opts, item) {
    const keys = opts.copy || (item && item.copy) || Object.keys(DATA.copy);
    return {
      locale,
      names: { ...(DATA.names[locale] || {}), ...(opts.names || {}) },
      emoji: EMOJI,
      appEmoji: APP_EMOJI,
      asset: (value) => value,
      avatar: DATA.avatar,
      blank: BLANK,
      time: opts.time || DATA.time,
      media: { ...MEDIA, ...(opts.media || {}) },
      copyIndex: copyIndex(keys, locale),
      wideIndex: opts.copy ? null : copyIndex(Object.keys(DATA.copy), locale),
    };
  }

  function asRecord(what, opts) {
    if (what && what.payload) return { payload: what.payload, ephemeral: opts.ephemeral ?? what.ephemeral, media: what.media };
    return { payload: what || {}, ephemeral: Boolean(opts.ephemeral), media: {} };
  }

  function html(what, opts) {
    const o = opts || {};
    const list = Array.isArray(what) ? what : [what];
    const lead = list.find((x) => x && x.payload) || null;
    const locale = o.locale || (lead && lead.locale) || "pt-br";
    const ctx = context(locale, o, lead && !o.copy ? { copy: [...new Set(list.flatMap((x) => (x && x.copy) || []))] } : null);
    const width = o.width === undefined ? "desktop" : o.width;
    const phone = width === "phone" || (typeof width === "number" && width <= 420);
    const style = typeof width === "number" ? ` style="--kit-w:${width}px"` : "";
    return `<div class="kit-discord${phone ? " phone" : ""}" lang="${locale}"${style}>${messages(list.map((x) => asRecord(x, o)), ctx)}</div>`;
  }

  function focus(rootEl, place) {
    if (!place || (place.length !== 1 && place.length !== 3)) return null;
    const [box, start, end] = place;
    const first = rootEl.querySelector('[data-kit-index="0"]') || rootEl;
    const parts = [];
    if (place.length === 1) {
      const found = first.querySelector(`[data-kit-path="components.${box}"]`);
      if (found) parts.push(found);
    }
    for (let child = start; place.length === 3 && child <= end; child += 1) {
      const found = first.querySelector(`[data-kit-path="components.${box}.components.${child}"]`);
      if (found) parts.push(found);
    }
    if (!parts.length) return null;
    const wrap = document.createElement("div");
    wrap.className = "kit-focus";
    parts[0].before(wrap);
    parts.forEach((part) => wrap.appendChild(part));
    return wrap;
  }

  function render(element, what, opts) {
    const target = typeof element === "string" ? document.querySelector(element) : element;
    const o = opts || {};
    target.innerHTML = html(what, o);
    const drawn = target.firstElementChild;
    const lead = Array.isArray(what) ? what[0] : what;
    const place = o.focus === true ? ((lead && lead.focus) || null) : o.focus;
    if (place) focus(drawn, place);
    return drawn;
  }

  const byPath = (a, b) => (a.path < b.path ? -1 : a.path > b.path ? 1 : a.order - b.order);

  function screensOf(command, locale) {
    return DATA.screens.filter((s) => s.command === command && (!locale || s.locale === locale)).sort(byPath);
  }

  function pathsOf(command, locale) {
    const out = {};
    screensOf(command, locale || "pt-br").forEach((s) => { (out[s.path] = out[s.path] || []).push(s); });
    return out;
  }

  function storiesOf(component, locale) {
    return DATA.stories.filter((s) => s.component === component && (!locale || s.locale === locale));
  }

  function t(prose, locale) {
    if (prose && typeof prose === "object") return prose[locale || "pt-br"] || prose.en || prose["en-us"] || "";
    const text = String(prose ?? "");
    if (String(locale || "pt-br").startsWith("pt")) return (DATA.catalog.pt || {})[text] || text;
    return text;
  }

  function steps(path) {
    return String(path).split(".").map((p) => (/^\d+$/.test(p) ? Number(p) : p));
  }

  function at(payload, path) {
    return steps(path).reduce((node, key) => (node == null ? undefined : node[key]), payload);
  }

  function put(payload, path, value) {
    const keys = steps(path);
    const last = keys.pop();
    const parent = keys.reduce((node, key) => node[key], payload);
    parent[last] = value;
    return payload;
  }

  function line(payload, element) {
    const path = element.getAttribute("data-kit-path");
    const range = (element.getAttribute("data-kit-line") || "").split("-").map(Number);
    const value = at(payload, path);
    if (typeof value !== "string" || Number.isNaN(range[0])) return value;
    return value.split("\n").slice(range[0], (range[1] ?? range[0]) + 1).join("\n");
  }

  root.Kit = {
    data: DATA,
    render,
    html,
    screensOf,
    pathsOf,
    storiesOf,
    t,
    copyOf: (key, locale) => ((DATA.copy[key] || {})[locale || "pt-br"]),
    command: (key) => DATA.commands.find((c) => c.key === key),
    component: (id) => DATA.catalog.components[id],
    match: (text, locale, keys) => matchCopy(text, { copyIndex: copyIndex(keys || Object.keys(DATA.copy), locale || "pt-br") }),
    at,
    put,
    line,
    markdown: (text, locale) => markdown(text, context(locale || "pt-br", {}, { copy: [] })),
    inline: (text, locale) => inline(text, context(locale || "pt-br", {}, { copy: [] })),
  };
})(window);
