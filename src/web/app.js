"use strict";
/* Verse Quartermaster's page. Each tab's work is done by the app (server.py and the web_*.py views):
   the page sends a tab's control values when one changes or a row is picked, and draws what comes
   back: tables and trees, detail panes and the controls' choices. */

const $ = (s, el = document) => el.querySelector(s);
const $$ = (s, el = document) => [...el.querySelectorAll(s)];
const esc = s => String(s ?? "").replace(/[&<>"]/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
const store = {
  get(k, d) { try { const v = localStorage.getItem("vq:" + k); return v == null ? d : JSON.parse(v); } catch { return d; } },
  set(k, v) { try { localStorage.setItem("vq:" + k, JSON.stringify(v)); } catch { /* private mode: fine */ } },
};
const debounce = (fn, ms) => { let t; return (...a) => { clearTimeout(t); t = setTimeout(() => fn(...a), ms); }; };

async function api(path, body) {
  const r = await fetch(path, body === undefined ? {} : {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body),
  });
  const j = await r.json().catch(() => ({ error: r.statusText }));
  if (!r.ok) throw new Error(j.error || r.statusText);
  return j;
}

/* ---------------------------------------------------------------- tables and trees */

class TreeTable {
  constructor(el, tab, name) {
    this.el = el; this.tab = tab; this.name = name;
    this.spec = null; this.flat = []; this.sel = new Set(); this.anchor = null;
    el.tabIndex = 0;
    el.addEventListener("click", e => this.onClick(e));
    el.addEventListener("dblclick", e => this.onDouble(e));
    el.addEventListener("keydown", e => this.onKey(e));
  }

  set(spec) {
    this.spec = spec;
    const saved = store.get(`sort:${this.tab.name}:${this.name}`);
    this.sort = spec.sortable === false ? null
      : (saved && saved[0] < spec.cols.length ? saved : spec.sort);
    if (this.sort) this.sortRows(spec.rows);
    let n = 0;
    const init = (rows, depth) => rows.forEach(r => {
      if (r.kids) {
        r._open = r.open ?? (spec.open_all || (depth === 0 && n++ < (spec.open_first || 0)));
        init(r.kids, depth + 1);
      }
    });
    init(spec.rows, 0);
    this.sel = new Set(spec.selected != null ? [String(spec.selected)] : []);
    this.el.scrollTop = 0;
    this.render();
    const s = $("tr.sel", this.el);
    if (s) s.scrollIntoView({ block: "nearest" });
    this.tab.selectionChanged(this.name);
  }

  key(r, col) { return r.k && r.k[col] !== undefined ? r.k[col] : undefined; }

  sortRows(rows) {
    const [col, dir] = this.sort;
    const sign = dir === "desc" ? -1 : 1;
    rows.sort((a, b) => {
      const ka = this.key(a, col), kb = this.key(b, col);
      let c;
      if (ka !== undefined && kb !== undefined) c = ka < kb ? -1 : ka > kb ? 1 : 0;
      else c = (a.c[col] || "").localeCompare(b.c[col] || "", undefined, { sensitivity: "base", numeric: true });
      return c * sign;
    });
    rows.forEach(r => r.kids && this.sortRows(r.kids));
  }

  render() {
    const spec = this.spec;
    if (!spec) return;
    const cols = spec.cols, tree = spec.tree;
    const rightCols = new Set();
    const firstRow = spec.rows.find(r => !r.kids) || spec.rows[0];
    (firstRow?.r || []).forEach(c => rightCols.add(c));
    if (spec.rows[0]?.kids) (spec.rows[0].kids[0]?.r || []).forEach(c => rightCols.add(c));
    let h = "<table><thead><tr>";
    cols.forEach((c, i) => {
      const tip = spec.tips && spec.tips[i] ? ` title="${esc(spec.tips[i])}"` : "";
      const arrow = this.sort && this.sort[0] === i ? `<span class="arrow">${this.sort[1] === "desc" ? "▼" : "▲"}</span>` : "";
      const cls = [spec.sortable !== false ? "sortable" : "", rightCols.has(i) ? "r" : ""].join(" ");
      const w = i === spec.stretch && cols.length > 1 ? ' style="width:100%"' : "";
      h += `<th data-col="${i}" class="${cls}"${tip}${w}>${esc(c)}${arrow}</th>`;
    });
    h += "</tr></thead><tbody>";
    this.flat = [];
    const walk = (rows, depth) => {
      for (const r of rows) {
        this.flat.push(r);
        h += this.rowHtml(r, depth, this.flat.length - 1, cols.length, tree);
        if (r.kids && r._open) walk(r.kids, depth + 1);
      }
    };
    walk(spec.rows, 0);
    h += "</tbody></table>";
    if (!spec.rows.length && spec.empty) h += `<div class="empty">${esc(spec.empty)}</div>`;
    this.el.innerHTML = h;
  }

  rowHtml(r, depth, i, ncols, tree) {
    const cls = [];
    if (r.id !== undefined) cls.push("pick");
    if (r.id !== undefined && this.sel.has(String(r.id))) cls.push("sel");
    if (r.kids && depth === 0 && tree) cls.push("group");
    if (r.cls) cls.push(r.cls);
    let h = `<tr data-i="${i}" class="${cls.join(" ")}"${r.id !== undefined ? ` data-id="${esc(r.id)}"` : ""}>`;
    const n = r.span ? 1 : ncols;
    for (let c = 0; c < n; c++) {
      const k = String(c);
      const tc = [];
      if (r.r && r.r.includes(c)) tc.push("r");
      if (r.b && r.b.includes(c)) tc.push("b");
      if (r.fg && r.fg[k]) tc.push(r.fg[k]);
      const tip = r.tip && r.tip[k] ? ` title="${esc(r.tip[k])}"` : "";
      const span = r.span ? ` colspan="${ncols}"` : "";
      let inner = esc(r.c[c] ?? "");
      if (c === 0 && tree) {
        const tw = r.kids && r.kids.length ? `<span class="tw">${r._open ? "▾" : "▸"}</span>` : `<span class="tw leaf"></span>`;
        inner = `<span style="padding-left:${depth * 16}px"></span>${tw}${inner}`;
      }
      h += `<td class="${tc.join(" ")}"${tip}${span}>${inner}</td>`;
    }
    return h + "</tr>";
  }

  rowOf(e) {
    const tr = e.target.closest("tr[data-i]");
    return tr ? this.flat[+tr.dataset.i] : null;
  }

  onClick(e) {
    const th = e.target.closest("th[data-col]");
    if (th) {
      if (this.spec.sortable === false) return;
      const col = +th.dataset.col;
      const cur = this.sort;
      const numeric = this.spec.rows.some(r => this.key(r, col) !== undefined);
      this.sort = cur && cur[0] === col ? [col, cur[1] === "asc" ? "desc" : "asc"] : [col, numeric ? "desc" : "asc"];
      store.set(`sort:${this.tab.name}:${this.name}`, this.sort);
      this.sortRows(this.spec.rows);
      const top = this.el.scrollTop;
      this.render();
      this.el.scrollTop = top;
      return;
    }
    const r = this.rowOf(e);
    if (!r) return;
    if (e.target.classList.contains("tw") || (r.id === undefined && r.kids)) {
      r._open = !r._open;
      const top = this.el.scrollTop;
      this.render();
      this.el.scrollTop = top;
      return;
    }
    if (r.id === undefined) return;
    const id = String(r.id);
    if (this.spec.multi && (e.ctrlKey || e.metaKey)) {
      this.sel.has(id) ? this.sel.delete(id) : this.sel.add(id);
      this.anchor = id;
      this.paint();
      this.tab.selectionChanged(this.name);
      return;
    }
    if (this.spec.multi && e.shiftKey && this.anchor != null) {
      const ids = this.flat.filter(x => x.id !== undefined).map(x => String(x.id));
      const a = ids.indexOf(this.anchor), b = ids.indexOf(id);
      if (a >= 0 && b >= 0) {
        this.sel = new Set(ids.slice(Math.min(a, b), Math.max(a, b) + 1));
        this.paint();
        this.tab.selectionChanged(this.name);
        return;
      }
    }
    this.choose(id);
  }

  choose(id, pick = true) {
    const was = this.sel.size === 1 && this.sel.has(id);
    this.sel = new Set([id]);
    this.anchor = id;
    this.paint();
    this.tab.selectionChanged(this.name);
    if (pick && !was) this.tab.pick(this.name, id);
  }

  paint() {
    $$("tr[data-id]", this.el).forEach(tr => tr.classList.toggle("sel", this.sel.has(tr.dataset.id)));
  }

  highlight(id) {
    this.sel = new Set([String(id)]);
    this.paint();
    const tr = $(`tr.sel`, this.el);
    if (tr) tr.scrollIntoView({ block: "nearest" });
    this.tab.selectionChanged(this.name);
  }

  selectFirst() {
    const r = this.flat.find(x => x.id !== undefined);
    if (r) this.choose(String(r.id));
  }

  onDouble(e) {
    const r = this.rowOf(e);
    if (r && r.id !== undefined && !e.target.classList.contains("tw")) this.tab.double(this.name, String(r.id));
  }

  onKey(e) {
    if (!["ArrowDown", "ArrowUp", "Enter", "ArrowLeft", "ArrowRight"].includes(e.key)) return;
    const pickable = this.flat.filter(x => x.id !== undefined);
    if (!pickable.length) return;
    const cur = pickable.findIndex(x => this.sel.has(String(x.id)));
    if (e.key === "Enter") { if (cur >= 0) this.tab.double(this.name, String(pickable[cur].id)); return; }
    if (e.key === "ArrowLeft" || e.key === "ArrowRight") {
      if (cur < 0 || !pickable[cur].kids) return;
      pickable[cur]._open = e.key === "ArrowRight";
      this.render();
      e.preventDefault();
      return;
    }
    e.preventDefault();
    const next = Math.max(0, Math.min(pickable.length - 1, cur + (e.key === "ArrowDown" ? 1 : -1)));
    this.choose(String(pickable[next].id));
    const tr = $("tr.sel", this.el);
    if (tr) tr.scrollIntoView({ block: "nearest" });
  }

  selected() { return [...this.sel]; }
}

/* ---------------------------------------------------------------- searchable drop-down */

class Combo {
  constructor(el, onChange, free = false) {
    this.el = el; this.onChange = onChange; this.free = free;
    this.opts = []; this.value = ""; this.list = null; this.hl = -1; this.shown = [];
    el.innerHTML = '<input type="text" spellcheck="false" autocomplete="off">';
    this.input = $("input", el);
    if (el.title) { this.input.title = el.title; el.removeAttribute("title"); }
    this.input.addEventListener("focus", () => { this.input.select(); this.open(""); });
    this.input.addEventListener("mousedown", () => { if (document.activeElement === this.input && !this.list) this.open(""); });
    this.input.addEventListener("input", () => this.open(this.input.value));
    this.input.addEventListener("keydown", e => this.key(e));
    this.input.addEventListener("blur", () => setTimeout(() => this.close(true), 150));
  }

  setOptions(opts, value) {
    this.opts = opts || [];
    if (value !== undefined) this.set(value);
    else this.set(this.value);
  }

  label(v) { const o = this.opts.find(o => o[0] === v); return o ? o[1] : ""; }

  set(v) {
    this.value = v ?? "";
    if (document.activeElement !== this.input || !this.list) this.input.value = this.label(this.value) || (this.free ? this.input.value : "");
  }

  open(filter) {
    const f = filter.trim().toLowerCase();
    const showAll = !f || filter === this.label(this.value);
    this.shown = this.opts.filter(o => showAll || (!o[2] && o[1].toLowerCase().includes(f)));
    if (!this.list) {
      this.list = document.createElement("div");
      this.list.className = "combo-list";
      this.list.addEventListener("mousedown", e => {
        e.preventDefault();
        const d = e.target.closest("div[data-i]");
        if (d) this.pick(this.shown[+d.dataset.i]);
      });
      document.body.appendChild(this.list);
    }
    const max = 500;
    let h = "";
    this.shown.slice(0, max).forEach((o, i) => {
      if (o[2]) h += `<div class="sep">${esc(o[1])}</div>`;
      else h += `<div data-i="${i}" class="${o[0] === this.value ? "cur" : ""}">${esc(o[1])}</div>`;
    });
    if (!this.shown.length) h = `<div class="none">Nothing matches</div>`;
    else if (this.shown.length > max) h += `<div class="none">… ${this.shown.length - max} more: type to narrow it down</div>`;
    this.list.innerHTML = h;
    const r = this.input.getBoundingClientRect();
    const below = window.innerHeight - r.bottom - 8;
    this.list.style.left = Math.min(r.left, window.innerWidth - 240) + "px";
    this.list.style.minWidth = r.width + "px";
    if (below < 200 && r.top > below) {
      this.list.style.top = ""; this.list.style.bottom = (window.innerHeight - r.top + 2) + "px";
      this.list.style.maxHeight = Math.min(360, r.top - 8) + "px";
    } else {
      this.list.style.bottom = ""; this.list.style.top = (r.bottom + 2) + "px";
      this.list.style.maxHeight = Math.min(360, below) + "px";
    }
    this.hl = showAll ? this.shown.findIndex(o => o[0] === this.value) : this.shown.findIndex(o => !o[2]);
    this.paint(true);
  }

  paint(scroll) {
    if (!this.list) return;
    $$("div[data-i]", this.list).forEach(d => d.classList.toggle("hl", +d.dataset.i === this.hl));
    const d = $(`div[data-i="${this.hl}"]`, this.list);
    if (d && scroll) d.scrollIntoView({ block: "nearest" });
  }

  key(e) {
    if (e.key === "ArrowDown" || e.key === "ArrowUp") {
      if (!this.list) this.open("");
      e.preventDefault();
      const step = e.key === "ArrowDown" ? 1 : -1;
      let i = this.hl;
      do { i += step; } while (i >= 0 && i < this.shown.length && this.shown[i][2]);
      if (i >= 0 && i < this.shown.length) { this.hl = i; this.paint(true); }
    } else if (e.key === "Enter") {
      e.preventDefault();
      if (this.list && this.hl >= 0) this.pick(this.shown[this.hl]);
      else this.close(true);
      this.input.blur();
    } else if (e.key === "Escape") {
      this.close(true);
      this.input.blur();
    }
  }

  pick(o) {
    if (!o || o[2]) return;
    const changed = o[0] !== this.value;
    this.value = o[0];
    this.input.value = o[1];
    this.close(false);
    this.input.blur();
    if (changed) this.onChange(this.value);
  }

  close(restore) {
    if (this.list) { this.list.remove(); this.list = null; }
    if (restore) {
      if (this.free) {
        const typed = this.input.value.trim();
        const o = this.opts.find(o => !o[2] && o[1].toLowerCase() === typed.toLowerCase());
        this.value = o ? o[0] : "";
      } else {
        this.input.value = this.label(this.value);
      }
    }
  }

  text() { return this.input.value.trim(); }
}

/* ---------------------------------------------------------------- splitters */

function initSplit(el) {
  const key = "split:" + el.dataset.split;
  const horizontal = el.classList.contains("h");
  const panes = [...el.children];
  const defaults = (el.dataset.sizes || "50").split(",").map(Number);
  let sizes = store.get(key, defaults);
  if (sizes.length !== panes.length - 1) sizes = defaults;
  panes.forEach((p, i) => {
    if (i < panes.length - 1) {
      const hd = document.createElement("div");
      hd.className = "handle";
      p.after(hd);
      hd.addEventListener("mousedown", e => drag(e, i, hd));
    }
  });
  const apply = () => panes.forEach((p, i) => {
    p.style.flex = i < sizes.length ? `0 0 ${sizes[i]}%` : "1 1 0";
    if (i === panes.length - 1) p.style.flex = "1 1 0";
  });
  apply();
  function drag(e, i, hd) {
    e.preventDefault();
    hd.classList.add("drag");
    const box = el.getBoundingClientRect();
    const total = horizontal ? box.width : box.height;
    const before = sizes.slice(0, i).reduce((a, b) => a + b, 0);
    const move = ev => {
      const pos = (horizontal ? ev.clientX - box.left : ev.clientY - box.top) / total * 100;
      const after = sizes.slice(i + 1).reduce((a, b) => a + b, 0);
      sizes[i] = Math.max(8, Math.min(100 - before - after - 8, pos - before));
      apply();
    };
    const up = () => {
      hd.classList.remove("drag");
      document.removeEventListener("mousemove", move);
      document.removeEventListener("mouseup", up);
      store.set(key, sizes);
    };
    document.addEventListener("mousemove", move);
    document.addEventListener("mouseup", up);
  }
}

/* ---------------------------------------------------------------- dialogs */

function dialog(title, body, buttons = [["ok", "OK", true]]) {
  const m = $("#modal");
  $("h3", m).textContent = title;
  const b = $(".body", m);
  b.innerHTML = "";
  if (typeof body === "string") b.textContent = body; else b.appendChild(body);
  const bar = $(".buttons", m);
  bar.innerHTML = "";
  return new Promise(resolve => {
    const done = v => { m.hidden = true; document.removeEventListener("keydown", onKey, true); resolve(v); };
    const onKey = e => {
      if (e.key === "Escape") { e.preventDefault(); done(null); }
      if (e.key === "Enter" && !e.target.closest(".combo") && e.target.tagName !== "TEXTAREA") {
        const p = buttons.find(x => x[2]);
        if (p) { e.preventDefault(); done(p[0]); }
      }
    };
    buttons.forEach(([k, label, primary]) => {
      const btn = document.createElement("button");
      btn.textContent = label;
      if (primary) btn.className = "primary";
      btn.onclick = () => done(k);
      bar.appendChild(btn);
    });
    document.addEventListener("keydown", onKey, true);
    m.hidden = false;
    const first = $("input, select", b) || $("button.primary", bar);
    if (first) setTimeout(() => first.focus(), 30);
  });
}
const message = (text, title = "Verse Quartermaster") => dialog(title, text);
const confirmBox = (text, title, yes = "Yes") => dialog(title, text, [["no", "Cancel"], ["yes", yes, true]]).then(v => v === "yes");

function el(tag, attrs = {}, ...kids) {
  const e = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (k === "class") e.className = v;
    else if (k.startsWith("on")) e.addEventListener(k.slice(2), v);
    else if (v === true) e.setAttribute(k, "");
    else if (v !== false && v != null) e.setAttribute(k, v);
  }
  kids.flat().forEach(k => e.append(k?.nodeType ? k : document.createTextNode(k ?? "")));
  return e;
}

