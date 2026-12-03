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

/**
 * One point per visible light, walking the sections in wiring order. Hidden sections (bulbs
 * tucked out of sight) get no points but still take their light numbers, so `index` is the
 * light's position on the strand.
 */
export function pointsFor(sections) {
  const points = [];
  let x = 0;
  let y = 0;
  let index = 0;
  sections.forEach((section, s) => {
    const [dx, dy] = STEP[section.direction] || STEP.right;
    for (let i = 0; i < section.count; i++, index++) {
      if (section.hidden) continue;
      x += dx;
      y += dy;
      points.push({ x, y, section: s, index });
    }
  });
  return points;
}

/** Per light on the strand: true unless it's in a hidden section. */
export function activeMask(sections) {
  return sections.flatMap((s) => Array(s.count).fill(!s.hidden));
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

/** [start, end) light indexes of each section. */
export function sectionRanges(sections) {
  let start = 0;
  return sections.map((s) => {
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

/** Repeat `colors`, `width` lights each, over the lights `mask` allows; the rest are off. */
export function stripes(colors, width, count, mask = null) {
  const out = [];
  let seen = 0;
  for (let i = 0; i < count; i++) {
    if (mask && !mask[i]) {
      out.push(OFF);
      continue;
    }
    out.push(colors[Math.floor(seen / width) % colors.length]);
    seen++;
  }
  return out;
}

/** Hidden lights forced off. */
export function maskOff(pixels, mask) {
  return pixels.map((p, i) => (mask[i] === false ? OFF : p));
}

/** Pixels resized to `count` lights: extra lights are warm white, missing ones dropped. */
export function fit(pixels, count) {
  const out = pixels.slice(0, count);
  while (out.length < count) out.push(WARM_WHITE);
  return out;
}

/** Sections that add up to the installed lights, or the reason they don't. */
export function checkLayout(lights, sections) {
  if (!Number.isInteger(lights) || lights < 1) return "Enter how many lights are installed.";
  if (sections.some((s) => !s.name.trim())) return "Every section needs a name.";
  if (sections.some((s) => !Number.isInteger(s.count) || s.count < 1)) return "Every section needs at least one light.";
  const total = sections.reduce((n, s) => n + s.count, 0);
  if (sections.length && total !== lights) return `Sections add up to ${total} lights, not ${lights}.`;
  if (sections.length && sections.every((s) => s.hidden)) return "At least one section has to be visible.";
  return null;
}
