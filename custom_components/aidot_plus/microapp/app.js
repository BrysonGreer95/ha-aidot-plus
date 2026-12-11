// Eave Lights: pick a scene, paint the roofline light by light, save looks, and see the real bulbs.
// Talks to Home Assistant only through the Micro Apps host (aidot_plus/devices, aidot_plus.* actions
// and the light's Look selector, which carries the colors on the bulbs right now).

import { connect } from "/microapps/_sdk/microapps-sdk.js";
import {
  DIRECTIONS,
  PARTS,
  OFF,
  PALETTE,
  WARM_WHITE,
  activeMask,
  checkLayout,
  fillVisible,
  fit,
  fromCss,
  pointsFor,
  previewColor,
  sectionRanges,
  stripes,
  viewBoxFor,
} from "./lights.js?v=0.4.0";

// The files are fetched as app.js?v=…, styles.css?v=… and lights.js?v=…, so a phone or a proxy
// on the way (like a Cloudflare tunnel) that kept the old files can't mix them with a new page.
// Raise it with manifest.json's version; microapp-tests check that they match.
const VERSION = "0.4.0";

const $ = (id) => document.getElementById(id);
const SVG = "http://www.w3.org/2000/svg";
const LIVE_DELAY = 250;
const DRAFT_DELAY = 1000;
const HISTORY = 30;
// Below this many screen pixels per light, the fitted roofline offers a zoom that scrolls instead.
const ZOOM_BELOW = 22;
// A touch paints the nearest light within this many screen pixels.
const REACH = 18;
// After painting, the bulbs' own colors wait this long before they may redraw the roofline.
const QUIET_AFTER_EDIT = 2500;

const state = {
  app: null,
  devices: [],
  device: null,
  pixels: [],
  color: WARM_WHITE,
  mode: "paint",
  brightness: 80,
  live: false, // auto update: off, so nothing reaches the house until Apply
  pending: false, // edits not on the house yet
  pendingLook: null, // a look opened but not applied yet
  full: false, // full-screen editor
  rotated: false, // full screen on a phone held upright: turned a quarter so it reads sideways
  history: [],
  stripe: [],
  points: [],
  mask: [],
  zoomed: false,
  scope: -1, // section being edited, or -1 for the whole roofline
  watch: null, // stops following the bulbs
  editedAt: 0,
};

let liveTimer;
let draftTimer;

function setStatus(text, tone = "") {
  $("status-text").textContent = text;
  $("status").dataset.tone = tone;
}

function el(tag, attrs = {}, children = []) {
  const node = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (k === "class") node.className = v;
    else if (k === "text") node.textContent = v;
    else if (k.startsWith("on")) node.addEventListener(k.slice(2), v);
    else if (v !== false && v !== undefined) node.setAttribute(k, v === true ? "" : v);
  }
  for (const child of children) node.append(child);
  return node;
}

function swatch(hex, extra = {}) {
  const fill = previewColor(hex);
  return el("span", { class: `swatch ${fill ? "" : "is-off"}`, style: fill ? `--c:${fill}` : undefined, ...extra });
}

// ---- data -------------------------------------------------------------------

async function loadDevices() {
  state.devices = await state.app.ws({ type: "aidot_plus/devices" });
  if (state.devices.length === 0) {
    setStatus("No AiDot lights found.", "warn");
    return false;
  }
  const picker = $("device");
  picker.hidden = state.devices.length < 2;
  picker.replaceChildren(...state.devices.map((d) => el("option", { value: d.entity_id, text: d.name })));
  const saved = await state.app.storage.get("device").catch(() => null);
  const keep = state.device && state.devices.find((d) => d.entity_id === state.device.entity_id);
  state.device = keep || state.devices.find((d) => d.entity_id === saved) || state.devices[0];
  picker.value = state.device.entity_id;
  return true;
}

async function openDevice() {
  const d = state.device;
  const draft = await state.app.storage.get(`draft:${d.entity_id}`).catch(() => null);
  const current = d.looks.find((l) => l.name === d.current_look);
  // The bulbs as they are now come first; then the look that's on; then the last painting.
  const live = d.live?.pixels;
  const start = live ?? current?.pixels ?? draft?.pixels ?? [];
  state.mask = activeMask(d.layout.sections);
  state.pixels = live && live.length === 0 ? Array(d.layout.lights).fill(OFF) : fit(start, d.layout.lights);
  state.brightness = d.live?.brightness_pct ?? current?.brightness_pct ?? draft?.brightness ?? 80;
  state.history = [];
  state.pending = false;
  state.pendingLook = null;
  updateApply();
  setBrightness(state.brightness);
  renderRoof();
  renderScenes();
  renderLooks();
  renderShows();
  updateUndo();
  setStatus(d.online ? onHouse() : `${d.name} is offline`, d.online ? "" : "warn");
  follow();
}

