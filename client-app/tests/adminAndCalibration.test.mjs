import test from "node:test";
import assert from "node:assert/strict";

import {
  authenticateDemoUser,
  canAccessAnalyticsReports,
  canAccessManualOverride,
  canAccessPolygonCalibration,
  isInstitutionalEmail,
} from "../src/utils/demoAuth.js";
import {
  DEFAULT_CAMERA_CALIBRATION,
  buildClientSidePdfBytes,
  computeCalibrationDiff,
  computePolygonArea,
  validatePolygonCalibration,
} from "../src/utils/polygonCalibration.js";

test("isInstitutionalEmail y authenticateDemoUser validan dominio @morelia.tecnm.mx y credenciales", () => {
  assert.equal(isInstitutionalEmail("admin@morelia.tecnm.mx"), true);
  assert.equal(isInstitutionalEmail("ADMIN@MORELIA.TECNM.MX"), true);
  assert.equal(isInstitutionalEmail("usuario@gmail.com"), false);
  assert.equal(isInstitutionalEmail("morelia.tecnm.mx"), false);

  const rejectedDomain = authenticateDemoUser("alguien@gmail.com", "Admin123*");
  assert.equal(rejectedDomain.ok, false);
  assert.equal(rejectedDomain.status, 422);

  const badPass = authenticateDemoUser("admin@morelia.tecnm.mx", "incorrecta");
  assert.equal(badPass.ok, false);
  assert.equal(badPass.status, 401);

  const adminOk = authenticateDemoUser("admin@morelia.tecnm.mx", "Admin123*");
  assert.equal(adminOk.ok, true);
  assert.equal(adminOk.user.rol, "Administrador");

  const vigOk = authenticateDemoUser("vigilancia@morelia.tecnm.mx", "Vigila123*");
  assert.equal(vigOk.ok, true);
  assert.equal(vigOk.user.rol, "Vigilancia");
});

test("canAccessManualOverride, canAccessAnalyticsReports y canAccessPolygonCalibration aplican RBAC por rol", () => {
  assert.equal(canAccessManualOverride("Administrador"), true);
  assert.equal(canAccessManualOverride("Vigilancia"), true);
  assert.equal(canAccessManualOverride("Estudiante"), false);

  assert.equal(canAccessAnalyticsReports("Administrador"), true);
  assert.equal(canAccessAnalyticsReports("Vigilancia"), true);
  assert.equal(canAccessAnalyticsReports("Estudiante"), false);
  assert.equal(canAccessAnalyticsReports("Invitado"), false);

  assert.equal(canAccessPolygonCalibration("Administrador"), true);
  assert.equal(canAccessPolygonCalibration("Vigilancia"), false);
  assert.equal(canAccessPolygonCalibration("Estudiante"), false);
});

test("computePolygonArea y validatePolygonCalibration validan geometría, unicidad y umbrales IoU", () => {
  assert.equal(
    computePolygonArea([
      [100, 90],
      [260, 90],
      [260, 230],
      [100, 230],
    ]),
    22400
  );
  assert.equal(computePolygonArea([[0, 0], [10, 0]]), 0);

  const validPreset = validatePolygonCalibration(DEFAULT_CAMERA_CALIBRATION);
  assert.equal(validPreset.valid, true);
  assert.equal(validPreset.errors.length, 0);

  const invalidTooFew = validatePolygonCalibration({
    ...DEFAULT_CAMERA_CALIBRATION,
    spots: [
      {
        spot_id: "s1",
        slot_name: "A-01",
        vertices: [
          [0, 0],
          [100, 0],
        ],
      },
    ],
  });
  assert.equal(invalidTooFew.valid, false);

  const invalidZeroArea = validatePolygonCalibration({
    ...DEFAULT_CAMERA_CALIBRATION,
    spots: [
      {
        spot_id: "s1",
        slot_name: "A-01",
        vertices: [
          [0, 0],
          [100, 0],
          [200, 0],
        ],
      },
    ],
  });
  assert.equal(invalidZeroArea.valid, false);

  const invalidDupAndIou = validatePolygonCalibration({
    ...DEFAULT_CAMERA_CALIBRATION,
    spots: [
      {
        spot_id: "dup",
        slot_name: "A-01",
        vertices: [
          [0, 0],
          [10, 0],
          [10, 10],
        ],
        iou_free_threshold: 0.6,
        iou_occupied_threshold: 0.4,
      },
      {
        spot_id: "dup",
        slot_name: "A-02",
        vertices: [
          [20, 0],
          [30, 0],
          [30, 10],
        ],
      },
    ],
  });
  assert.equal(invalidDupAndIou.valid, false);
  assert.ok(invalidDupAndIou.errors.length >= 2);
});

test("computeCalibrationDiff detecta agregados, modificados, eliminados y conservados", () => {
  const next = structuredClone(DEFAULT_CAMERA_CALIBRATION);
  next.spots[0].slot_name = "A-01-MOD";
  next.spots.pop();
  next.spots.push({
    spot_id: "poly-itm-new",
    slot_name: "N-01",
    vertices: [
      [10, 10],
      [60, 10],
      [60, 60],
    ],
  });

  const diff = computeCalibrationDiff(DEFAULT_CAMERA_CALIBRATION, next);
  assert.equal(diff.status, "recargado");
  assert.deepEqual(diff.agregados, ["poly-itm-new"]);
  assert.deepEqual(diff.modificados, ["poly-itm-a01"]);
  assert.deepEqual(diff.eliminados, ["poly-itm-004"]);
  assert.equal(diff.conservados.length, 10);
});

test("buildClientSidePdfBytes genera un documento PDF 1.4 válido", () => {
  const bytes = buildClientSidePdfBytes({
    filtros: {
      fecha_inicio: "2026-11-26",
      fecha_fin: "2026-12-02",
      dias_analizados: 7,
      campus: "CAMPUS-1",
      turno: "Matutino",
    },
    resumen: {
      cajones_totales: 180,
      ocupacion_promedio_pct: 82.5,
      hora_pico: "09:00",
      ocupacion_hora_pico_pct: 92,
      estancia_promedio_min: 142,
      indice_rotacion_vehicular: 2.79,
      total_movimientos_periodo: 3500,
    },
    horas_pico: [
      { hora: "09:00", turno: "Matutino", ocupacion_pct: 92, vehiculos_estimados: 166 },
    ],
  });

  const text = new TextDecoder().decode(bytes);
  assert.equal(text.startsWith("%PDF-1.4\n"), true);
  assert.equal(text.endsWith("%%EOF\n"), true);
  assert.match(text, /PARKFLOW: REPORTE EJECUTIVO/);
});