/* ---------------------------------------------------------------- tabs */

class Tab {
  constructor(name, root) {
    this.name = name; this.el = root;
    this.tables = {}; this.combos = {}; this.data = {};
    this.ver = -1; this.dirty = true; this.seq = 0; this.pickSeq = 0;
    $$("[data-t]", root).forEach(t => { this.tables[t.dataset.t] = new TreeTable(t, this, t.dataset.t); });
    $$(".combo[data-c]", root).forEach(c => { this.combos[c.dataset.c] = new Combo(c, () => this.fill(c.dataset.c)); });
    $$("input[data-c], select[data-c]", root).forEach(c => {
      const k = c.dataset.c;
      if (c.type === "search" || c.type === "text") c.addEventListener("input", debounce(() => this.fill(k), 250));
      else if (c.type === "number") {
        const go = debounce(() => this.fill(k), 450);
        c.addEventListener("input", go);
      } else c.addEventListener("change", () => this.fill(k));
    });
    $$(".pages", root).forEach(g => {
      $$(":scope > nav button", g).forEach(b => b.addEventListener("click", () => {
        showPage(g, b.dataset.p);
        if (g.dataset.c) this.fill(g.dataset.c);
        else store.set("page:" + g.dataset.group, b.dataset.p);
      }));
      if (!g.dataset.c) showPage(g, store.get("page:" + g.dataset.group, $(":scope > nav button", g).dataset.p));
    });
    $$("button[data-a]", root).forEach(b => b.addEventListener("click", () => this.call(b.dataset.a)));
    $$("button[data-js]", root).forEach(b => b.addEventListener("click", () => handlers[b.dataset.js](this, b)));
    $$("[data-split]", root).forEach(initSplit);
  }