function setBrightness(value) {
  state.brightness = value;
  $("brightness").value = value;
  $("brightness-out").textContent = `${value}%`;
}

/** What the status line says the house shows. */
function onHouse(lightState) {
  const d = state.device;
  const scene = (d.scenes || []).find((s) => s.id === d.scene);
  if (lightState?.state === "off" || (d.live?.pixels && d.live.pixels.length === 0)) return "The lights are off";
  if (scene) return `On the house: ${sceneName(scene)}`;
  const effect = lightState?.attributes?.effect;
  if (effect) return `On the house: the ${effect} effect`;
  return `${d.layout.lights} lights`;
}

// ---- the bulbs as they are --------------------------------------------------

/** Follow the light and its Look selector, so the roofline shows the real bulbs. */
function follow() {
  if (state.watch) state.watch();
  state.watch = null;
  const d = state.device;
  const ids = [d.entity_id, d.look_entity].filter(Boolean);
  state.watch = state.app.subscribeEntities(ids, (states) => showBulbs(states[d.entity_id], states[d.look_entity]));
}

function showBulbs(light, look) {
  const d = state.device;
  if (!light || state.full) return;
  // Unsent painting, or painting a moment ago, wins over what the bulbs report.
  if (state.pending || Date.now() - state.editedAt < QUIET_AFTER_EDIT) return;
  const known = look?.attributes?.live_known;
  const pixels = look?.attributes?.live_pixels;
  let next = null;
  if (light.state === "off") next = Array(d.layout.lights).fill(OFF);
  else if (known && Array.isArray(pixels) && pixels.length) next = fit(pixels, d.layout.lights);
  if (next && next.join() !== state.pixels.join()) {
    state.pixels = next;
    paintDots();
  }
  const pct = look?.attributes?.live_brightness_pct;
  if (light.state === "on" && typeof pct === "number" && pct !== state.brightness) setBrightness(pct);
  if ($("status").dataset.tone !== "warn") setStatus(onHouse(light));
}

function changed({ send = true } = {}) {
  state.editedAt = Date.now();
  paintDots();
  clearTimeout(draftTimer);
  const entity = state.device.entity_id;
  const draft = { pixels: state.pixels, brightness: state.brightness };
  draftTimer = setTimeout(() => state.app.storage.set(`draft:${entity}`, draft).catch(() => {}), DRAFT_DELAY);
  if (!send) return;
  if (state.live) {
    clearTimeout(liveTimer);
    liveTimer = setTimeout(sendLive, LIVE_DELAY);
    return;
  }
  markPending(null);
}

/** With auto update off, edits wait for Apply. */
function markPending(look) {
  state.pending = true;
  state.pendingLook = look;
  updateApply();
  setStatus("Not on the house yet. Press Apply.");
}

function updateApply() {
  for (const id of ["apply", "full-apply"]) {
    $(id).hidden = state.live;
    $(id).disabled = !state.pending;
  }
}

/** Send what's on screen to the house: the opened look by name if nothing changed since. */
async function apply() {
  clearTimeout(liveTimer);
  const look = state.pendingLook;
  if (look) {
    await act(() => state.app.callService("aidot_plus", "apply_look", { entity_id: state.device.entity_id, name: look }), `${look} is on`);
  } else {
    await sendLive();
  }
  if ($("status").dataset.tone !== "warn") {
    state.pending = false;
    state.pendingLook = null;
    updateApply();
  }
}

async function sendLive() {
  try {
    await state.app.callService("aidot_plus", "set_pattern", {
      entity_id: state.device.entity_id,
      colors: state.pixels,
      brightness_pct: state.brightness,
      exact: true,
    });
    state.pending = false;
    state.pendingLook = null;
    updateApply();
    setStatus("On the house", "ok");
  } catch (err) {
    setStatus(err.message, "warn");
  }
}

function remember() {
  state.history.push(state.pixels.slice());
  if (state.history.length > HISTORY) state.history.shift();
  updateUndo();
}

