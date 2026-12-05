/* Keiko's flows screen, the Quadro: each command's screens on one board, joined by the paths the golden runs recorded. */
(function () {
  "use strict";
  if (!window.Kit || !window.Kit.data) return;
  const Q = {};

  /* The model: the language, the boards (each command's recorded paths merged into one flow
     graph), the overview of every command, the heights of the drawn screens (measured once,
     shared by every board) and the intro GIF stills. Editing stays in the shell. */
  const RAW = window.KIT_DATA;
  const KD = Kit.data;

  /* ------------------------------------------------------------ language */
  Q.locale = "pt-br";
  Q.t = (key, vars) => {
    const dict = (window.KEIKO_FLOW_I18N || {})[Q.locale] || {};
    let value = key.split(".").reduce((node, part) => (node == null ? undefined : node[part]), dict);
    if (value && typeof value === "object" && vars && "n" in vars) value = vars.n === 1 ? value.one : value.other;
    if (typeof value !== "string") return key;
    return vars ? value.replace(/\{(\w+)\}/g, (m, name) => (name in vars ? String(vars[name]) : m)) : value;
  };
  Q.esc = (text) => String(text ?? "").replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;");
  Q.num = (n) => new Intl.NumberFormat(Q.locale === "en-us" ? "en-US" : "pt-BR").format(n);

  /* ------------------------------------------------------------ screens */
  Q.byId = new Map(KD.screens.map((s) => [s.id, s]));
  const payloadIndex = new Map((RAW.screens || []).map((s) => [s.id, s.payload]));
  const hash = (text) => { let h = 2166136261; for (let i = 0; i < text.length; i += 1) { h ^= text.charCodeAt(i); h = Math.imul(h, 16777619); } return (h >>> 0).toString(36); };
  const payloadOf = (s) => { const raw = payloadIndex.get(s.id); return typeof raw === "number" || typeof raw === "string" ? `p${raw}` : `h${hash(JSON.stringify(s.payload))}`; };
  Q.payloadKey = (s) => `${payloadOf(s)}|${s.locale}|${s.ephemeral ? 1 : 0}`;

  /* Heights of drawn screens by payload, shared by every board and kept while the page lives. */
  Q.heights = new Map();
  Q.commands = () => KD.commands.filter((c) => c.kit);
  Q.commandName = (key) => { const c = Kit.command(key); return c ? c.name[Q.locale] || c.name["pt-br"] : key; };
  Q.channelName = (key) => "#" + String(Q.commandName(key)).toLowerCase().replace(/\s+/g, "-");
  Q.screenName = (s) => (s.name && (s.name[Q.locale] || s.name["pt-br"])) || s.screen;
  Q.pathName = (id) => {
    const named = Q.t(`paths.${id}`);
    if (named !== `paths.${id}`) return named;
    const words = id.replace(/^(setup|manager|member)_/, "").replace(/_/g, " ");
    return words.charAt(0).toUpperCase() + words.slice(1);
  };
  /* The kind of a path, read from its recorded name: setup, the panel, or what a member does. */
  Q.groupName = (g) => (g.other ? Q.t("board.inOther", { g: Q.t(`board.${g.kind}`), l: Q.t(`board.lang.${g.shownIn}`) }) : Q.t(`board.${g.kind}`));
  Q.pathKind = (id) => (id.startsWith("setup") ? "setup" : id.startsWith("member") ? "member" : "panel");

  /* ------------------------------------------------------------ boards */
  const ACTION_KEYS = { done: "done", back: "back", pause: "pause", remove: "remove", add: "add", continue: "configure" };
  function buttonsOf(payload) {
    const out = [];
    const walk = (list) => (list || []).forEach((c) => {
      if (!c) return;
      if (c.type === 2 && c.label) out.push(c);
      if (c.components) walk(c.components);
      if (c.accessory) walk([c.accessory]);
    });
    walk(payload.components);
    return out;
  }

  function actionLabel(label, previous, locale) {
    const raw = String(label || "").split("@")[0].split("#")[0];
    if (!raw || raw === "start_command") return "";
    const words = ((window.KEIKO_FLOW_I18N || {})[locale] || {}).act || {};
    const base = raw.replace(/[=:$].*$/, "");
    if (ACTION_KEYS[base] && previous) {
      const wanted = Kit.copyOf(`buttons.${ACTION_KEYS[base]}.label`, locale);
      const buttons = buttonsOf(previous.payload);
      const hit = buttons.find((b) => b.label === wanted) || (base === "done" || base === "continue" ? buttons.find((b) => b.style === 1) : null);
      if (hit) return hit.label;
      if (wanted) return wanted;
    }
    if (base === "modal_submit") return words.modal_submit || "";
    if (base === "customize") return words.customize || "";
    if (base === "page") return words.page || "";
    if (base === "section") return words.section || "";
    if (base === "remove_items" || raw.includes("$")) return words.items || "";
    if (base === "user" || base === "Amiga") return words.member || "";
    if (/[=:]/.test(raw)) return words.pick || "";
    return "";
  }

  const ORDER = (a, b) => {
    const rank = (p) => (p === "setup_happy" ? 0 : { setup: 1, panel: 2, member: 3 }[Q.pathKind(p)]);
    return rank(a) - rank(b) || (a < b ? -1 : a > b ? 1 : 0);
  };
  Q.ORDER = ORDER;

  /* One command: its recorded paths merged by shared prefix, so the board is the graph.
     Identical screens (the same recorded payload) at the same place become one node. */
  function buildBoard(command, locale) {
    const pt = Kit.pathsOf(command, "pt-br");
    const en = Kit.pathsOf(command, "en-us");
    const ids = [...new Set([...Object.keys(pt), ...Object.keys(en)])].sort(ORDER);
    const groups = [];
    const byKey = {};
    const paths = [];
    const nodes = [];
    let seq = 0;
    ids.forEach((id) => {
      const own = locale === "en-us" ? en[id] : pt[id];
      const list = own || pt[id] || en[id];
      if (!list || !list.length) return;
      const other = list[0].locale !== locale;
      const kind = Q.pathKind(id);
      const gkey = kind + (other ? "Other" : "");
      if (!byKey[gkey]) {
        byKey[gkey] = { key: gkey, kind, other, shownIn: list[0].locale, command, roots: [], rootMap: new Map(), paths: [] };
        groups.push(byKey[gkey]);
      }
      const group = byKey[gkey];
      const path = { id, key: `${command}/${id}`, command, group, nodes: [], screens: list };
      let parent = null;
      list.forEach((s) => {
        const ident = Q.payloadKey(s);
        if (parent && parent.ident === ident) { parent.members.push(s); return; }
        const map = parent ? parent.childMap : group.rootMap;
        let node = map.get(ident);
        if (!node) {
          node = { id: `${command}:n${seq++}`, ident, screen: s, members: [], children: [], childMap: new Map(), parent,
            depth: parent ? parent.depth + 1 : 0, paths: [], group, label: actionLabel(s.label, parent && parent.screen, locale),
            event: (s.event && s.event.kind) || "edit", command };
          map.set(ident, node);
          if (parent) parent.children.push(node); else group.roots.push(node);
          nodes.push(node);
        }
        node.members.push(s);
        if (!node.paths.includes(path)) node.paths.push(path);
        path.nodes.push(node);
        parent = node;
      });
      group.paths.push(path);
      paths.push(path);
    });
    const order = ["setup", "panel", "member", "setupOther", "panelOther", "memberOther"];
    groups.sort((a, b) => order.indexOf(a.key) - order.indexOf(b.key));
    nodes.forEach((n) => { n.paths.sort((a, b) => ORDER(a.id, b.id)); });
    paths.forEach((p) => { p.leaf = p.nodes[p.nodes.length - 1]; });
    return { command, locale, groups, paths, nodes, byId: new Map(nodes.map((n) => [n.id, n])) };
  }

  /* Fresh objects on every mount: the canvas writes positions and elements on the nodes. */
  Q.board = (command, locale) => {
    const b = buildBoard(command, locale);
    b.regions = [{ command, groups: b.groups, paths: b.paths, nodes: b.nodes }];
    b.groups.forEach((g) => { g.region = b.regions[0]; });
    return b;
  };

  /* Every command with screens on one board, each in its own region. */
  Q.overview = (locale) => {
    const regions = Q.commands().map((c) => {
      const b = buildBoard(c.key, locale);
      const region = { command: c.key, groups: b.groups, paths: b.paths, nodes: b.nodes };
      b.groups.forEach((g) => { g.region = region; });
      return region;
    }).filter((r) => r.nodes.length);
    const nodes = regions.flatMap((r) => r.nodes);
    return {
      command: null, locale, regions, groups: regions.flatMap((r) => r.groups), paths: regions.flatMap((r) => r.paths),
      nodes, byId: new Map(nodes.map((n) => [n.id, n])),
    };
  };

  Q.containerOf = (payload) => (payload.components || []).find((c) => c && c.type === 17) || null;

  /* ------------------------------------------------------------ the intro GIFs draw as a still frame */
  const animated = new Set((RAW.animated || []).map((id) => (RAW.images || {})[id]).filter(Boolean));
  const stills = new Map();
  const stillDone = new Map();
  const animList = [...animated];
  Q.isAnimated = (src) => animated.has(src);
  Q.animIndex = (src) => animList.indexOf(src);
  Q.animSrc = (i) => animList[i];
  Q.still = (src) => {
    if (stills.has(src)) return stills.get(src);
    const promise = new Promise((resolve) => {
      const img = new Image();
      img.onload = () => {
        try {
          const c = document.createElement("canvas");
          c.width = img.naturalWidth; c.height = img.naturalHeight;
          c.getContext("2d").drawImage(img, 0, 0);
          resolve(c.toDataURL("image/webp", 0.86));
        } catch (e) { resolve(src); }
      };
      img.onerror = () => resolve(src);
      img.src = src;
    });
    stills.set(src, promise);
    promise.then((still) => stillDone.set(src, still));
    return promise;
  };
  Q.stillNow = (src) => stillDone.get(src) || null;
  Q.warmStills = () => Promise.all([...animated].map((src) => Q.still(src)));

  /* The canvas: artboards are DOM (real Kit renders) inside one transformed world; the dot
     grid, the arrows, the names, the branch tags and the rings are drawn on a canvas under it,
     in screen space, so they stay crisp at any zoom. It holds regions (the overview holds every
     command), pending marks, the step numbers of a highlighted path, colours read from the
     site's tokens, and lazy drawing:
     heights are measured once off screen (a command at a time in the overview), only the
     artboards near the view live in the DOM, and the rest are drawn as blocks. */
  const AW = 596;
  const GAP_X = 168;
  const GAP_Y = 88;
  const LABEL_H = 26;
  const START_H = 24;
  const GROUP_TITLE = 64;
  const EDGE_Y = 34;
  const MIN_Z = 0.02;
  const MAX_Z = 2.5;
  const FAR = 0.06;
  const GUTTER_PX = 200;
  const PITCH_PX = 22;
  const LIVE_MAX = 120;
  /* Solid edits the same message, dashed sends another (also into a channel), dotted opens a form. */
  const DASH = { send: [5, 4], channel_send: [5, 4], modal: [0.5, 4.5] };
  const MEASURE_CHUNK = 16;

  const reduced = () => window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches;

  function bezier(x1, y1, x2, y2) {
    const cx = 3 * x1, bx = 3 * (x2 - x1) - cx, ax = 1 - cx - bx;
    const cy = 3 * y1, by = 3 * (y2 - y1) - cy, ay = 1 - cy - by;
    const sx = (t) => ((ax * t + bx) * t + cx) * t;
    const sy = (t) => ((ay * t + by) * t + cy) * t;
    const dx = (t) => (3 * ax * t + 2 * bx) * t + cx;
    return (x) => {
      let t = x;
      for (let i = 0; i < 6; i += 1) { const d = dx(t); if (Math.abs(d) < 1e-6) break; t -= (sx(t) - x) / d; }
      return sy(Math.min(1, Math.max(0, t)));
    };
  }
  const EASE = bezier(0.22, 1, 0.36, 1);

  class Canvas {
    constructor(stage, board, hooks, opts) {
      this.stage = stage;
      this.board = board;
      this.hooks = hooks || {};
      this.opts = opts || {};
      this.overview = !board.command;
      this.groupGap = 280;
      this.regionGap = 2400;
      this.pitch = 0;
      this.gutter = 0;
      this.cam = { x: 0, y: 0, z: 0.5 };
      this.selected = null;
      this.hover = null;
      this.focusPath = null;
      this.flight = null;
      this.space = false;
      this.pointers = new Map();
      this.tags = [];
      this.titles = [];
      this.live = new Set();
      this.lane = Promise.resolve();
      this.stage.innerHTML = "";
      this.bg = document.createElement("canvas");
      this.bg.className = "kf-bg";
      this.bg.setAttribute("aria-hidden", "true");
      this.world = document.createElement("div");
      this.world.className = "kf-world";
      this.measurer = document.createElement("div");
      this.measurer.className = "kf-measure";
      this.measurer.setAttribute("aria-hidden", "true");
      this.stage.append(this.bg, this.world, this.measurer);
      this.size = { w: stage.clientWidth || 800, h: stage.clientHeight || 600 };
      this.readColours();
      this.bind();
    }

    /* ---------------------------------------------------------------- building */
    /* A board measures every screen before it shows; the overview measures the command it opens on,
       shows, and measures the others in the background, one command at a time. */
    async build(onProgress, first) {
      const b = this.board;
      const lead = this.overview ? (first || b.regions[0]) : null;
      await this.queueMeasure(lead ? lead.nodes : b.nodes, onProgress);
      if (this.dead) return;
      this.estimate();
      this.layout();
      this.world.classList.add("kf-ready");
      if (this.overview) this.measureRest();
    }

    htmlOf(node) {
      const s = this.shown(node);
      const live = this.selected === node;
      return Kit.html(s, { locale: s.locale, width: 580 }).replace(/src="([^"]+)"/g, (m, src) => {
        if (!Q.isAnimated(src)) return m;
        const still = Q.stillNow(src);
        return `data-anim="${Q.animIndex(src)}" src="${live || !still ? src : still}"`;
      });
    }

    shown(node) { return node.members.find((s) => node.pendingIds && node.pendingIds.has(s.id)) || node.screen; }
    heightKey(node) { return node.pendingIds && node.pendingIds.size ? null : node.ident; }

    /* One lane, so the background pass and a command asked for now never measure at the same time. */
    queueMeasure(nodes, onProgress) {
      const run = this.lane.then(() => this.measureNodes(nodes, onProgress));
      this.lane = run.catch(() => {});
      return run;
    }

    async measureNodes(nodes, onProgress) {
      await (document.fonts && document.fonts.ready);
      const todo = [];
      const seen = new Set();
      nodes.forEach((n) => {
        const key = this.heightKey(n);
        if (key && Q.heights.has(key)) { n.h = Q.heights.get(key); n.measured = true; return; }
        const k = key || n.id;
        if (!seen.has(k)) { seen.add(k); todo.push(n); }
      });
      for (let i = 0; i < todo.length; i += MEASURE_CHUNK) {
        if (this.dead) return;
        const chunk = todo.slice(i, i + MEASURE_CHUNK);
        this.measurer.innerHTML = chunk.map((n) => `<div class="kf-frame"><div class="kf-render">${this.htmlOf(n)}</div></div>`).join("");
        const imgs = [...this.measurer.querySelectorAll("img:not(.emoji)")];
        if (imgs.length) await Promise.race([Promise.all(imgs.map((img) => (img.decode ? img.decode().catch(() => {}) : null))), new Promise((r) => setTimeout(r, 400))]);
        const frames = [...this.measurer.children];
        chunk.forEach((n, j) => {
          const h = frames[j] ? frames[j].offsetHeight : 0;
          n.h = h || 200;
          n.measured = true;
          const key = this.heightKey(n);
          if (key) Q.heights.set(key, n.h);
        });
        this.measurer.innerHTML = "";
        if (onProgress) onProgress(Math.min(1, (i + MEASURE_CHUNK) / todo.length));
        await new Promise((r) => requestAnimationFrame(r));
      }
      nodes.forEach((n) => {
        if (n.measured) return;
        const key = this.heightKey(n);
        if (key && Q.heights.has(key)) { n.h = Q.heights.get(key); n.measured = true; }
      });
      if (onProgress) onProgress(1);
    }

    /* A command not measured yet takes the typical height of its kind of screen. */
    estimate() {
      const by = new Map();
      const all = [];
      this.board.nodes.forEach((n) => {
        if (!n.measured) return;
        all.push(n.h);
        const c = n.screen.component || "";
        if (!by.has(c)) by.set(c, []);
        by.get(c).push(n.h);
      });
      const mid = (list) => { const s = [...list].sort((a, b) => a - b); return s[Math.floor(s.length / 2)]; };
      const any = all.length ? mid(all) : 480;
      this.board.nodes.forEach((n) => { if (!n.measured) n.h = by.has(n.screen.component || "") ? mid(by.get(n.screen.component || "")) : any; });
    }

    async measureRest() {
      for (;;) {
        if (this.dead) return;
        const left = this.board.regions.filter((r) => !r.measured && !r.nodes.every((n) => n.measured));
        this.board.regions.forEach((r) => { if (!r.measured && r.nodes.every((n) => n.measured)) r.measured = true; });
        if (!left.length) { if (this.hooks.measured) this.hooks.measured(); return; }
        const mid = this.screenToWorld(0, this.view().h / 2).y;
        left.sort((a, b) => Math.abs(a.y + a.h / 2 - mid) - Math.abs(b.y + b.h / 2 - mid));
        await this.ensure(left[0]);
        await new Promise((r) => setTimeout(r, 30));
      }
    }

    /* Measure one command of the overview now (the pane or a click asked for it). */
    async ensure(region) {
      if (!region || region.measured || region.nodes.every((n) => n.measured)) { if (region) region.measured = true; return; }
      await this.queueMeasure(region.nodes);
      if (this.dead) return;
      region.measured = true;
      this.relayout();
    }

    /* Lay out again and keep what is in the middle of the view where it was. */
    relayout() {
      const anchor = this.anchor();
      const before = anchor ? { x: anchor.x, y: anchor.y } : null;
      this.layout();
      if (!anchor) return;
      const dx = (anchor.x - before.x) * this.cam.z, dy = (anchor.y - before.y) * this.cam.z;
      if (!dx && !dy) return;
      this.cam = { ...this.cam, x: this.cam.x - dx, y: this.cam.y - dy };
      if (this.flightTo) this.flightTo = { ...this.flightTo, x: this.flightTo.x - dx, y: this.flightTo.y - dy };
      this.apply();
    }
    relayoutSoon() { clearTimeout(this.relayoutTimer); this.relayoutTimer = setTimeout(() => { if (!this.dead) this.relayout(); }, 120); }
    anchor() {
      if (!this.bounds) return null;
      const v = this.view();
      const c = this.screenToWorld(v.w / 2, v.h / 2);
      if (this.selected) {
        const n = this.selected;
        if (n.x < c.x + v.w / this.cam.z && n.x + AW > c.x - v.w / this.cam.z) return n;
      }
      let best = null, d = Infinity;
      this.board.nodes.forEach((n) => {
        const dd = Math.abs(n.x + AW / 2 - c.x) + Math.abs(n.y + n.h / 2 - c.y);
        if (dd < d) { d = dd; best = n; }
      });
      return best;
    }

    /* ---------------------------------------------------------------- the artboards that live in the DOM */
    paintInto(node) {
      node.el.querySelector(".kf-render").innerHTML = this.htmlOf(node);
    }

    createEl(node) {
      const el = document.createElement("div");
      el.className = "kf-ab";
      el.dataset.kfNode = node.id;
      el.innerHTML = '<div class="kf-frame"><div class="kf-render"></div></div>';
      el.style.left = `${node.x}px`;
      el.style.top = `${node.y}px`;
      el.style.containIntrinsicSize = `${AW}px ${node.h}px`;
      if (this.selected === node) el.classList.add("is-sel");
      if (this.onPath && this.onPath.has(node)) el.classList.add("is-on");
      node.el = el;
      this.paintInto(node);
      this.world.appendChild(el);
      this.live.add(node);
    }

    dropEl(node) {
      if (!node.el) return;
      node.el.remove();
      node.el = null;
      this.live.delete(node);
    }

    /* Paint the artboards near the view, a few per frame (fewer while the camera moves), check
       their heights, and let go of the ones far away once too many are alive. */
    sync() {
      if (!this.bounds || this.dead) return;
      if (this.far) return;
      const v = this.view();
      const z = this.cam.z;
      const a = this.screenToWorld(-v.w * 0.5, -v.h * 0.5);
      const b = this.screenToWorld(v.w * 1.5, v.h * 1.5);
      const near = (n) => n.x + AW > a.x && n.x < b.x && n.y + n.h > a.y && n.y < b.y;
      const cx = (a.x + b.x) / 2, cy = (a.y + b.y) / 2;
      const want = this.board.nodes.filter((n) => !n.el && near(n));
      if (want.length) {
        want.sort((m, n) => Math.hypot(m.x - cx, m.y - cy) - Math.hypot(n.x - cx, n.y - cy));
        const budget = this.flight || this.world.classList.contains("kf-moving") ? 3 : 12;
        const made = want.slice(0, budget);
        made.forEach((n) => this.createEl(n));
        made.forEach((n) => { n.el.style.contentVisibility = "visible"; });
        let moved = false;
        made.forEach((n) => {
          const h = n.el.firstElementChild.offsetHeight;
          n.el.style.contentVisibility = "";
          if (h && Math.abs(h - n.h) > 2) {
            n.h = h;
            const key = this.heightKey(n);
            if (key) Q.heights.set(key, h);
            n.el.style.containIntrinsicSize = `${AW}px ${h}px`;
            moved = true;
          }
        });
        if (moved) this.relayoutSoon();
        if (want.length > made.length) this.schedule();
      }
      if (this.live.size > LIVE_MAX) {
        const keepA = this.screenToWorld(-v.w, -v.h), keepB = this.screenToWorld(v.w * 2, v.h * 2);
        const far = [...this.live].filter((n) => n !== this.selected && !(n.x + AW > keepA.x && n.x < keepB.x && n.y + n.h > keepA.y && n.y < keepB.y));
        far.sort((m, n) => Math.hypot(n.x - cx, n.y - cy) - Math.hypot(m.x - cx, m.y - cy));
        far.slice(0, this.live.size - Math.floor(LIVE_MAX * 0.8)).forEach((n) => this.dropEl(n));
      }
      if (z !== this.syncZ) this.syncZ = z;
    }

    /* The intro GIFs play on the selected screen only; the rest show a still frame. */
    animate(node, live) {
      if (!node.el) return;
      node.el.querySelectorAll("img[data-anim]").forEach((img) => {
        const src = Q.animSrc(Number(img.dataset.anim));
        const next = live ? src : Q.stillNow(src) || src;
        if (img.getAttribute("src") !== next) img.setAttribute("src", next);
      });
    }
    stillsReady() { this.live.forEach((n) => this.animate(n, n === this.selected)); }

    layoutRegion(region) {
      let cursor = 0;
      region.groups.forEach((group) => {
        group.top = cursor;
        cursor += GROUP_TITLE;
        let next = -1;
        const rows = [];
        const dfs = (node, row) => {
          node.row = row;
          (rows[row] = rows[row] || []).push(node);
          node.children.forEach((c, i) => { if (i === 0) dfs(c, row); else { next += 1; dfs(c, next); } });
        };
        group.roots.forEach((root) => { next += 1; dfs(root, next); });
        group.rows = rows.length;
        group.firstTop = cursor + START_H + LABEL_H;
        rows.forEach((list) => {
          const h = Math.max(...list.map((n) => n.h));
          const top = cursor + START_H + LABEL_H;
          list.forEach((n) => { n.x = n.depth * (AW + GAP_X); n.y = top; });
          cursor = top + Math.max(h + GAP_Y, this.pitch - START_H - LABEL_H);
        });
        group.bottom = cursor - GAP_Y;
        cursor += this.groupGap - GAP_Y;
      });
      region.w = Math.max(...region.nodes.map((n) => n.x + AW));
      region.h = Math.max(...region.nodes.map((n) => n.y + n.h));
    }

    /* Regions stack in one column. Spacing is set in screen pixels at the zoom that fits the widest
       region across the view: each row is tall enough for its branch name, and each region keeps a
       gutter on its left where those names sit when the board is far. */
    placeRegions() {
      const regions = this.board.regions;
      const v = this.view();
      this.pitch = 0; this.gutter = 0; this.groupGap = 280;
      regions.forEach((r) => this.layoutRegion(r));
      const widest = Math.max(...regions.map((r) => r.w));
      const z = Math.max(0.005, (v.w - 64 - GUTTER_PX) / widest);
      this.widthZoom = z;
      this.pitch = PITCH_PX / z;
      this.groupGap = Math.max(280, 64 / z);
      this.regionGap = Math.max(2400, 120 / z);
      this.gutter = Math.round(GUTTER_PX / z);
      let y = 0;
      regions.forEach((r) => {
        this.layoutRegion(r);
        r.gx = 0;
        r.x = this.gutter;
        r.y = y;
        y += r.h + this.regionGap;
        r.nodes.forEach((n) => { n.x += r.x; n.y += r.y; n.region = r; });
        r.groups.forEach((g) => { g.x = r.x; g.top += r.y; g.firstTop += r.y; g.bottom += r.y; });
      });
    }

    layout() {
      const b = this.board;
      this.placeRegions();
      b.nodes.forEach((n) => { if (n.el) { n.el.style.left = `${n.x}px`; n.el.style.top = `${n.y}px`; } });
      b.paths.forEach((p) => { p.start = p.nodes.find((n) => n.row === p.leaf.row) || p.nodes[0]; });
      const starts = new Map();
      b.paths.forEach((p) => { const list = starts.get(p.start) || []; list.push(p); starts.set(p.start, list); });
      this.starts = starts;
      const heads = [...starts.keys()];
      heads.forEach((n) => {
        const after = heads.filter((m) => m !== n && m.group === n.group && m.row === n.row && m.x > n.x).sort((a, c) => a.x - c.x)[0];
        n.nextStart = after || null;
      });
      const xs = b.nodes.map((n) => n.x + AW);
      const ys = b.nodes.map((n) => n.y + n.h);
      const left = Math.min(...b.regions.map((r) => r.gx));
      this.bounds = { x: left, y: -24, w: Math.max(...xs) - left + 40, h: Math.max(...ys) + 64 };
      if (this.hooks.laidOut) this.hooks.laidOut();
      this.schedule();
    }

    /* Repaint the artboards whose screens changed (an undo in the shell, a pending change). */
    async rerender(ids) {
      const nodes = this.board.nodes.filter((n) => n.members.some((s) => ids.has(s.id)));
      if (!nodes.length) return [];
      nodes.forEach((n) => { n.measured = false; if (n.el) this.paintInto(n); });
      await this.queueMeasure(nodes);
      if (this.dead) return nodes;
      nodes.forEach((n) => { if (n.el) n.el.style.containIntrinsicSize = `${AW}px ${n.h}px`; });
      this.relayout();
      return nodes;
    }

    destroy() {
      this.dead = true;
      cancelAnimationFrame(this.raf);
      cancelAnimationFrame(this.flight);
      clearTimeout(this.relayoutTimer);
      window.removeEventListener("keydown", this.onKeyDown);
      window.removeEventListener("keyup", this.onKeyUp);
      if (this.ro) this.ro.disconnect();
    }

    /* ---------------------------------------------------------------- camera */
    apply() {
      const { x, y, z } = this.cam;
      this.world.style.transform = `translate3d(${x}px, ${y}px, 0) scale(${z})`;
      const far = z < FAR;
      if (far !== this.far) { this.far = far; this.world.classList.toggle("kf-far", far); }
      this.schedule();
      if (this.hooks.camera) this.hooks.camera(this.cam);
    }

    moving() {
      this.world.classList.add("kf-moving");
      clearTimeout(this.still);
      this.still = setTimeout(() => this.world.classList.remove("kf-moving"), 180);
    }

    zoomAt(sx, sy, factor) {
      const { x, y, z } = this.cam;
      const nz = Math.min(MAX_Z, Math.max(MIN_Z, z * factor));
      const wx = (sx - x) / z, wy = (sy - y) / z;
      this.cam = { x: sx - wx * nz, y: sy - wy * nz, z: nz };
      this.moving();
      this.apply();
    }

    panBy(dx, dy) {
      this.cam = { ...this.cam, x: this.cam.x + dx, y: this.cam.y + dy };
      this.moving();
      this.apply();
    }

    zoomStep(dir) {
      const steps = [0.03, 0.05, 0.1, 0.15, 0.25, 0.33, 0.5, 0.67, 0.8, 1, 1.25, 1.5, 2];
      const z = this.cam.z;
      const target = dir > 0 ? steps.find((s) => s > z + 0.001) || MAX_Z : [...steps].reverse().find((s) => s < z - 0.001) || MIN_Z;
      const cx = this.size.w / 2, cy = this.size.h / 2;
      const wx = (cx - this.cam.x) / z, wy = (cy - this.cam.y) / z;
      this.fly({ x: cx - wx * target, y: cy - wy * target, z: target });
    }

    /* The visible part of the stage: the HUD covers its bottom. */
    view() {
      const bottom = this.opts.reserve ? this.opts.reserve() : 0;
      return { w: this.size.w, h: Math.max(120, this.size.h - bottom) };
    }

    rectCam(rect, opts) {
      const o = opts || {};
      const v = this.view();
      const pad = o.pad == null ? 56 : o.pad;
      const top = o.topPad == null ? pad : o.topPad;
      const left = o.leftPad == null ? pad : Math.min(o.leftPad, v.w * 0.3);
      const w = Math.max(40, v.w - left - pad), h = Math.max(40, v.h - top - pad);
      let z = Math.min(w / rect.w, h / rect.h);
      z = Math.min(o.max || 1, Math.max(MIN_Z, z));
      const x = left + w / 2 - (rect.x + rect.w / 2) * z;
      const y = o.align === "top" ? top - rect.y * z : top + h / 2 - (rect.y + rect.h / 2) * z;
      return { x, y, z };
    }

    fly(target, ms) {
      cancelAnimationFrame(this.flight);
      if (reduced()) { this.flight = 0; this.flightTo = null; this.cam = target; this.apply(); return; }
      const from = { ...this.cam };
      this.flightTo = { ...target };
      const span = ms || 340;
      const t0 = performance.now();
      this.world.classList.add("kf-moving");
      const lz0 = Math.log(from.z), lz1 = Math.log(target.z);
      const cx = this.size.w / 2, cy = this.size.h / 2;
      const w0 = { x: (cx - from.x) / from.z, y: (cy - from.y) / from.z };
      const step = (now) => {
        const k = Math.min(1, (now - t0) / span);
        const e = EASE(k);
        const to = this.flightTo || target;
        const z = Math.exp(lz0 + (lz1 - lz0) * e);
        const w1n = { x: (cx - to.x) / to.z, y: (cy - to.y) / to.z };
        const wx = w0.x + (w1n.x - w0.x) * e, wy = w0.y + (w1n.y - w0.y) * e;
        this.cam = { x: cx - wx * z, y: cy - wy * z, z };
        this.apply();
        if (k < 1) this.flight = requestAnimationFrame(step);
        else { this.flight = 0; this.flightTo = null; this.cam = to; this.apply(); this.moving(); }
      };
      this.flight = requestAnimationFrame(step);
    }

    go(target, instant) { if (instant) { cancelAnimationFrame(this.flight); this.flight = 0; this.flightTo = null; this.cam = target; this.apply(); } else this.fly(target); }

    /* Room above a rect for the names and tags drawn over the first row, in screen pixels. */
    headroom() { return this.overview ? 112 : 64; }

    fitAll(instant) {
      this.go(this.rectCam(this.bounds, { pad: 32, topPad: this.headroom() }), instant);
    }
    fitNode(node, instant, max) {
      this.go(this.rectCam({ x: node.x, y: node.y - LABEL_H, w: AW, h: node.h + LABEL_H }, { pad: 48, max: max || 1 }), instant);
    }
    rectOf(nodes) {
      const xs = nodes.map((n) => n.x), ys = nodes.map((n) => n.y);
      const x2 = nodes.map((n) => n.x + AW), y2 = nodes.map((n) => n.y + n.h);
      return { x: Math.min(...xs), y: Math.min(...ys), w: Math.max(...x2) - Math.min(...xs), h: Math.max(...y2) - Math.min(...ys) };
    }
    /* Reading size: the screen whole when it fits, never smaller than its text can be read, centred
       so the arrows and the screens beside it stay in view. */
    readNode(node, instant) {
      const v = this.view();
      const narrow = v.w < 600;
      const side = narrow ? 8 : 64;
      const top = narrow ? 48 : 64;
      const zw = (v.w - 2 * side) / AW;
      const zh = (v.h - top - 24) / (node.h + LABEL_H);
      const z = Math.max(MIN_Z, Math.min(narrow ? zw : 0.8, zw, Math.max(zh, 0.62)));
      const x = v.w / 2 - (node.x + AW / 2) * z;
      const room = v.h - top - 24;
      const tall = (node.h + LABEL_H) * z;
      const y = tall <= room ? top + (room - tall) / 2 - (node.y - LABEL_H) * z : top - (node.y - LABEL_H) * z;
      this.go({ x, y, z }, instant);
    }
    fitPath(path, instant) {
      this.go(this.rectCam(this.rectOf(path.nodes), { pad: 40, topPad: 80, leftPad: 176, max: 0.8, align: "top" }), instant);
    }
    fitRegion(region, instant) {
      this.go(this.rectCam(this.rectOf(region.nodes), { pad: 32, topPad: 96, max: 0.8 }), instant);
    }
    /* The overview opens across the width of the widest command, at the top; it scrolls down. */
    overviewHome(instant) {
      const v = this.view();
      const z = Math.min(0.8, this.widthZoom);
      const first = this.board.regions[0];
      this.go({ x: 32 - this.bounds.x * z, y: this.headroom() - first.groups[0].top * z, z }, instant);
    }
    regionTop(region, instant) {
      const z = Math.max(this.cam.z, Math.min(0.8, this.widthZoom));
      this.go({ x: 32 - this.bounds.x * z, y: this.headroom() - region.groups[0].top * z, z }, instant);
    }

    /* A command opens on its first screens at a readable size. */
    home(instant) {
      const b = this.board;
      const main = b.paths[0];
      if (!main) return;
      const first = main.nodes.slice(0, 3);
      const h = Math.max(...first.map((n) => n.h));
      const v = this.view();
      const usable = v.h - 112;
      const wide = (v.w - 96) / (1.6 * (AW + GAP_X));
      const z = Math.min(0.9, Math.max(0.24, Math.min(wide, usable / (h + LABEL_H + START_H))));
      this.go({ x: 40 - first[0].x * z, y: 72 - (first[0].y - LABEL_H - START_H) * z, z }, instant);
    }
    reveal(node) {
      const { x, y, z } = this.cam;
      const v = this.view();
      const sx = node.x * z + x, sy = node.y * z + y, sw = AW * z, sh = node.h * z;
      const m = 40;
      if (sx >= m && sy >= m && sx + sw <= v.w - m && sy + Math.min(sh, v.h * 0.6) <= v.h - m) return;
      if (sw > v.w - 2 * m || z < 0.25) { this.fitNode(node, false, Math.max(z, 0.5)); return; }
      const tx = sx < m ? x + (m - sx) : sx + sw > v.w - m ? x - (sx + sw - (v.w - m)) : x;
      const ty = sy < m ? y + (m - sy) : sy + Math.min(sh, v.h * 0.6) > v.h - m ? y - (sy + Math.min(sh, v.h * 0.6) - (v.h - m)) : y;
      this.fly({ x: tx, y: ty, z });
    }

    screenToWorld(sx, sy) { return { x: (sx - this.cam.x) / this.cam.z, y: (sy - this.cam.y) / this.cam.z }; }
    nodeOf(el) {
      const ab = el && el.closest && el.closest(".kf-ab");
      return ab ? this.board.byId.get(ab.dataset.kfNode) : null;
    }
    pathByKey(key) { return key ? this.board.paths.find((p) => p.key === key) || null : null; }

    /* ---------------------------------------------------------------- selection */
    select(node, opts) {
      const o = opts || {};
      const prev = this.selected;
      if (prev === node) { if (o.reveal && node) this.reveal(node); return; }
      this.selected = node;
      if (prev && prev.el) { prev.el.classList.remove("is-sel"); this.animate(prev, false); }
      if (node) {
        if (node.el) { node.el.classList.add("is-sel"); this.animate(node, true); }
        if (o.reveal) this.reveal(node);
      }
      this.schedule();
      if (this.hooks.select) this.hooks.select(node);
    }

    neighbour(dir) {
      const n = this.selected;
      if (!n) return null;
      if (dir === "next") {
        if (!n.children.length) return null;
        const p = this.pathByKey(this.focusPath);
        const at = p ? p.nodes.indexOf(n) : -1;
        if (p && at >= 0 && p.nodes[at + 1]) return p.nodes[at + 1];
        return n.children[0];
      }
      if (dir === "prev") return n.parent;
      const rows = this.board.nodes.filter((m) => (dir === "down" ? m.y > n.y + 1 : m.y < n.y - 1));
      if (!rows.length) return null;
      const yTarget = dir === "down" ? Math.min(...rows.map((m) => m.y)) : Math.max(...rows.map((m) => m.y));
      const row = rows.filter((m) => m.y === yTarget);
      return row.sort((a, b) => Math.abs(a.x - n.x) - Math.abs(b.x - n.x))[0];
    }

    setFocusPath(key) {
      this.focusPath = key;
      const p = this.pathByKey(key);
      const on = new Set(p ? p.nodes : []);
      this.onPath = on;
      this.world.classList.toggle("kf-dim", Boolean(p));
      this.live.forEach((n) => n.el.classList.toggle("is-on", on.has(n)));
      this.schedule();
    }

    /* ---------------------------------------------------------------- drawing */
    readColours() {
      const css = getComputedStyle(this.opts.tokens || this.stage);
      const v = (name) => css.getPropertyValue(name).trim();
      this.colours = {
        dot: v("--kf-dot"), edge: v("--kf-edge"), label: v("--kf-t3"), strong: v("--kf-t1"), accent: v("--kf-accent"),
        hover: v("--kf-ring"), group: v("--kf-t2"), frame: "#2e2e33", far: v("--kf-far"), mini: v("--kf-mini"),
        canvas: v("--kf-canvas"),
      };
      this.font = getComputedStyle(this.stage).fontFamily || "system-ui";
    }

    schedule() {
      if (this.raf || this.dead) return;
      this.raf = requestAnimationFrame(() => { this.raf = 0; this.sync(); this.draw(); });
    }

    fitText(ctx, text, room) {
      let out = text;
      if (ctx.measureText(out).width <= room) return out;
      while (out.length > 1 && ctx.measureText(`${out}…`).width > room) out = out.slice(0, -1);
      return `${out}…`;
    }

    draw() {
      if (!this.bounds) return;
      const ctx = this.bg.getContext("2d");
      const dpr = window.devicePixelRatio || 1;
      const { w, h } = this.size;
      if (this.bg.width !== Math.round(w * dpr) || this.bg.height !== Math.round(h * dpr)) {
        this.bg.width = Math.round(w * dpr); this.bg.height = Math.round(h * dpr);
        this.bg.style.width = `${w}px`; this.bg.style.height = `${h}px`;
      }
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
      ctx.clearRect(0, 0, w, h);
      const { x: cx, y: cy, z } = this.cam;
      const C = this.colours;
      const sx = (wx) => wx * z + cx;
      const sy = (wy) => wy * z + cy;
      const F = this.font;

      let step = 24 * z;
      while (step < 16) step *= 4;
      ctx.fillStyle = C.dot;
      const ox = ((cx % step) + step) % step, oy = ((cy % step) + step) % step;
      const d = step > 40 ? 1.5 : 1;
      for (let gx = ox; gx < w; gx += step) for (let gy = oy; gy < h; gy += step) ctx.fillRect(gx - d / 2, gy - d / 2, d, d);

      const focus = this.pathByKey(this.focusPath);
      const onEdge = new Set();
      if (focus) focus.nodes.forEach((n, i) => { if (i) onEdge.add(`${focus.nodes[i - 1].id}>${n.id}`); });
      const stepOf = new Map();
      if (focus) focus.nodes.forEach((n, i) => { if (!stepOf.has(n)) stepOf.set(n, i + 1); });

      ctx.textBaseline = "alphabetic";
      const compact = (START_H + LABEL_H + GAP_Y) * z < 48;
      const tagLift = compact ? 8 : LABEL_H * Math.max(1, z) + 10;
      const showTags = !this.overview || z >= 0.02;

      this.titles = [];
      if (this.overview) {
        this.board.regions.forEach((r) => {
          const first = r.groups[0];
          if (!first) return;
          const tx = sx(r.gx), ty = sy(first.firstTop) - tagLift - (this.groupGap * z >= 40 ? 36 : 12) - 24;
          if (ty < -40 || ty > h + 40) return;
          ctx.font = `500 16px ${F}`;
          ctx.fillStyle = C.strong;
          const name = Q.channelName(r.command);
          ctx.fillText(name, tx, ty);
          const nw = ctx.measureText(name).width;
          ctx.font = `400 12px ${F}`;
          ctx.fillStyle = C.label;
          const screens = r.nodes.length;
          ctx.fillText(Q.t("board.stats", { n: r.paths.length, s: Q.num(screens) }), tx + nw + 12, ty);
          this.titles.push({ region: r, x: tx - 4, y: ty - 20, w: nw + 8, h: 28 });
        });
      }
      this.board.groups.forEach((g) => {
        if (this.groupGap * z < 40) return;
        const tx = sx(g.x || 0), ty = sy(g.firstTop) - tagLift - 28;
        if (ty < -40 || ty > h + 40) return;
        ctx.fillStyle = C.group;
        ctx.font = `500 14px ${F}`;
        ctx.fillText(Q.groupName(g), tx, ty);
      });
      ctx.font = `400 12px ${F}`;

      const vis = (n) => sx(n.x + AW) > -200 && sx(n.x) < w + 200 && sy(n.y + n.h) > -200 && sy(n.y) < h + 200;
      const head = 7;
      const litEdges = [];
      this.litSegs = [];
      if (focus) focus.nodes.forEach((n, i) => {
        const p = i ? focus.nodes[i - 1] : null;
        if (!p || Math.abs(p.y - n.y) < 1) return;
        this.litSegs.push({ x: sx(p.x + AW + GAP_X * 0.36), y0: Math.min(sy(p.y + EDGE_Y), sy(n.y + EDGE_Y)), y1: Math.max(sy(p.y + EDGE_Y), sy(n.y + EDGE_Y)) });
      });
      const edge = (n) => {
        const p = n.parent;
        if (!p) return;
        if (!vis(n) && !vis(p)) return;
        const lit = onEdge.has(`${p.id}>${n.id}`);
        if (lit && !this.litPass) { litEdges.push(n); return; }
        const faded = focus && !lit;
        ctx.globalAlpha = faded ? 0.28 : 1;
        ctx.strokeStyle = lit ? C.accent : C.edge;
        ctx.lineWidth = lit ? 2 : 1.25;
        ctx.setLineDash(DASH[n.event] || []);
        ctx.lineCap = n.event === "modal" ? "round" : "butt";
        const x0 = sx(p.x + AW), y0 = sy(p.y + EDGE_Y), x1 = sx(n.x) - 2, y1 = sy(n.y + EDGE_Y);
        ctx.beginPath();
        let lx0 = x0;
        if (Math.abs(y1 - y0) < 0.5) { ctx.moveTo(x0, y0); ctx.lineTo(x1, y1); }
        else {
          const tx = sx(p.x + AW + GAP_X * 0.36);
          const r = Math.min(12, Math.abs(y1 - y0) / 2, Math.max(0, (x1 - tx) / 2));
          ctx.moveTo(x0, y0); ctx.lineTo(tx - r, y0);
          ctx.quadraticCurveTo(tx, y0, tx, y0 + Math.sign(y1 - y0) * r);
          ctx.lineTo(tx, y1 - Math.sign(y1 - y0) * r);
          ctx.quadraticCurveTo(tx, y1, tx + r, y1);
          ctx.lineTo(x1, y1);
          lx0 = tx;
        }
        ctx.stroke();
        ctx.setLineDash([]);
        ctx.lineCap = "butt";
        if (GAP_X * z >= 10) {
          ctx.fillStyle = lit ? C.accent : C.edge;
          ctx.beginPath();
          ctx.moveTo(x1 + 1, y1); ctx.lineTo(x1 - head, y1 - head * 0.6); ctx.lineTo(x1 - head, y1 + head * 0.6); ctx.closePath();
          ctx.fill();
        }
        if (n.label && z >= 0.42) {
          const room = x1 - lx0 - 12;
          const text = ctx.measureText(n.label).width > room ? "" : n.label;
          if (text) {
            ctx.fillStyle = lit ? C.strong : C.label;
            ctx.fillText(text, lx0 + (x1 - lx0 - ctx.measureText(text).width) / 2, y1 - 7);
          }
        }
        ctx.globalAlpha = 1;
      };
      this.litPass = false;
      this.board.nodes.forEach(edge);

      this.tags = [];
      this.labels = [];
      this.gutterRects = [];
      const dim = Boolean(focus);
      this.board.nodes.forEach((n) => {
        if (!vis(n)) return;
        const fx = sx(n.x), fy = sy(n.y), fw = AW * z, fh = n.h * z;
        const on = !dim || stepOf.has(n);
        if (this.far || !n.el) {
          ctx.fillStyle = C.frame;
          ctx.fillRect(fx, fy, fw, fh);
          const accent = (Q.containerOf(this.shown(n).payload) || {}).accent_color;
          if (accent != null) {
            ctx.fillStyle = `#${Number(accent).toString(16).padStart(6, "0")}`;
            ctx.fillRect(fx + 56 * z, fy + 26 * z, Math.max(1, 4 * z), Math.max(2, (n.h - 60) * z));
          }
          if (!on) { ctx.fillStyle = C.far; ctx.fillRect(fx, fy, fw, fh); }
        }
        const starts = this.starts && this.starts.get(n);
        const same = starts && fw >= 60 && (compact || (starts.length === 1 && Q.pathName(starts[0].id).toLowerCase() === Q.screenName(n.screen).toLowerCase()));
        if (fw >= 44 && !same && !compact) {
          const sel = this.selected === n;
          ctx.font = `${sel ? 500 : 400} 12px ${F}`;
          ctx.globalAlpha = on ? 1 : 0.5;
          ctx.fillStyle = sel || (dim && on) ? C.strong : C.label;
          const num = dim && on ? `${stepOf.get(n)} · ` : "";
          const name = this.fitText(ctx, num + Q.screenName(n.screen), n.pending ? fw * 0.55 : fw);
          ctx.fillText(name, fx, fy - 8);
          ctx.globalAlpha = 1;
          this.labels.push({ node: n, x: fx, y: fy - 22, w: Math.min(fw, ctx.measureText(name).width), h: 18 });
        }
        if (starts && compact && showTags) this.gutterTag(ctx, n, starts, sx, sy);
        if (dim && on && compact && fw >= 14) {
          const num = String(stepOf.get(n));
          ctx.font = `500 12px ${F}`;
          ctx.fillStyle = C.strong;
          ctx.fillText(num, fx + fw / 2 - ctx.measureText(num).width / 2, fy - (n.pending ? 12 : 6));
          ctx.font = `400 12px ${F}`;
        }
        if (starts && !compact && fw >= 60 && showTags) {
          let tx = fx;
          const ty = same ? fy - 8 : fy - tagLift;
          ctx.font = `500 12px ${F}`;
          starts.forEach((p) => {
            const lit = this.focusPath === p.key;
            const limit = compact ? Math.min(420, n.nextStart ? (n.nextStart.x - n.x) * z - 16 : 420) : fw + 40;
            const room = limit - (tx - fx) - 14;
            if (room < 24) return;
            const label = this.fitText(ctx, Q.pathName(p.id), room);
            const tw = ctx.measureText(label).width;
            ctx.globalAlpha = !dim || lit ? 1 : 0.5;
            ctx.fillStyle = lit ? C.accent : C.group;
            ctx.beginPath();
            ctx.moveTo(tx, ty - 9); ctx.lineTo(tx + 7, ty - 4.5); ctx.lineTo(tx, ty); ctx.closePath(); ctx.fill();
            ctx.fillStyle = lit ? C.strong : C.group;
            ctx.fillText(label, tx + 12, ty);
            ctx.globalAlpha = 1;
            this.tags.push({ path: p, x: tx - 4, y: ty - 14, w: tw + 20, h: 20 });
            tx += tw + 32;
          });
          ctx.font = `400 12px ${F}`;
        }
        if (n.pending) {
          ctx.strokeStyle = C.strong; ctx.lineWidth = 1.5; ctx.setLineDash([4, 3]);
          ctx.strokeRect(fx - 7, fy - 7, fw + 14, fh + 14); ctx.setLineDash([]);
          if (fw >= 160 && !compact) {
            ctx.font = `500 12px ${F}`;
            ctx.fillStyle = C.strong;
            const text = Q.t("canvas.pending", { n: n.pending });
            const tw = ctx.measureText(text).width;
            const px = fx + fw - tw;
            ctx.fillText(text, px, fy - 8);
            this.pencil(ctx, px - 18, fy - 20, C.strong);
            ctx.font = `400 12px ${F}`;
          }
        }
      });

      this.litPass = true;
      ctx.font = `400 12px ${F}`;
      litEdges.forEach(edge);
      this.litPass = false;

      if (this.hover && this.hover !== this.selected && vis(this.hover)) {
        const n = this.hover;
        ctx.strokeStyle = C.hover; ctx.lineWidth = 1.5;
        ctx.strokeRect(sx(n.x) - 3, sy(n.y) - 3, AW * z + 6, n.h * z + 6);
      }
      if (this.selected && vis(this.selected)) {
        const n = this.selected;
        ctx.strokeStyle = C.strong; ctx.lineWidth = 2;
        ctx.strokeRect(sx(n.x) - 4, sy(n.y) - 4, AW * z + 8, n.h * z + 8);
      }
      if (this.hooks.drawn) this.hooks.drawn();
    }

    /* A far board names each branch on its row, right-aligned against where it starts, over the
       row's empty start (a branch row is empty before its first screen) and the region's gutter. */
    gutterTag(ctx, n, starts, sx, sy) {
      const C = this.colours;
      const lit = starts.some((p) => p.key === this.focusPath);
      const right = (n.parent ? sx(n.parent.x + AW + GAP_X * 0.36) : sx(n.x)) - 8;
      const y0 = sy(n.y + EDGE_Y);
      let left = Math.max(8, sx((n.region ? n.region.gx : 0)) + 4);
      if (!lit) (this.litSegs || []).forEach((g) => { if (g.x < right && y0 >= g.y0 - 8 && y0 <= g.y1 + 8) left = Math.max(left, g.x + 6); });
      const room = right - left - 12;
      if (room < 40) return;
      ctx.font = `500 12px ${this.font}`;
      const names = starts.map((p) => Q.pathName(p.id));
      const text = this.fitText(ctx, names.join(", "), room);
      const tw = ctx.measureText(text).width;
      const y = sy(n.y + EDGE_Y) + 4;
      const x = right - 10 - tw;
      const box = { x: x - 4, y: y - 13, w: tw + 18, h: 17 };
      if (this.gutterRects.some((b) => box.x < b.x + b.w && b.x < box.x + box.w && box.y < b.y + b.h && b.y < box.y + box.h)) { ctx.font = `400 12px ${this.font}`; return; }
      this.gutterRects.push(box);
      ctx.fillStyle = C.canvas;
      ctx.fillRect(x - 4, y - 13, tw + 18, 18);
      ctx.globalAlpha = !this.focusPath || lit ? 1 : 0.5;
      ctx.fillStyle = lit ? C.strong : C.group;
      ctx.fillText(text, x, y);
      ctx.fillStyle = lit ? C.accent : C.group;
      ctx.beginPath();
      ctx.moveTo(right - 6, y - 9); ctx.lineTo(right + 1, y - 4.5); ctx.lineTo(right - 6, y); ctx.closePath(); ctx.fill();
      ctx.globalAlpha = 1;
      ctx.font = `400 12px ${this.font}`;
      this.tags.push({ path: starts.find((p) => p.key === this.focusPath) || starts[0], x: x - 4, y: y - 14, w: tw + 18, h: 20 });
    }

    /* The lucide pencil, 14 px, for the pending mark. */
    pencil(ctx, x, y, colour) {
      ctx.save();
      ctx.translate(x, y);
      ctx.scale(14 / 24, 14 / 24);
      ctx.strokeStyle = colour;
      ctx.lineWidth = 2.4;
      ctx.lineCap = "round";
      ctx.lineJoin = "round";
      ctx.stroke(new Path2D("M21.174 6.812a1 1 0 0 0-3.986-3.987L3.842 16.174a2 2 0 0 0-.5.83l-1.321 4.352a.5.5 0 0 0 .623.622l4.353-1.32a2 2 0 0 0 .83-.497z"));
      ctx.stroke(new Path2D("m15 5 4 4"));
      ctx.restore();
    }

    hitCanvas(px, py) {
      const inside = (t) => px >= t.x && px <= t.x + t.w && py >= t.y && py <= t.y + t.h;
      const tag = this.tags.find(inside);
      if (tag) return { tag };
      const title = this.titles.find(inside);
      if (title) return { region: title.region };
      const label = (this.labels || []).find(inside);
      if (label) return { node: label.node };
      {
        const wpt = this.screenToWorld(px, py);
        const node = this.board.nodes.find((n) => wpt.x >= n.x && wpt.x <= n.x + AW && wpt.y >= n.y && wpt.y <= n.y + n.h);
        if (node) return { node };
      }
      return null;
    }

    /* ---------------------------------------------------------------- input */
    bind() {
      const st = this.stage;
      this.rect = st.getBoundingClientRect();
      this.ro = new ResizeObserver(() => {
        this.size = { w: st.clientWidth, h: st.clientHeight };
        this.rect = st.getBoundingClientRect();
        this.draw();
        if (this.hooks.resize) this.hooks.resize();
      });
      this.ro.observe(st);

      st.addEventListener("wheel", (e) => {
        e.preventDefault();
        cancelAnimationFrame(this.flight);
        const r = this.rect;
        const unit = e.deltaMode === 1 ? 16 : e.deltaMode === 2 ? r.height : 1;
        if (e.ctrlKey || e.metaKey) this.zoomAt(e.clientX - r.left, e.clientY - r.top, Math.exp(-e.deltaY * unit * 0.0024));
        else if (e.shiftKey && !e.deltaX) this.panBy(-e.deltaY * unit, 0);
        else this.panBy(-e.deltaX * unit, -e.deltaY * unit);
      }, { passive: false });

      st.addEventListener("pointerdown", (e) => this.down(e));
      st.addEventListener("pointermove", (e) => this.move(e));
      st.addEventListener("pointerup", (e) => this.up(e));
      st.addEventListener("pointercancel", (e) => this.up(e, true));
      st.addEventListener("pointerleave", () => { if (this.hover) { this.hover = null; this.schedule(); } });

      this.onKeyDown = (e) => {
        if (e.code === "Space" && !this.typing(e) && (document.activeElement === st || st.contains(document.activeElement))) {
          if (!this.space) { this.space = true; st.classList.add("kf-space"); }
          e.preventDefault();
        }
      };
      this.onKeyUp = (e) => { if (e.code === "Space") { this.space = false; st.classList.remove("kf-space"); } };
      window.addEventListener("keydown", this.onKeyDown);
      window.addEventListener("keyup", this.onKeyUp);
    }

    typing(e) {
      const t = e.target;
      return t && (t.tagName === "INPUT" || t.tagName === "TEXTAREA" || t.tagName === "SELECT" || t.isContentEditable);
    }

    down(e) {
      if (e.button === 2) return;
      cancelAnimationFrame(this.flight);
      const r = this.rect;
      this.pointers.set(e.pointerId, { x: e.clientX, y: e.clientY });
      if (this.pointers.size === 2) {
        [...this.pointers.keys()].forEach((id) => { try { this.stage.setPointerCapture(id); } catch (err) { /* ignore */ } });
        const [a, b] = [...this.pointers.values()];
        this.pinch = { d: Math.hypot(a.x - b.x, a.y - b.y), mx: (a.x + b.x) / 2 - r.left, my: (a.y + b.y) / 2 - r.top };
        this.drag = null;
        return;
      }
      this.drag = { x: e.clientX, y: e.clientY, lx: e.clientX, ly: e.clientY, moved: false, target: e.target };
      if (this.space || e.button === 1) this.stage.classList.add("kf-grabbing");
    }

    move(e) {
      const r = this.rect;
      if (this.pointers.has(e.pointerId)) this.pointers.set(e.pointerId, { x: e.clientX, y: e.clientY });
      if (this.pinch && this.pointers.size === 2) {
        const [a, b] = [...this.pointers.values()];
        const dist = Math.hypot(a.x - b.x, a.y - b.y);
        const mx = (a.x + b.x) / 2 - r.left, my = (a.y + b.y) / 2 - r.top;
        this.panBy(mx - this.pinch.mx, my - this.pinch.my);
        this.zoomAt(mx, my, dist / (this.pinch.d || dist));
        this.pinch = { d: dist, mx, my };
        return;
      }
      const g = this.drag;
      if (!g) {
        if (e.pointerType === "mouse") {
          const hit = this.hitCanvas(e.clientX - r.left, e.clientY - r.top);
          const node = this.nodeOf(e.target) || (hit && hit.node) || null;
          if (node !== this.hover) { this.hover = node; this.schedule(); }
          this.stage.classList.toggle("kf-pointer", Boolean(node || (hit && (hit.tag || hit.region))));
        }
        return;
      }
      const dx = e.clientX - g.lx, dy = e.clientY - g.ly;
      if (!g.moved && Math.hypot(e.clientX - g.x, e.clientY - g.y) > 4) {
        g.moved = true;
        try { this.stage.setPointerCapture(e.pointerId); } catch (err) { /* not capturable */ }
        this.stage.classList.add("kf-grabbing");
      }
      if (!g.moved) return;
      g.lx = e.clientX; g.ly = e.clientY;
      this.panBy(dx, dy);
    }

    up(e, cancelled) {
      this.pointers.delete(e.pointerId);
      if (this.pinch) { if (this.pointers.size < 2) this.pinch = null; this.drag = null; return; }
      const g = this.drag;
      this.drag = null;
      this.stage.classList.remove("kf-grabbing");
      if (!g || g.moved || cancelled) return;
      const r = this.rect;
      const node = this.nodeOf(g.target);
      if (node) { if (this.hooks.click) this.hooks.click(node, e); return; }
      const hit = this.hitCanvas(e.clientX - r.left, e.clientY - r.top);
      if (hit && hit.tag) { if (this.hooks.tag) this.hooks.tag(hit.tag.path); return; }
      if (hit && hit.region) { if (this.hooks.region) this.hooks.region(hit.region); return; }
      if (hit && hit.node) { if (this.hooks.click) this.hooks.click(hit.node, e); return; }
      if (this.hooks.background) this.hooks.background();
    }
  }
  Canvas.AW = AW;
  Q.Canvas = Canvas;

  /* The flows screen, the Quadro, behind window.KeikoFlow: the canvas fills the shell's
     main area, a pane on the right lists the paths (or the commands, in the overview) and the
     selected screen, and a bar at the bottom carries the minimap, the legend, the step-through of
     a highlighted path and the zoom. Moving between the overview, a command and a path goes
     through ctx.navigate, so the shell's header, channel list and back button follow. */
  const LUCIDE = {
    minus: '<path d="M5 12h14"/>',
    plus: '<path d="M5 12h14"/><path d="M12 5v14"/>',
    fit: '<path d="M3 7V5a2 2 0 0 1 2-2h2"/><path d="M17 3h2a2 2 0 0 1 2 2v2"/><path d="M21 17v2a2 2 0 0 1-2 2h-2"/><path d="M7 21H5a2 2 0 0 1-2-2v-2"/>',
    keyboard: '<path d="M10 8h.01"/><path d="M12 12h.01"/><path d="M14 8h.01"/><path d="M16 12h.01"/><path d="M18 8h.01"/><path d="M6 8h.01"/><path d="M7 16h10"/><path d="M8 12h.01"/><rect width="20" height="16" x="2" y="4" rx="2"/>',
    x: '<path d="M18 6 6 18"/><path d="m6 6 12 12"/>',
    play: '<polygon points="6 3 20 12 6 21 6 3"/>',
    hash: '<path d="M4 9h16"/><path d="M4 15h16"/><path d="M10 3 8 21"/><path d="M16 3l-2 18"/>',
    route: '<circle cx="6" cy="19" r="3"/><path d="M9 19h8.5a3.5 3.5 0 0 0 0-7h-11a3.5 3.5 0 0 1 0-7H15"/><circle cx="18" cy="5" r="3"/>',
    pencil: '<path d="M21.174 6.812a1 1 0 0 0-3.986-3.987L3.842 16.174a2 2 0 0 0-.5.83l-1.321 4.352a.5.5 0 0 0 .623.622l4.353-1.32a2 2 0 0 0 .83-.497z"/><path d="m15 5 4 4"/>',
    down: '<path d="m6 9 6 6 6-6"/>',
    left: '<path d="m15 18-6-6 6-6"/>',
    right: '<path d="m9 18 6-6-6-6"/>',
    reload: '<path d="M3 12a9 9 0 0 1 9-9 9.75 9.75 0 0 1 6.74 2.74L21 8"/><path d="M21 3v5h-5"/><path d="M21 12a9 9 0 0 1-9 9 9.75 9.75 0 0 1-6.74-2.74L3 16"/><path d="M8 16H3v5"/>',
    back: '<path d="m12 19-7-7 7-7"/><path d="M19 12H5"/>',
    shrink: '<path d="m15 15 6 6m-6-6v4.8m0-4.8h4.8"/><path d="M9 19.8V15m0 0H4.2M9 15l-6 6"/><path d="M15 4.2V9m0 0h4.8M15 9l6-6"/><path d="M9 4.2V9m0 0H4.2M9 9 3 3"/>',
    board: '<rect width="18" height="18" x="3" y="3" rx="2"/><path d="M3 9h18"/><path d="M9 21V9"/>',
  };
  Q.cams = Q.cams || new Map();
  const icon = (name, size) => `<svg class="kf-i" width="${size || 18}" height="${size || 18}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${LUCIDE[name] || ""}</svg>`;
  const esc = (t) => Q.esc(t);

  class FlowView {
    constructor(el, ctx) {
      this.el = el;
      el.kfView = this;
      this.ctx = { ...ctx };
      this.expanded = null;
      this.sheet = false;
      this.onKey = (e) => this.key(e);
      this.onDocDown = (e) => { if (this.keysPop && !this.keysPop.contains(e.target) && !e.target.closest(".kf-keys-btn")) this.closeKeys(); };
      document.addEventListener("pointerdown", this.onDocDown, true);
      this.ro = new ResizeObserver(() => this.fitMode());
      this.ro.observe(el);
      this.start();
    }

    /* ---------------------------------------------------------------- lifecycle */
    camKey() { return `${this.ctx.command || "*"}|${Q.locale}`; }
    saveCam() { const c = this.canvas; if (c && c.bounds && this.camFor) Q.cams.set(this.camFor, { ...c.cam }); }

    start() {
      this.saveCam();
      Q.locale = this.ctx.locale === "en-us" ? "en-us" : "pt-br";
      if (this.canvas) { this.canvas.destroy(); this.canvas = null; }
      this.camFor = null;
      this.closeKeys();
      const cmd = this.ctx.command ? Kit.command(this.ctx.command) : null;
      if (this.ctx.command && (!cmd || !cmd.kit)) { this.empty(Q.t("board.empty", { name: cmd ? Q.channelName(cmd.key) : this.ctx.command }), true); return; }
      let board;
      try { board = this.ctx.command ? Q.board(this.ctx.command, Q.locale) : Q.overview(Q.locale); } catch (e) { this.fail(); return; }
      if (!board.nodes.length) { this.empty(Q.t(this.ctx.command ? "board.empty" : "board.emptyAll", { name: Q.channelName(this.ctx.command || "") }), Boolean(this.ctx.command)); return; }
      this.board = board;
      this.expanded = this.ctx.command || (board.regions[0] && board.regions[0].command) || null;
      this.skeleton();
      this.applyPending();
      const stage = this.el.querySelector(".kf-stage");
      const canvas = new Q.Canvas(stage, board, {
        select: (node) => this.selected(node),
        camera: () => { this.zoomText(); this.scheduleMini(); this.here(); },
        click: (node) => this.clickNode(node),
        tag: (path) => this.focus(path.key, true),
        region: (region) => this.nav({ command: region.command }),
        background: () => { if (canvas.selected) canvas.select(null); else if (canvas.focusPath) this.focus(null); },
        resize: () => this.scheduleMini(),
        laidOut: () => { this.scheduleMini(); this.here(); },
        measured: () => this.drawMini(),
      }, { tokens: this.el.querySelector(".kf"), reserve: () => this.reserve() });
      this.canvas = canvas;
      stage.addEventListener("dblclick", (e) => { const node = canvas.nodeOf(e.target); if (node) this.open(node); });
      stage.addEventListener("keydown", this.onKey);
      this.renderPane();
      this.fitMode();
      const bar = this.el.querySelector(".kf-progress span");
      const go = async () => {
        Q.warmStills().then(() => { if (this.canvas === canvas && !canvas.dead) canvas.stillsReady(); }).catch(() => {});
        await canvas.build((k) => { if (bar) bar.style.transform = `scaleX(${k})`; });
        if (this.canvas !== canvas || canvas.dead) return;
        this.el.querySelector(".kf-loading").hidden = true;
        this.el.querySelector(".kf").classList.add("is-ready");
        const path = this.ctx.path && this.ctx.command ? canvas.pathByKey(`${this.ctx.command}/${this.ctx.path}`) : null;
        const saved = Q.cams.get(this.camKey());
        this.camFor = this.camKey();
        if (path) { this.focus(path.key, false, null, false); this.frame(path, true); }
        else if (saved) canvas.go(saved, true);
        else if (this.ctx.command) canvas.home(true);
        else { canvas.overviewHome(true); if (this.phone()) this.toggleSheet(true); }
        this.zoomText();
        this.drawMini();
      };
      go().catch(() => { if (this.canvas === canvas) this.fail(); });
    }

    update(next) {
      const before = this.ctx;
      this.ctx = { ...before, ...next };
      const c = this.ctx;
      if (c.locale !== before.locale || c.command !== before.command) { this.start(); return; }
      if (c.theme !== before.theme && this.canvas) {
        requestAnimationFrame(() => { if (!this.canvas) return; this.canvas.readColours(); this.canvas.draw(); this.drawMini(); });
      }
      if (c.pending !== before.pending && this.canvas) {
        const ids = new Set([...(before.pending || []), ...(c.pending || [])].map((p) => p.screen));
        this.applyPending();
        if (this.canvas.bounds) this.canvas.rerender(ids);
        this.renderPane();
      }
      if (c.path !== before.path && this.canvas && this.canvas.bounds) {
        const path = c.path && c.command ? this.canvas.pathByKey(`${c.command}/${c.path}`) : null;
        if (this.canvas.selected) this.canvas.select(null);
        this.focus(path ? path.key : null, Boolean(path), null, false);
        if (!path && this.ctx.command) this.canvas.fitAll();
      }
    }

    unmount() {
      this.saveCam();
      if (this.canvas) this.canvas.destroy();
      this.canvas = null;
      this.closeKeys();
      document.removeEventListener("pointerdown", this.onDocDown, true);
      this.ro.disconnect();
      cancelAnimationFrame(this.miniRaf);
      this.el.innerHTML = "";
    }

    /* ---------------------------------------------------------------- states */
    skeleton() {
      const overview = !this.ctx.command;
      const label = overview ? Q.t("board.overview") : `${Q.t("board.canvas")}: ${Q.channelName(this.ctx.command)}`;
      this.el.innerHTML = `<div class="kf${overview ? " is-overview" : ""}">
        <section class="kf-stagewrap">
          <div class="kf-stage" tabindex="0" role="application" aria-roledescription="${esc(Q.t("board.canvas"))}" aria-label="${esc(label)}" aria-describedby="kf-keys-line"></div>
          <p class="kf-sr" id="kf-keys-line">${esc([Q.t("keys.next"), Q.t("keys.prev"), Q.t("keys.other"), Q.t("keys.open")].join(". "))}</p>
          <div class="kf-loading" role="status"><span>${esc(Q.t("board.loading"))}</span><span class="kf-progress"><span></span></span></div>
          <div class="kf-hud">
            <canvas class="kf-mini" width="176" height="112" role="img" aria-label="${esc(Q.t("bar.minimap"))}"></canvas>
            ${this.legend("kf-legend")}
            <div class="kf-stepper" role="group" aria-label="${esc(Q.t("bar.steps"))}" hidden>
              <button class="kf-ib" type="button" data-kf-act="prev" aria-label="${esc(Q.t("bar.prev"))}" data-kf-tip="${esc(Q.t("bar.prev"))}">${icon("left")}</button>
              <span class="kf-step-at num" aria-live="off"></span>
              <button class="kf-ib" type="button" data-kf-act="next" aria-label="${esc(Q.t("bar.next"))}" data-kf-tip="${esc(Q.t("bar.next"))}">${icon("right")}</button>
              <button class="kf-ib" type="button" data-kf-act="whole" aria-label="${esc(Q.t("bar.whole"))}" data-kf-tip="${esc(Q.t("bar.whole"))}">${icon("shrink")}</button>
            </div>
            <div class="kf-zoom" role="group" aria-label="${esc(Q.t("bar.zoom"))}">
              <button class="kf-ib kf-paths-btn" type="button" data-kf-act="sheet" aria-label="${esc(Q.t("bar.paths"))}" data-kf-tip="${esc(Q.t("bar.paths"))}">${icon("route")}</button>
              <button class="kf-ib" type="button" data-kf-act="out" aria-label="${esc(Q.t("bar.zoomOut"))}" data-kf-tip="${esc(Q.t("bar.zoomOut"))}">${icon("minus")}</button>
              <output class="kf-zval num" aria-live="off">100%</output>
              <button class="kf-ib" type="button" data-kf-act="in" aria-label="${esc(Q.t("bar.zoomIn"))}" data-kf-tip="${esc(Q.t("bar.zoomIn"))}">${icon("plus")}</button>
              <button class="kf-ib" type="button" data-kf-act="fit" aria-label="${esc(Q.t("bar.fit"))}" data-kf-tip="${esc(Q.t("bar.fit"))}">${icon("fit")}</button>
              <button class="kf-ib kf-keys-btn" type="button" data-kf-act="keys" aria-label="${esc(Q.t("bar.keys"))}" aria-haspopup="dialog" aria-expanded="false" data-kf-tip="${esc(Q.t("bar.keys"))}">${icon("keyboard")}</button>
            </div>
          </div>
          <p class="kf-sr" aria-live="polite" id="kf-live"></p>
        </section>
        <aside class="kf-pane" aria-label="${esc(Q.t(overview ? "pane.commands" : "pane.paths"))}"><div class="kf-pane-in"></div></aside>
        <div class="kf-scrim"></div>
      </div>`;
      this.el.querySelector(".kf-zoom").addEventListener("click", (e) => this.barAction(e));
      const steps = this.el.querySelector(".kf-stepper");
      steps.addEventListener("click", (e) => this.barAction(e));
      steps.addEventListener("keydown", (e) => {
        if (e.key !== "ArrowRight" && e.key !== "ArrowLeft") return;
        e.preventDefault();
        this.walk(e.key === "ArrowRight" ? 1 : -1);
      });
      this.el.querySelector(".kf-pane").addEventListener("click", (e) => this.paneClick(e));
      this.el.querySelector(".kf-scrim").addEventListener("click", () => this.toggleSheet(false));
      this.bindMini();
    }

    legend(cls) {
      const row = (dash, key, cap) => `<span><svg width="24" height="8" aria-hidden="true"><path d="M1 4H23"${dash ? ` stroke-dasharray="${dash}"` : ""}${cap ? ' stroke-linecap="round"' : ""}/></svg>${esc(Q.t(key))}</span>`;
      const forms = this.board && this.board.nodes.some((n) => n.event === "modal");
      return `<div class="${cls}">${row("", "bar.edit")}${row("5 4", "bar.send")}${forms ? row("0.5 4.5", "bar.modal", true) : ""}</div>`;
    }

    empty(text, toOverview) {
      this.board = null;
      this.el.innerHTML = `<div class="kf kf-state"><div class="kf-state-in"><p>${esc(text)}</p>
        ${toOverview ? `<button class="kf-btn2" type="button" data-kf-act="all">${esc(Q.t("board.openAll"))}</button>` : ""}</div></div>`;
      const b = this.el.querySelector("[data-kf-act='all']");
      if (b) b.addEventListener("click", () => this.nav({ command: null }));
    }

    fail() {
      if (this.canvas) { this.canvas.destroy(); this.canvas = null; }
      this.el.innerHTML = `<div class="kf kf-state" role="alert"><div class="kf-state-in"><p>${esc(Q.t("board.failed"))}</p>
        <button class="kf-btn2" type="button" data-kf-act="retry">${icon("reload", 16)}${esc(Q.t("board.retry"))}</button></div></div>`;
      this.el.querySelector("[data-kf-act='retry']").addEventListener("click", () => this.start());
    }

    /* ---------------------------------------------------------------- pending changes */
    applyPending() {
      const by = new Map();
      (this.ctx.pending || []).forEach((p) => { if (!by.has(p.screen)) by.set(p.screen, []); by.get(p.screen).push(p.says); });
      this.pendingBy = by;
      if (!this.board) return;
      this.board.nodes.forEach((n) => {
        const ids = n.members.map((s) => s.id).filter((id) => by.has(id));
        n.pendingIds = new Set(ids);
        n.pending = ids.reduce((k, id) => k + by.get(id).length, 0);
      });
    }
    pendingOf(path) { return path.nodes.reduce((k, n, i) => (path.nodes.indexOf(n) === i ? k + (n.pending || 0) : k), 0); }

    /* ---------------------------------------------------------------- layout modes */
    fitMode() {
      const root = this.el.querySelector(".kf");
      if (!root || root.classList.contains("kf-state")) return;
      const w = this.el.clientWidth;
      root.classList.toggle("is-narrow", w < 880);
      root.classList.toggle("is-phone", w < 600);
      this.stepper();
      if (w >= 880) this.toggleSheet(false);
    }
    reserve() {
      const zoom = this.el.querySelector(".kf-zoom");
      const steps = this.el.querySelector(".kf-stepper");
      const above = steps && !steps.hidden && !this.phone() ? steps.offsetHeight + 12 : 0;
      return zoom ? zoom.offsetHeight + 24 + above : 64;
    }
    toggleSheet(open) {
      const root = this.el.querySelector(".kf");
      if (!root) return;
      this.sheet = open === undefined ? !this.sheet : open;
      root.classList.toggle("sheet-open", this.sheet && root.classList.contains("is-narrow"));
      const b = this.el.querySelector(".kf-paths-btn");
      if (b) b.setAttribute("aria-expanded", String(this.sheet));
    }

    /* ---------------------------------------------------------------- pane */
    stepOf(node) {
      const c = this.canvas;
      const focus = c && c.pathByKey(c.focusPath);
      const path = focus && focus.nodes.includes(node) ? focus : node.paths[0];
      return { path, i: path.nodes.indexOf(node) + 1, n: path.nodes.length, screen: node.members.find((s) => s.path === path.id) || node.screen };
    }

    pathRow(p) {
      const c = this.canvas;
      const on = c && c.focusPath === p.key;
      const mark = "";
      const sel = c && c.selected;
      const steps = on ? `<ol class="kf-steps" aria-label="${esc(Q.pathName(p.id))}">${p.nodes.map((n, i) => `<li><button class="kf-step" type="button" data-kf-node="${esc(n.id)}"${sel === n ? ' aria-current="step"' : ""}>
        <span class="kf-step-n num">${i + 1}</span><span class="kf-row-name">${esc(Q.screenName(n.screen))}</span>${n.pending ? `<span class="kf-pend" aria-label="${esc(Q.t("pane.pendingCount", { n: n.pending }))}">${icon("pencil", 14)}</span>` : ""}</button></li>`).join("")}</ol>` : "";
      return `<button class="kf-row" type="button" data-kf-path="${esc(p.key)}" aria-pressed="${on}">
        <span class="kf-row-name">${esc(Q.pathName(p.id))}</span>${mark}<span class="kf-row-n num" aria-label="${esc(Q.t("pane.screens", { n: p.nodes.length }))}">${p.nodes.length}</span></button>${steps}`;
    }

    groupRows(groups) {
      return groups.map((g) => `<div class="kf-cat"><span>${esc(Q.groupName(g))}</span><span class="kf-row-n num">${g.paths.length}</span></div>${g.paths.map((p) => this.pathRow(p)).join("")}`).join("");
    }

    renderPane(focusKey) {
      const host = this.el.querySelector(".kf-pane-in");
      if (!host || !this.board) return;
      const c = this.canvas;
      const parts = [`<div class="kf-sheet-bar"><button class="kf-ib" type="button" data-kf-act="hide" aria-label="${esc(Q.t("pane.hide"))}">${icon("x")}</button></div>`];
      if (this.ctx.command) {
        const fp = c && c.pathByKey(c.focusPath);
        const where = fp ? Q.t("pane.convoAt", { c: Q.channelName(this.ctx.command), p: Q.pathName(fp.id) }) : Q.channelName(this.ctx.command);
        parts.push(`<div class="kf-convo"><button class="kf-btn2" type="button" data-kf-act="convo" aria-label="${esc(Q.t("pane.convo"))}: ${esc(where)}">${icon("back", 16)}${esc(Q.t("pane.convo"))}</button>
          <span class="kf-sub">${esc(where)}</span></div>`);
      }
      const node = c && c.selected;
      if (node) {
        const st = this.stepOf(node);
        const others = node.paths.length - 1;
        const says = node.members.flatMap((s) => (this.pendingBy.get(s.id) || []));
        parts.push(`<section class="kf-sel" aria-label="${esc(Q.screenName(node.screen))}">
          <div class="kf-sel-head"><div class="kf-sel-text">
            ${!this.ctx.command ? `<span class="kf-sub">${esc(Q.channelName(node.command))}</span>` : ""}
            <h2>${esc(Q.screenName(node.screen))}</h2>
            <span class="kf-sub">${esc(Q.t("pane.step", { i: st.i, n: st.n, p: Q.pathName(st.path.id) }))}</span>
            ${others > 0 ? `<span class="kf-sub">${esc(Q.t("pane.also", { n: others }))}</span>` : ""}</div>
            <button class="kf-ib" type="button" data-kf-act="unselect" aria-label="${esc(Q.t("pane.close"))}">${icon("x")}</button></div>
          <div class="kf-actions"><button class="kf-btn1" type="button" data-kf-act="open">${esc(Q.t("pane.open"))}</button>
            <button class="kf-btn2" type="button" data-kf-act="play">${icon("play", 16)}${esc(Q.t("pane.play"))}</button></div>
          ${says.length ? `<div class="kf-says"><h3>${icon("pencil", 14)}${esc(Q.t("pane.pending"))}</h3><ul>${says.map((t) => `<li>${Kit.inline(String(t).replace(/[*_~`|\\]/g, (m) => "\\" + m), Q.locale)}</li>`).join("")}</ul></div>` : ""}
        </section>`);
      }
      const clear = c && c.focusPath ? `<button class="kf-link" type="button" data-kf-act="clear">${esc(Q.t("pane.clear"))}</button>` : "";
      if (this.ctx.command) {
        parts.push(`<section class="kf-list"><div class="kf-list-head"><h3>${esc(Q.t("pane.paths"))}</h3>${clear}</div>${this.groupRows(this.board.groups)}</section>`);
      } else {
        const rows = this.board.regions.map((r) => {
          const open = this.expanded === r.command;
          const pend = r.paths.reduce((k, p) => k + this.pendingOf(p), 0);
          const mark = pend ? `<span class="kf-pend" aria-label="${esc(Q.t("pane.pendingCount", { n: pend }))}">${icon("pencil", 14)}<span class="num">${pend}</span></span>` : "";
          return `<button class="kf-cmd" type="button" data-kf-cmd="${esc(r.command)}" aria-expanded="${open}" aria-label="${esc(Q.t("pane.frame", { c: Q.channelName(r.command) }))}">
              ${icon("hash")}<span class="kf-row-name">${esc(Q.channelName(r.command).slice(1))}</span>${mark}<span class="kf-row-n num">${r.nodes.length}</span>${icon("down", 16)}</button>
            ${open ? `<div class="kf-nest" role="group" aria-label="${esc(Q.t("pane.group", { c: Q.channelName(r.command) }))}">
              <button class="kf-row kf-board" type="button" data-kf-board="${esc(r.command)}">${icon("board", 16)}<span class="kf-row-name">${esc(Q.t("pane.board"))}</span></button>${this.groupRows(r.groups)}</div>` : ""}`;
        }).join("");
        parts.push(`<section class="kf-list"><div class="kf-list-head"><h3>${esc(Q.t("pane.commands"))}</h3>${clear}</div>${rows}</section>`);
      }
      parts.push(this.legend("kf-legend kf-legend-pane"));
      const scroller = this.el.querySelector(".kf-pane");
      const top = scroller.scrollTop;
      host.innerHTML = parts.join("");
      scroller.scrollTop = top;
      if (!this.ctx.command && this.inView) { const b = host.querySelector(`[data-kf-cmd="${CSS.escape(this.inView)}"]`); if (b) b.setAttribute("aria-current", "location"); }
      if (focusKey) { const b = host.querySelector(`[data-kf-path="${CSS.escape(focusKey)}"], [data-kf-cmd="${CSS.escape(focusKey)}"]`); if (b) b.focus(); }
      this.showStep();
    }

    /* Keep the current step of the numbered list in sight inside the pane, without moving focus. */
    showStep() {
      const pane = this.el.querySelector(".kf-pane");
      const cur = pane && pane.querySelector('.kf-step[aria-current="step"]');
      if (!cur) return;
      const a = pane.getBoundingClientRect(), b = cur.getBoundingClientRect();
      if (b.top < a.top + 48) pane.scrollTop += b.top - a.top - 48;
      else if (b.bottom > a.bottom - 16) pane.scrollTop += b.bottom - a.bottom + 16;
    }

    paneClick(e) {
      const t = e.target;
      const row = t.closest("[data-kf-path]");
      if (row) {
        const p = this.canvas.pathByKey(row.dataset.kfPath);
        if (!this.ctx.command && p) { this.nav({ command: p.command, path: p.id }); return; }
        const off = row.dataset.kfPath === this.canvas.focusPath;
        if (this.canvas.selected) this.canvas.select(null);
        this.focus(off ? null : row.dataset.kfPath, true, row.dataset.kfPath);
        if (off) this.canvas.fitAll();
        return;
      }
      const step = t.closest("[data-kf-node]");
      if (step) {
        const node = this.board.byId.get(step.dataset.kfNode);
        if (node) { this.canvas.select(node); this.canvas.readNode(node); this.focusStep(node.id); }
        return;
      }
      const brd = t.closest("[data-kf-board]");
      if (brd) { this.nav({ command: brd.dataset.kfBoard }); return; }
      const cmd = t.closest("[data-kf-cmd]");
      if (cmd) { this.openRegion(this.expanded === cmd.dataset.kfCmd ? null : cmd.dataset.kfCmd, true, cmd.dataset.kfCmd); return; }
      const act = t.closest("[data-kf-act]");
      if (!act) return;
      const node = this.canvas && this.canvas.selected;
      if (act.dataset.kfAct === "hide") { this.toggleSheet(false); const b = this.el.querySelector(".kf-paths-btn"); if (b) b.focus(); return; }
      if (act.dataset.kfAct === "clear") { this.focus(null); const s = this.el.querySelector(".kf-stage"); if (s) s.focus({ preventScroll: true }); }
      if (act.dataset.kfAct === "unselect") { this.canvas.select(null); const s = this.el.querySelector(".kf-stage"); if (s) s.focus({ preventScroll: true }); }
      if (act.dataset.kfAct === "open" && node) this.open(node);
      if (act.dataset.kfAct === "play" && node) this.play(node);
      if (act.dataset.kfAct === "convo") this.toConversation();
    }

    /* Back to the command's channel, on the highlighted path. */
    toConversation() {
      const c = this.canvas;
      const p = c && c.pathByKey(c.focusPath);
      if (this.ctx.open) this.ctx.open({ command: this.ctx.command, path: p ? p.id : null });
    }

    /* Move between the overview, a command and a path: the shell routes it, so its header, its
       channel list and the browser's back button follow. Without a shell, the module moves itself. */
    nav(target) {
      const command = target.command || null;
      const path = command ? target.path || null : null;
      if (!this.ctx.navigate) {
        const before = this.ctx;
        this.ctx = { ...before, command, path };
        if (command !== before.command) this.start();
        return;
      }
      if (command === this.ctx.command) this.ctx = { ...this.ctx, path };
      this.ctx.navigate({ command, path });
    }

    focusStep(id) { const b = this.el.querySelector(`[data-kf-node="${CSS.escape(id)}"]`); if (b) b.focus({ preventScroll: false }); }

    /* ---------------------------------------------------------------- actions */
    target(node) { const st = this.stepOf(node); return { command: node.command, path: st.path.id, screen: st.screen.id }; }
    open(node) { if (this.ctx.open) this.ctx.open(this.target(node)); }
    play(node) { if (this.ctx.play) this.ctx.play(this.target(node)); }

    clickNode(node) {
      this.canvas.select(node);
      if (this.el.querySelector(".kf.is-narrow")) this.toggleSheet(true);
    }

    selected(node) {
      this.renderPane();
      this.stepper();
      if (node) {
        const st = this.stepOf(node);
        this.say(Q.t("live.screen", { s: Q.screenName(node.screen), p: Q.t("pane.step", { i: st.i, n: st.n, p: Q.pathName(st.path.id) }) }));
      }
      this.drawMini();
    }

    focus(key, fly, refocus, push) {
      const c = this.canvas;
      if (!c || !c.bounds) return;
      if (!this.ctx.command && key) { const p0 = c.pathByKey(key); if (p0) this.nav({ command: p0.command, path: p0.id }); return; }
      c.setFocusPath(key);
      const p = c.pathByKey(key);
      if (p && !this.ctx.command && this.expanded !== p.command) this.expanded = p.command;
      this.renderPane(refocus);
      if (p) {
        if (fly) this.frame(p);
        this.say(Q.t("live.path", { p: Q.pathName(p.id), n: p.nodes.length }));
      }
      if (this.phone() && fly && p) this.toggleSheet(false);
      this.stepper();
      if (push !== false && this.ctx.command) this.nav({ command: this.ctx.command, path: p ? p.id : null });
    }

    phone() { return Boolean(this.el.querySelector(".kf.is-phone")); }
    /* A highlighted path opens framed whole; on a phone, on the screen where it splits, at reading size. */
    frame(p, instant) {
      const c = this.canvas;
      if (!this.phone()) { c.fitPath(p, instant); return; }
      const node = p.start || p.nodes[0];
      c.select(node);
      c.readNode(node, instant);
    }
    stepper() {
      const box = this.el.querySelector(".kf-stepper");
      const c = this.canvas;
      if (!box || !c) return;
      const p = c.pathByKey(c.focusPath);
      box.hidden = !p;
      const root = this.el.querySelector(".kf");
      if (root) root.classList.toggle("has-steps", Boolean(p));
      if (!p) return;
      const i = c.selected ? p.nodes.indexOf(c.selected) : -1;
      box.querySelector(".kf-step-at").textContent = i < 0 ? Q.t("bar.count", { n: p.nodes.length }) : Q.t("bar.at", { i: i + 1, n: p.nodes.length });
      const prev = box.querySelector("[data-kf-act='prev']");
      const next = box.querySelector("[data-kf-act='next']");
      const whole = box.querySelector("[data-kf-act='whole']");
      prev.disabled = i <= 0;
      next.disabled = i >= p.nodes.length - 1;
      whole.disabled = i < 0;
      next.setAttribute("aria-label", i < 0 ? Q.t("bar.first") : Q.t("bar.next"));
      next.dataset.kfTip = i < 0 ? Q.t("bar.first") : Q.t("bar.next");
    }
    /* The step-through: the camera moves screen by screen along the highlighted path, at reading size. */
    walk(dir) {
      const c = this.canvas;
      const p = c && c.pathByKey(c.focusPath);
      if (!p) return;
      const i = c.selected ? p.nodes.indexOf(c.selected) : -1;
      const j = i < 0 ? 0 : Math.max(0, Math.min(p.nodes.length - 1, i + dir));
      const next = p.nodes[j];
      if (!next || (next === c.selected && i >= 0)) return;
      c.select(next);
      c.readNode(next);
      this.say(Q.t("live.step", { i: j + 1, n: p.nodes.length, s: Q.screenName(next.screen) }));
    }
    whole() {
      const c = this.canvas;
      const p = c && c.pathByKey(c.focusPath);
      if (!p) return;
      c.select(null);
      c.fitPath(p);
    }

    openRegion(command, fly, refocus) {
      this.expanded = command;
      const c = this.canvas;
      if (c && c.focusPath && (!command || !c.focusPath.startsWith(`${command}/`))) c.setFocusPath(null);
      this.renderPane(refocus);
      const region = command && this.board.regions.find((r) => r.command === command);
      if (c && c.bounds && fly) {
        if (!region) { c.overviewHome(); return; }
        c.ensure(region).then(() => { if (this.canvas === c && !c.dead) c.regionTop(region); });
      }
    }

    /* The overview marks, in the pane, the command whose board is in view. */
    here() {
      const c = this.canvas;
      if (this.ctx.command || !c || !c.bounds) return;
      const mid = c.screenToWorld(0, c.view().h / 2).y;
      const r = this.board.regions.find((x) => mid >= x.y - c.regionGap / 2 && mid <= x.y + x.h + c.regionGap / 2);
      const key = r ? r.command : null;
      if (key === this.inView) return;
      this.inView = key;
      this.el.querySelectorAll("[data-kf-cmd]").forEach((b) => { if (b.dataset.kfCmd === key) b.setAttribute("aria-current", "location"); else b.removeAttribute("aria-current"); });
    }

    say(text) { const live = this.el.querySelector("#kf-live"); if (live) live.textContent = text; }

    barAction(e) {
      const b = e.target.closest("[data-kf-act]");
      const c = this.canvas;
      if (!b || b.disabled || !c || !c.bounds) return;
      const act = b.dataset.kfAct;
      if (act === "in") c.zoomStep(1);
      if (act === "out") c.zoomStep(-1);
      if (act === "fit") c.fitAll();
      if (act === "keys") { if (this.keysPop) this.closeKeys(); else this.openKeys(b); }
      if (act === "sheet") this.toggleSheet();
      if (act === "prev") this.walk(-1);
      if (act === "next") this.walk(1);
      if (act === "whole") this.whole();
    }

    zoomText() {
      const out = this.el.querySelector(".kf-zval");
      if (out && this.canvas) { const v = `${Math.round(this.canvas.cam.z * 100)}%`; if (out.textContent !== v) out.textContent = v; }
    }

    actualSize() {
      const c = this.canvas;
      const v = c.view();
      if (c.selected) { c.fly({ x: v.w / 2 - (c.selected.x + Q.Canvas.AW / 2), y: 72 - c.selected.y, z: 1 }); return; }
      const w = c.screenToWorld(v.w / 2, v.h / 2);
      c.fly({ x: v.w / 2 - w.x, y: v.h / 2 - w.y, z: 1 });
    }

    key(e) {
      const c = this.canvas;
      if (!c || !c.bounds || e.target !== this.el.querySelector(".kf-stage")) return;
      if (e.metaKey || e.ctrlKey || e.altKey) return;
      if (e.shiftKey && e.code === "Digit1") { e.preventDefault(); c.fitAll(); return; }
      if (e.shiftKey && e.code === "Digit0") { e.preventDefault(); this.actualSize(); return; }
      if (e.key === "+" || e.key === "=") { e.preventDefault(); c.zoomStep(1); return; }
      if (e.key === "-" || e.key === "_") { e.preventDefault(); c.zoomStep(-1); return; }
      if (e.key === "?") { e.preventDefault(); this.openKeys(this.el.querySelector(".kf-keys-btn")); return; }
      if ((e.key === "ArrowRight" || e.key === "ArrowLeft") && c.pathByKey(c.focusPath)) {
        e.preventDefault();
        this.walk(e.key === "ArrowRight" ? 1 : -1);
        return;
      }
      const dirs = { ArrowRight: "next", ArrowLeft: "prev", ArrowDown: "down", ArrowUp: "up" };
      if (dirs[e.key]) {
        e.preventDefault();
        if (!c.selected) {
          const p = c.pathByKey(c.focusPath) || this.board.paths[0];
          if (p) c.select(p.nodes[0], { reveal: true });
          return;
        }
        const n = c.neighbour(dirs[e.key]);
        if (n) c.select(n, { reveal: true });
        return;
      }
      if (e.key === "Enter" && c.selected) { e.preventDefault(); this.open(c.selected); return; }
      if (e.key === "Escape") {
        if (c.selected) { e.preventDefault(); e.stopPropagation(); c.select(null); return; }
        if (c.focusPath) { e.preventDefault(); e.stopPropagation(); this.focus(null); }
      }
    }

    /* ---------------------------------------------------------------- shortcuts */
    openKeys(anchor) {
      if (!anchor) return;
      this.closeKeys();
      const rows = [["pan", "panKey"], ["zoom", "zoomKey"], ["next", "→"], ["prev", "←"], ["other", "↑ ↓"], ["open", "Enter"], ["fit", "Shift 1"], ["actual", "Shift 0"], ["clear", "Esc"]];
      const pop = document.createElement("div");
      pop.className = "kf-pop";
      pop.setAttribute("role", "dialog");
      pop.setAttribute("aria-label", Q.t("keys.title"));
      pop.innerHTML = `<div class="kf-pop-head"><h2>${esc(Q.t("keys.title"))}</h2><button class="kf-ib" type="button" aria-label="${esc(Q.t("keys.close"))}">${icon("x")}</button></div>
        <dl class="kf-keys">${rows.map(([a, b]) => `<div><dt>${esc(Q.t(`keys.${a}`))}</dt><dd><kbd>${esc(b.endsWith("Key") ? Q.t(`keys.${b}`) : b)}</kbd></dd></div>`).join("")}</dl>`;
      this.el.querySelector(".kf-stagewrap").appendChild(pop);
      anchor.setAttribute("aria-expanded", "true");
      this.keysPop = pop;
      this.keysAnchor = anchor;
      pop.querySelector("button").addEventListener("click", () => { this.closeKeys(); anchor.focus(); });
      pop.addEventListener("keydown", (e) => { if (e.key === "Escape") { e.stopPropagation(); this.closeKeys(); anchor.focus(); } });
      pop.querySelector("button").focus();
    }
    closeKeys() {
      if (this.keysPop) this.keysPop.remove();
      if (this.keysAnchor) this.keysAnchor.setAttribute("aria-expanded", "false");
      this.keysPop = null;
    }

    /* ---------------------------------------------------------------- minimap */
    scheduleMini() { if (!this.miniRaf) this.miniRaf = requestAnimationFrame(() => { this.miniRaf = 0; this.drawMini(); }); }
    miniGeom() {
      const c = this.canvas;
      const el = this.el.querySelector(".kf-mini");
      if (!c || !el || !c.bounds || !el.clientWidth) return null;
      const W = el.clientWidth, H = el.clientHeight;
      const b = c.bounds;
      const s = Math.min((W - 12) / b.w, (H - 12) / b.h);
      return { el, W, H, s, ox: (W - b.w * s) / 2 - b.x * s, oy: (H - b.h * s) / 2 - b.y * s };
    }
    drawMini() {
      const g = this.miniGeom();
      if (!g) return;
      const c = this.canvas;
      const dpr = window.devicePixelRatio || 1;
      if (g.el.width !== g.W * dpr) { g.el.width = g.W * dpr; g.el.height = g.H * dpr; }
      const ctx = g.el.getContext("2d");
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
      ctx.clearRect(0, 0, g.W, g.H);
      const C = c.colours;
      const focus = c.pathByKey(c.focusPath);
      const on = new Set(focus ? focus.nodes : []);
      c.board.nodes.forEach((n) => {
        ctx.fillStyle = focus && on.has(n) ? C.accent : C.mini;
        ctx.fillRect(g.ox + n.x * g.s, g.oy + n.y * g.s, Math.max(1, Q.Canvas.AW * g.s), Math.max(1, n.h * g.s));
      });
      if (c.selected) { ctx.fillStyle = C.strong; const n = c.selected; ctx.fillRect(g.ox + n.x * g.s - 1, g.oy + n.y * g.s - 1, Math.max(3, Q.Canvas.AW * g.s + 2), Math.max(3, n.h * g.s + 2)); }
      const v0 = c.screenToWorld(0, 0), v1 = c.screenToWorld(c.size.w, c.size.h);
      ctx.strokeStyle = C.group;
      ctx.lineWidth = 1;
      ctx.strokeRect(g.ox + v0.x * g.s + 0.5, g.oy + v0.y * g.s + 0.5, (v1.x - v0.x) * g.s, (v1.y - v0.y) * g.s);
    }
    bindMini() {
      const el = this.el.querySelector(".kf-mini");
      let dragging = false;
      const go = (e) => {
        const g = this.miniGeom();
        if (!g) return;
        const r = el.getBoundingClientRect();
        const wx = (e.clientX - r.left - g.ox) / g.s, wy = (e.clientY - r.top - g.oy) / g.s;
        const c = this.canvas;
        cancelAnimationFrame(c.flight);
        c.cam = { ...c.cam, x: c.size.w / 2 - wx * c.cam.z, y: c.size.h / 2 - wy * c.cam.z };
        c.moving();
        c.apply();
      };
      el.addEventListener("pointerdown", (e) => { dragging = true; el.setPointerCapture(e.pointerId); go(e); e.stopPropagation(); });
      el.addEventListener("pointermove", (e) => { if (dragging) go(e); });
      el.addEventListener("pointerup", () => { dragging = false; });
    }
  }

  window.KeikoFlow = {
    mount(el, ctx) {
      const view = new FlowView(el, ctx || {});
      return { update: (next) => view.update(next || {}), unmount: () => view.unmount() };
    },
  };
})();
