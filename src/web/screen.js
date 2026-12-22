/* The cockpit data screen. The app (screen.py) works out each page as a list of shapes and text on a
   1024x600 grid; this draws the list: panels and pictures at the back, shapes in one SVG, text on top.
   Colours come as names ("mk" is the main colour, ice blue, "red", "dim"...), "#rrggbb", or "~a~b~t" (t of
   the way from a to b), or "%a%c" (c, see-through: a of 1 is solid). It asks for a new list twice a second. */
"use strict";
const $ = s => document.querySelector(s);
const stage = $("#stage"), draw = $("#draw");
const esc = s => String(s).replace(/[&<>"]/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" })[c]);

function col(c) {
  if (!c) return "none";
  if (c[0] === "#") return c;
  if (c[0] === "~") {
    const [, a, b, t] = c.split("~");
    return `color-mix(in srgb, ${col(a)}, ${col(b)} ${Math.round(+t * 100)}%)`;
  }
  if (c[0] === "%") {
    const [, a, b] = c.split("%");
    return `color-mix(in srgb, ${col(b)} ${Math.round(+a * 100)}%, transparent)`;
  }
  return `var(--c-${c})`;
}

// Fit the 1024x600 stage to the window (the 7" screen is exactly that; elsewhere it scales)
function fit() {
  const s = Math.min(innerWidth / 1024, innerHeight / 600);
  stage.style.transform = `translate(${(innerWidth - 1024 * s) / 2}px, ${(innerHeight - 600 * s) / 2}px) scale(${s})`;
}
addEventListener("resize", fit);
fit();

// ---- shapes ----
function arcPath(cx, cy, r, from, extent) {      // degrees, counter-clockwise from 3 o'clock, extent < 0 is clockwise
  const p = a => [cx + r * Math.cos(a * Math.PI / 180), cy - r * Math.sin(a * Math.PI / 180)];
  const [x0, y0] = p(from), [x1, y1] = p(from + extent);
  return `M${x0.toFixed(1)} ${y0.toFixed(1)} A${r} ${r} 0 ${Math.abs(extent) > 180 ? 1 : 0} ${extent < 0 ? 1 : 0} ${x1.toFixed(1)} ${y1.toFixed(1)}`;
}

function svgOf(item) {
  const [k] = item;
  if (k === "r") {
    const [, x0, y0, x1, y1, fill, line, w] = item;
    return `<rect x="${x0}" y="${y0}" width="${x1 - x0}" height="${y1 - y0}" style="fill:${col(fill)};stroke:${col(line)};stroke-width:${line ? w : 0}"/>`;
  }
  if (k === "l") {
    const [, pts, c, w] = item;
    return `<polyline points="${pts.join(" ")}" style="fill:none;stroke:${col(c)};stroke-width:${w}"/>`;
  }
  if (k === "o") {
    const [, x0, y0, x1, y1, fill, line] = item;
    return `<ellipse cx="${(x0 + x1) / 2}" cy="${(y0 + y1) / 2}" rx="${(x1 - x0) / 2}" ry="${(y1 - y0) / 2}" style="fill:${col(fill)};stroke:${col(line)}"/>`;
  }
  if (k === "p") {
    const [, pts, fill, line, w, dash] = item;
    return `<polygon points="${pts.join(" ")}" style="fill:${col(fill)};stroke:${col(line)};stroke-width:${line ? w : 0};stroke-linejoin:round${dash ? `;stroke-dasharray:${dash.join(" ")}` : ""}"/>`;
  }
  if (k === "arc") {      // a 270° gauge, open at the bottom, filling clockwise
    const [, cx, cy, r, frac, c, w] = item;
    let s = `<path d="${arcPath(cx, cy, r, 225, -270)}" style="fill:none;stroke:var(--c-track);stroke-width:${w}"/>`;
    if (frac > 0.002) s += `<path d="${arcPath(cx, cy, r, 225, -270 * Math.min(frac, 1))}" style="fill:none;stroke:${col(c)};stroke-width:${w}"/>`;
    for (let i = 0; i < 11; i++) {
      const a = (225 - 27 * i) * Math.PI / 180, r0 = r + w / 2 + 3, r1 = r + w / 2 + (i % 5 ? 6 : 10);
      s += `<line x1="${(cx + r0 * Math.cos(a)).toFixed(1)}" y1="${(cy - r0 * Math.sin(a)).toFixed(1)}" x2="${(cx + r1 * Math.cos(a)).toFixed(1)}" y2="${(cy - r1 * Math.sin(a)).toFixed(1)}" style="stroke:var(--c-faint);stroke-width:${i % 5 ? 1 : 2}"/>`;
    }
    return s;
  }
  if (k === "seg") {      // a bar in segments, each swept like the tabs
    const [, x, y, w, h, frac, c, n, gap] = item;
    const k = Math.min(h * 0.45, 7), sw = (w - k - (n - 1) * gap) / n, on = frac == null ? 0 : Math.round(frac * n);
    let s = "";
    for (let i = 0; i < n; i++) {
      const a = x + i * (sw + gap), f = v => v.toFixed(1);
      s += `<polygon points="${f(a + k)} ${y} ${f(a + sw + k)} ${y} ${f(a + sw)} ${y + h} ${f(a)} ${y + h}" style="fill:${i < on ? col(c) : "var(--c-track)"}"/>`;
    }
    return s;
  }
  return "";
}

