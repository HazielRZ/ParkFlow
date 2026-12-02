import test from "node:test";
import assert from "node:assert/strict";
import {
  normalizePolygon,
  denormalizePolygon,
  polygonArea,
  polygonsIntersect,
} from "../src/utils/polygonGeometry.js";

test("normaliza y desnormaliza vértices sin cambiar su geometría", () => {
  const vertices = [[100, 90], [260, 90], [260, 230], [100, 230]];
  const normalized = normalizePolygon(vertices, 1280, 720);
  assert.deepEqual(normalized[0], [0.078125, 0.125]);
  assert.deepEqual(denormalizePolygon(normalized, 1280, 720)[0], [100, 90]);
});

test("calcula área y detecta solapamiento", () => {
  assert.equal(polygonArea([[0, 0], [10, 0], [10, 10], [0, 10]]), 100);
  assert.equal(polygonsIntersect(
    [[0, 0], [10, 0], [10, 10], [0, 10]],
    [[5, 5], [15, 5], [15, 15], [5, 15]],
  ), true);
  assert.equal(polygonsIntersect(
    [[0, 0], [10, 0], [10, 10], [0, 10]],
    [[20, 20], [30, 20], [30, 30], [20, 30]],
  ), false);
});