function updateUndo() {
  $("undo").disabled = state.history.length === 0;
  $("full-undo").disabled = state.history.length === 0;
}

// ---- roofline ---------------------------------------------------------------

function renderRoof() {
  const svg = $("roof");
  const { sections, closed } = state.device.layout;
  state.points = pointsFor(sections, { closed: !!closed });
  const box = viewBoxFor(state.points);
  // A single row would be a sliver; give the night sky some height and keep the lights centered.
  const minH = state.full ? 0 : box.w / 7;
  if (box.h < minH) {
    box.y -= (minH - box.h) / 2;
    box.h = minH;
  }
  state.box = box;
  svg.setAttribute("viewBox", `${box.x} ${box.y} ${box.w} ${box.h}`);
  svg.style.setProperty("--units", box.w.toFixed(2));
  svg.style.setProperty("--ratio", `${box.w.toFixed(2)} / ${box.h.toFixed(2)}`);
  svg.replaceChildren();

  // One line per run of bulbs; cords are dashed with no bulbs on them.
  let run = [];
  const flush = () => {
    if (run.length > 1) {
      const line = document.createElementNS(SVG, "polyline");
      line.setAttribute("class", "roof-line");
      line.setAttribute("points", run.map((p) => `${p.x},${p.y}`).join(" "));
      svg.append(line);
    }
    run = [];
  };
  let lastSection = -1;
  for (const p of state.points) {
    if (lastSection >= 0 && sections.slice(lastSection + 1, p.section).some((s) => s.cord)) flush();
    run.push(p);
    lastSection = p.section;
  }
  flush();
  // Ends meet: join the last bulb back to the first, as on the house.
  if (closed && state.points.length > 1) {
    run = [state.points.at(-1), state.points[0]];
    flush();
  }
  for (const [a, b] of state.points.cords) {
    const cord = document.createElementNS(SVG, "line");
    cord.setAttribute("class", "cord-line");
    for (const [k, v] of Object.entries({ x1: a.x, y1: a.y, x2: b.x, y2: b.y })) cord.setAttribute(k, v);
    svg.append(cord);
  }

  state.points.forEach((p) => {
    const dot = document.createElementNS(SVG, "circle");
    dot.setAttribute("cx", p.x);
    dot.setAttribute("cy", p.y);
    dot.setAttribute("r", 0.36);
    dot.dataset.i = p.index;
    dot.dataset.s = p.section;
    svg.append(dot);
  });

  // Pick what you're editing: the whole roofline or one section.
  if (state.scope >= sections.length || sections[state.scope]?.cord) state.scope = -1;
  const chip = (i, text) =>
    el("button", { type: "button", role: "radio", class: "section-chip", "data-scope": String(i), text, onclick: () => setScope(i) });
  $("sections").replaceChildren(
    chip(-1, "All"),
    ...sections.flatMap((s, i) => (s.cord ? [] : chip(i, `${s.name} · ${s.count}`))),
  );
  showScope();
  paintDots();
  fitRoof();
}

/** Fit the whole roofline on screen; offer a zoom when that makes the lights too small to tap. */
function fitRoof() {
  const svg = $("roof");
  const wrap = $("roof-scroll");
  const perLight = wrap.clientWidth / state.box.w;
  const zoomable = perLight > 0 && perLight < ZOOM_BELOW;
  if (!zoomable) state.zoomed = false;
  $("zoom").hidden = !zoomable;
  $("zoom").setAttribute("aria-pressed", String(state.zoomed));
  $("zoom").setAttribute("aria-label", state.zoomed ? "Show the whole roofline" : "Zoom in on the lights");
  svg.classList.toggle("is-zoomed", state.zoomed);
  requestAnimationFrame(() => {
    svg.classList.toggle("is-scrolling", wrap.scrollWidth > wrap.clientWidth + 1);
    edges();
  });
}

/** Fade the side of the roofline that has more off screen. */
function edges() {
  const wrap = $("roof-scroll");
  wrap.classList.toggle("more-left", wrap.scrollLeft > 2);
  wrap.classList.toggle("more-right", wrap.scrollLeft + wrap.clientWidth < wrap.scrollWidth - 2);
}

