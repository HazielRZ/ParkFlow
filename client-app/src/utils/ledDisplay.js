/**
 * Lógica pura de la vista para Paneles LED (PF-23 / INT-UI-03 / RF-04).
 * Licencia: PolyForm Noncommercial License 1.0.0
 */

import { getLotMetrics, getZoneTrafficLight } from "../data/campusLots.js";

export const LED_ALERT_THRESHOLD = 0.9;
export const LED_ROTATE_MS = 10000;

export const SATURATION_LEVEL = {
  NORMAL: "normal",
  ALMOST_FULL: "almost_full",
  FULL: "full",
};

export const SATURATION_MESSAGES = {
  [SATURATION_LEVEL.ALMOST_FULL]: "ESTACIONAMIENTO CASI LLENO",
  [SATURATION_LEVEL.FULL]: "ESTACIONAMIENTO LLENO",
};

/**
 * RF-04: "CASI LLENO" desde 90 % de ocupación; "LLENO" cuando no queda ningún cajón libre.
 */
export function getSaturationState(metrics) {
  const total = metrics?.total_slots ?? 0;
  const free = metrics?.free ?? 0;
  const ratio = metrics?.occupancy_ratio ?? 0;

  let level = SATURATION_LEVEL.NORMAL;
  if (total > 0 && free === 0) {
    level = SATURATION_LEVEL.FULL;
  } else if (metrics?.high_occupancy_alert || ratio >= LED_ALERT_THRESHOLD) {
    level = SATURATION_LEVEL.ALMOST_FULL;
  }

  return { level, message: SATURATION_MESSAGES[level] || "" };
}

/** Filas de zonas con cajones libres para el panel (número grande por zona). */
export function buildLedZoneRows(lot) {
  const zones = Array.isArray(lot?.zones) ? lot.zones : [];
  return zones.map((zone) => ({
    id: zone.id,
    label: zone.shortLabel || zone.name || zone.id,
    free: zone.free_count ?? 0,
    total: zone.total_count ?? 0,
    status: getZoneTrafficLight(zone),
  }));
}

/** Resumen del estacionamiento para el panel. */
export function buildLedSummary(lot) {
  const metrics = getLotMetrics(lot);
  return { metrics, saturation: getSaturationState(metrics) };
}

/**
 * Lee los parámetros de la URL: ?display=led  (modo panel)
 *                                &lot=ID     (fija un estacionamiento; sin él rota entre todos)
 */
export function parseLedParams(search = "", validLotIds = []) {
  const params = new URLSearchParams(search || "");
  const lotParam = params.get("lot");
  return {
    isLed: params.get("display") === "led",
    lotId: validLotIds.includes(lotParam) ? lotParam : null,
  };
}
