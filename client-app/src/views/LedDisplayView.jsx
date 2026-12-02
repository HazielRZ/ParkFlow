/**
 * Vista quiosco para Pantallas Informativas Físicas / Paneles LED (PF-23).
 * Alto contraste, actualización por WebSocket y alerta parpadeante al llegar al 90 % (RF-04).
 * Uso: /?display=led  (rota entre estacionamientos)  o  /?display=led&lot=ITM-CAMPUS1-EST-NORTE
 * Licencia: PolyForm Noncommercial License 1.0.0
 */

import React, { useEffect, useMemo, useState } from "react";
import { CAMPUS_LOTS, adaptFlatPolygonsToLot } from "../data/campusLots.js";
import { useParkingSocket } from "../hooks/useParkingSocket.js";
import {
  LED_ROTATE_MS,
  SATURATION_LEVEL,
  buildLedSummary,
  buildLedZoneRows,
  parseLedParams,
} from "../utils/ledDisplay.js";
import "../led-display.css";

const STATUS_LABELS = {
  available: "DISPONIBLE",
  limited: "POCOS",
  full: "LLENO",
};

export function LedDisplayView({ wsUrl, search }) {
  const {
    parkingLotId,
    polygons: livePolygons,
    polygonsByLot,
    connected,
  } = useParkingSocket(wsUrl);

  const { lotId: fixedLotId } = useMemo(
    () =>
      parseLedParams(
        search ?? (typeof window !== "undefined" ? window.location.search : ""),
        CAMPUS_LOTS.map((lot) => lot.id)
      ),
    [search]
  );

  const [rotationIndex, setRotationIndex] = useState(0);

  // Misma resolución de datos que el Dashboard: en vivo si hay polígonos, si no la plantilla.
  const lots = useMemo(
    () =>
      CAMPUS_LOTS.map((template) => {
        const fromByLot =
          polygonsByLot && Array.isArray(polygonsByLot[template.id])
            ? polygonsByLot[template.id]
            : [];
        const live =
          fromByLot.length > 0
            ? fromByLot
            : parkingLotId === template.id && Array.isArray(livePolygons)
              ? livePolygons
              : [];
        return adaptFlatPolygonsToLot(template, live);
      }),
    [polygonsByLot, parkingLotId, livePolygons]
  );

  const rotating = !fixedLotId && lots.length > 1;

  useEffect(() => {
    if (!rotating) {
      return undefined;
    }
    const id = setInterval(
      () => setRotationIndex((index) => (index + 1) % lots.length),
      LED_ROTATE_MS
    );
    return () => clearInterval(id);
  }, [rotating, lots.length]);

  const lot = fixedLotId
    ? lots.find((item) => item.id === fixedLotId)
    : lots[rotationIndex % lots.length];

  const { metrics, saturation } = useMemo(() => buildLedSummary(lot), [lot]);
  const zoneRows = useMemo(() => buildLedZoneRows(lot), [lot]);
  const isAlert = saturation.level !== SATURATION_LEVEL.NORMAL;

  return (
    <main className="led-screen" data-level={saturation.level}>
      <header className="led-header">
        <div>
          <p className="led-campus">{lot.campus}</p>
          <h1 className="led-lot-name">{lot.name.split("—").pop().trim()}</h1>
        </div>
        <span
          className="led-conn"
          data-online={String(connected)}
          title="Estado de la conexión en tiempo real"
        >
          {connected ? "EN VIVO" : "SIN CONEXIÓN"}
        </span>
      </header>

      {isAlert && (
        <div
          className="led-alert"
          data-level={saturation.level}
          role="alert"
          aria-live="assertive"
        >
          {saturation.message}
        </div>
      )}

      <section className="led-total" aria-live="polite">
        <span className="led-total-number">{metrics.free}</span>
        <span className="led-total-label">
          {metrics.free === 1 ? "CAJÓN LIBRE" : "CAJONES LIBRES"}
        </span>
      </section>

      <ul className="led-zones" aria-label="Cajones libres por zona">
        {zoneRows.map((zone) => (
          <li key={zone.id} className="led-zone" data-status={zone.status}>
            <span className="led-zone-name">{zone.label}</span>
            <span className="led-zone-free">{zone.free}</span>
            <span className="led-zone-status">
              {STATUS_LABELS[zone.status]} · de {zone.total}
            </span>
          </li>
        ))}
      </ul>

      {rotating && (
        <footer className="led-dots" aria-hidden="true">
          {lots.map((item, index) => (
            <span
              key={item.id}
              className="led-dot"
              data-active={String(index === rotationIndex % lots.length)}
            />
          ))}
        </footer>
      )}
    </main>
  );
}
