/* The edit mode `python -m scripts.keiko design serve` adds to the page. It edits what
   the bot reads (a colour, a button's look, a text role's markdown, a component's
   accent and picture, a row's order and its buttons' looks) and the catalog's prose
   (summary, use, code note, variants, rules, do and don't). An editor starts from the
   catalog's own text, never from the drawn page. Each edit posts to /api/edit; the
   panel shows the file's diff and every story drawn differently, before and after.
   Nothing is committed here. */
(function () {
  "use strict";

  const P = window.KeikoPage;
  const R = window.KeikoRender;
  const esc = R.esc;
  const STYLES = ["primary", "secondary", "success", "danger"];
  const NOTICE = document.documentElement.dataset.notice || "";
  const NONE = "(none)";

  const banner = document.createElement("span");
  banner.className = "edit-on";
  banner.title = NOTICE;
  banner.innerHTML = "<b>Edit mode</b><span> · Save writes the catalog in your working tree</span>";
  document.querySelector(".top").insertBefore(banner, document.querySelector(".tools"));

  const panel = document.createElement("aside");
  panel.className = "edit-panel";
  panel.setAttribute("aria-label", "Edits");
  panel.innerHTML = `<div class="eh"><b>Edit mode</b><span class="grow"></span><button class="icon-btn" data-edit="close">Hide</button></div>` +
    `<p class="notice">${esc(NOTICE)}</p><div class="eb" id="edit-body"><p class="hint">Change a colour, a button, a text role, a component's accent or picture, a row, or the catalog's words; the result shows here.</p></div>`;
  document.body.appendChild(panel);

  const fileOf = (key) => P.CAT.sources[key] || key;

  function show(html) {
    document.getElementById("edit-body").innerHTML = html;
    panel.classList.add("open");
  }

  async function post(request) {
    show('<p class="hint">Writing the file, drawing the stories again and rebuilding the page…</p>');
    let answer;
    try {
      const response = await fetch("/api/edit", { method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify(request) });
      answer = await response.json();
      if (!response.ok) { show(`<p class="refused">${esc(answer.error || "Refused")}</p>`); return; }
    } catch (error) {
      show(`<p class="refused">The tool did not answer: ${esc(String(error))}</p>`);
      return;
    }
    Object.assign(P.CAT.assets, answer.assets || {});
    const diff = (answer.diff || "").split("\n").map((line) => {
      const kind = line.startsWith("+") && !line.startsWith("+++") ? "add" : line.startsWith("-") && !line.startsWith("---") ? "del" : "";
      return `<span class="${kind}">${esc(line)}</span>`;
    }).join("\n");
    const moved = (answer.changed || []).map((item) => {
      const side = (rec) => rec ? R.messages([{ payload: rec.payload, ephemeral: rec.ephemeral, media: rec.media }], P.context(item.locale)) :
        '<p class="hint">not drawn</p>';
      return `<div class="moved"><div class="mh"><code>${esc(item.story)}</code> ${esc(item.screen || "")}</div>` +
        `<div class="sides"><div><div class="hint">before (HEAD)</div><div class="dc phone">${side(item.before)}</div></div>` +
        `<div><div class="hint">after</div><div class="dc phone">${side(item.after)}</div></div></div></div>`;
    }).join("");
    show(`<p><code>${esc(answer.file)}</code> written in your working tree. The page in docs/ was rebuilt.</p>` +
      `<pre class="diff">${diff || "No change against HEAD."}</pre>` +
      `<h4>${(answer.changed || []).length} stories drawn differently</h4>${moved || '<p class="hint">Every story draws as before.</p>'}` +
      '<p><button class="icon-btn" data-edit="reload">Reload the page</button></p>');
  }

  function choice(role, options, current) {
    return `<select data-role="${role}">${options.map((o) => `<option${o === current ? " selected" : ""}>${esc(o)}</option>`).join("")}</select>`;
  }

  function textEditor(target, request, source, reopen) {
    const area = document.createElement("div");
    area.className = "edit-text";
    const lines = Math.max(3, Math.min(14, Math.ceil(source.length / 90) + source.split("\n").length));
    area.innerHTML = `<textarea rows="${lines}" spellcheck="false"></textarea><div class="edit-acts">` +
      '<button class="icon-btn" data-role="save">Save</button><button class="icon-btn" data-role="cancel">Cancel</button>' +
      `<span class="hint">Save writes ${esc(fileOf(request.file))} in your working tree.</span></div>`;
    area.querySelector("textarea").value = source;
    target.appendChild(area);
    area.querySelector("[data-role=save]").addEventListener("click", () => post({ ...request, value: area.querySelector("textarea").value }));
    area.querySelector("[data-role=cancel]").addEventListener("click", () => { area.remove(); reopen(); });
  }

  function editButton(target, request, source) {
    const button = document.createElement("button");
    button.className = "icon-btn edit-btn";
    button.textContent = "Edit";
    const reopen = () => target.appendChild(button);
    button.addEventListener("click", () => { button.remove(); textEditor(target, request, source, reopen); });
    reopen();
  }

  function saveRow(inner, onSave) {
    const form = document.createElement("div");
    form.className = "edit-row";
    form.innerHTML = inner + '<button class="icon-btn" data-role="save">Save</button>';
    form.querySelector("[data-role=save]").addEventListener("click", () => onSave(form));
    return form;
  }

  function decoratePage() {
    const F = P.CAT.foundations;
    document.querySelectorAll("[data-edit-colour]").forEach((card) => {
      const name = card.dataset.editColour;
      const colour = F.colours.find((c) => c.name === name);
      const form = saveRow(`<input type="color" value="#${esc(colour.hex)}" aria-label="Pick ${esc(name)}">` +
        `<input type="text" value="${esc(colour.hex)}" maxlength="6" aria-label="${esc(name)} hex" spellcheck="false">`,
      (row) => post({ file: "tokens", op: "set", path: ["colours", name, "hex"], value: row.querySelector("input[type=text]").value }));
      const [pick, typed] = form.querySelectorAll("input");
      pick.addEventListener("input", () => { typed.value = pick.value.slice(1).toUpperCase(); });
      card.querySelector(".meta").appendChild(form);
    });
    document.querySelectorAll("tr[data-edit-button]").forEach((row) => {
      const name = row.dataset.editButton;
      const button = F.buttons.find((b) => b.name === name);
      const form = saveRow(choice("style", STYLES, button.style) +
        `<input type="text" value="${esc(button.emoji)}" placeholder="no emoji" aria-label="${esc(name)} emoji">`, async (line) => {
        const style = line.querySelector("[data-role=style]").value;
        const emoji = line.querySelector("input").value;
        if (style !== button.style) await post({ file: "tokens", op: "set", path: ["buttons", name, "style"], value: style });
        if (emoji !== button.emoji) await post({ file: "tokens", op: "set", path: ["buttons", name, "emoji"], value: emoji });
      });
      row.children[0].appendChild(form);
    });
    document.querySelectorAll("tr[data-edit-role]").forEach((row) => {
      const role = row.dataset.editRole;
      const found = F.text.find((r) => r.role === role);
      row.children[1].appendChild(saveRow(choice("markdown", F.markdowns, found.markdown), (line) =>
        post({ file: "tokens", op: "set", path: ["text", role], value: line.querySelector("[data-role=markdown]").value })));
    });
    document.querySelectorAll('[data-edit-rule^="tokens:"]').forEach((item) => {
      const index = Number(item.dataset.editRule.split(":")[1]);
      editButton(item, { file: "tokens", op: "set", path: ["rules", index, "says"] }, F.rules[index].says);
    });
  }

  function decorateDocs() {
    const c = P.comp();
    if (!c) return;
    const file = `component:${c.id}`;
    const sub = document.querySelector(".doc .sub");
    if (sub) {
      const colours = [NONE, ...P.CAT.foundations.colours.map((x) => x.name)];
      const pictures = [NONE, ...P.CAT.foundations.pictures.map((x) => x.name)];
      sub.after(saveRow(`<span class="hint">accent</span>${choice("accent", colours, c.accent || NONE)}` +
        `<span class="hint">picture</span>${choice("picture", pictures, c.picture || NONE)}`, async (line) => {
        const accent = line.querySelector("[data-role=accent]").value;
        const picture = line.querySelector("[data-role=picture]").value;
        if (accent !== (c.accent || NONE)) await post({ file, op: "set", path: ["accent"], value: accent === NONE ? null : accent });
        if (picture !== (c.picture || NONE)) await post({ file, op: "set", path: ["picture"], value: picture === NONE ? null : picture });
      }));
    }
    document.querySelectorAll("[data-edit-prose]").forEach((item) => {
      const key = item.dataset.editProse;
      editButton(item, { file, op: "set", path: [key] }, c[key]);
    });
    document.querySelectorAll("[data-edit-variant]").forEach((item) => {
      const name = item.dataset.editVariant;
      editButton(item, { file, op: "set", path: ["variants", name, "says"] }, c.variants.find((v) => v.name === name).says);
    });
    document.querySelectorAll("[data-edit-row]").forEach((item) => {
      const row = item.dataset.editRow.split(":")[1];
      const spec = c.rows.find((r) => r.name === row);
      const form = document.createElement("div");
      form.className = "edit-rows";
      form.innerHTML = spec.buttons.map((b, i) => `<div class="edit-row" data-i="${i}">` +
        (b.feature ? `<i>${esc(P.FEATURE_BUTTONS)}</i>` : `<code>${esc(b.name)}</code>`) +
        `<button class="icon-btn" data-move="-1" aria-label="Move up"${i === 0 ? " disabled" : ""}>Up</button>` +
        `<button class="icon-btn" data-move="1" aria-label="Move down"${i === spec.buttons.length - 1 ? " disabled" : ""}>Down</button>` +
        (b.feature ? "" : choice("style", ["(token)", ...STYLES], b.own ? b.style : "(token)") +
          `<input type="text" value="${esc(b.emoji)}" placeholder="no emoji" aria-label="${esc(b.name)} emoji">` +
          '<button class="icon-btn" data-role="save">Save look</button>') + "</div>").join("");
      form.addEventListener("click", (event) => {
        const target = event.target.closest("button");
        if (!target) return;
        const line = target.closest(".edit-row");
        const index = Number(line.dataset.i);
        if (target.dataset.move) {
          post({ file, op: "move", path: ["rows", row], from: index, to: index + Number(target.dataset.move) });
          return;
        }
        const style = line.querySelector("[data-role=style]").value;
        const emoji = line.querySelector("input").value;
        const button = spec.buttons[index];
        const at = ["rows", row, index];
        (async () => {
          if (style === "(token)") await post({ file, op: "unset", path: [...at, "style"] });
          else await post({ file, op: "set", path: [...at, "style"], value: style });
          if (emoji !== button.emoji) await post({ file, op: "set", path: [...at, "emoji"], value: emoji });
        })();
      });
      item.appendChild(form);
    });
    document.querySelectorAll('[data-edit-rule^="component:"]').forEach((item) => {
      const index = Number(item.dataset.editRule.split(":")[2]);
      editButton(item, { file, op: "set", path: ["rules", index, "says"] }, c.rules[index].says);
    });
    ["do", "dont"].forEach((kind) => {
      document.querySelectorAll(`[data-edit-${kind}]`).forEach((item) => {
        const index = Number(item.getAttribute(`data-edit-${kind}`).split(":")[1]);
        editButton(item, { file, op: "set", path: [kind, index] }, c[kind][index]);
      });
    });
  }

  panel.addEventListener("click", (event) => {
    const target = event.target.closest("[data-edit]");
    if (!target) return;
    if (target.dataset.edit === "close") panel.classList.remove("open");
    if (target.dataset.edit === "reload") location.reload();
  });

  P.onRender((what) => {
    if (what === "page") decoratePage();
    if (what === "tabs" && P.state.tab === "docs") decorateDocs();
  });
  P.render();
})();
