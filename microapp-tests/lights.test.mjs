import assert from "node:assert/strict";
import { test } from "node:test";
import {
  OFF, WARM_WHITE, activeMask, checkLayout, fillVisible, fit, fromCss, pointsFor, previewColor, sectionRanges, stripes, viewBoxFor,
} from "../custom_components/aidot_plus/microapp/lights.js";

// Bryson's run: bulbs tucked at the bottom left, the bottom eave to the right, a bare extension
// cord up the corner, the top eave back to the left, more tucked bulbs at the end.
const HOUSE = [
  { name: "Tucked start", count: 2, direction: "right", hidden: true },
  { name: "Bottom eave", count: 3, direction: "right" },
  { name: "Corner cord", count: 3, direction: "up", cord: true },
  { name: "Top eave", count: 3, direction: "left" },
  { name: "Tucked end", count: 2, direction: "left", hidden: true },
];
const PEAK = HOUSE;

test("every bulb gets a point; cords only move the pen", () => {
  const pts = pointsFor(HOUSE);
  assert.equal(pts.length, 10);
  assert.deepEqual(pts.map((p) => p.index), [0, 1, 2, 3, 4, 5, 6, 7, 8, 9]);
  assert.deepEqual(pts.map((p) => p.hidden), [true, true, false, false, false, false, false, false, true, true]);
  assert.equal(pts.cords.length, 1);
  const lastBottom = pts[4];
  const firstTop = pts[5];
  assert.ok(firstTop.y === lastBottom.y - 3, "the top row sits a cord length above");
  assert.equal(firstTop.x, lastBottom.x, "the rows line up at the corner");
  assert.equal(pts[9].x, pts[0].x, "and at the far end, since both rows have the same bulbs");
  const box = viewBoxFor(pts);
  assert.ok(box.w > 0 && box.h >= 2.4);
});

test("fills and stripes skip tucked bulbs but keep their colors", () => {
  const mask = activeMask(HOUSE);
  assert.equal(mask.length, 10);
  assert.deepEqual(mask.slice(0, 3), [false, false, true]);
  const prev = ["t", "t", "x", "x", "x", "x", "x", "x", "t", "t"];
  assert.deepEqual(fillVisible(prev, mask, "r"), ["t", "t", "r", "r", "r", "r", "r", "r", "t", "t"]);
  assert.deepEqual(stripes(["a", "b"], 1, 10, mask, prev), ["t", "t", "a", "b", "a", "b", "a", "b", "t", "t"]);
  assert.deepEqual(stripes(["a"], 1, 2, [false, true]), [OFF, "a"]);
});

test("section ranges skip cords", () => {
  assert.deepEqual(sectionRanges(HOUSE), [[0, 2], [2, 5], null, [5, 8], [8, 10]]);
});

test("preview colors add the white channels and hide off", () => {
  assert.equal(previewColor(OFF), null);
  assert.equal(previewColor("ff00000000"), "rgb(255, 0, 0)");
  assert.equal(previewColor(WARM_WHITE), "rgb(255, 184, 108)");
  assert.equal(previewColor("nope"), null);
});

test("css colors become light colors", () => {
  assert.equal(fromCss("#FF8000"), "ff80000000");
  assert.equal(fromCss("red"), null);
});

test("stripes and fit", () => {
  assert.deepEqual(stripes(["a", "b"], 2, 5), ["a", "a", "b", "b", "a"]);
  assert.deepEqual(fit(["a"], 3), ["a", "a", "a"]);
  assert.deepEqual(fit(["a", "b", "c"], 2), ["a", "b"]);
  assert.deepEqual(fit([], 2), [WARM_WHITE, WARM_WHITE]);
  // Strand 7 of the house: a look saved for 72 lights carries its repeat on to 84.
  const look = Array.from({ length: 72 }, (_, i) => ["r", "r", "g", "g", "w", "w"][i % 6]);
  assert.deepEqual(fit(look, 84).slice(72), ["r", "r", "g", "g", "w", "w", "r", "r", "g", "g", "w", "w"]);
  assert.deepEqual(fit(["a", "b", "c", "a"], 6), ["a", "b", "c", "a", "b", "c"]);
});

test("layout checks", () => {
  assert.equal(checkLayout(10, PEAK), null);
  assert.match(checkLayout(7, PEAK), /add up to 10 bulbs/);
  assert.match(checkLayout(2, [{ name: "A", count: 2, direction: "right", hidden: true }]), /see/);
  assert.match(checkLayout(2, [{ name: "A", count: 2, direction: "up", cord: true, hidden: true }]), /cord/);
  assert.match(checkLayout(0, []), /installed/);
  assert.match(checkLayout(2, [{ name: " ", count: 2, direction: "right" }]), /name/);
  assert.equal(checkLayout(5, []), null);
});