function paintDots() {
  for (const dot of $("roof").querySelectorAll("circle")) {
    const hex = state.pixels[Number(dot.dataset.i)] || OFF;
    const fill = previewColor(hex);
    const out = state.scope >= 0 && Number(dot.dataset.s) !== state.scope;
    dot.setAttribute("class", `light${fill ? "" : " is-off"}${out ? " is-out" : ""}`);
    dot.style.setProperty("--c", fill || "transparent");
  }
}

function setScope(i) {
  state.scope = i;
  showScope();
  paintDots();
}

/** Mark the chosen chip and say on the Fill button what it will fill. */
function showScope() {
  for (const b of $("sections").querySelectorAll("[data-scope]")) {
    b.setAttribute("aria-checked", String(Number(b.dataset.scope) === state.scope));
  }
  const section = state.device.layout.sections[state.scope];
  $("fill-all").textContent = section ? `Fill ${section.name}` : "Fill all";
}

/** Bulbs the tools may change: the chosen section, or every bulb in use. */
function scopeMask() {
  if (state.scope < 0) return state.mask;
  const [start, end] = sectionRanges(state.device.layout.sections)[state.scope];
  return state.pixels.map((_, i) => i >= start && i < end);
}

function lightAt(event) {
  const { pt, perUnit } = roofPoint(event);
  if (!pt) return null;
  let best = null;
  let bestDist = Math.max(0.75, REACH / perUnit) ** 2;
  for (const p of state.points) {
    const d = (p.x - pt.x) ** 2 + (p.y - pt.y) ** 2;
    if (d < bestDist) {
      best = p;
      bestDist = d;
    }
  }
  return best;
}

function setupPainting() {
  const svg = $("roof");
  $("roof-scroll").addEventListener("scroll", edges, { passive: true });
  window.addEventListener("resize", () => {
    placeFull();
    if (state.device) renderRoof();
  });
  $("zoom").addEventListener("click", () => {
    state.zoomed = !state.zoomed;
    fitRoof();
  });
  let painting = false;

  const paint = (event, first) => {
    const point = lightAt(event);
    if (!point) return;
    const i = point.index;
    if (state.mode === "section") {
      if (!first) return;
      const [start, end] = sectionRanges(state.device.layout.sections)[point.section];
      state.pixels.fill(state.color, start, end);
      if (state.scope >= 0) setScope(point.section);
      changed();
      return;
    }
    // With one section chosen, the others can't be painted by accident.
    if (state.scope >= 0 && point.section !== state.scope) return;
    if (state.pixels[i] === state.color) return;
    state.pixels[i] = state.color;
    changed();
  };

  // When the roofline is zoomed and scrolls, a swipe scrolls and a tap paints one light.
  // Otherwise, dragging paints every light it crosses.
  let tapStart = null;
  const scrolling = () => svg.classList.contains("is-scrolling");

  svg.addEventListener("pointerdown", (event) => {
    if (!state.device) return;
    if (scrolling()) {
      tapStart = { x: event.clientX, y: event.clientY };
      return;
    }
    painting = true;
    svg.setPointerCapture(event.pointerId);
    remember();
    paint(event, true);
  });
  svg.addEventListener("pointermove", (event) => painting && paint(event, false));
  svg.addEventListener("pointerup", (event) => {
    painting = false;
    if (!tapStart) return;
    const moved = Math.hypot(event.clientX - tapStart.x, event.clientY - tapStart.y);
    tapStart = null;
    if (moved > 10 || !lightAt(event)) return;
    remember();
    paint(event, true);
  });
  svg.addEventListener("pointercancel", () => {
    painting = false;
    tapStart = null;
  });
}

/** Where a touch lands in roofline units, and how many screen pixels one unit is. */
function roofPoint(event) {
  const svg = $("roof");
  const box = state.box;
  if (!state.rotated) {
    const matrix = svg.getScreenCTM();
    if (!matrix) return {};
    const pt = new DOMPoint(event.clientX, event.clientY).matrixTransform(matrix.inverse());
    return { pt, perUnit: svg.getBoundingClientRect().width / box.w };
  }
  // Turned a quarter clockwise: the roofline's x runs down the screen and its y runs right to
  // left. Worked out by hand, since not every browser counts CSS turns in getScreenCTM.
  const r = svg.getBoundingClientRect();
  const [w, h] = [r.height, r.width];
  const scale = Math.min(w / box.w, h / box.h); // the viewBox is fitted, centered
  const along = event.clientY - r.top - (w - box.w * scale) / 2;
  const across = r.right - event.clientX - (h - box.h * scale) / 2;
  return { pt: { x: box.x + along / scale, y: box.y + across / scale }, perUnit: scale };
}

