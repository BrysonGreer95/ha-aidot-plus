import assert from "node:assert/strict";
import { test } from "node:test";
import {
  OFF, WARM_WHITE, checkLayout, fit, fromCss, pointsFor, previewColor, sectionRanges, stripes, viewBoxFor,
} from "../custom_components/aidot_plus/microapp/lights.js";

const PEAK = [
  { name: "Left", count: 2, shape: "flat" },
  { name: "Up", count: 2, shape: "up" },
  { name: "Down", count: 2, shape: "down" },
];

test("points walk the sections in wiring order", () => {
  const pts = pointsFor(PEAK);
  assert.equal(pts.length, 6);
  assert.deepEqual(pts.map((p) => p.section), [0, 0, 1, 1, 2, 2]);
  assert.ok(pts[3].y < pts[1].y, "up goes up");
  assert.ok(Math.abs(pts[5].y - pts[1].y) < 1e-9, "down comes back to the eave");
  const box = viewBoxFor(pts);
  assert.ok(box.w > 0 && box.h >= 2.4);
});

test("section ranges", () => {
  assert.deepEqual(sectionRanges(PEAK), [[0, 2], [2, 4], [4, 6]]);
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
  assert.equal(checkLayout(6, PEAK), null);
  assert.match(checkLayout(7, PEAK), /add up to 6/);
  assert.match(checkLayout(0, []), /installed/);
  assert.match(checkLayout(2, [{ name: " ", count: 2, shape: "flat" }]), /name/);
  assert.equal(checkLayout(5, []), null);
});