test("a run that turns back is drawn as the next row up, not on top of the first", () => {
  const pts = pointsFor([
    { name: "Bottom", count: 36, direction: "right" },
    { name: "Top", count: 36, direction: "left" },
  ]);
  const bottom = pts.filter((p) => p.section === 0);
  const top = pts.filter((p) => p.section === 1);
  assert.ok(top.every((p) => p.y < bottom[0].y));
  assert.equal(top[0].x, bottom.at(-1).x); // the turn is straight up
  assert.equal(top.at(-1).x, bottom[0].x);
  const seen = new Set(pts.map((p) => `${p.x},${p.y}`));
  assert.equal(seen.size, 72);
  assert.equal(pts.cords.length, 1);
});

test("bottom, a cord up the corner, then top: two rows a row apart, top above", () => {
  const pts = pointsFor([
    { name: "Bottom", count: 36, direction: "right" },
    { name: "Cord", count: 1, direction: "up", cord: true },
    { name: "Top", count: 36, direction: "left" },
  ]);
  const top = pts.filter((p) => p.section === 2);
  const bottom = pts.filter((p) => p.section === 0);
  assert.equal(pts.length, 72);
  assert.equal(top[0].x, bottom.at(-1).x);
  assert.ok(bottom[0].y - top[0].y >= 3); // a 1-bulb cord is still drawn a row high
  assert.equal(pts.cords.length, 1);
});

// Bryson's house as configured Dec 8: down the side, the bottom eave right, a cord up the far
// corner, the longer top eave left, then the new strand down the left side to meet the start.
const ROUND = [
  { name: "Side", count: 3, direction: "down" },
  { name: "Bottom eave", count: 33, direction: "right" },
  { name: "Cord", count: 1, direction: "up", cord: true },
  { name: "Top eave", count: 39, direction: "left" },
  { name: "Side", count: 9, direction: "down" },
];

test("open runs draw as before, so the ends don't meet", () => {
  const pts = pointsFor(ROUND);
  assert.deepEqual(pointsFor(ROUND, { closed: false }), pts);
  const [first, last] = [pts[0], pts.at(-1)];
  assert.notDeepEqual([last.x, last.y + 1], [first.x, first.y]);
});

test("ends meet: the last bulb sits one step before the first, like on the house", () => {
  const pts = pointsFor(ROUND, { closed: true });
  assert.equal(pts.length, 84);
  const [first, last] = [pts[0], pts.at(-1)];
  assert.equal(last.x, first.x);
  assert.equal(last.y + 1, first.y, "the new strand runs down into the first bulb");
  // The corner cord stretches to the height of the left side (12), not the bulbs.
  const [[a, b]] = pts.cords;
  assert.equal(a.y - b.y, 12);
  // The shorter bottom eave spreads out to the top eave's length; nothing gets closer than 1.
  const bottom = pts.filter((p) => p.section === 1);
  const top = pts.filter((p) => p.section === 3);
  assert.equal(bottom.at(-1).x, top[0].x, "rows still line up at the corner");
  assert.equal(top.at(-1).x, first.x, "and at the left side");
  for (let i = 1; i < pts.length; i++) {
    const d = Math.hypot(pts[i].x - pts[i - 1].x, pts[i].y - pts[i - 1].y);
    if (pts[i].section === pts[i - 1].section) assert.ok(d >= 1 - 1e-9, `bulb ${i} crowds`);
  }
});

test("ends meet leaves an axis alone when the run never comes back that way", () => {
  const line = [{ name: "Eave", count: 5, direction: "right" }];
  assert.deepEqual(pointsFor(line, { closed: true }), pointsFor(line));
});

test("the page asks for this version's files, so no cache can mix old and new", async () => {
  const fs = await import("node:fs");
  const dir = new URL("../custom_components/aidot_plus/microapp/", import.meta.url);
  const read = (f) => fs.readFileSync(new URL(f, dir), "utf8");
  const { version } = JSON.parse(read("manifest.json"));
  const html = read("index.html");
  const app = read("app.js");
  assert.ok(html.includes(`styles.css?v=${version}"`), "index.html loads styles.css?v=<version>");
  assert.ok(html.includes(`app.js?v=${version}"`), "index.html loads app.js?v=<version>");
  assert.ok(app.includes(`"./lights.js?v=${version}"`), "app.js imports lights.js?v=<version>");
  assert.ok(app.includes(`const VERSION = "${version}"`), "app.js VERSION matches");
});