function textOf(item) {
  const [, x, y, text, font, c, anchor, width] = item;
  const cls = `t ${font} ${anchor === "nw" ? "" : anchor}${width ? " cut" : ""}`;
  const pos = `left:${x}px;top:${y}px;${width ? `max-width:${width}px;` : ""}color:${col(c)}`;
  const body = Array.isArray(text)
    ? text.map(([t, f, rc]) => `<span class="${f}" style="color:${col(rc)}">${esc(t)}</span>`).join("")
    : esc(text);
  return `<div class="${cls}" style="${pos}">${body}</div>`;
}

function panelOf([, x, y, w, h, title, acc, right, rc]) {
  const a = acc ? `--acc:${col(acc)};` : "";
  return `<div class="panel" style="${a}left:${x}px;top:${y}px;width:${w}px;height:${h}px">` +
    (title || right ? `<div class="ph"><b style="color:${acc ? col(acc) : "var(--c-text)"}">${esc(title)}</b><span style="color:${col(rc)}">${esc(right)}</span></div>` : "") +
    `</div>`;
}

function chipsOf([, x, y, chips, anchor]) {
  return `<div class="chips ${anchor}" style="left:${x}px;top:${y}px">` +
    chips.map(([t, c, lit]) => `<span class="${lit ? "lit" : ""}" style="color:${col(c)}"><em>${esc(t)}</em></span>`).join("") + `</div>`;
}

// The ship's picture: one <img> per picture, kept between redraws so it doesn't flicker
const pics = new Map();
function picOf([, cx, cy, w, h, url, n = 1, secs = 12]) {
  let im = pics.get(url);
  if (!im) {
    im = new Image(w, h);
    im.className = "holo";
    if (n > 1) {          // a strip of frames side by side: show one at a time (see sway below)
      im.style.objectFit = "none";
      Object.assign(im.dataset, { n, w, secs });
      swayOne(im);
    }
    im.src = url;
    im.onerror = () => { pics.delete(url); };     // not made yet: asked for again on a later draw
    pics.set(url, im);
    if (pics.size > 6) pics.delete(pics.keys().next().value);
  }
  im.style.left = `${cx - w / 2}px`;
  im.style.top = `${cy - h / 2}px`;
  return im;
}

// The hologram's swing: pick the frame from the clock, so redraws (which put the picture back in the page)
// don't restart it
function swayOne(im) {
  const n = +im.dataset.n, i = Math.floor(performance.now() / 1000 * n / +im.dataset.secs) % n;
  im.style.objectPosition = `${-i * +im.dataset.w}px 0`;
}
setInterval(() => { for (const im of pics.values()) if (im.dataset.n) swayOne(im); }, 100);

function render(list) {
  let back = "", shapes = "", front = "";
  const imgs = [];
  for (const it of list) {
    if (it[0] === "panel") back += panelOf(it);
    else if (it[0] === "img") imgs.push(picOf(it));
    else if (it[0] === "t") front += textOf(it);
    else if (it[0] === "chips") front += chipsOf(it);
    else shapes += svgOf(it);
  }
  draw.innerHTML = back + `<svg width="1024" height="600" viewBox="0 0 1024 600">${shapes}</svg>` + front;
  const svg = draw.querySelector("svg");
  for (const im of imgs) draw.insertBefore(im, svg);
}

