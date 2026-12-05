import test from "node:test";
import assert from "node:assert/strict";
import {
  ATLAS_MAX_ROW_HEIGHT,
  ATLAS_MIN_ROW_HEIGHT,
  adjustedGridZoom,
  aspectRatioOf,
  packJustifiedRows,
} from "./atlasGrid.js";

test("packJustifiedRows fills completed rows to container width and keeps trailing row unstretched", () => {
  const items = [
    { id: "1", width: 1000, height: 1000 },
    { id: "2", width: 1000, height: 1000 },
    { id: "3", width: 1000, height: 1000 },
    { id: "4", width: 1000, height: 1000 },
    { id: "5", width: 1000, height: 1000 },
  ];
  const rows = packJustifiedRows(items, 824, 200, 12);
  assert.equal(rows.length, 2);
  assert.equal(rows[0].cells.length, 4);
  const firstRowWidth = rows[0].cells.reduce((s, c) => s + c.width, 0) + 12 * 3;
  assert.ok(Math.abs(firstRowWidth - 824) <= 4);
  // Trailing single item must not blow up to 824px tall
  assert.equal(rows[1].cells.length, 1);
  assert.equal(rows[1].height, 200);
});

test("aspectRatioOf falls back cleanly for pending placeholders without dimensions", () => {
  assert.equal(aspectRatioOf(null), 0.8);
  assert.equal(aspectRatioOf({ width: 0, height: 0 }), 0.8);
  assert.equal(aspectRatioOf({ width: 1600, height: 800 }), 2);
});

test("adjustedGridZoom clamps smoothly within Atlas thumbnail bounds", () => {
  assert.equal(adjustedGridZoom(200, 0), 200);
  const up = adjustedGridZoom(200, 10);
  assert.ok(up > 200 && up <= 212);
  const down = adjustedGridZoom(200, -10);
  assert.ok(down < 200 && down >= 188);
  assert.equal(adjustedGridZoom(ATLAS_MIN_ROW_HEIGHT, -50), ATLAS_MIN_ROW_HEIGHT);
  assert.equal(adjustedGridZoom(ATLAS_MAX_ROW_HEIGHT, 50), ATLAS_MAX_ROW_HEIGHT);
});