  values() {
    const p = {};
    $$("[data-c]", this.el).forEach(c => {
      const k = c.dataset.c;
      // A drop-down the app hasn't filled yet has no value to send: sending "" would wipe the saved one
      if (c.classList.contains("combo")) { if (this.combos[k].opts.length) p[k] = this.combos[k].value; }
      else if (c.tagName === "SELECT" && !c.options.length) { /* not filled yet */ }
      else if (c.classList.contains("pages")) p[k] = c.dataset.cur || "";
      else if (c.type === "checkbox") p[k] = c.checked;
      else if (c.type === "number") p[k] = c.value === "" ? null : Number(c.value);
      else p[k] = c.value;
    });
    if (this.extra) Object.assign(p, this.extra());
    return p;
  }

  setControl(k, spec) {
    if (k === "h_rows") { haul.set(spec.value || []); return; }
    const c = $(`[data-c="${k}"]`, this.el);
    if (!c) return;
    if (c.classList.contains("combo")) {
      this.combos[k].setOptions(spec.options || this.combos[k].opts, spec.value);
    } else if (c.classList.contains("pages")) {
      if (spec.value) showPage(c, spec.value);
    } else if (c.tagName === "SELECT") {
      if (spec.options) {
        c.innerHTML = spec.options.map(o => `<option value="${esc(o[0])}"${o[2] ? " disabled" : ""}>${esc(o[1])}</option>`).join("");
      }
      if (spec.value !== undefined) c.value = spec.value;
      if (c.selectedIndex < 0 && c.options.length) c.selectedIndex = 0;
    } else if (c.type === "checkbox") {
      if (spec.value !== undefined) c.checked = !!spec.value;
    } else if (spec.value !== undefined && document.activeElement !== c) {
      c.value = spec.value;
    }
    if (spec.tip) (c.closest("label") || c).title = spec.tip;
  }

  async call(action, extra = {}) {
    const isFill = action === "fill";
    const seq = isFill ? ++this.seq : this.seq;
    const pseq = action === "pick" ? ++this.pickSeq : this.pickSeq;
    let res;
    try {
      res = await api(`/api/tab/${this.name}/${action}`, Object.assign(this.values(), extra));
    } catch (e) {
      this.setText("status", `Something went wrong: ${e.message}`);
      return;
    }
    if (isFill && seq !== this.seq) return;               // a newer change is on its way
    if (action === "pick" && pseq !== this.pickSeq) return;
    if (isFill) this.dirty = false;
    this.apply(res);
    if (res.poll) {
      setTimeout(() => {
        if (action === "pick" && pseq === this.pickSeq) this.call("pick", extra);
        else if (action !== "pick" && seq === this.seq) this.call("poll");
      }, res.poll);
    }
    return res;
  }

  fill(changed = "") { return this.call("fill", { _changed: changed }); }
  pick(table, id) { return this.call("pick", { table, id }); }
  double(table, id) { (doubles[this.name] || {})[table]?.(this, id); }

  setText(k, v) { $$(`[data-x="${k}"]`, this.el).forEach(e => { e.textContent = v; }); }

  apply(res) {
    for (const [k, v] of Object.entries(res.controls || {})) this.setControl(k, v);
    for (const [k, v] of Object.entries(res.tables || {})) this.tables[k]?.set(v);
    for (const [k, v] of Object.entries(res.html || {})) $$(`[data-h="${k}"]`, this.el).forEach(e => { e.innerHTML = v; });
    for (const [k, v] of Object.entries(res.text || {})) this.setText(k, v);
    for (const [k, v] of Object.entries(res.tips || {})) $$(`[data-x="${k}"], [data-l="${k}"]`, this.el).forEach(e => { e.title = v; });
    for (const [k, v] of Object.entries(res.labels || {})) $$(`[data-l="${k}"]`, this.el).forEach(e => { e.textContent = v; });
    for (const [k, v] of Object.entries(res.show || {})) $$(`[data-s="${k}"]`, this.el).forEach(e => { e.hidden = !v; });
    for (const [g, p] of Object.entries(res.page || {})) { const ge = $(`.pages[data-group="${g}"]`, this.el); if (ge) showPage(ge, p); }
    Object.assign(this.data, res.data || {});
    if (res.haul) haul.update(res.haul);
    for (const [t, id] of Object.entries(res.select || {})) {
      const tt = this.tables[t];
      if (!tt) continue;
      if (id === "first") tt.selectFirst(); else tt.highlight(id);
    }
    if (res.message) message(res.message);
  }

  selectionChanged(table) {
    if (this.name === "fleet" && table === "ships") {
      const n = this.tables.ships.selected().length;
      $$("[data-needs]", this.el).forEach(b => { b.disabled = b.dataset.needs === "one" ? n !== 1 : n < 1; });
    }
    if (this.name === "ccu" && table === "targets") {
      const none = targetIndex(this) == null;
      $$("[data-needs]", this.el).forEach(b => { b.disabled = none; });
    }
  }
}