// ---- full screen ------------------------------------------------------------

/** Size the full-screen editor to the window; on a phone held upright, turn it sideways. */
function placeFull() {
  const stage = $("stage");
  const [w, h] = [window.innerWidth, window.innerHeight];
  state.rotated = state.full && h > w;
  stage.classList.toggle("is-full", state.full);
  stage.classList.toggle("is-rotated", state.rotated);
  document.body.classList.toggle("is-full", state.full);
  stage.style.setProperty("--full-w", `${state.rotated ? h : w}px`);
  stage.style.setProperty("--full-h", `${state.rotated ? w : h}px`);
  stage.style.setProperty("--full-left", `${w}px`);
}

function setFull(on) {
  state.full = on;
  if (on) state.zoomed = false; // the whole roofline fits; no sideways scrolling to fight the turn
  placeFull();
  if (state.device) renderRoof();
  (on ? $("full-close") : $("full-open")).focus();
}

function setupFull() {
  $("full-open").addEventListener("click", () => setFull(true));
  $("full-close").addEventListener("click", () => setFull(false));
  $("full-undo").addEventListener("click", () => $("undo").click());
  $("full-apply").addEventListener("click", apply);
  $("apply").addEventListener("click", apply);
  document.addEventListener("keydown", (event) => event.key === "Escape" && state.full && setFull(false));
}

// ---- color and tools --------------------------------------------------------

/** The color picker, and the same colors along the bottom of the full-screen editor. */
function renderPalette() {
  const pick = (hex, key) => {
    state.color = hex;
    for (const b of document.querySelectorAll(".pick[data-key]")) b.setAttribute("aria-checked", String(b.dataset.key === key));
    if (!$("stripe-panel").hidden) addStripe(hex);
  };
  const buttons = () =>
    PALETTE.map(({ name, hex }) => {
      const button = el("button", { type: "button", class: "pick", role: "radio", "data-key": hex, "aria-checked": String(hex === state.color), "aria-label": name, title: name }, [swatch(hex)]);
      button.addEventListener("click", () => pick(hex, hex));
      return button;
    });
  const custom = el("input", { type: "color", value: "#ff8000", "aria-label": "Custom color" });
  const customButton = el("label", { class: "pick custom", role: "radio", "data-key": "custom", "aria-checked": "false", title: "Custom" }, [custom]);
  custom.addEventListener("input", () => {
    const hex = fromCss(custom.value);
    if (hex) pick(hex, "custom");
  });
  $("palette").replaceChildren(...buttons(), customButton);
  $("full-palette").replaceChildren(...buttons());
}

function addStripe(hex) {
  if (state.stripe.length >= 8) return;
  state.stripe.push(hex);
  renderStripe();
}

function renderStripe() {
  $("stripe-colors").replaceChildren(
    ...state.stripe.map((hex, i) =>
      el("button", { type: "button", class: "pick small", "aria-label": "Remove color", onclick: () => {
        state.stripe.splice(i, 1);
        renderStripe();
      } }, [swatch(hex)]),
    ),
  );
  $("stripe-apply").disabled = state.stripe.length === 0;
}

function setupTools() {
  for (const button of document.querySelectorAll("[data-mode]")) {
    button.addEventListener("click", () => {
      state.mode = button.dataset.mode;
      for (const b of document.querySelectorAll("[data-mode]")) b.setAttribute("aria-checked", String(b === button));
    });
  }
  // Fill and stripes cover the chosen section, or the whole roofline.
  $("fill-all").addEventListener("click", () => {
    remember();
    state.pixels = fillVisible(state.pixels, scopeMask(), state.color);
    changed();
  });
  $("undo").addEventListener("click", () => {
    const last = state.history.pop();
    if (!last) return;
    state.pixels = last;
    updateUndo();
    changed();
  });
  $("stripes").addEventListener("click", () => {
    const panel = $("stripe-panel");
    panel.hidden = !panel.hidden;
    $("stripes").setAttribute("aria-expanded", String(!panel.hidden));
  });
  $("stripe-clear").addEventListener("click", () => {
    state.stripe = [];
    renderStripe();
  });
  $("stripe-apply").addEventListener("click", () => {
    const width = Math.max(1, Math.min(20, Number($("stripe-width").value) || 1));
    remember();
    state.pixels = stripes(state.stripe, width, state.pixels.length, scopeMask(), state.pixels);
    changed();
  });
  $("brightness").addEventListener("input", (event) => {
    state.brightness = Number(event.target.value);
    $("brightness-out").textContent = `${state.brightness}%`;
    changed();
  });
  $("live").addEventListener("change", (event) => {
    state.live = event.target.checked;
    updateApply();
    if (state.live && state.pending) apply();
    else setStatus(state.live ? "Changes go to the house as you paint" : "Changes wait for Apply");
  });
  $("scene").addEventListener("change", (event) => runScene(event.target.value));
  $("device").addEventListener("change", async (event) => {
    state.device = state.devices.find((d) => d.entity_id === event.target.value);
    state.app.storage.set("device", state.device.entity_id).catch(() => {});
    await openDevice();
  });
}