// ---- the bottom bar ----
let pages = [], page = "", title = "";
function bottom(d) {
  pages = d.pages;
  page = d.page;
  title = d.head.title;
  $("#afk").hidden = d.head.afk == null;
  if (d.head.afk != null) $("#afk").textContent = `AFK ON ${Math.floor(d.head.afk / 60)}:${String(d.head.afk % 60).padStart(2, "0")}`;
  $("#lights").innerHTML = d.head.lights.map(([t, c]) => `<span style="color:${col(c)}">${esc(t)}</span>`).join("");
  const [txt, c, kind] = d.foot.left;
  const fl = $("#foot-left");
  fl.textContent = txt;
  fl.className = kind;
  fl.style.color = col(c);
  $("#foot-right").innerHTML = d.foot.parts.map(([l, v, c]) => `<span style="color:${col(c || "text")}"><i>${esc(l)}</i>${esc(v)}</span>`).join("");
  const root = document.documentElement.style;
  root.setProperty("--c-mk", d.theme[0]);
  root.setProperty("--c-mk2", d.theme[1]);
}

async function go(p) {
  page = p;
  await fetch("/api/screen/page", { method: "POST", body: JSON.stringify({ page: p }) }).catch(() => {});
  tick(true);
}
const step = n => pages.length && go(pages[(pages.indexOf(page) + n + pages.length) % pages.length]);
// the Stream Deck changes pages; a tap on the left or right third does too
stage.addEventListener("click", e => {
  const r = stage.getBoundingClientRect(), x = (e.clientX - r.left) / r.width;
  if (x < 1 / 3) step(-1);
  else if (x > 2 / 3) step(1);
});
addEventListener("keydown", e => {
  if (e.key >= "1" && e.key <= String(pages.length)) go(pages[+e.key - 1]);
  else if (e.key === "ArrowRight" || e.key === " ") step(1);
  else if (e.key === "ArrowLeft") step(-1);
});
// the pointer only shows while the mouse moves (a touch screen has none)
let hide;
addEventListener("mousemove", () => {
  document.body.classList.add("mouse");
  clearTimeout(hide);
  hide = setTimeout(() => document.body.classList.remove("mouse"), 3000);
});

function clock() { $("#clock").textContent = new Date().toTimeString().slice(0, 5); }
setInterval(clock, 1000);
clock();

// A page slides in when it's opened. The page's box moves, not what's in it: that's drawn again twice a second
let shown = null, nameOff;
function slide(p) {
  const back = pages.indexOf(p) < pages.indexOf(shown), first = shown == null;
  shown = p;
  if (first) return;
  const name = $("#name");
  name.textContent = title;
  name.hidden = false;
  clearTimeout(nameOff);
  nameOff = setTimeout(() => { name.hidden = true; }, 1000);
  if (matchMedia("(prefers-reduced-motion: reduce)").matches) return;
  name.getAnimations().forEach(a => a.cancel());
  name.animate([{ opacity: 0 }, { opacity: 1, offset: .12 }, { opacity: 1, offset: .7 }, { opacity: 0 }], { duration: 1000 });
  draw.animate([{ opacity: 0, transform: `translateX(${back ? -36 : 36}px)` }, { opacity: 1, transform: "none" }],
    { duration: 240, easing: "cubic-bezier(.2,.8,.3,1)" });
}

let timer, busy = false, asked = 0;
async function tick(now = false) {
  clearTimeout(timer);
  if (busy && !now) return;
  busy = true;
  const mine = ++asked;       // a page change asks again at once: the answer to an older request is dropped
  try {
    const r = await fetch("/api/screen", { cache: "no-store" });
    const d = await r.json();
    if (mine !== asked) return;
    $("#offline").hidden = true;
    bottom(d);
    render(d.draw);
    const al = $("#alert");        // kept between redraws, so its pulse runs on
    al.hidden = !d.alert;
    if (d.alert) al.className = d.alert;
    if (d.page !== shown) slide(d.page);
  } catch {
    if (mine === asked) $("#offline").hidden = false;
  } finally {
    if (mine === asked) {
      busy = false;
      timer = setTimeout(tick, 500);
    }
  }
}
tick();
