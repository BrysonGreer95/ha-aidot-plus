import assert from "node:assert/strict";
import { test } from "node:test";
import {
  OFF, WARM_WHITE, activeMask, checkLayout, fit, fromCss, maskOff, pointsFor, previewColor, sectionRanges, stripes, viewBoxFor,
} from "../custom_components/aidot_plus/microapp/lights.js";

// Bryson's run: bulbs tucked at the bottom left, porch eave to the right, up the side,
// then the upper eave back to the left.
const HOUSE = [
  { name: "Hidden start", count: 2, direction: "right", hidden: true },
  { name: "Lower eave", count: 3, direction: "right" },
  { name: "Right side", count: 2, direction: "up" },
  { name: "Upper eave", count: 3, direction: "left" },
];
const PEAK = HOUSE;

test("points walk the sections in wiring order and skip hidden bulbs", () => {
  const pts = pointsFor(HOUSE);
  assert.equal(pts.length, 8);
  assert.deepEqual(pts.map((p) => p.index), [2, 3, 4, 5, 6, 7, 8, 9]);
  assert.deepEqual(pts.map((p) => p.section), [1, 1, 1, 2, 2, 3, 3, 3]);
  assert.ok(pts[4].y < pts[2].y && pts[4].x === pts[2].x, "the side goes straight up");
  assert.ok(pts[7].x < pts[5].x && pts[7].y === pts[5].y, "the upper eave runs back left");
  const box = viewBoxFor(pts);
  assert.ok(box.w > 0 && box.h >= 2.4);
});

test("hidden bulbs are masked off and stripes skip them", () => {
  const mask = activeMask(HOUSE);
  assert.deepEqual(mask.slice(0, 3), [false, false, true]);
  assert.deepEqual(maskOff(["a", "b", "c"], mask), [OFF, OFF, "c"]);
  assert.deepEqual(stripes(["a", "b"], 1, 5, mask), [OFF, OFF, "a", "b", "a"]);
});

test("section ranges", () => {
  assert.deepEqual(sectionRanges(HOUSE), [[0, 2], [2, 5], [5, 7], [7, 10]]);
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
  assert.deepEqual(fit(["a"], 3), ["a", WARM_WHITE, WARM_WHITE]);
  assert.deepEqual(fit(["a", "b", "c"], 2), ["a", "b"]);
});

test("layout checks", () => {
  assert.equal(checkLayout(10, PEAK), null);
  assert.match(checkLayout(7, PEAK), /add up to 10/);
  assert.match(checkLayout(2, [{ name: "A", count: 2, direction: "right", hidden: true }]), /visible/);
  assert.match(checkLayout(0, []), /installed/);
  assert.match(checkLayout(2, [{ name: " ", count: 2, direction: "right" }]), /name/);
  assert.equal(checkLayout(5, []), null);
});
