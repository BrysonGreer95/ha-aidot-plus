// Pure helpers for the Eave Lights app: roofline geometry and colors. No DOM, so Node can test it.

/** Light colors are 10 hex digits: red, green, blue, cool white, warm white. */
export const OFF = "0000000000";
export const WARM_WHITE = "00000000ff";

export const PALETTE = [
  { name: "Warm white", hex: WARM_WHITE },
  { name: "Cool white", hex: "000000ff00" },
  { name: "Red", hex: "ff00000000" },
  { name: "Orange", hex: "ff50000000" },
  { name: "Gold", hex: "ffb0000000" },
  { name: "Green", hex: "00c0300000" },
  { name: "Teal", hex: "00c0a00000" },
  { name: "Blue", hex: "0040ff0000" },
  { name: "Purple", hex: "8000ff0000" },
  { name: "Pink", hex: "ff30900000" },
  { name: "Off", hex: OFF },
];

/** Which way a section runs, as seen from the street. y grows downward. */
export const DIRECTIONS = [
  ["right", "→ Right", [1, 0]],
  ["left", "← Left", [-1, 0]],
  ["up", "↑ Up", [0, -1]],
  ["down", "↓ Down", [0, 1]],
  ["up-right", "↗ Up right", [0.72, -0.72]],
  ["down-right", "↘ Down right", [0.72, 0.72]],
  ["up-left", "↖ Up left", [-0.72, -0.72]],
  ["down-left", "↙ Down left", [-0.72, 0.72]],
];
const STEP = Object.fromEntries(DIRECTIONS.map(([key, , step]) => [key, step]));

/** How far above the last row a run that turns back is drawn, in bulb spacings. */
export const ROW_GAP = 3;

/**
 * One point per bulb, walking the sections in wiring order. `index` is the bulb's position on the
 * strand. Hidden bulbs get points too, marked `hidden`, so every bulb can be painted.
 * Cord sections (an extension cord with no bulbs) only move the pen; `cords` holds their lines.
 * A run that heads back the way the last one came (right, then left) is the next row up the
 * house, so it's drawn above instead of on top of the bulbs it would otherwise cover.
 *
 * With `closed`, the run goes all the way round the house: the last bulb sits one step before the
 * first, as it does on the roof. See closeLoop for how the drawing is stretched to get there.
 */
export function pointsFor(sections, { closed = false } = {}) {
  const moves = movesFor(sections);
  if (closed) closeLoop(moves, sections);
  const points = [];
  const cords = [];
  let x = 0;
  let y = 0;
  for (const m of moves) {
    const from = { x: round(x), y: round(y) };
    x += m.dx;
    y += m.dy;
    if (m.kind === "cord") cords.push([from, { x: round(x), y: round(y) }]);
    if (m.kind === "bulb") points.push({ x: round(x), y: round(y), ...m.bulb });
  }
  points.cords = cords;
  return points;
}

const round = (v) => Math.round(v * 1e4) / 1e4;

/**
 * The pen's moves in wiring order. A bulb move steps to the next bulb; a cord move draws a cord
 * (free: it can be drawn any length); a gap move only lines the next row up.
 */
function movesFor(sections) {
  const moves = [];
  let index = 0;
  let afterCord = false;
  let lastDx = 0;
  let bulbs = 0;
  sections.forEach((section, s) => {
    const [dx, dy] = STEP[section.direction] || STEP.right;
    if (section.cord) {
      // Drawn at least a row's height long, so the rows a cord joins never crowd each other.
      const length = Math.max(section.count, ROW_GAP);
      moves.push({ kind: "cord", dx: dx * length, dy: dy * length });
      afterCord = true;
      return;
    }
    // A cord ends where the next bulb hangs, so rows joined by a cord line up.
    if (afterCord) {
      moves.push({ kind: "gap", dx: -dx, dy: -dy });
      afterCord = false;
    } else if (bulbs && dy === 0 && dx !== 0 && Math.sign(dx) === -Math.sign(lastDx)) {
      moves.push({ kind: "cord", dx: 0, dy: -ROW_GAP });
      moves.push({ kind: "gap", dx: -dx, dy: 0 });
    }
    if (dx !== 0) lastDx = dx;
    for (let i = 0; i < section.count; i++, index++, bulbs++) {
      moves.push({ kind: "bulb", dx, dy, bulb: { section: s, index, hidden: !!section.hidden } });
    }
  });
  return moves;
}

/**
 * Stretch the moves so the step after the last bulb lands on the first bulb. On each axis the
 * side that travels less (say, the bottom row going right against the longer top row going left)
 * is stretched to match the other: its cords first, since a cord can be drawn any length, and
 * only if it has none, its bulb spacing. Nothing shrinks, so bulbs never crowd. An axis that only
 * ever goes one way can't come back round, and is left as it is.
 */
