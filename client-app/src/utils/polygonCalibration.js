/**
 * Utilidades puras de calibración de polígonos (RF-06 / INT-UI-02 / PF-28)
 * y generación de PDF 1.4 local para reportes analíticos (RF-05).
 * Sin dependencias de DOM ni librerías externas (PolyForm Noncommercial 1.0.0).
 */

export const DEFAULT_CAMERA_CALIBRATION = {
  parking_lot_id: "ITM-CAMPUS1-EST-NORTE",
  zone_id: "C1N-Z1",
  camera_id: "e6f4776b-3122-4a0b-857e-3c22db92dcb1",
  reference_width: 1280,
  reference_height: 720,
  normalized: false,
  spots: [
    {
      spot_id: "poly-itm-a01",
      slot_name: "A-01",
      zone_id: "C1N-Z1",
      vertices: [
        [100, 90],
        [260, 90],
        [260, 230],
        [100, 230],
      ],
    },
    {
      spot_id: "poly-itm-a02",
      slot_name: "A-02",
      zone_id: "C1N-Z1",
      vertices: [
        [320, 90],
        [480, 90],
        [480, 230],
        [320, 230],
      ],
    },
    {
      spot_id: "poly-itm-a03",
      slot_name: "A-03",
      zone_id: "C1N-Z1",
      vertices: [
        [540, 90],
        [700, 90],
        [700, 230],
        [540, 230],
      ],
    },
    {
      spot_id: "poly-itm-a04",
      slot_name: "A-04",
      zone_id: "C1N-Z1",
      vertices: [
        [760, 90],
        [920, 90],
        [920, 230],
        [760, 230],
      ],
    },
    {
      spot_id: "poly-itm-b01",
      slot_name: "B-01",
      zone_id: "C1N-Z1",
      vertices: [
        [100, 280],
        [260, 280],
        [260, 420],
        [100, 420],
      ],
    },
    {
      spot_id: "poly-itm-b02",
      slot_name: "B-02",
      zone_id: "C1N-Z1",
      vertices: [
        [320, 280],
        [480, 280],
        [480, 420],
        [320, 420],
      ],
    },
    {
      spot_id: "poly-itm-b03",
      slot_name: "B-03",
      zone_id: "C1N-Z1",
      vertices: [
        [540, 280],
        [700, 280],
        [700, 420],
        [540, 420],
      ],
    },
    {
      spot_id: "poly-itm-b04",
      slot_name: "B-04",
      zone_id: "C1N-Z1",
      vertices: [
        [760, 280],
        [920, 280],
        [920, 420],
        [760, 420],
      ],
    },
    {
      spot_id: "poly-itm-001",
      slot_name: "C-01",
      zone_id: "C1N-Z1",
      vertices: [
        [100, 470],
        [260, 470],
        [260, 610],
        [100, 610],
      ],
    },
    {
      spot_id: "poly-itm-002",
      slot_name: "C-02",
      zone_id: "C1N-Z1",
      vertices: [
        [320, 470],
        [480, 470],
        [480, 610],
        [320, 610],
      ],
    },
    {
      spot_id: "poly-itm-003",
      slot_name: "C-03",
      zone_id: "C1N-Z1",
      vertices: [
        [540, 470],
        [700, 470],
        [700, 610],
        [540, 610],
      ],
    },
    {
      spot_id: "poly-itm-004",
      slot_name: "C-04",
      zone_id: "C1N-Z1",
      vertices: [
        [760, 470],
        [920, 470],
        [920, 610],
        [760, 610],
      ],
    },
  ],
};

/**
 * Calcula el área de un polígono 2D mediante la fórmula de Gauss (shoelace).
 */
export function computePolygonArea(vertices) {
  if (!Array.isArray(vertices) || vertices.length < 3) {
    return 0;
  }
  let sum = 0;
  for (let i = 0; i < vertices.length; i += 1) {
    const curr = vertices[i];
    const next = vertices[(i + 1) % vertices.length];
    if (
      !Array.isArray(curr) ||
      !Array.isArray(next) ||
      !Number.isFinite(curr[0]) ||
      !Number.isFinite(curr[1]) ||
      !Number.isFinite(next[0]) ||
      !Number.isFinite(next[1])
    ) {
      return 0;
    }
    sum += curr[0] * next[1] - next[0] * curr[1];
  }
  return Math.abs(sum) / 2;
}