function showPage(group, p) {
  const buttons = $$(":scope > nav button", group);
  if (!buttons.some(b => b.dataset.p === p)) p = buttons[0].dataset.p;
  buttons.forEach(b => b.classList.toggle("on", b.dataset.p === p));
  $$(":scope > .pane", group).forEach(x => x.classList.toggle("on", x.dataset.pane === p));
  group.dataset.cur = p;
  syncSub();
}

/* ---------------------------------------------------------------- tab groups
   A header button with several tabs (data-tab="trade money") shows them as one: a row of sub-tabs at
   the top of each, made of every member's own pages (Trade routes, Sell my cargo, Missions, ...) or,
   for a member without pages, the member itself (its data-label). Each member keeps its own view. */

let subEntries = [];

const headOf = name => $(`#tabs button[data-tab~="${name}"]`);
const topPages = name => $(':scope > .pages[data-c="page"]', tabs[name].el);

function initGroups() {
  for (const b of $$("#tabs button")) {
    const members = b.dataset.tab.split(" ");
    if (members.length < 2) continue;
    const entries = [];
    for (const m of members) {
      const pg = topPages(m);
      if (pg) {
        const nav = $(":scope > nav", pg);
        nav.classList.add("merged");
        $$("button", nav).forEach(x => entries.push({ tab: m, page: x.dataset.p, label: x.textContent }));
      } else entries.push({ tab: m, page: null, label: tabs[m].el.dataset.label || m });
    }
    for (const m of members) {
      const nav = el("nav", { class: "subtabs" });
      for (const e of entries) {
        const x = el("button", { onclick: () => showSub(e) }, e.label);
        x.entry = e;
        nav.append(x);
      }
      tabs[m].el.prepend(nav);
    }
    subEntries.push(...entries);
  }
}

function showSub(e) {
  showTab(e.tab, false);
  if (e.page) showPage(topPages(e.tab), e.page);
  tabs[e.tab].fill(e.page ? "page" : "");
}

function syncSub() {
  if (!current) return;
  $$(`main > .tab[data-tab="${current}"] > .subtabs button`).forEach(x => {
    const e = x.entry;
    x.classList.toggle("on", e.tab === current && (!e.page || topPages(e.tab).dataset.cur === e.page));
  });
}

/* ---------------------------------------------------------------- precision jump (Aaron Halo) */

// Where to cut quantum travel between two anchors to drop into a band of the Aaron Halo, Stanton's
// asteroid belt: a ring around the star. The jump runs in a straight line, so the drop-out is where that
// line first meets the band's peak radius; the coordinate to watch (r_DisplayInfo 1 shows it in metres)
// is the one changing fastest along the route. The data (pjump.json): anchors by Jordessey via VerseBase,
// band survey by cstone.space.
const fmt = n => Number(n).toLocaleString("en-GB");
const pjump = {
  data: null,
  async load() {
    if (!this.data) this.data = await fetch("pjump.json").then(r => r.json());
    return this.data;
  },

  // The first point (0..1 along a→b) where the line is r metres from the star, or null
  cross(a, b, r) {
    const d = [b.x - a.x, b.y - a.y, b.z - a.z], q = [a.x, a.y, a.z];
    const A = d[0] ** 2 + d[1] ** 2 + d[2] ** 2, B = 2 * (q[0] * d[0] + q[1] * d[1] + q[2] * d[2]);
    const C = q[0] ** 2 + q[1] ** 2 + q[2] ** 2 - r * r, disc = B * B - 4 * A * C;
    if (!A || disc < 0) return [];
    const s = Math.sqrt(disc);
    return [(-B - s) / (2 * A), (-B + s) / (2 * A)].filter(u => u > 1e-10 && u <= 1 + 1e-10).sort((x, y) => x - y);
  },
  at(a, b, u) { return { x: a.x + (b.x - a.x) * u, y: a.y + (b.y - a.y) * u, z: a.z + (b.z - a.z) * u }; },

  solve(a, b, band) {
    const d = { x: b.x - a.x, y: b.y - a.y, z: b.z - a.z };
    const len = Math.hypot(d.x, d.y, d.z);
    if (!len) return { error: "From and To are the same place." };
    const us = this.cross(a, b, band.peak * 1000);
    if (!us.length) {
      const t = Math.max(0, Math.min(1, -(a.x * d.x + a.y * d.y + a.z * d.z) / (len * len)));
      const p = this.at(a, b, t), far = Math.max(Math.hypot(a.x, a.y, a.z), Math.hypot(b.x, b.y, b.z));
      return { error: `This jump never reaches ${band.name} (${fmt(band.peak)} km from the star): it runs from `
        + `${fmt(Math.round(Math.hypot(p.x, p.y, p.z) / 1000))} to ${fmt(Math.round(far / 1000))} km out.` };
    }
    // How near the whole jump passes the star: the game won't plot a jump through it
    const t = Math.max(0, Math.min(1, -(a.x * d.x + a.y * d.y + a.z * d.z) / (len * len)));
    const c = this.at(a, b, t), starKm = Math.hypot(c.x, c.y, c.z) / 1000;
    const u = us[0], p = this.at(a, b, u), axis = Math.abs(d.x) >= Math.abs(d.y) ? "x" : "y";
    const rlen = Math.hypot(p.x, p.y, p.z);
    // How straight on it crosses: 1 = straight out from the star, 0 = along the belt
    const f = Math.abs((d.x * p.x + d.y * p.y + d.z * p.z) / (len * rlen));
    const near = (r, u0) => { const xs = this.cross(a, b, r * 1000); return xs.length ? xs.reduce((m, x) => Math.abs(x - u0) < Math.abs(m - u0) ? x : m) : null; };
    const ui = near(band.inner, u), uo = near(band.outer, u);
    const edges = [ui, uo].filter(x => x != null).sort((x, y) => x - y).map(x => this.at(a, b, x)[axis]);
    return {
      u, p, axis, rising: d[axis] >= 0, trig: p[axis], f, angle: Math.acos(Math.min(1, f)) * 180 / Math.PI,
      margin: f >= 0.5 ? ["High", "ok"] : f >= 0.25 ? ["Moderate", "warn"] : ["Skims the band", "bad"],
      starKm, zKm: Math.abs(p.z) / 1000, km: len / 1000 * u, leftKm: len / 1000 * (1 - u),
      inside: (band.outer - band.inner) / Math.max(f, 0.01),     // km of the route inside the band
      edges: edges.length === 2 ? edges : null,
    };
  },

  NEAR_STAR_KM: 9e6,       // a jump passing nearer the star than this may not plot: not suggested, and warned of

  height(zKm, half) { return zKm <= half * 0.6 ? ["Well inside", "ok"] : zKm <= half ? ["Near the edge", "warn"] : ["Above or below the belt", "bad"]; },

  // The routes to a band with the most margin
  best(band, n = 6) {
    const A = this.data.anchors, out = [];
    for (const a of A) for (const b of A) {
      if (a === b || (a.x === b.x && a.y === b.y)) continue;
      const s = this.solve(a, b, band);
      if (!s.error && s.zKm <= this.data.beltHalfHeightKm * 0.6 && s.starKm >= this.NEAR_STAR_KM) out.push({ a, b, s });
    }
    // one route from each place (a station and its planet are one place), for a choice of where to start
    const seen = new Set();
    return out.sort((x, y) => y.s.f - x.s.f || x.s.km - y.s.km)
      .filter(r => { const k = `${r.a.x},${r.a.y}`; if (seen.has(k)) return false; seen.add(k); return true; }).slice(0, n);
  },

  async open() {
    let D;
    try { D = await this.load(); } catch (e) { return message(`Couldn't load the route data: ${e.message}`, "Precision jump"); }
    const saved = store.get("pjump", {});
    const select = (id) => {
      const s = el("select", { id });
      for (const g of ["Planets", "Moons", "Lagrange points", "Stations"]) {
        const og = el("optgroup", { label: g });
        D.anchors.forEach((a, i) => { if (a.group === g) og.append(el("option", { value: i }, a.name)); });
        s.append(og);
      }
      return s;
    };
    const from = select("pj-from"), to = select("pj-to");
    const band = el("select", {});
    D.bands.forEach((b, i) => band.append(el("option", { value: i }, `${b.name} · ${b.density.replace("-", " ")} density · ${fmt(b.peak)} km`)));
    const idx = (n, dflt) => { const i = D.anchors.findIndex(a => a.name === n); return i >= 0 ? i : dflt; };
    from.value = idx(saved.from || "microTech", 0);
    to.value = idx(saved.to || "Hurston", 1);
    band.value = Math.min(D.bands.length - 1, saved.band ?? 4);
    const swap = el("button", { title: "Swap From and To", onclick: () => { [from.value, to.value] = [to.value, from.value]; show(); } }, "⇄");
    const out = el("div", { class: "pj-out" });
    const body = el("div", { class: "pj" },
      el("div", { class: "pick" },
        el("label", { for: "pj-from" }, "From"), from, swap,
        el("label", { for: "pj-to" }, "Quantum to"), to, el("span"),
        el("label", {}, "Halo band"), band, el("span")),
      out,
      el("div", { class: "pj-note" }, "In game: open the console (`), type ", el("b", {}, "r_DisplayInfo 1"),
        " to show your position, set your quantum target and jump; cut the drive when the coordinate reaches the value. "
        + "Stations count as their planet's centre. Route method and positions by Jordessey (via VerseBase), band survey by "
        + "cstone.space, as of patch 4.10.3: a patch can move things, so check the first jump."));

    const show = () => {
      store.set("pjump", { from: D.anchors[from.value].name, to: D.anchors[to.value].name, band: +band.value });
      const a = D.anchors[from.value], b = D.anchors[to.value], bd = D.bands[band.value];
      const s = this.solve(a, b, bd);
      out.innerHTML = "";
      if (s.error) {
        out.append(el("p", { class: "err" }, s.error + " Try another route below."));
      } else {
        const ax = s.axis.toUpperCase(), value = fmt(Math.round(s.trig));
        const copy = el("button", { onclick: () => navigator.clipboard.writeText(String(Math.round(s.trig)))
          .then(() => { copy.textContent = "Copied"; }, () => { copy.textContent = "Couldn't copy"; }) }, "Copy");
        const h = this.height(s.zKm, D.beltHalfHeightKm);
        out.append(
          el("div", { class: "trig" },
            el("div", { class: "sub" }, `Cut the drive as ${ax} ${s.rising ? "rises" : "falls"} to`),
            el("div", { class: "big" }, `${ax} = ${value} `, copy),
            el("div", { class: "sub" }, `metres, as r_DisplayInfo shows it · ${fmt(Math.round(s.km))} km into the `
              + `${fmt(Math.round(s.km + s.leftKm))} km jump`)),
          el("div", { class: "facts" },
            el("span", {}, "Margin for error"), el("span", {}, el("b", { class: s.margin[1] }, s.margin[0]),
              ` · crosses ${Math.round(s.angle)}° off straight out · about ${fmt(Math.round(s.inside))} km of the route is inside the band`),
            el("span", {}, "Height in the belt"), el("span", {}, el("b", { class: h[1] }, h[0]),
              ` · ${fmt(Math.round(s.zKm))} km off the middle (the belt is ±${fmt(D.beltHalfHeightKm)} km)`),
            ...(s.starKm < this.NEAR_STAR_KM ? [el("span", {}, "Route"), el("span", {}, el("b", { class: "warn" }, "Passes near the star"),
              ` · ${fmt(Math.round(s.starKm))} km from it: the game may not plot this jump`)] : []),
            ...(s.edges ? [el("span", {}, "The band runs"), el("span", {},
              `${ax} ${fmt(Math.round(s.edges[0]))} to ${fmt(Math.round(s.edges[1]))}: cut anywhere in there to land in it`)] : [])));
      }
      const rows = this.best(bd).map(r => {
        const tr = el("tr", { class: "route", title: "Use this route", onclick: () => {
          from.value = D.anchors.indexOf(r.a); to.value = D.anchors.indexOf(r.b); show(); } },
          el("td", {}, r.a.name), el("td", {}, "→ " + r.b.name), el("td", {}, r.s.margin[0]),
          el("td", {}, `${Math.round(r.s.angle)}°`), el("td", {}, `${fmt(Math.round(r.s.km / 1000))} Mm`));
        return tr;
      });
      out.append(el("div", {}, el("b", {}, `Best routes to ${bd.name}`), " (most margin first; click one to use it)",
        el("table", {}, el("tr", {}, el("th", {}, "From"), el("th", {}, "Quantum to"), el("th", {}, "Margin"),
          el("th", {}, "Angle"), el("th", {}, "Jump to the cut")), ...rows)));
    };
    for (const s of [from, to, band]) s.addEventListener("change", show);
    show();
    await dialog("Precision jump · Aaron Halo", body, [["ok", "Close", true]]);
  },
};

