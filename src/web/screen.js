/* The cockpit data screen. The app (screen.py, screen_pages.py) works out each page as a list of shapes and text
   on a 1024x600 grid, or 2048x576 on a wide, short monitor (screen_edge.py); this draws the list: panels and pictures at the back, shapes in one SVG, text on top.
   Colours come as names ("mk" is the main colour, yellow, "red", "dim"...), "#rrggbb", or "~a~b~t" (t of the way
   from a to b), or "%a%c" (c, see-through: a of 1 is solid). Fonts are "b18" or "r16": bold or regular, and the
   size. It asks for a new list twice a second. */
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

// Fit the stage to the window: 1024x600 (the 7" screen is exactly that), or 2048x576 in one that's wide and short
// (a Xeneon Edge is 2560x720). Anything else scales
let wide = null, W = 1024, H = 600, scale = 1;
function fit() {
  const was = wide;
  wide = innerWidth / innerHeight > 2.6;
  [W, H] = wide ? [2048, 576] : [1024, 600];
  scale = Math.min(innerWidth / W, innerHeight / H);
  stage.classList.toggle("edge", wide);
  stage.style.transform = `translate(${(innerWidth - W * scale) / 2}px, ${(innerHeight - H * scale) / 2}px) scale(${scale})`;
  if (was !== null && was !== wide) tick(true);
}
addEventListener("resize", fit);

// ---- shapes ----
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
  if (k === "p") {
    const [, pts, fill, line, w, dash] = item;
    return `<polygon points="${pts.join(" ")}" style="fill:${col(fill)};stroke:${col(line)};stroke-width:${line ? w : 0};stroke-linejoin:round${dash ? `;stroke-dasharray:${dash.join(" ")}` : ""}"/>`;
  }
  return "";
}

const fontOf = f => `font-size:${f.slice(1)}px;font-weight:${f[0] === "b" ? 700 : 400};`;

function textOf(item) {
  const [, x, y, text, font, c, anchor, width] = item;
  const pos = `left:${x}px;top:${y}px;${fontOf(font)}${width ? `max-width:${width}px;` : ""}color:${col(c)}`;
  const body = Array.isArray(text)
    ? text.map(([t, f, rc]) => `<span style="${fontOf(f)}color:${col(rc)}">${esc(t)}</span>`).join("")
    : esc(text);
  return `<div class="t ${anchor === "nw" ? "" : anchor}${width ? " cut" : ""}" style="${pos}">${body}</div>`;
}

function panelOf([, x, y, w, h, title, kind, right, rc]) {
  return `<div class="panel ${kind}" style="left:${x}px;top:${y}px;width:${w}px;height:${h}px">` +
    (title || right ? `<div class="ph"><b>${esc(title)}</b><span style="color:${col(rc)}">${esc(right)}</span></div>` : "") +
    `</div>`;
}

// The ship's picture: one <img> per picture, kept between redraws so it doesn't flicker
const pics = new Map();
function picOf([, cx, cy, w, h, url, n = 1, most = 36, how = ""]) {
  let im = pics.get(url);
  if (!im) {
    const px = +new URL(url, location).searchParams.get("w") || w;      // made at the screen's own size, shown at the grid's
    im = new Image(px, Math.round(h * px / w));
    im.className = "holo";
    Object.assign(im.dataset, { n, w: px, most, how });
    if (n > 1) im.style.objectFit = "none";       // a strip of frames side by side: one at a time shows (see lean below)
    im.src = url;
    im.onerror = () => { pics.delete(url); };     // not made yet: asked for again on a later draw
    pics.set(url, im);
    if (pics.size > 14) pics.delete(pics.keys().next().value);
  }
  im.style.left = `${cx - im.width / 2}px`;
  im.style.top = `${cy - im.height / 2}px`;
  im.dataset.scale = w / im.width;
  lean(im);
  return im;
}