function closeLoop(moves, sections) {
  const first = moves.findIndex((m) => m.kind === "bulb");
  const lastBulb = moves.findLastIndex((m) => m.kind === "bulb");
  if (first < 0 || first === lastBulb) return;
  const last = sections[moves[lastBulb].bulb.section];
  const [ex, ey] = STEP[last.direction] || STEP.right;
  const closing = { kind: "bulb", dx: ex, dy: ey };
  const loop = [...moves.slice(first + 1), closing];
  for (const axis of ["dx", "dy"]) {
    const sum = (sign, free) =>
      loop.reduce((t, m) => (Math.sign(m[axis]) === sign && (m.kind === "cord") === free ? t + Math.abs(m[axis]) : t), 0);
    const plus = sum(1, true) + sum(1, false);
    const minus = sum(-1, true) + sum(-1, false);
    const need = Math.abs(plus - minus);
    if (!plus || !minus || need < 1e-9) continue;
    const short = plus < minus ? 1 : -1;
    // Cords first; otherwise bulb spacing. Gaps keep their size so rows still line up at corners.
    const stretch = sum(short, true) > 0 ? "cord" : "bulb";
    const base = loop.reduce((t, m) => (m.kind === stretch && Math.sign(m[axis]) === short ? t + Math.abs(m[axis]) : t), 0);
    if (!base) continue;
    const factor = (base + need) / base;
    for (const m of moves) {
      if (m.kind === stretch && Math.sign(m[axis]) === short) m[axis] *= factor;
    }
  }
}

/** Per bulb on the strand: true if fills and stripes should use it (not hidden). */
export function activeMask(sections) {
  return sections.filter((s) => !s.cord).flatMap((s) => Array(s.count).fill(!s.hidden));
}

/** viewBox that fits the points with room for the dots. */
export function viewBoxFor(points, pad = 1.2) {
  if (points.length === 0) return { x: 0, y: 0, w: 10, h: 4 };
  const xs = points.map((p) => p.x);
  const ys = points.map((p) => p.y);
  const minX = Math.min(...xs) - pad;
  const minY = Math.min(...ys) - pad;
  const w = Math.max(...xs) - minX + pad;
  const h = Math.max(Math.max(...ys) - minY + pad, 2.4);
  return { x: minX, y: minY, w, h };
}

/** [start, end) bulb indexes of each section; null for a cord. */
export function sectionRanges(sections) {
  let start = 0;
  return sections.map((s) => {
    if (s.cord) return null;
    const range = [start, start + s.count];
    start += s.count;
    return range;
  });
}

const byte = (hex, i) => parseInt(hex.slice(i * 2, i * 2 + 2), 16) || 0;

/** What a light looks like on screen: RGB plus the white channels' tint. */
export function previewColor(hex) {
  if (!/^[0-9a-f]{10}$/i.test(hex) || hex === OFF) return null;
  const cool = byte(hex, 3) / 255;
  const warm = byte(hex, 4) / 255;
  const r = byte(hex, 0) + 222 * cool + 255 * warm;
  const g = byte(hex, 1) + 234 * cool + 184 * warm;
  const b = byte(hex, 2) + 255 * cool + 108 * warm;
  const clamp = (v) => Math.max(0, Math.min(255, Math.round(v)));
  return `rgb(${clamp(r)}, ${clamp(g)}, ${clamp(b)})`;
}

/** "#rrggbb" from a color input to a light color. */
export function fromCss(css) {
  const m = /^#?([0-9a-f]{6})$/i.exec(css);
  return m ? `${m[1].toLowerCase()}0000` : null;
}

/**
 * Repeat `colors`, `width` bulbs each, over the bulbs `mask` allows. Hidden bulbs keep their color
 * from `prev` (or go off without one), so the stripes start at the first bulb anyone can see.
 */
export function stripes(colors, width, count, mask = null, prev = null) {
  const out = [];
  let seen = 0;
  for (let i = 0; i < count; i++) {
    if (mask && !mask[i]) {
      out.push(prev ? prev[i] || OFF : OFF);
      continue;
    }
    out.push(colors[Math.floor(seen / width) % colors.length]);
    seen++;
  }
  return out;
}

/** `color` on every bulb the mask allows; hidden bulbs keep theirs. */
export function fillVisible(pixels, mask, color) {
  return pixels.map((p, i) => (mask[i] === false ? p : color));
}

/**
 * Pixels resized to `count` lights. A look saved before lights were added carries its repeat on
 * over the new ones, as the integration sends it (red, red, green, green, white keeps going); a
 * look with no repeat starts over. Longer looks are cut. Nothing at all becomes warm white.
 */
export function fit(pixels, count) {
  const n = pixels.length;
  if (n === 0) return Array(count).fill(WARM_WHITE);
  if (n >= count) return pixels.slice(0, count);
  let period = 1;
  while (period < n && !pixels.every((p, i) => p === pixels[i % period])) period += 1;
  return Array.from({ length: count }, (_, i) => pixels[i % period]);
}

/** The parts of a roofline a section can be. Cord is a stretch of wire with no bulbs. */
export const PARTS = [
  { name: "Bottom", direction: "right" },
  { name: "Top", direction: "left" },
  { name: "Peak", direction: "up-right" },
  { name: "Side", direction: "up" },
  { name: "Cord", direction: "up", cord: true },
];

/** Sections that add up to the installed lights, or the reason they don't. */
export function checkLayout(lights, sections) {
  if (!Number.isInteger(lights) || lights < 1) return "Enter how many lights are installed.";
  if (sections.some((s) => !s.name.trim())) return "Every section needs a name.";
  if (sections.some((s) => !Number.isInteger(s.count) || s.count < 1)) return "Every section needs at least one light.";
  if (sections.some((s) => s.cord && s.hidden)) return "A cord has no bulbs to hide.";
  const bulbs = sections.filter((s) => !s.cord);
  const total = bulbs.reduce((n, s) => n + s.count, 0);
  if (sections.length && total !== lights) return `Sections add up to ${total} bulbs, not ${lights}.`;
  if (sections.length && bulbs.every((s) => s.hidden)) return "At least one section needs bulbs you can see.";
  return null;
}
