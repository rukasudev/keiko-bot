/* Discord's dark look for the payloads the bot sends, drawn in the browser with no
   dependency. Its input is the payload JSON only: KeikoRender.messages(records, ctx),
   each record {payload, ephemeral, media}; ctx holds how to draw it (locale, names,
   emoji, asset, avatar, time). Every part drawn carries data-k, its place in the
   payload ("2" a top-level component, "0.5" a container's child), and every message
   data-m, its index. */
(function (root) {
  "use strict";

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

  function markdown(text, ctx) {
    const lines = String(text || "").split("\n");
    const blocks = [], paragraph = [], items = [], quote = [];
    function flush() {
      if (paragraph.length) { blocks.push('<div class="p">' + paragraph.join("<br>") + "</div>"); paragraph.length = 0; }
      if (items.length) {
        const tag = items[0][0];
        blocks.push(`<${tag}>` + items.map((i) => `<li>${i[1]}</li>`).join("") + `</${tag}>`);
        items.length = 0;
      }
      if (quote.length) { blocks.push("<blockquote>" + markdown(quote.join("\n"), ctx) + "</blockquote>"); quote.length = 0; }
    }
    let index = 0;
    while (index < lines.length) {
      const line = lines[index];
      if (line.startsWith("```")) {
        flush();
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
        blocks.push('<pre class="codeblock">' + withEmoji(esc(body.join("\n")), ctx) + "</pre>");
        continue;
      }
      const quoted = line.match(/^>\s?(.*)$/);
      if (quoted && !line.startsWith(">>>")) {
        if (paragraph.length || items.length) { const saved = quote.splice(0); flush(); quote.push(...saved); }
        quote.push(quoted[1]);
        index += 1;
        continue;
      }
      if (quote.length) flush();
      const heading = line.match(/^(#{1,3}) (.+)$/);
      const sub = line.match(/^-# (.+)$/);
      const bullet = line.match(/^\s*[-*] (.+)$/);
      const numbered = line.match(/^\s*\d+\. (.+)$/);
      if (heading) {
        flush();
        const level = heading[1].length;
        blocks.push(`<h${level}>${inline(heading[2], ctx)}</h${level}>`);
      } else if (sub) {
        flush();
        blocks.push(`<div class="sub">${inline(sub[1], ctx)}</div>`);
      } else if (bullet || numbered) {
        if (paragraph.length) { const saved = items.splice(0); flush(); items.push(...saved); }
        items.push([bullet ? "ul" : "ol", inline((bullet || numbered)[1], ctx)]);
      } else {
        if (items.length) flush();
        paragraph.push(line ? inline(line, ctx) : "");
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

  function button(item, ctx) {
    const emoji = item.emoji || {};
    const label = item.label || "";
    const style = STYLES[item.style || 2] || "s2";
    let inner = "";
    if (emoji.id) inner += appEmoji(emoji.name, ctx);
    else if (emoji.name) inner += withEmoji(esc(emoji.name), ctx);
    inner += label ? `<span class="bl">${inline(label, ctx)}</span>` : "";
    if (item.style === 5) inner += SVG.link;
    const off = item.disabled ? " off" : "";
    return `<span class="btn ${style}${off}">${inner}</span>`;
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

  function select(item, ctx) {
    const picked = chosen(item, ctx);
    const text = picked || inline(item.placeholder || words(ctx).pick, ctx);
    const off = item.disabled ? " off" : "";
    return `<div class="sel${off}"><span class="ph${picked ? " chosen" : ""}">${text}</span>${SVG.chev}</div>`;
  }

  function row(item, ctx, at) {
    const children = item.components || [];
    const parts = children.map((child) => (child.type === 2 ? button(child, ctx) : select(child, ctx)));
    const picks = children.some((child) => child.type !== 2) ? " picks" : "";
    return `<div class="row${picks}"${at}>` + parts.join("") + "</div>";
  }

  function component(item, ctx, key) {
    const kind = item.type;
    const at = key === undefined ? "" : ` data-k="${key}"`;
    if (kind === 17) {
      const accent = item.accent_color;
      const style = accent != null ? ` style="--ctr-accent:#${Number(accent).toString(16).padStart(6, "0")}"` : "";
      const inner = (item.components || []).map((c, index) => component(c, ctx, `${key}.${index}`)).join("");
      return `<div class="ctr"${style}${at}>${inner}</div>`;
    }
    if (kind === 10) return `<div class="content"${at}>${markdown(item.content || "", ctx)}</div>`;
    if (kind === 9) {
      const texts = (item.components || []).map((c) => component(c, ctx)).join("");
      const side = item.accessory ? component(item.accessory, ctx) : "";
      return `<div class="section"${at}><div class="texts">${texts}</div><div class="acc">${side}</div></div>`;
    }
    if (kind === 11) return img("thumb", (item.media || {}).url, ctx, at);
    if (kind === 12) {
      const pics = (item.items || []).map((e) => img("", (e.media || {}).url, ctx)).join("");
      return `<div class="gallery"${at}>${pics}</div>`;
    }
    if (kind === 14) {
      const size = item.spacing === 2 ? "s2" : "s1";
      const divider = item.divider === false ? "" : " div";
      return `<div class="sep ${size}${divider}"${at}></div>`;
    }
    if (kind === 1) return row(item, ctx, at);
    if (kind === 2) return button(item, ctx);
    if ([3, 5, 6, 7, 8].includes(kind)) return select(item, ctx);
    if (kind === 13) return `<div class="file"${at}>${esc(((item.file || {}).url || "").replace("attachment://", ""))}</div>`;
    return "";
  }

  function embed(data, ctx) {
    const colour = data.color;
    const style = colour != null ? ` style="border-left-color:#${Number(colour).toString(16).padStart(6, "0")}"` : "";
    const main = [];
    const author = data.author || {};
    if (author.name) {
      const icon = author.icon_url ? img("", author.icon_url, ctx) : "";
      main.push(`<div class="author">${icon}${inline(author.name, ctx)}</div>`);
    }
    if (data.title) main.push(`<div class="title"${data.url ? ' style="color:#00a8fc"' : ""}>${inline(data.title, ctx)}</div>`);
    if (data.description) main.push(`<div class="desc">${markdown(data.description, ctx)}</div>`);
    const fields = data.fields || [];
    if (fields.length) {
      main.push('<div class="fields">' + fields.map((f) =>
        `<div class="field${f.inline ? " inl" : ""}"><div class="fname">${inline(f.name || "", ctx)}</div>` +
        `<div>${markdown(f.value || "", ctx)}</div></div>`).join("") + "</div>");
    }
    const parts = [`<div class="main">${main.join("")}</div>`];
    const thumb = (data.thumbnail || {}).url;
    parts.push(thumb ? img("thumbnail", thumb, ctx) : "<div></div>");
    const image = (data.image || {}).url;
    if (image) parts.push(img("image", image, ctx));
    const footer = data.footer || {};
    if (footer.text) {
      const icon = footer.icon_url ? img("", footer.icon_url, ctx) : "";
      parts.push(`<div class="footer">${icon}<span>${inline(footer.text, ctx)}</span></div>`);
    }
    return `<div class="embed"${style}>${parts.join("")}</div>`;
  }

  function header(ctx) {
    const w = words(ctx);
    const time = ctx.time ? stamp(ctx.time, "t", ctx) : "";
    return `<div class="head"><span class="name">Keiko</span><span class="bot">APP</span>` +
      `<span class="time">${esc(w.today)} ${esc(time)}</span></div>`;
  }

  function message(record, ctx, grouped, index) {
    const payload = record.payload || {};
    const local = { ...ctx, media: record.media || {} };
    const parts = [];
    if (payload.content) parts.push(`<div class="content">${markdown(payload.content, local)}</div>`);
    (payload.embeds || []).forEach((e) => parts.push(embed(e, local)));
    (payload.components || []).forEach((c, at) => parts.push(component(c, local, String(at))));
    if (record.ephemeral) {
      const w = words(ctx);
      parts.push(`<div class="eph">${SVG.eye}<span>${esc(w.eph)} · <a>${esc(w.dismiss)}</a></span></div>`);
    }
    const avatar = grouped ? '<div class="gutter"></div>' : `<div><img class="avatar" alt="" src="${ctx.avatar}"></div>`;
    return `<div class="msg${grouped ? " grouped" : ""}" data-m="${index}">${avatar}<div>${grouped ? "" : header(ctx)}` +
      `<div class="body">${parts.join("")}</div></div></div>`;
  }

  function modal(record, ctx, index) {
    const data = record.payload.modal;
    const w = words(ctx);
    const fields = [];
    (data.components || []).forEach((item) => {
      let inner, label, description;
      if (item.type === 10) { fields.push(`<div class="fd">${markdown(item.content || "", ctx)}</div>`); return; }
      if (item.type === 18) { inner = item.component || {}; label = item.label || ""; description = item.description || ""; }
      else if (item.type === 1 && (item.components || []).length) { inner = item.components[0]; label = inner.label || ""; description = ""; }
      else return;
      const required = inner.required === undefined ? inner.type === 4 : inner.required;
      let head = `<div class="fl">${inline(label, ctx)}${required ? ' <span class="req">*</span>' : ""}</div>`;
      if (description) head += `<div class="fd">${inline(description, ctx)}</div>`;
      let box;
      if (inner.type === 4) {
        const value = inner.value || "";
        const shown = esc(value || inner.placeholder || "");
        const cls = "in" + (inner.style === 2 ? " para" : "") + (value ? "" : " ph");
        box = `<div class="${cls}">${withEmoji(shown, ctx)}</div>`;
        if (inner.max_length && value) box += `<div class="count">${value.length}/${inner.max_length}</div>`;
      } else if (inner.type === 19) {
        box = `<div class="drop">${SVG.up}<div>${esc(w.drop)} <span class="browse">${esc(w.browse)}</span> ${esc(w.file)}</div></div>`;
      } else {
        box = select(inner, ctx);
      }
      fields.push(`<div class="fld">${head}${box}</div>`);
    });
    return `<div class="modal" data-m="${index}"><div class="mh"><div class="mt">${inline(data.title || "", ctx)}</div><div class="x">×</div></div>` +
      `<div class="mb">${fields.join("")}</div><div class="mf"><span class="cancel">${esc(w.cancel)}</span>` +
      `<span class="btn s1">${esc(w.submit)}</span></div></div>`;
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

  root.KeikoRender = { messages, button, markdown, inline, withEmoji, esc };
})(window);