// The ship leans as you fly: banked into a turn, nose up in a climb. The app works out by how much (flight.Motion), and
// this eases the picture there. A strip has the ship drawn at every bank from left to right; a single picture is tipped
// as a flat card. Flying level, it rocks a little so that it doesn't look stuck
const still = matchMedia("(prefers-reduced-motion: reduce)"), VIEW = 52 * Math.PI / 180;     // a flat card tips as if seen from here
let bank = 0, pitch = 0, want = { bank: 0, pitch: 0 };
function lean(im) {
  const n = +im.dataset.n, most = +im.dataset.most, s = +im.dataset.scale || 1;
  if (im.dataset.how === "turn") {         // the armoured figure: it turns slowly from side to side, by the clock, so its pieces keep together
    const i = still.matches ? 5 : Math.round((Math.sin(performance.now() / 1000 * 2 * Math.PI / 14) + 1) / 2 * (n - 1));
    im.style.objectPosition = `${-i * +im.dataset.w}px 0`;
    im.style.transform = `scale(${s})`;
    return;
  }
  const tall = Math.sin(VIEW + pitch * Math.PI / 180) / Math.sin(VIEW);       // nose up shows more of its top
  if (n > 1) {
    const i = Math.round((Math.max(-1, Math.min(1, bank / most)) + 1) / 2 * (n - 1));
    im.style.objectPosition = `${-i * +im.dataset.w}px 0`;
  }
  im.style.transform = `scale(${s}, ${s * tall})` + (n > 1 ? "" : ` perspective(700px) rotateY(${bank * .7}deg)`);
}
const shownPics = () => [...pics.values()].filter(im => im.isConnected);
setInterval(() => {
  if (still.matches) return;
  const rock = 4 * Math.sin(performance.now() / 1000 * 2 * Math.PI / 9);
  bank += (want.bank + rock - bank) * .18;
  pitch += (want.pitch - pitch) * .12;
  for (const im of shownPics()) lean(im);
}, 40);
setInterval(async () => {
  if (still.matches || document.hidden || !shownPics().length) return;
  try { want = await (await fetch("/api/screen/tilt", { cache: "no-store" })).json(); } catch { want = { bank: 0, pitch: 0 }; }
}, 150);

// Where a tap does something, on the page as it's drawn now: [_, x, y, w, h, what]
let buttons = [];
async function press(b) {
  const [, x, y, w, h, what] = b;
  const f = $("#tap");             // shows at once that the tap counted
  f.style.cssText = `left:${x}px;top:${y}px;width:${w}px;height:${h}px`;
  f.getAnimations().forEach(a => a.cancel());
  f.animate([{ opacity: .45 }, { opacity: 0 }], { duration: 260 });
  if (what.startsWith("page:")) return go(what.slice(5));
  await fetch("/api/screen/press", { method: "POST", body: JSON.stringify({ what }) }).catch(() => {});
  tick(true);
}

// The projector the ship floats over: a ring on the floor with marks round it, and its light going up behind the ship
function ringOf([, cx, cy, rx, ry, c]) {
  const ell = (k, w, o, f = 0) => `<ellipse cx="${cx}" cy="${cy}" rx="${rx * k}" ry="${ry * k}" fill="${c}" fill-opacity="${f}" stroke="${c}" stroke-opacity="${o}" stroke-width="${w}"/>`;
  let marks = "", rays = "";
  for (let i = 0; i < 48; i++) {
    const a = i / 48 * 2 * Math.PI, far = i % 4 ? 1.05 : 1.09, x = rx * Math.cos(a), y = ry * Math.sin(a);
    marks += `M${(cx + x).toFixed(1)} ${(cy + y).toFixed(1)}L${(cx + x * far).toFixed(1)} ${(cy + y * far).toFixed(1)}`;
  }
  for (let i = -4; i <= 4; i++) {
    const x = cx + i * rx * .16, w = rx * .05, lean = i * rx * .07;
    rays += `M${x - w} ${cy}L${x - w * 1.6 + lean} ${cy - rx * .95}H${x + w * 1.6 + lean}L${x + w} ${cy}Z`;
  }
  return `<defs><linearGradient id="rays" x1="0" y1="1" x2="0" y2="0"><stop offset="0" stop-color="${c}" stop-opacity=".2"/><stop offset="1" stop-color="${c}" stop-opacity="0"/></linearGradient></defs>`
    + ell(1, 1.6, .65, .06) + ell(.93, .7, .3) + ell(.55, .7, .4, .1) + ell(.3, .7, .25)
    + `<path d="${marks}" stroke="${c}" stroke-opacity=".6"/><path d="${rays}" fill="url(#rays)"/>`;
}

function render(list) {
  buttons = [];
  let back = "", under = "", shapes = "", front = "";
  const imgs = [];
  for (const it of list) {
    if (it[0] === "panel") back += panelOf(it);
    else if (it[0] === "img") imgs.push(picOf(it));
    else if (it[0] === "btn") buttons.push(it);
    else if (it[0] === "ring") under += ringOf(it);
    else if (it[0] === "t") front += textOf(it);
    else shapes += svgOf(it);
  }
  draw.innerHTML = back + (under && `<svg class="under" width="${W}" height="${H}" viewBox="0 0 ${W} ${H}">${under}</svg>`) + `<svg class="over" width="${W}" height="${H}" viewBox="0 0 ${W} ${H}">${shapes}</svg>` + front;
  const svg = draw.querySelector("svg.over");
  for (const im of imgs) draw.insertBefore(im, svg);
}