/**
 * Valida la estructura, unicidad, geometría y umbrales IoU de una calibración de polígonos.
 */
export function validatePolygonCalibration(calibration) {
  const errors = [];
  if (!calibration || typeof calibration !== "object") {
    return { valid: false, errors: ["La calibración debe ser un objeto válido."] };
  }

  if (!calibration.parking_lot_id || typeof calibration.parking_lot_id !== "string") {
    errors.push("parking_lot_id es obligatorio.");
  }
  if (!calibration.camera_id || typeof calibration.camera_id !== "string") {
    errors.push("camera_id es obligatorio.");
  }
  if (!Array.isArray(calibration.spots) || calibration.spots.length === 0) {
    errors.push("Debe incluir al menos un polígono en spots.");
    return { valid: false, errors };
  }

  const seenIds = new Set();
  for (let idx = 0; idx < calibration.spots.length; idx += 1) {
    const spot = calibration.spots[idx];
    const prefix = spot?.slot_name || spot?.spot_id || `#${idx + 1}`;
    if (!spot?.spot_id || typeof spot.spot_id !== "string") {
      errors.push(`Cajón ${prefix}: falta spot_id.`);
    } else if (seenIds.has(spot.spot_id)) {
      errors.push(`spot_id duplicado: '${spot.spot_id}'.`);
    } else {
      seenIds.add(spot.spot_id);
    }

    if (!spot?.slot_name || typeof spot.slot_name !== "string") {
      errors.push(`Cajón ${prefix}: falta slot_name.`);
    }

    if (!Array.isArray(spot?.vertices) || spot.vertices.length < 3) {
      errors.push(`Cajón ${prefix}: requiere al menos 3 vértices.`);
    } else if (computePolygonArea(spot.vertices) <= 0) {
      errors.push(`Cajón ${prefix}: el polígono tiene área cero.`);
    }

    const hasFree = spot?.iou_free_threshold !== undefined && spot?.iou_free_threshold !== null;
    const hasOcc =
      spot?.iou_occupied_threshold !== undefined && spot?.iou_occupied_threshold !== null;
    if (hasFree) {
      const f = spot.iou_free_threshold;
      if (typeof f !== "number" || !Number.isFinite(f) || f < 0 || f > 1) {
        errors.push(`Cajón ${prefix}: iou_free_threshold debe estar entre 0 y 1.`);
      }
    }
    if (hasOcc) {
      const o = spot.iou_occupied_threshold;
      if (typeof o !== "number" || !Number.isFinite(o) || o < 0 || o > 1) {
        errors.push(`Cajón ${prefix}: iou_occupied_threshold debe estar entre 0 y 1.`);
      }
    }
    if (
      hasFree &&
      hasOcc &&
      typeof spot.iou_free_threshold === "number" &&
      typeof spot.iou_occupied_threshold === "number" &&
      spot.iou_free_threshold >= spot.iou_occupied_threshold
    ) {
      errors.push(
        `Cajón ${prefix}: iou_free_threshold debe ser menor que iou_occupied_threshold.`
      );
    }
  }

  return { valid: errors.length === 0, errors };
}

/**
 * Calcula el resumen de recarga en caliente entre una calibración anterior y una nueva (PF-28).
 */
export function computeCalibrationDiff(prevCalibration, nextCalibration) {
  const prevMap = new Map(
    (prevCalibration?.spots || []).map((spot) => [spot.spot_id, spot])
  );
  const nextSpots = nextCalibration?.spots || [];
  const nextIds = new Set();

  const agregados = [];
  const modificados = [];
  const conservados = [];

  for (const spot of nextSpots) {
    nextIds.add(spot.spot_id);
    const prev = prevMap.get(spot.spot_id);
    if (!prev) {
      agregados.push(spot.spot_id);
      continue;
    }
    if (JSON.stringify(prev) === JSON.stringify(spot)) {
      conservados.push(spot.spot_id);
    } else {
      modificados.push(spot.spot_id);
    }
  }

  const eliminados = Array.from(prevMap.keys()).filter((id) => !nextIds.has(id));

  return {
    status: "recargado",
    parking_lot_id: nextCalibration?.parking_lot_id || "",
    camera_id: nextCalibration?.camera_id || "",
    cajones: nextSpots.length,
    agregados,
    eliminados,
    modificados,
    conservados,
    aplicado_en: new Date().toISOString(),
  };
}