// ---- looks ------------------------------------------------------------------

function renderLooks() {
  const d = state.device;
  $("looks-empty").hidden = d.looks.length > 0;
  $("looks").replaceChildren(
    ...d.looks.map((look) => {
      const strip = el("span", { class: "strip", "aria-hidden": "true" });
      const step = Math.max(1, Math.floor(look.pixels.length / 24));
      for (let i = 0; i < look.pixels.length; i += step) strip.append(swatch(look.pixels[i]));
      const remove = el("button", { type: "button", class: "btn icon", "aria-label": `Delete ${look.name}`, text: "×" });
      remove.addEventListener("click", async () => {
        if (remove.dataset.confirm !== "1") {
          remove.dataset.confirm = "1";
          remove.textContent = "Delete?";
          setTimeout(() => {
            remove.dataset.confirm = "";
            remove.textContent = "×";
          }, 3000);
          return;
        }
        await act(() => state.app.callService("aidot_plus", "delete_look", { entity_id: d.entity_id, name: look.name }), `Deleted ${look.name}`);
      });
      const open = el("button", { type: "button", class: "look-open" }, [
        el("span", { class: "look-name", text: look.name }),
        strip,
      ]);
      // Picking a look puts it on the house straight away; only painting waits for Apply.
      open.addEventListener("click", async () => {
        remember();
        state.pixels = fit(look.pixels, d.layout.lights);
        if (look.brightness_pct) setBrightness(look.brightness_pct);
        changed({ send: false });
        clearPending();
        await act(() => state.app.callService("aidot_plus", "apply_look", { entity_id: d.entity_id, name: look.name }), `${look.name} is on`);
      });
      return el("li", { class: `look ${d.current_look === look.name ? "is-current" : ""}` }, [open, remove]);
    }),
  );
}

function clearPending() {
  clearTimeout(liveTimer);
  state.pending = false;
  state.pendingLook = null;
  updateApply();
}

// ---- scenes -----------------------------------------------------------------

function sceneName(item) {
  return item.group === "Scenes" || item.group === "Looks" ? item.label : `${item.group}: ${item.label}`;
}

/** The light's scene menu, the same one the wall panel and iPhone app show, grouped. */
function renderScenes() {
  const d = state.device;
  const picker = $("scene");
  const items = d.scenes || [];
  const groups = new Map();
  for (const item of items) {
    if (!groups.has(item.group)) groups.set(item.group, []);
    groups.get(item.group).push(item);
  }
  const current = items.some((i) => i.id === d.scene) ? d.scene : "";
  picker.replaceChildren(
    el("option", { value: "", text: items.length ? (current ? "Pick a scene" : "Custom") : "No scenes yet", disabled: true }),
    ...[...groups].map(([group, list]) =>
      el("optgroup", { label: group }, list.map((item) => el("option", { value: item.id, text: item.label }))),
    ),
  );
  picker.value = current;
  picker.disabled = items.length === 0 || !d.online;
}

async function runScene(id) {
  const d = state.device;
  const item = (d.scenes || []).find((s) => s.id === id);
  if (!item) return;
  clearPending();
  state.editedAt = 0;
  await act(() => state.app.callService("aidot_plus", "run_scene", { entity_id: d.entity_id, scene: id }), `On the house: ${sceneName(item)}`);
}

async function act(run, done) {
  try {
    await run();
    await refresh();
    setStatus(done, "ok");
    state.app.haptic("success");
  } catch (err) {
    setStatus(err.message, "warn");
  }
}