// ---- the bottom bar ----
let pages = [], page = "", title = "", names = {};
function bottom(d) {
  pages = d.pages;
  names = d.names;
  page = d.page;
  title = d.head.title;
  $("#afk").hidden = d.head.afk == null;
  if (d.head.afk != null) $("#afk").textContent = `AFK ${Math.floor(d.head.afk / 60)}:${String(d.head.afk % 60).padStart(2, "0")}`;
  $("#lights").innerHTML = d.head.lights.map(([t, c]) => `<span style="color:${col(c)}">${esc(t)}</span>`).join("");
  const fl = $("#foot-left");
  fl.textContent = d.foot.left[0];
  fl.style.color = col(d.foot.left[1]);
  $("#foot-place").textContent = d.foot.place;
  $("#foot-right").innerHTML = d.foot.parts.map(([l, v, c]) => `<span style="color:${col(c)}">${l ? `<i>${esc(l)}</i>` : ""}${esc(v)}</span>`).join("");
  stage.classList.toggle("hit", d.hit);
  $("#lamps").innerHTML = (d.lamps || []).map(([n, c, on]) =>
    `<b style="${on ? `background:${col(c)};color:var(--c-on)` : `color:${c === "faint" ? "var(--c-dim)" : col(c)}`}">${esc(n)}</b>`).join("");
  tabs();
}

// The wide screen's tabs. Made once: a tap that lands during a redraw still counts
function tabs() {
  const nav = $("#tabs");
  if (nav.childElementCount !== pages.length)
    nav.innerHTML = pages.map(p => `<button data-page="${esc(p)}">${esc(names[p])}</button>`).join("");
  for (const b of nav.children) b.classList.toggle("on", b.dataset.page === page);
}

let before = "FLIGHT";      // the page the menu was opened from
async function go(p) {
  if (page !== "MENU") before = page;
  page = p;
  tabs();
  await fetch("/api/screen/page", { method: "POST", body: JSON.stringify({ page: p }) }).catch(() => {});
  tick(true);
}
const step = n => pages.length && go(pages[(pages.indexOf(page === "MENU" ? before : page) + n + pages.length) % pages.length]);
// A swipe turns the page, as on a phone: left for the next one, right for the one before. The click a mouse sends at the
// end of a drag, any way, isn't a tap as well
let from = null, swiped = false;
stage.addEventListener("pointerdown", e => {
  swiped = false;
  from = e.isPrimary ? { x: e.clientX, y: e.clientY } : null;       // a second finger: not a swipe
});
addEventListener("pointercancel", () => { from = null; });
addEventListener("pointerup", e => {
  if (!from || !e.isPrimary) return;
  const dx = (e.clientX - from.x) / scale, dy = (e.clientY - from.y) / scale;
  from = null;
  swiped = Math.hypot(dx, dy) > 30;
  if (Math.abs(dx) >= 80 && Math.abs(dx) > 1.5 * Math.abs(dy)) step(dx < 0 ? 1 : -1);
});
// the Stream Deck changes pages; a tap on the left or right third does too, and one in the middle or on the bottom bar
// opens the menu of them all
stage.addEventListener("click", e => {
  if (swiped) return void (swiped = false);
  const s = stage.getBoundingClientRect(), px = (e.clientX - s.left) / scale, py = (e.clientY - s.top) / scale;
  const hit = $("#offline").hidden && buttons.find(([, x0, y0, w, h]) => px >= x0 && px < x0 + w && py >= y0 && py < y0 + h);
  if (hit) return press(hit);
  if (!wide && py > 564) return go(page === "MENU" ? before : "MENU");
  if (!wide && ["CONTROLS", "MENU"].includes(page)) return;      // a near miss shouldn't turn the page
  if (wide) {
    const b = e.target.closest("#tabs button");
    if (b) go(b.dataset.page);
    return;
  }
  const r = stage.getBoundingClientRect(), x = (e.clientX - r.left) / r.width;
  if (x < 1 / 3) step(-1);
  else if (x > 2 / 3) step(1);
  else go("MENU");
});
addEventListener("keydown", e => {
  if (e.key >= "1" && e.key <= "9") go(pages[+e.key - 1]);
  else if (e.key === "m") go("MENU");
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
  if (first || wide) return;      // the wide screen has tabs: no need to say which page it is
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

let timer, busy = false, asked = 0, version;
async function tick(now = false) {
  clearTimeout(timer);
  if (busy && !now) return;
  busy = true;
  const mine = ++asked;       // a page change asks again at once: the answer to an older request is dropped
  try {
    const r = await fetch(wide ? "/api/screen?edge" : "/api/screen", { cache: "no-store" });
    const d = await r.json();
    if (mine !== asked) return;
    $("#offline").hidden = true;
    if (version && d.v !== version) return location.reload();     // the app was updated: get its new page
    version = d.v;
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
fit();
tick();