/* ---------------------------------------------------------------- hauling: loads typed in by hand */

const haul = {
  rows: [], sel: -1, calc: [], best: -1,
  el: null,
  COLS: ["", "Load", "Crates or SCU", "Pay (aUEC)", "Minutes a trip", "Trips", "Total time", "Per hour", "Per SCU"],
  F: ["name", "cargo", "pay", "min"],
  set(rows) { this.rows = rows.map(r => ({ on: r.on ?? true, name: r.name ?? "", cargo: r.cargo ?? "", pay: r.pay ?? "", min: r.min ?? "" })); this.render(); },
  render() {
    this.el = this.el || $("#haul");
    let h = "<table><thead><tr>" + this.COLS.map((c, i) => `<th${i === 1 ? ' style="width:100%"' : ""}${i === 0 ? ' title="Show in the hold"' : ""}>${c}</th>`).join("") + "</tr></thead><tbody>";
    this.rows.forEach((r, i) => {
      const c = this.calc[i] || ["", "", "", ""];
      h += `<tr data-i="${i}" class="${i === this.sel ? "on" : ""}"><td><input type="checkbox" data-f="on" title="Show in the hold"${r.on ? " checked" : ""}></td>` +
        this.F.map(f => `<td><input data-f="${f}" value="${esc(r[f])}"${f === "pay" || f === "min" ? ' class="r" inputmode="numeric"' : f === "cargo" ? ' placeholder="4x8, 2x16 or 96"' : ""}></td>`).join("") +
        c.map((v, j) => `<td class="calc r${j === 2 && i === this.best ? " best" : ""}">${esc(v)}</td>`).join("") + "</tr>";
    });
    this.el.innerHTML = h + "</tbody></table>";
  },
  update({ calc, best }) {
    this.calc = calc; this.best = best;
    $$("tbody tr", this.el).forEach((tr, i) => {
      $$("td.calc", tr).forEach((td, j) => {
        td.textContent = (calc[i] || [])[j] || "";
        td.classList.toggle("best", j === 2 && i === best);
      });
    });
  },
  init(tab) {
    this.el = $("#haul");
    const send = debounce(() => tab.fill("h_rows"), 400);
    this.el.addEventListener("input", e => {
      const tr = e.target.closest("tr[data-i]");
      if (!tr) return;
      const f = e.target.dataset.f;
      this.rows[+tr.dataset.i][f] = f === "on" ? e.target.checked : e.target.value;
      send();
    });
    this.el.addEventListener("focusin", e => {
      const tr = e.target.closest("tr[data-i]");
      if (!tr) return;
      this.sel = +tr.dataset.i;
      $$("tbody tr", this.el).forEach((x, i) => x.classList.toggle("on", i === this.sel));
    });
    tab.extra = () => ({ h_rows: this.rows });
  },
};

/* ---------------------------------------------------------------- buttons that open forms */