async function refresh() {
  if (!(await loadDevices())) return;
  renderScenes();
  renderLooks();
  renderShows();
}

// ---- shows ------------------------------------------------------------------

let showTimer;

function renderShows() {
  const d = state.device;
  const shows = d.shows || [];
  $("shows").replaceChildren(
    ...shows.map((show) => {
      const on = d.show === show.key;
      const button = el("button", { type: "button", class: "look-open" }, [
        el("span", { class: "look-name", text: show.title }),
        el("span", { class: "show-sub", text: on ? "Playing · Stop" : "Play with the song" }),
      ]);
      button.addEventListener("click", () => (on ? stopShow() : playShow(show)));
      return el("li", { class: `look show-row ${on ? "is-current" : ""}` }, [button]);
    }),
  );
  // A show ends on its own when the song does; check back while one plays.
  clearInterval(showTimer);
  if (d.show) showTimer = setInterval(() => refresh().catch(() => {}), 5000);
}

async function playShow(show) {
  const data = { entity_id: state.device.entity_id, show: show.key, delay: Number($("delay").value) || 0 };
  if ($("speaker").value) data.media_player = $("speaker").value;
  await act(() => state.app.callService("aidot_plus", "play_show", data), `${show.title} is playing`);
}

async function stopShow() {
  await act(() => state.app.callService("aidot_plus", "stop_show", { entity_id: state.device.entity_id }), "Show stopped");
}

async function loadSpeakers() {
  const picker = $("speaker");
  const states = await state.app.getStates().catch(() => []);
  const speakers = states
    .filter((s) => s.entity_id.startsWith("media_player.") && s.state !== "unavailable")
    .sort((a, b) => name(a).localeCompare(name(b)));
  picker.replaceChildren(
    el("option", { value: "", text: "No music" }),
    ...speakers.map((s) => el("option", { value: s.entity_id, text: name(s) })),
  );
  const saved = await state.app.storage.get("speaker").catch(() => null);
  const fallback = speakers.find((s) => /echo/i.test(s.entity_id));
  picker.value = [saved, fallback?.entity_id].find((id) => id && speakers.some((s) => s.entity_id === id)) || "";
  const delay = await state.app.storage.get("delay").catch(() => null);
  if (typeof delay === "number") $("delay").value = delay;
  picker.addEventListener("change", () => state.app.storage.set("speaker", picker.value).catch(() => {}));
  $("delay").addEventListener("change", () => state.app.storage.set("delay", Number($("delay").value) || 0).catch(() => {}));
}

function name(s) {
  return String(s.attributes?.friendly_name || s.entity_id);
}

function setupLooks() {
  const form = $("save-form");
  $("save").addEventListener("click", () => {
    form.hidden = false;
    $("save").hidden = true;
    $("save-name").focus();
  });
  const close = () => {
    form.hidden = true;
    $("save").hidden = false;
    form.reset();
  };
  $("save-cancel").addEventListener("click", close);
  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    const name = $("save-name").value.trim();
    if (!name) return;
    await act(
      () =>
        state.app.callService("aidot_plus", "save_look", {
          entity_id: state.device.entity_id,
          name,
          colors: state.pixels,
          brightness_pct: state.brightness,
        }),
      `Saved ${name}`,
    );
    close();
  });
}

// ---- layout -----------------------------------------------------------------

