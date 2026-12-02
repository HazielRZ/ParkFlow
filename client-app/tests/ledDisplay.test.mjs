import test from "node:test";
import assert from "node:assert/strict";

import {
  CAMPUS_LOTS,
  applyHighOccupancySimulation,
  getLotMetrics,
} from "../src/data/campusLots.js";
import {
  SATURATION_LEVEL,
  buildLedSummary,
  buildLedZoneRows,
  getSaturationState,
  parseLedParams,
} from "../src/utils/ledDisplay.js";

const metrics = (free, total) => {
  const occupied = total - free;
  return {
    total_slots: total,
    free,
    occupied,
    occupancy_ratio: Number((occupied / total).toFixed(4)),
    high_occupancy_alert: occupied / total >= 0.9,
  };
};

test("getSaturationState: normal por debajo del 90 %", () => {
  assert.equal(getSaturationState(metrics(11, 100)).level, SATURATION_LEVEL.NORMAL); // 89 %
  assert.equal(getSaturationState(metrics(50, 100)).message, "");
});

test("getSaturationState: CASI LLENO desde el 90 % y LLENO sin cajones libres", () => {
  const almost = getSaturationState(metrics(10, 100)); // 90 % exacto
  assert.equal(almost.level, SATURATION_LEVEL.ALMOST_FULL);
  assert.equal(almost.message, "ESTACIONAMIENTO CASI LLENO");

  const full = getSaturationState(metrics(0, 100));
  assert.equal(full.level, SATURATION_LEVEL.FULL);
  assert.equal(full.message, "ESTACIONAMIENTO LLENO");
});

test("getSaturationState tolera datos vacíos", () => {
  assert.equal(getSaturationState(null).level, SATURATION_LEVEL.NORMAL);
  assert.equal(getSaturationState({ total_slots: 0, free: 0 }).level, SATURATION_LEVEL.NORMAL);
});

test("buildLedZoneRows entrega una fila por zona con cajones libres", () => {
  for (const lot of CAMPUS_LOTS) {
    const rows = buildLedZoneRows(lot);
    assert.equal(rows.length, lot.zones.length);
    for (const [index, row] of rows.entries()) {
      assert.equal(row.free, lot.zones[index].free_count);
      assert.equal(row.total, lot.zones[index].total_count);
      assert.ok(["available", "limited", "full"].includes(row.status));
    }
    const sumFree = rows.reduce((acc, row) => acc + row.free, 0);
    assert.equal(sumFree, getLotMetrics(lot).free);
  }
});

test("la simulación de alta ocupación dispara la alerta del panel", () => {
  const lot = applyHighOccupancySimulation(CAMPUS_LOTS[0]);
  const { saturation } = buildLedSummary(lot);
  assert.notEqual(saturation.level, SATURATION_LEVEL.NORMAL);
});

test("parseLedParams detecta el modo LED y valida el estacionamiento", () => {
  const ids = CAMPUS_LOTS.map((lot) => lot.id);
  assert.deepEqual(parseLedParams("?display=led", ids), { isLed: true, lotId: null });
  assert.deepEqual(parseLedParams("?display=led&lot=ITM-CAMPUS2-EST-CENTRAL", ids), {
    isLed: true,
    lotId: "ITM-CAMPUS2-EST-CENTRAL",
  });
  assert.equal(parseLedParams("?display=led&lot=NO-EXISTE", ids).lotId, null);
  assert.equal(parseLedParams("", ids).isLed, false);
  assert.equal(parseLedParams("?display=otro", ids).isLed, false);
});