const handlers = {
  async "add-ship"(tab) { shipForm(tab, null); },
  async "edit-ship"(tab) { const s = tab.tables.ships.selected(); if (s.length === 1) shipForm(tab, s[0]); },
  async "remove-ship"(tab) {
    const ids = tab.tables.ships.selected();
    if (!ids.length) return;
    const names = tab.tables.ships.flat.filter(r => ids.includes(String(r.id))).map(r => r.c[0]);
    if (await confirmBox(`Remove ${names.join(", ")} from your fleet?`, "Remove", "Remove")) {
      tab.apply(await api("/api/tab/fleet/remove", { sel: ids }));
    }
  },

  async "no-land"(tab) {
    const picked = ["salvage", "s_refine"].flatMap(t => {
      const tt = tab.tables[t];
      if (!tt) return [];
      const ids = tt.selected();
      return tt.flat.filter(r => ids.includes(String(r.id))).map(r => [String(r.id), r.c[0]]);
    });
    if (!picked.length) return message("Pick the buyers or refineries your ship can't land at in the tables first.", "Can't land here");
    const names = Object.fromEntries(picked);
    if (!await confirmBox(`Mark ${Object.values(names).join(", ")} as somewhere your ship can't land? They'll be hidden for ships its size and bigger.`, "Can't land here", "Mark")) return;
    tab.apply(await api("/api/tab/money/no_land", { sel: Object.keys(names), names }));
  },

  async "no-land-list"(tab) {
    const { form } = await api("/api/tab/money/no_land_form", {});
    if (!form.marks.length) return message("You haven't marked anywhere yet. Pick a buyer or refinery your ship can't land at and click Can't land here.", "Places I can't land");
    const list = el("div", { class: "checklist" }, form.marks.map(m =>
      el("label", {}, el("input", { type: "checkbox", "data-id": m.id, checked: true }), m.label)));
    const body = el("div", {}, el("p", {}, "Places you've marked as not fitting your ship. Untick one to show it again."), list);
    if (await dialog("Places I can't land", body, [["no", "Cancel"], ["ok", "OK", true]]) !== "ok") return;
    const keep = {};
    $$("input", list).forEach(i => { keep[i.dataset.id] = i.checked; });
    tab.apply(await api("/api/tab/money/save_no_land", { keep }));
  },

  async melts(tab) {
    const { form } = await api("/api/tab/ccu/melt_form", {});
    if (!form.pledges.length) return message("No pledges to melt: import your hangar on My fleet first (Hangar Manager carries what you paid).", "Pledges I'd melt");
    const list = el("div", { class: "checklist" }, form.pledges.map(p =>
      el("label", { title: p.tip }, el("input", { type: "checkbox", "data-id": p.id, checked: p.on }), p.label)));
    const body = el("div", {}, el("p", {}, "Melting a pledge gives back what you paid as store credit, but you lose its ships and insurance (you can buy it back later, at a price). The plan only melts what it needs, from the ones ticked here, keeping pledges with lifetime insurance if it can."), list);
    if (await dialog("Pledges I'd melt", body, [["no", "Cancel"], ["ok", "OK", true]]) !== "ok") return;
    const melt = {};
    $$("input", list).forEach(i => { melt[i.dataset.id] = i.checked; });
    tab.apply(await api("/api/tab/ccu/save_melts", { melt }));
  },

  async melting(tab) {
    const { form } = await api("/api/tab/ccu/melting_form", {});
    if (!form.pledges.length) return message("No pledges to melt: import your hangar on My fleet first (Hangar Manager carries what you paid).", "Pledges I'm melting");
    const list = el("div", { class: "checklist" }, form.pledges.map(p =>
      el("label", {}, el("input", { type: "checkbox", "data-id": p.id, checked: p.on }), p.label)));
    const body = el("div", {}, el("p", {}, "Tick the pledges you'll melt. The plan then treats their ships as gone and their value as store credit, so add the ships you want back (say, the Reclaimer from a pack) as targets. A melted pledge's insurance is lost with it."), list);
    if (await dialog("Pledges I'm melting", body, [["no", "Cancel"], ["ok", "OK", true]]) !== "ok") return;
    const melting = {};
    $$("input", list).forEach(i => { melting[i.dataset.id] = i.checked; });
    tab.apply(await api("/api/tab/ccu/save_melting", { melting }));
  },

  async "target-up"(tab) { await moveTarget(tab, -1); },
  async "target-down"(tab) { await moveTarget(tab, 1); },

  async "target-remove"(tab) {
    const index = targetIndex(tab);
    if (index == null) return;
    tab.apply(await api("/api/tab/ccu/remove_target", { index }));
  },

  async "target-from"(tab) {
    const index = targetIndex(tab);
    if (index == null) return;
    const res = await api("/api/tab/ccu/from_form", { index });
    if (res.message) return message(res.message, "Start from");
    const { form } = res;
    const sel = el("select", { style: "width:100%" }, form.options.map(o => el("option", { value: o[0] }, o[1])));
    sel.value = form.value;
    if (sel.selectedIndex < 0) sel.selectedIndex = 0;
    const body = el("div", {}, el("p", {}, `Where ${form.name} is upgraded from. Picking a target above it makes a CCU ladder: you upgrade that one into this one once you have it, so you give it up.`), sel);
    if (await dialog("Start from", body, [["no", "Cancel"], ["ok", "OK", true]]) !== "ok") return;
    tab.apply(await api("/api/tab/ccu/save_from", { index, from: sel.value }));
  },

  async packs(tab) {
    const { form } = await api("/api/tab/ccu/packs_form", {});
    const items = form.packs.map((p, i) => [String(i), p.name]);
    let cur = items.length ? "0" : null;
    const list = el("div", { class: "list" });
    const paint = () => {
      list.innerHTML = "";
      if (!items.length) list.append(el("div", { class: "dim" }, "No packs added yet."));
      items.forEach(([i, name]) => list.append(el("div", { class: i === cur ? "on" : "", onclick: () => { cur = i; paint(); },
        ondblclick: () => { cur = i; $("#modal .buttons button.primary")?.click(); } }, name)));
    };
    paint();
    const body = el("div", {}, el("p", {}, "Packs you've added by hand, for ones the Wiki's list doesn't have."), list);
    const btns = [["close", "Close"], ["remove", "Remove"], ["add", "Add a pack…"]];
    if (items.length) btns.push(["edit", "Edit…", true]); else btns[2][2] = true;
    const what = await dialog("My packs", body, btns);
    if (what === "add") return packForm(tab, form, null);
    if (what === "edit" && cur != null) return packForm(tab, form, +cur);
    if (what === "remove" && cur != null) {
      if (await confirmBox(`Remove ${form.packs[+cur].name}?`, "My packs", "Remove")) {
        tab.apply(await api("/api/tab/ccu/save_pack", { index: +cur, remove: true }));
      }
    }
  },

  async ranks(tab) {
    const { form } = await api("/api/tab/money/ranks_form", {});
    const grid = el("div", { class: "form" });
    const sels = {};
    form.givers.forEach(g => {
      const s = el("select", {}, g.options.map(o => el("option", { value: o[0] }, o[1])));
      s.value = String(g.value);
      sels[g.name] = s;
      grid.append(el("label", {}, g.name + ":"), s);
    });
    if (!form.givers.length) grid.append(el("div", { class: "hint" }, "No mission giver lists ranks in this patch."));
    const body = el("div", {}, el("p", {}, "Pick your rank with each mission giver (mobiGlas → Reputation). Contracts needing a higher rank are hidden while Only ones I can take is ticked. Givers left on New (0 rep) count as a fresh start."), grid);
    if (await dialog("My reputation", body, [["no", "Cancel"], ["ok", "OK", true]]) !== "ok") return;
    const ranks = {};
    for (const [n, s] of Object.entries(sels)) ranks[n] = +s.value;
    tab.apply(await api("/api/tab/money/save_ranks", { ranks }));
  },

  "haul-add"(tab) { haul.rows.push({ on: true, name: "", cargo: "", pay: "", min: "" }); haul.sel = haul.rows.length - 1; haul.render(); tab.fill("h_rows").then(() => $$("#haul tbody tr input[data-f=name]")[haul.sel]?.focus()); },
  "haul-remove"(tab) { if (haul.sel < 0 || haul.sel >= haul.rows.length) return; haul.rows.splice(haul.sel, 1); haul.sel = -1; haul.render(); tab.fill("h_rows"); },

  "job-add"(tab) { jobForm(tab, null); },
  "job-edit"(tab) {
    const s = tab.tables.r_jobs.selected();
    if (s.length !== 1) return message("Pick one job in the table to change it.", "Refinery jobs");
    jobForm(tab, s[0]);
  },
  async "job-collect"(tab) {
    const sel = tab.tables.r_jobs.selected();
    if (!sel.length) return message("Pick the jobs you've collected in the table first.", "Refinery jobs");
    tab.apply(await api("/api/tab/money/job_collect", { sel }));
  },
  async "job-remove"(tab) {
    const sel = tab.tables.r_jobs.selected();
    if (!sel.length) return;
    if (!await confirmBox(`Remove ${sel.length === 1 ? "this job" : `these ${sel.length} jobs`} from the list?`, "Refinery jobs", "Remove")) return;
    tab.apply(await api("/api/tab/money/job_remove", { sel }));
  },

  async "strata-key"(tab) {
    const { form } = await api("/api/tab/money/strata_form", {});
    const input = el("input", { type: "password", placeholder: form.has ? `Saved: ${form.masked}` : "celd_…", autocomplete: "off", spellcheck: "false" });
    input.style.width = "100%";
    const body = el("div", {},
      el("p", {}, "Strata's free API says where each ore is found and how much of the rocks there hold it. Each user needs their own key: sign in at ",
        el("a", { href: form.url, target: "_blank", rel: "noopener" }, "strata.celd.space/api-keys"),
        " with Discord, make a key and paste it here."),
      el("p", { class: "hint" }, "The key stays in this PC's settings file and is only sent to Strata. Its terms: free, non-commercial use only."),
      input);
    const btns = [["no", "Cancel"]];
    if (form.has) btns.push(["remove", "Remove key"]);
    btns.push(["ok", "Save", true]);
    for (;;) {
      const what = await dialog("Strata key", body, btns);
      if (what === "remove") { tab.apply(await api("/api/tab/money/save_strata_key", { key: "" })); return; }
      if (what !== "ok") return;
      if (!input.value.trim()) return;
      const res = await api("/api/tab/money/save_strata_key", { key: input.value });
      if (!res.tables) { await message(res.message, "Strata key"); continue; }
      tab.apply(res);
      return;
    }
  },

  "precision-jump"() { pjump.open(); },
  "open-site"(tab, b) { if (/^https:\/\//.test(b.dataset.url || "")) window.open(b.dataset.url, "_blank", "noopener"); },
  "go-sell"() { showSub({ tab: "trade", page: "sell" }); },

  "open-post"(tab) { if (tab.data.o_url) window.open(tab.data.o_url, "_blank", "noopener"); },
  "to-finder"(tab) {
    const name = tab.data.o_item;
    if (!name) return;
    const f = tabs.finder;
    $('[data-c="source"]', f.el).value = "";
    $('[data-c="section"]', f.el).value = "";
    $('[data-c="search"]', f.el).value = name;
    showTab("finder", false);
    f.fill("search");
  },
  "to-craft"(tab) {
    const name = tab.data.craft;
    if (!name) return;
    const c = tabs.crafting;
    $('[data-c="unlockable"]', c.el).checked = false;     // default blueprints have no missions
    $('[data-c="owned"]', c.el).value = "";               // nor would one hidden by the owned filter
    $('[data-c="search"]', c.el).value = name;
    showTab("crafting", false);
    c.fill("search");
  },
};

const doubles = {
  fleet: { ships: tab => handlers["edit-ship"](tab) },
  finder: { market: (tab, url) => { if (/^https:\/\//.test(url)) window.open(url, "_blank", "noopener"); } },
  money: { orders: tab => handlers["open-post"](tab), r_jobs: (tab, id) => jobForm(tab, id) },
};

async function shipForm(tab, index) {
  const { form } = await api("/api/tab/fleet/ship_form", { index: index == null ? null : +index });
  const shipBox = el("div", { class: "combo" });
  const combo = new Combo(shipBox, () => {}, true);
  combo.setOptions(form.ships, form.vehicle);
  if (!form.vehicle) combo.input.value = form.name;
  const nick = el("input", { type: "text", value: form.nickname });
  const source = el("select", {}, form.sources.map(s => el("option", { value: s }, s)));
  source.value = form.source;
  const insId = "ins-list";
  const ins = el("input", { type: "text", value: form.insurance, list: insId });
  const insList = el("datalist", { id: insId }, form.insurances.map(s => el("option", { value: s })));
  const pledge = el("input", { type: "text", value: form.pledge });
  const cost = el("input", { type: "text", value: form.cost, placeholder: "e.g. $45.00 USD, or the aUEC you paid" });
  const grid = el("div", { class: "form" },
    el("label", {}, "Ship:"), shipBox,
    el("label", {}, "Name you gave it:"), nick,
    el("label", {}, "Got it from:"), source,
    el("label", {}, "Insurance:"), ins, insList,
    el("label", {}, "Pledge / note:"), pledge,
    el("label", {}, "Paid:"), cost);
  for (;;) {
    if (await dialog(form.edit ? "Edit ship" : "Add ship", grid, [["no", "Cancel"], ["ok", "OK", true]]) !== "ok") return;
    combo.close(true);
    const res = await api("/api/tab/fleet/save_ship", {
      index: index == null ? null : +index, vehicle: combo.value, name: combo.text(), nickname: nick.value,
      source: source.value, insurance: ins.value, pledge: pledge.value, cost: cost.value,
    });
    if (res.message && !res.tables) { await message(res.message); continue; }
    tab.apply(res);
    return;
  }
}

async function jobForm(tab, id) {
  const { form } = await api("/api/tab/money/job_form", { id });
  const j = form.job || { refinery: "", where: "", method: "", items: [], cost: "", note: "", hours: "", minutes: "" };
  const refBox = el("div", { class: "combo" });
  const ref = new Combo(refBox, () => {}, true);
  ref.setOptions(form.refineries, j.refinery);
  if (!j.refinery) ref.input.value = j.where;
  const method = el("input", { type: "text", value: j.method, list: "job-methods", placeholder: "optional" });
  const methods = el("datalist", { id: "job-methods" }, form.methods.map(m => el("option", { value: m })));
  const mats = el("datalist", { id: "job-mats" }, form.materials.map(m => el("option", { value: m[1] })));
  const ids = Object.fromEntries(form.materials.map(m => [m[1].toLowerCase(), m[0]]));
  const lines = el("div", { class: "joblines" });
  const addLine = (name = "", scu = "") => {
    const row = el("div", { class: "row-flex" },
      el("input", { type: "text", value: name, list: "job-mats", placeholder: "Material, e.g. Quantainium" }),
      el("input", { type: "number", min: 0, step: "0.01", value: scu || "", placeholder: "SCU", title: "Leave empty if you don't know how much you'll get back", class: "num" }),
      el("button", { title: "Take this material out", onclick: () => { row.remove(); if (!lines.children.length) addLine(); } }, "×"));
    lines.append(row);
    return row;
  };
  j.items.forEach(it => addLine(it.name, it.scu));
  if (!j.items.length) addLine();
  const more = el("button", { onclick: () => $("input", addLine()).focus() }, "Add material");
  const hours = el("input", { type: "number", min: 0, value: j.hours, class: "num" });
  const mins = el("input", { type: "number", min: 0, max: 59, value: j.minutes, class: "num" });
  let newTime = !form.job;
  [hours, mins].forEach(i => i.addEventListener("input", () => { newTime = true; }));
  const cost = el("input", { type: "number", min: 0, value: j.cost, placeholder: "aUEC, optional" });
  const note = el("input", { type: "text", value: j.note, placeholder: "optional, e.g. whose ore it is" });
  const grid = el("div", { class: "form" },
    el("label", {}, "Refinery:"), refBox,
    el("label", {}, "Materials:"), el("div", {}, lines, more), mats,
    el("label", {}, "Time left:"), el("div", { class: "row-flex" }, hours, " h ", mins, " min"),
    el("label", {}, "Cost:"), cost,
    el("label", {}, "Method:"), method, methods,
    el("label", {}, "Note:"), note,
    el("div", { class: "hint" }, "Only the refinery and the time left are needed. Add the materials, their SCU and the cost if you know them, now or later with Edit: worth and profit show once a job has SCU."));
  for (;;) {
    if (await dialog(form.job ? "Edit refinery job" : "Add refinery job", grid, [["no", "Cancel"], ["ok", "Save", true]]) !== "ok") return;
    ref.close(true);
    const items = $$(".row-flex", lines).map(r => {
      const [n, s] = $$("input", r);
      return { name: n.value.trim(), scu: s.value, mat: ids[n.value.trim().toLowerCase()] || "" };
    });
    const res = await api("/api/tab/money/save_job", {
      id, refinery: ref.value, where: ref.text(), method: method.value, items, hours: hours.value, minutes: mins.value,
      new_time: newTime, cost: cost.value, note: note.value,
    });
    if (res.message && !res.tables) { await message(res.message, "Refinery job"); continue; }
    tab.apply(res);
    // Asked once, on a click: a Windows notification when a job is ready, while the app is open
    if (window.Notification && Notification.permission === "default") Notification.requestPermission().catch(() => {});
    return;
  }
}

/* A refinery job's time left counts down while the page is open, and the page says when one is ready */
const due = {
  told: new Set(store.get("jobs-told", [])),
  tick() {
    const jobs = tabs.money?.data.r_due || [];
    const now = Date.now() / 1000;
    const fresh = jobs.filter(j => j[1] <= now && !this.told.has(j[0]));
    if (!fresh.length) return;
    fresh.forEach(j => this.told.add(j[0]));
    // Forget the jobs that are gone, so the list doesn't grow for ever
    const live = new Set(jobs.map(j => j[0]));
    this.told = new Set([...this.told].filter(k => live.has(k)));
    store.set("jobs-told", [...this.told]);
    tabs.money.call("jobs");
    const text = fresh.map(j => `${j[3]} at ${j[2]}`).join("\n");
    if (window.Notification && Notification.permission === "granted") {
      try { new Notification("Refinery job ready", { body: text, icon: "icon.png" }); return; } catch { /* fall through */ }
    }
    toast(`Refinery job ready: ${text.replace(/\n/g, "; ")}`);
  },
};

function toast(text) {
  const t = el("div", { class: "toast", title: "Click to close", onclick: () => t.remove() }, text);
  document.body.append(t);
  setTimeout(() => t.remove(), 30000);
}

/* The target picked in the CCU planner's list (any row of its tree picks it), or null */
function targetIndex(tab) {
  const m = /^t(\d+)/.exec(tab.tables.targets?.selected()[0] || "");
  return m ? +m[1] : null;
}

async function moveTarget(tab, by) {
  const index = targetIndex(tab);
  if (index == null) return;
  tab.apply(await api("/api/tab/ccu/move_target", { index, by }));
}

async function packForm(tab, form, index) {
  const p = index == null ? { name: "", price: 0, warbond: false, ships: [] } : form.packs[index];
  const names = Object.fromEntries(form.ships);
  let ships = [...p.ships];
  let cur = -1;
  const name = el("input", { type: "text", value: p.name, placeholder: "e.g. Dominus Pack" });
  const price = el("input", { type: "number", min: 0, step: "0.01", value: p.price });
  const wb = el("input", { type: "checkbox", checked: p.warbond });
  const shipBox = el("div", { class: "combo" });
  const combo = new Combo(shipBox, () => {});
  combo.setOptions(form.ships, "");
  const list = el("div", { class: "list" });
  const paint = () => {
    list.innerHTML = "";
    ships.forEach((v, i) => list.append(el("div", { class: i === cur ? "on" : "", onclick: () => { cur = i; paint(); } }, names[v] || v)));
  };
  paint();
  const add = el("button", { onclick: () => { if (combo.value) { ships.push(combo.value); combo.set(""); paint(); } } }, "Add");
  const rm = el("button", { onclick: () => { if (cur >= 0) { ships.splice(cur, 1); cur = -1; paint(); } } }, "Remove");
  const grid = el("div", { class: "form" },
    el("label", {}, "Pack:"), name,
    el("label", {}, "Store price (USD):"), price,
    el("span", {}), el("label", { class: "check" }, wb, " Warbond (new money only)"),
    el("label", {}, "Ship:"), el("div", { class: "row-flex" }, shipBox, add, rm),
    el("label", {}, "Ships in it:"), list,
    el("div", { class: "hint" }, "For a pack the Wiki's list doesn't have: copy its ships and price from the RSI pledge store. Items that aren't ships can be left out."));
  shipBox.style.flex = "1";
  for (;;) {
    if (await dialog(index == null ? "Add pack" : "Edit pack", grid, [["no", "Cancel"], ["ok", "OK", true]]) !== "ok") return;
    const res = await api("/api/tab/ccu/save_pack", { index, old_name: index == null ? "" : p.name, name: name.value, price: +price.value || 0, warbond: wb.checked, ships });
    if (res.message && !res.tables) { await message(res.message, "Pack"); continue; }
    tab.apply(res);
    return;
  }
}

/* ---------------------------------------------------------------- start */

const tabs = {};
let current = "";

function showTab(name, fill = true) {
  if (!tabs[name]) name = "fleet";
  current = name;
  const head = headOf(name);
  $$("#tabs button").forEach(b => b.classList.toggle("on", b === head));
  $$("main > .tab").forEach(t => t.classList.toggle("on", t.dataset.tab === name));
  store.set("group:" + head.dataset.tab, name);
  api("/api/ui", { tab: name }).catch(() => {});
  syncSub();
  if (fill && tabs[name].dirty) tabs[name].fill();
}

// A header button opens the member of its group you were on last
function showHead(b) {
  const members = b.dataset.tab.split(" ");
  const last = store.get("group:" + b.dataset.tab, members[0]);
  showTab(members.includes(last) ? last : members[0]);
}

async function poll() {
  let st;
  try {
    st = await api("/api/status");
    $("#offline").hidden = true;
  } catch {
    $("#offline").hidden = false;
    setTimeout(poll, 3000);
    return;
  }
  let busy = false;
  const heads = new Map();     // header button -> [busy, error, tip], over every tab it shows
  for (const [name, s] of Object.entries(st)) {
    const t = tabs[name];
    if (!t) continue;
    const h = heads.get(headOf(name)) || [false, false, []];
    h[0] = h[0] || s.busy;
    h[1] = h[1] || (!s.busy && !!s.err && !s.ready);
    if (s.busy ? s.msg : s.err) h[2].push(s.busy ? s.msg : `Couldn't download: ${s.err}`);
    heads.set(headOf(name), h);
    busy = busy || s.busy || !s.ready;
    if (s.busy && s.msg && name === current) t.setText("status", s.msg);
    if (s.ver !== t.ver) {
      t.ver = s.ver;
      t.dirty = true;
      if (name === current) t.fill();
    }
  }
  for (const [b, [isBusy, err, tip]] of heads) {
    b.classList.toggle("busy", isBusy);
    b.classList.toggle("err", !isBusy && err);
    b.title = tip.join("\n");
  }
  setTimeout(poll, busy ? 600 : 4000);
}

async function start() {
  for (const sec of $$("main > .tab")) tabs[sec.dataset.tab] = new Tab(sec.dataset.tab, sec);
  initGroups();
  haul.init(tabs.money);
  setInterval(() => due.tick(), 5000);
  // Time left moves on while the Refinery jobs page is in view
  setInterval(() => { if (current === "money" && $('.pages[data-group="moneypage"]').dataset.cur === "refinery" && $("#modal").hidden) tabs.money.call("jobs"); }, 30000);
  $$("#tabs button").forEach(b => b.addEventListener("click", () => showHead(b)));
  let init;
  try {
    init = await api("/api/init");
  } catch {
    $("#offline").hidden = false;
    return;
  }
  $("#author").textContent = init.author;
  document.title = `Verse Quartermaster by ${init.author}`;
  for (const [name, cs] of Object.entries(init.controls)) {
    for (const [k, v] of Object.entries(cs)) tabs[name]?.setControl(k, v);
  }
  tabs.money.call("jobs");     // after the saved settings are in the checkboxes
  // The tab you were on: saved by name (older versions saved the header button's text)
  const old = $$("#tabs button").find(b => b.textContent === init.tab);
  showTab(tabs[init.tab] ? init.tab : old ? old.dataset.tab.split(" ")[0] : "fleet", false);
  poll();
  switches();
  $("#quit").addEventListener("click", async () => {
    if (!confirm("Quit Verse Quartermaster? Sale alerts and the game-following parts stop until you run it again.")) return;
    await api("/api/quit", {}).catch(() => {});
    $("#offline").hidden = false;
  });
}

// The header's Game companion, Scan overlay, SignalRGB and Discord switches (game_companion.py's
// "enabled", "overlay", "signalrgb" and "discord")
async function switches() {
  const comp = $("#sw-companion"), rgb = $("#sw-signalrgb"), ov = $("#sw-overlay"), disc = $("#sw-discord");
  const show = s => {
    comp.checked = !!s.enabled;
    rgb.checked = !!s.signalrgb;
    ov.checked = !!s.overlay;
    disc.checked = !!s.discord;
    for (const sw of [rgb, ov, disc]) sw.closest("label").classList.toggle("off", !s.enabled);   // nothing while it's off
  };
  const send = async body => {
    try { show(await api("/api/game/switches", body)); }
    catch (e) { alert(`Couldn't change that: ${e.message}`); show(await api("/api/game").catch(() => ({}))); }
  };
  comp.addEventListener("change", () => send({ enabled: comp.checked }));
  rgb.addEventListener("change", () => send({ signalrgb: rgb.checked }));
  ov.addEventListener("change", () => send({ overlay: ov.checked }));
  disc.addEventListener("change", () => send({ discord: disc.checked }));
  show(await api("/api/game").catch(() => ({})));
}

start();