/** One section in the roofline editor: move up or down, part, bulbs, direction, remove. */
function sectionRow(section) {
  const known = PARTS.some((p) => p.name === section.name);
  const partName = section.cord ? "Cord" : section.name;
  const part = el(
    "select",
    { "aria-label": "Part", class: "s-part" },
    [
      ...(known || section.cord ? [] : [{ name: section.name }]),
      ...PARTS,
    ].map((p) => el("option", { value: p.name, text: p.cord ? "Cord, no bulbs" : p.name, selected: p.name === partName })),
  );
  const count = el("input", {
    type: "number",
    min: "1",
    value: String(section.count),
    inputmode: "numeric",
    "aria-label": "Bulbs",
    class: "s-count",
  });
  const direction = el(
    "select",
    { "aria-label": "Direction", class: "s-dir" },
    DIRECTIONS.map(([v, t]) => el("option", { value: v, text: t, selected: v === section.direction })),
  );
  const isCord = () => PARTS.find((p) => p.name === part.value)?.cord === true;
  const showCount = () => {
    count.classList.toggle("is-blank", isCord());
    count.disabled = isCord();
  };
  part.addEventListener("change", () => {
    const p = PARTS.find((x) => x.name === part.value);
    if (p) direction.value = p.direction;
    showCount();
  });
  showCount();
  const move = (by) => (event) => {
    const li = event.currentTarget.closest("li");
    if (by < 0 && li.previousElementSibling) li.previousElementSibling.before(li);
    if (by > 0 && li.nextElementSibling) li.nextElementSibling.after(li);
    orderButtons();
    li.querySelector(by < 0 ? ".s-up" : ".s-down").focus();
  };
  return el("li", { class: "section-row" }, [
    el("div", { class: "s-move" }, [
      el("button", { type: "button", class: "btn icon s-up", "aria-label": "Move up", text: "↑", onclick: move(-1) }),
      el("button", { type: "button", class: "btn icon s-down", "aria-label": "Move down", text: "↓", onclick: move(1) }),
    ]),
    part,
    count,
    direction,
    el("button", {
      type: "button",
      class: "btn icon",
      "aria-label": "Remove section",
      text: "×",
      onclick: (e) => {
        e.currentTarget.closest("li").remove();
        orderButtons();
      },
    }),
  ]);
}

/** The first section can't move up and the last can't move down. */
function orderButtons() {
  const rows = [...$("section-list").children];
  rows.forEach((li, i) => {
    li.querySelector(".s-up").disabled = i === 0;
    li.querySelector(".s-down").disabled = i === rows.length - 1;
  });
}

function setupLayout() {
  const dialog = $("layout");
  $("layout-open").addEventListener("click", () => {
    const { lights, sections, closed } = state.device.layout;
    $("lights").value = lights;
    $("closed").checked = !!closed;
    $("lights").max = state.device.bulb_count;
    $("section-list").replaceChildren(...sections.map(sectionRow));
    orderButtons();
    $("layout-error").textContent = "";
    dialog.showModal();
  });
  $("layout-cancel").addEventListener("click", () => dialog.close());
  $("section-add").addEventListener("click", () => {
    const used = [...$("section-list").querySelectorAll(".s-part")].map((s) => s.value);
    const next = PARTS.find((p) => !p.cord && !used.includes(p.name)) || PARTS[0];
    $("section-list").append(sectionRow({ name: next.name, count: 1, direction: next.direction, hidden: false, cord: false }));
    orderButtons();
  });
  $("layout-form").addEventListener("submit", async (event) => {
    event.preventDefault();
    const lights = Number($("lights").value);
    const sections = [...$("section-list").children].map((li) => {
      const name = li.querySelector(".s-part").value;
      const cord = PARTS.find((p) => p.name === name)?.cord === true;
      return {
        name,
        count: cord ? 1 : Number(li.querySelector(".s-count").value),
        direction: li.querySelector(".s-dir").value,
        hidden: false,
        cord,
      };
    });
    const problem = checkLayout(lights, sections);
    if (problem) {
      $("layout-error").textContent = problem;
      return;
    }
    try {
      const closed = $("closed").checked;
      await state.app.callService("aidot_plus", "set_layout", { entity_id: state.device.entity_id, lights, sections, closed });
      await loadDevices();
      state.mask = activeMask(state.device.layout.sections);
      state.pixels = fit(state.pixels, state.device.layout.lights);
      renderRoof();
      changed();
      dialog.close();
      setStatus("Roofline saved", "ok");
    } catch (err) {
      $("layout-error").textContent = err.message;
    }
  });
}

// ---- start ------------------------------------------------------------------

async function start() {
  try {
    state.app = await connect();
  } catch (err) {
    setStatus(err.code === "no_host" ? "Open Eave Lights from your home app." : err.message, "warn");
    return;
  }
  state.app.on("connection", (up) => setStatus(up ? "Connected" : "Offline: changes wait until it's back", up ? "" : "warn"));
  renderPalette();
  setupTools();
  setupPainting();
  setupLooks();
  setupLayout();
  setupFull();
  updateApply();
  try {
    await loadSpeakers();
    if (await loadDevices()) await openDevice();
  } catch (err) {
    setStatus(err.message, "warn");
  }
  $("app-version").textContent = `Eave Lights ${VERSION}`;
  $("app").setAttribute("aria-busy", "false");
}

start();