function toAsciiPdfLine(text) {
  return String(text || "")
    .normalize("NFD")
    .replace(/[\u0300-\u036f]/g, "")
    .replace(/\\/g, "\\\\")
    .replace(/\(/g, "\\(")
    .replace(/\)/g, "\\)")
    .replace(/[^\x20-\x7e]/g, " ");
}

/**
 * Genera un documento PDF 1.4 válido en bytes (Uint8Array) sin dependencias externas,
 * equivalente al exportador del backend (`AnalyticsService.exportar_pdf`).
 */
export function buildClientSidePdfBytes(reporte) {
  const filtros = reporte?.filtros || {};
  const resumen = reporte?.resumen || {};
  const horas = Array.isArray(reporte?.horas_pico) ? reporte.horas_pico : [];

  const lines = [
    "TECNOLOGICO NACIONAL DE MEXICO - CAMPUS MORELIA",
    "PARKFLOW: REPORTE EJECUTIVO DE ANALITICA HISTORICA (CU-04)",
    "------------------------------------------------------------------",
    `Periodo: ${filtros.fecha_inicio || ""} al ${filtros.fecha_fin || ""} (${filtros.dias_analizados || 1} dias)`,
    `Campus: ${filtros.campus || "TODOS"}   |   Turno: ${filtros.turno || "TODOS"}`,
    `Generado: ${new Date().toISOString().slice(0, 16).replace("T", " ")} UTC`,
    "",
    "1. INDICADORES CLAVE DE DESEMPENO (KPIs)",
    `   * Capacidad instalada: ${resumen.cajones_totales ?? 0} cajones`,
    `   * Ocupacion promedio: ${resumen.ocupacion_promedio_pct ?? 0}%`,
    `   * Hora pico maxima: ${resumen.hora_pico || "--"} hrs (${resumen.ocupacion_hora_pico_pct ?? 0}%)`,
    `   * Tiempo promedio de estancia: ${resumen.estancia_promedio_min ?? 0} minutos`,
    `   * Indice de rotacion vehicular: ${resumen.indice_rotacion_vehicular ?? 0} vehiculos/cajon/dia`,
    `   * Movimientos acumulados: ${resumen.total_movimientos_periodo ?? 0} vehiculos`,
    "",
    "2. COMPORTAMIENTO POR FRANJA HORARIA",
    ...horas.map(
      (h) =>
        `   - ${h.hora} hrs [${h.turno}]: ${h.ocupacion_pct}% (${h.vehiculos_estimados} veh.)`
    ),
  ];

  const textCommands = ["BT", "/F1 10 Tf", "50 770 Td", "14 TL"];
  for (const line of lines) {
    textCommands.push(`(${toAsciiPdfLine(line)}) Tj T*`);
  }
  textCommands.push("ET");
  const streamText = textCommands.join("\n");

  const objects = [
    "1 0 obj << /Type /Catalog /Pages 2 0 R >> endobj\n",
    "2 0 obj << /Type /Pages /Kids [3 0 R] /Count 1 >> endobj\n",
    "3 0 obj << /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >> endobj\n",
    "4 0 obj << /Type /Font /Subtype /Type1 /BaseFont /Helvetica >> endobj\n",
    `5 0 obj << /Length ${streamText.length} >> stream\n${streamText}\nendstream endobj\n`,
  ];

  let body = "%PDF-1.4\n";
  const offsets = [0];
  for (const obj of objects) {
    offsets.push(body.length);
    body += obj;
  }

  const xrefPos = body.length;
  body += `xref\n0 ${offsets.length}\n`;
  body += "0000000000 65535 f \n";
  for (let i = 1; i < offsets.length; i += 1) {
    body += `${String(offsets[i]).padStart(10, "0")} 00000 n \n`;
  }
  body += `trailer << /Size ${offsets.length} /Root 1 0 R >>\nstartxref\n${xrefPos}\n%%EOF\n`;

  const encoder = new TextEncoder();
  return encoder.encode(body);
}
