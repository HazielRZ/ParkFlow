import React, { useMemo, useRef, useState } from "react";
import { denormalizePolygon } from "../../utils/polygonGeometry.js";

export function PolygonCalibrationEditor({
  editor,
  referenceWidth,
  referenceHeight,
  referenceImageUrl,
  onSave,
  saving,
  error,
}) {
  const svgRef = useRef(null);
  const [drag, setDrag] = useState(null);

  const selected = editor.selectedSpot;
  const viewBox = `0 0 ${referenceWidth} ${referenceHeight}`;

  const scaledPoints = useMemo(() => {
    if (!selected) return "";
    return denormalizePolygon(selected.vertices, referenceWidth, referenceHeight)
      .map((point) => point.join(","))
      .join(" ");
  }, [selected, referenceWidth, referenceHeight]);

  function svgPoint(event) {
    const svg = svgRef.current;
    if (!svg) return null;
    const point = svg.createSVGPoint();
    point.x = event.clientX;
    point.y = event.clientY;
    return point.matrixTransform(svg.getScreenCTM().inverse());
  }

  function startVertex(index, event) {
    event.stopPropagation();
    setDrag(index);
  }

  function onPointerMove(event) {
    if (drag === null || !selected) return;
    const point = svgPoint(event);
    if (!point) return;
    const next = selected.vertices.map((vertex, index) =>
      index === drag
        ? [
            Math.max(0, Math.min(1, point.x / referenceWidth)),
            Math.max(0, Math.min(1, point.y / referenceHeight)),
          ]
        : vertex,
    );
    editor.updateSpot(selected.spot_id, { vertices: next });
  }

  function endDrag() {
    setDrag(null);
  }

  function addVertex() {
    if (!selected) return;
    if (selected.vertices.length >= 64) return;
    const [x1, y1] = selected.vertices[selected.vertices.length - 1];
    const [x2, y2] = selected.vertices[0];
    const next = [
      ...selected.vertices,
      [(x1 + x2) / 2, (y1 + y2) / 2],
    ];
    editor.updateSpot(selected.spot_id, { vertices: next });
  }

  function removeVertex() {
    if (!selected || selected.vertices.length <= 3) return;
    editor.updateSpot(selected.spot_id, {
      vertices: selected.vertices.slice(0, -1),
    });
  }

  function onCanvasClick(event) {
    if (event.target !== svgRef.current && event.target.tagName !== "image") return;
    if (!selected) return;
  }

  return (
    <section className="pf-calibration-editor">
      <div className="pf-calibration-toolbar">
        <button type="button" onClick={editor.addSpot}>Agregar cajón</button>
        <button type="button" onClick={addVertex} disabled={!selected}>Agregar vértice</button>
        <button type="button" onClick={removeVertex} disabled={!selected || selected?.vertices.length <= 3}>
          Eliminar vértice
        </button>
        <button type="button" onClick={() => selected && editor.removeSpot(selected.spot_id)}>
          Eliminar cajón
        </button>
      </div>

      {selected && (
        <div className="pf-calibration-form">
          <label>
            Slot
            <input
              value={selected.slot_name}
              onChange={(event) =>
                editor.updateSpot(selected.spot_id, { slot_name: event.target.value })
              }
            />
          </label>
          <label>
            spot_id
            <input
              value={selected.spot_id}
              onChange={(event) =>
                editor.updateSpot(selected.spot_id, { spot_id: event.target.value })
              }
            />
          </label>
        </div>
      )}

      <div className="pf-calibration-stage">
        <svg
          ref={svgRef}
          viewBox={viewBox}
          onPointerMove={onPointerMove}
          onPointerUp={endDrag}
          onPointerLeave={endDrag}
          onClick={onCanvasClick}
        >
          {referenceImageUrl && (
            <image href={referenceImageUrl} width={referenceWidth} height={referenceHeight} />
          )}
          {editor.spots.map((spot) => {
            const points = denormalizePolygon(
              spot.vertices,
              referenceWidth,
              referenceHeight,
            ).map((point) => point.join(",")).join(" ");
            const active = spot.spot_id === editor.selectedSpotId;
            return (
              <polygon
                key={spot.spot_id}
                points={points}
                fill={active ? "rgba(27,57,106,.28)" : "rgba(27,57,106,.12)"}
                stroke={active ? "#1b396a" : "#74a0d4"}
                strokeWidth="3"
                onClick={(event) => {
                  event.stopPropagation();
                  editor.setSelectedSpotId(spot.spot_id);
                }}
              />
            );
          })}
          {selected && scaledPoints && (
            denormalizePolygon(selected.vertices, referenceWidth, referenceHeight).map(
              ([x, y], index) => (
                <circle
                  key={index}
                  cx={x}
                  cy={y}
                  r="12"
                  fill="#ffffff"
                  stroke="#1b396a"
                  strokeWidth="4"
                  onPointerDown={(event) => startVertex(index, event)}
                />
              ),
            )
          )}
        </svg>
      </div>

      {editor.validationError && (
        <p className="pf-calibration-error" role="alert">{editor.validationError}</p>
      )}
      {error && <p className="pf-calibration-error" role="alert">{error}</p>}
      <button
        type="button"
        className="pf-calibration-save"
        disabled={saving || Boolean(editor.validationError)}
        onClick={onSave}
      >
        {saving ? "Guardando..." : "Guardar calibración"}
      </button>
    </section>
  );
}
