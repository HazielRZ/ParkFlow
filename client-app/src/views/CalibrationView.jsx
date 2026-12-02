import React, { useEffect, useState } from "react";
import { usePolygonEditor } from "../hooks/usePolygonEditor.js";
import { PolygonCalibrationEditor } from "../components/calibration/PolygonCalibrationEditor.jsx";
import { authHeaders } from "../services/authService.js";

const API_BASE_URL = (import.meta.env.VITE_BACKEND_URL || "http://localhost:8000").replace(/\/$/, "");

export function CalibrationView({ parkingLotId, session, onBack }) {
  const [calibration, setCalibration] = useState(null);
  const [error, setError] = useState("");
  const [saving, setSaving] = useState(false);
  const editor = usePolygonEditor([]);

  useEffect(() => {
    let active = true;
    async function load() {
      setError("");
      const response = await fetch(
        `${API_BASE_URL}/api/calibracion/zones/${parkingLotId}/polygons`,
        { headers: authHeaders(session) },
      );
      if (response.status === 404) {
        setCalibration({
          parking_lot_id: parkingLotId,
          zone_id: "C1N-Z1",
          camera_id: "e6f4776b-3122-4a0b-857e-3c22db92dcb1",
          version: 1,
          base_version: 1,
          reference_width: 1280,
          reference_height: 720,
          normalized: true,
          spots: [],
        });
        editor.setSpots([]);
        return;
      }
      const payload = await response.json();
      if (!response.ok) throw new Error(payload.detail || "No se pudo cargar la calibración");
      if (active) {
        setCalibration(payload);
        editor.setSpots(payload.spots || []);
      }
    }
    load().catch((loadError) => active && setError(loadError.message));
    return () => { active = false; };
  }, [parkingLotId, session]);

  async function save() {
    if (!calibration) return;
    setSaving(true);
    setError("");
    try {
      const response = await fetch(
        `${API_BASE_URL}/api/calibracion/zones/${parkingLotId}/polygons`,
        {
          method: "PUT",
          headers: {
            "Content-Type": "application/json",
            ...authHeaders(session),
          },
          body: JSON.stringify({
            base_version: calibration.version,
            camera_id: calibration.camera_id,
            zone_id: calibration.zone_id,
            reference_width: calibration.reference_width,
            reference_height: calibration.reference_height,
            normalized: true,
            spots: editor.spots,
          }),
        },
      );
      const payload = await response.json();
      if (response.status === 409) {
        setError("Otro administrador modificó la calibración. Recarga y vuelve a intentar.");
        return;
      }
      if (response.status === 403) {
        setError("Solo un Administrador puede guardar la calibración.");
        return;
      }
      if (!response.ok) throw new Error(payload.detail || "No se pudo guardar");
      setCalibration(payload);
      editor.setSpots(payload.spots);
    } catch (saveError) {
      setError(saveError.message);
    } finally {
      setSaving(false);
    }
  }

  if (!calibration) return <main className="pf-calibration-loading">Cargando calibración...</main>;

  return (
    <main className="pf-calibration-view">
      <header className="pf-calibration-header">
        <button type="button" onClick={onBack}>← Volver</button>
        <div>
          <h2>Calibración de polígonos</h2>
          <p>{parkingLotId} · Versión {calibration.version}</p>
        </div>
      </header>
      <PolygonCalibrationEditor
        editor={editor}
        referenceWidth={calibration.reference_width}
        referenceHeight={calibration.reference_height}
        referenceImageUrl={`${API_BASE_URL}/reference/${parkingLotId}.jpg`}
        onSave={save}
        saving={saving}
        error={error}
      />
    </main>
  );
}
