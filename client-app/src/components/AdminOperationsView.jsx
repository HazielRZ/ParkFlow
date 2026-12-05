/**
 * Centro Operativo, Seguridad RBAC, Control Manual y Calibración de Polígonos
 * (RNF-02 · RF-03 · INT-HW-02 · RF-06 / INT-UI-02 · PF-28).
 * Cumple style-agents.md (cero emojis nativos, SVG vectoriales, Light/Dark mode)
 * y OT-01 (imágenes cargadas solo en RAM del navegador).
 * Licencia: PolyForm Noncommercial License 1.0.0
 */

import React, { useMemo, useRef, useState } from "react";
import {
  AlertTriangleIcon,
  ArrowLeftIcon,
  CheckCircleIcon,
  CrosshairIcon,
  DownloadIcon,
  LockIcon,
  LogOutIcon,
  PlusIcon,
  RadioIcon,
  ShieldIcon,
  TrashIcon,
  UnlockIcon,
  UploadIcon,
} from "./Icons.jsx";
import {
  DEMO_USERS,
  RBAC_MATRIX,
  authenticateDemoUser,
  canAccessAnalyticsReports,
  canAccessManualOverride,
  canAccessPolygonCalibration,
} from "../utils/demoAuth.js";
import { AnalyticsReportsView } from "./AnalyticsReportsView.jsx";
import {
  DEFAULT_CAMERA_CALIBRATION,
  computeCalibrationDiff,
  computePolygonArea,
  validatePolygonCalibration,
} from "../utils/polygonCalibration.js";

const API_BASE =
  (typeof import.meta !== "undefined" && import.meta.env?.VITE_API_BASE_URL) ||
  "http://localhost:8000";

const MANUAL_STATES = [
  "Libre",
  "Ocupado",
  "Reservado",
  "Obras",
  "Emergencia",
];

function formatPolygonPoints(vertices) {
  return (vertices || []).map(([x, y]) => `${x},${y}`).join(" ");
}

function getPolygonCenter(vertices) {
  if (!Array.isArray(vertices) || vertices.length === 0) {
    return { x: 0, y: 0 };
  }
  const sum = vertices.reduce(
    (acc, [x, y]) => ({ x: acc.x + x, y: acc.y + y }),
    { x: 0, y: 0 }
  );
  return {
    x: Math.round(sum.x / vertices.length),
    y: Math.round(sum.y / vertices.length),
  };
}

export function AdminOperationsView({
  lots = [],
  manualOverrides = {},
  onApplyManualOverride,
  onReleaseManualOverride,
  onBack,
}) {
  const [session, setSession] = useState(null);
  const [emailInput, setEmailInput] = useState("");
  const [passwordInput, setPasswordInput] = useState("");
  const [authError, setAuthError] = useState("");
  const [authLoading, setAuthLoading] = useState(false);

  const [activeTab, setActiveTab] = useState("manual");

  // --- Estado RF-03 (Control Manual y Barreras) ---
  const [selectedLotId, setSelectedLotId] = useState(
    lots[0]?.id || "ITM-CAMPUS1-EST-NORTE"
  );
  const selectedLot = useMemo(
    () => lots.find((l) => l.id === selectedLotId) || lots[0],
    [lots, selectedLotId]
  );
  const lotSpots = useMemo(
    () => (selectedLot?.zones || []).flatMap((z) => z.spots || []),
    [selectedLot]
  );
  const [selectedPolygonId, setSelectedPolygonId] = useState(
    lotSpots[0]?.polygon_id || "poly-itm-a01"
  );
  const [overrideState, setOverrideState] = useState("Obras");
  const [overrideReason, setOverrideReason] = useState(
    "Mantenimiento preventivo de cajón"
  );
  const [manualPlate, setManualPlate] = useState("ITM-2026");
  const [manualFeedback, setManualFeedback] = useState("");
  const [barrierNetFlow, setBarrierNetFlow] = useState(0);
  const [auditLog, setAuditLog] = useState([]);

  // --- Estado RF-06 (Editor Interactivo de Polígonos) ---
  const [calibration, setCalibration] = useState(() =>
    structuredClone(DEFAULT_CAMERA_CALIBRATION)
  );
  const [savedCalibration, setSavedCalibration] = useState(() =>
    structuredClone(DEFAULT_CAMERA_CALIBRATION)
  );
  const [selectedCalSpotId, setSelectedCalSpotId] = useState(
    DEFAULT_CAMERA_CALIBRATION.spots[0].spot_id
  );
  const [drawingMode, setDrawingMode] = useState(false);
  const [draftVertices, setDraftVertices] = useState([]);
  const [cameraPreviewUrl, setCameraPreviewUrl] = useState(null);
  const [calFeedback, setCalFeedback] = useState(null);
  const [calSummary, setCalSummary] = useState(null);
  const svgRef = useRef(null);

  const appendAudit = (action, detail) => {
    setAuditLog((prev) => [
      {
        id: `${Date.now()}-${prev.length}`,
        time: new Date().toLocaleTimeString("es-MX", { hour12: false }),
        actor: session?.correo || "sistema",
        action,
        detail,
      },
      ...prev.slice(0, 9),
    ]);
  };

  // --- Autenticación RNF-02 ---
  const handleLoginSubmit = async (
    event,
    overrideEmail = null,
    overridePassword = null
  ) => {
    if (event) {
      event.preventDefault();
    }
    const targetEmail = (overrideEmail ?? emailInput).trim();
    const targetPassword = overridePassword ?? passwordInput;

    setAuthError("");
    setAuthLoading(true);

    try {
      const res = await fetch(`${API_BASE}/api/auth/login`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ correo: targetEmail, password: targetPassword }),
      });

      if (res.ok) {
        const data = await res.json();
        setSession({
          correo: targetEmail.toLowerCase(),
          rol: data.rol,
          access_token: data.access_token,
          mode: "backend",
        });
        setAuthLoading(false);
        return;
      }

      if (res.status === 422 || res.status === 401) {
        const errData = await res.json().catch(() => ({}));
        const detail = Array.isArray(errData.detail)
          ? errData.detail[0]?.msg || "Dominio no institucional (@morelia.tecnm.mx)."
          : errData.detail || "Correo o contraseña incorrectos.";
        setAuthError(`HTTP ${res.status}: ${detail}`);
        setAuthLoading(false);
        return;
      }
    } catch {
      // Backend fuera de línea: fallback transparente a catálogo demo institucional
    }

    const demoResult = authenticateDemoUser(targetEmail, targetPassword);
    if (!demoResult.ok) {
      setAuthError(`HTTP ${demoResult.status}: ${demoResult.error}`);
      setAuthLoading(false);
      return;
    }

    setSession(demoResult.user);
    setAuthLoading(false);
  };

  const handleQuickDemoLogin = (demoUser) => {
    setEmailInput(demoUser.correo);
    setPasswordInput(demoUser.password);
    handleLoginSubmit(null, demoUser.correo, demoUser.password);
  };

  const handleLogout = () => {
    setSession(null);
    setAuthError("");
    setManualFeedback("");
    setCalFeedback(null);
    setCalSummary(null);
  };

  // --- Control Manual RF-03 ---
  const activeSlotId = useMemo(() => {
    if (lotSpots.some((s) => s.polygon_id === selectedPolygonId)) {
      return selectedPolygonId;
    }
    return lotSpots[0]?.polygon_id || "";
  }, [lotSpots, selectedPolygonId]);

  const currentManualLock =
    manualOverrides?.[selectedLotId]?.[activeSlotId] || null;

  const handleApplyManualLock = async () => {
    if (!session || !canAccessManualOverride(session.rol)) {
      return;
    }
    if (overrideReason.trim().length < 3) {
      setManualFeedback("Indica un motivo de al menos 3 caracteres.");
      return;
    }

    let backendSynced = false;
    if (session.mode === "backend") {
      try {
        const res = await fetch(`${API_BASE}/api/accesos/sobrescritura-manual`, {
          method: "POST",
          headers: {
            "Content-Type": "application/json",
            Authorization: `Bearer ${session.access_token}`,
          },
          body: JSON.stringify({
            parking_lot_id: selectedLotId,
            polygon_id: activeSlotId,
            estado: overrideState,
            motivo: overrideReason.trim(),
          }),
        });
        backendSynced = res.ok;
      } catch {
        backendSynced = false;
      }
    }

    if (onApplyManualOverride) {
      onApplyManualOverride({
        lotId: selectedLotId,
        polygonId: activeSlotId,
        state: overrideState,
        reason: overrideReason.trim(),
      });
    }

    const spotObj = lotSpots.find((s) => s.polygon_id === activeSlotId);
    const label = spotObj?.slot_name || activeSlotId;
    appendAudit(
      "OVERRIDE_MANUAL_LOCK",
      `${label} -> ${overrideState} (${overrideReason.trim()})`
    );
    setManualFeedback(
      `Lock manual aplicado a ${label} (${overrideState})${
        backendSynced ? " y sincronizado con backend." : " en vista operativa."
      }`
    );
  };

  const handleReleaseLock = async () => {
    if (!session || !canAccessManualOverride(session.rol)) {
      return;
    }
    if (session.mode === "backend") {
      try {
        await fetch(`${API_BASE}/api/accesos/liberar-bloqueo`, {
          method: "POST",
          headers: {
            "Content-Type": "application/json",
            Authorization: `Bearer ${session.access_token}`,
          },
          body: JSON.stringify({
            parking_lot_id: selectedLotId,
            polygon_id: activeSlotId,
            motivo: "Control devuelto a CV",
          }),
        });
      } catch {
        // Degradación local
      }
    }

    if (onReleaseManualOverride) {
      onReleaseManualOverride({
        lotId: selectedLotId,
        polygonId: activeSlotId,
      });
    }

    const spotObj = lotSpots.find((s) => s.polygon_id === activeSlotId);
    const label = spotObj?.slot_name || activeSlotId;
    appendAudit("LIBERAR_LOCK_MANUAL", `${label} devuelto a inferencia YOLO/CV`);
    setManualFeedback(`Bloqueo liberado en ${label}; visión computacional activa.`);
  };

  const handleManualPlateRegistry = async (targetState) => {
    if (!session || !canAccessManualOverride(session.rol)) {
      return;
    }
    const cleanPlate = manualPlate.trim().replace(/[^A-Za-z0-9-]/g, "");
    if (!cleanPlate) {
      setManualFeedback("Ingresa una placa válida (letras, números o guion).");
      return;
    }

    if (session.mode === "backend") {
      try {
        await fetch(`${API_BASE}/api/accesos/registro-manual`, {
          method: "POST",
          headers: {
            "Content-Type": "application/json",
            Authorization: `Bearer ${session.access_token}`,
          },
          body: JSON.stringify({
            parking_lot_id: selectedLotId,
            polygon_id: activeSlotId,
            placa: cleanPlate,
            estado: targetState,
          }),
        });
      } catch {
        // Degradación local
      }
    }

    if (onApplyManualOverride) {
      onApplyManualOverride({
        lotId: selectedLotId,
        polygonId: activeSlotId,
        state: targetState,
        reason: `Registro caseta placa ${cleanPlate}`,
      });
    }

    const spotObj = lotSpots.find((s) => s.polygon_id === activeSlotId);
    const label = spotObj?.slot_name || activeSlotId;
    appendAudit("REGISTRO_MANUAL_ACCESO", `Placa ${cleanPlate} · ${label} -> ${targetState}`);
    setManualFeedback(`Acceso registrado (${cleanPlate}) en ${label}: ${targetState}.`);
  };

  const handleBarrierPulse = async (evento) => {
    setBarrierNetFlow((prev) =>
      evento === "ENTRADA" ? prev + 1 : Math.max(0, prev - 1)
    );
    try {
      await fetch(`${API_BASE}/api/accesos/barreras/pulso`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          parking_lot_id: selectedLotId,
          barrier_id: "PLUMA-NORTE-01",
          evento,
        }),
      });
    } catch {
      // Simulación local si backend está apagado
    }
    appendAudit("PULSO_BARRERA", `${selectedLotId} · PLUMA-NORTE-01 -> ${evento}`);
    setManualFeedback(`Pulso de barrera ${evento} procesado (INT-HW-02).`);
  };

  // --- Editor de Polígonos RF-06 ---
  const selectedCalSpot = useMemo(
    () =>
      calibration.spots.find((s) => s.spot_id === selectedCalSpotId) ||
      calibration.spots[0] ||
      null,
    [calibration.spots, selectedCalSpotId]
  );

  const handleSvgCanvasClick = (event) => {
    if (!drawingMode || !svgRef.current) {
      return;
    }
    const rect = svgRef.current.getBoundingClientRect();
    if (!rect.width || !rect.height) {
      return;
    }
    const x = Math.round(
      ((event.clientX - rect.left) / rect.width) * calibration.reference_width
    );
    const y = Math.round(
      ((event.clientY - rect.top) / rect.height) * calibration.reference_height
    );
    const clampedX = Math.max(0, Math.min(calibration.reference_width, x));
    const clampedY = Math.max(0, Math.min(calibration.reference_height, y));
    setDraftVertices((prev) => [...prev, [clampedX, clampedY]]);
  };

  const handleCompletePolygon = () => {
    if (draftVertices.length < 3) {
      setCalFeedback({
        type: "error",
        text: "Marca al menos 3 vértices sobre el lienzo para cerrar el polígono.",
      });
      return;
    }
    if (computePolygonArea(draftVertices) <= 10) {
      setCalFeedback({
        type: "error",
        text: "El polígono dibujado tiene área insuficiente o colineal.",
      });
      return;
    }
    const nextIndex = calibration.spots.length + 1;
    const suffix = String(nextIndex).padStart(2, "0");
    const newSpot = {
      spot_id: `poly-itm-custom-${Date.now().toString().slice(-4)}`,
      slot_name: `N-${suffix}`,
      zone_id: calibration.zone_id || "C1N-Z1",
      vertices: draftVertices,
      iou_free_threshold: 0.2,
      iou_occupied_threshold: 0.5,
    };
    setCalibration((prev) => ({
      ...prev,
      spots: [...prev.spots, newSpot],
    }));
    setSelectedCalSpotId(newSpot.spot_id);
    setDraftVertices([]);
    setDrawingMode(false);
    setCalFeedback({
      type: "ok",
      text: `Cajón ${newSpot.slot_name} agregado. Aplica Hot-Reload para enviarlo a CV.`,
    });
  };

  const handleUpdateSelectedSpot = (patch) => {
    if (!selectedCalSpot) {
      return;
    }
    setCalibration((prev) => ({
      ...prev,
      spots: prev.spots.map((spot) =>
        spot.spot_id === selectedCalSpot.spot_id ? { ...spot, ...patch } : spot
      ),
    }));
  };

  const handleDeleteSelectedSpot = () => {
    if (!selectedCalSpot || calibration.spots.length <= 1) {
      setCalFeedback({
        type: "error",
        text: "Debe quedar al menos 1 polígono en la calibración.",
      });
      return;
    }
    const remaining = calibration.spots.filter(
      (spot) => spot.spot_id !== selectedCalSpot.spot_id
    );
    setCalibration((prev) => ({ ...prev, spots: remaining }));
    setSelectedCalSpotId(remaining[0].spot_id);
    setCalFeedback({
      type: "ok",
      text: `Polígono ${selectedCalSpot.slot_name} marcado para eliminación en el próximo Hot-Reload.`,
    });
  };

  const handleLoadFramePreview = (event) => {
    const file = event.target.files?.[0];
    if (!file) {
      return;
    }
    if (cameraPreviewUrl) {
      URL.revokeObjectURL(cameraPreviewUrl);
    }
    // OT-01: solo ObjectURL local en RAM del navegador, nunca se envía al servidor.
    setCameraPreviewUrl(URL.createObjectURL(file));
    setCalFeedback({
      type: "ok",
      text: "Frame de referencia cargado en memoria local (OT-01: sin subida ni persistencia).",
    });
  };

  const handleLoadFromBackend = async () => {
    if (!session || session.mode !== "backend") {
      setCalibration(structuredClone(DEFAULT_CAMERA_CALIBRATION));
      setCalFeedback({
        type: "ok",
        text: "Calibración base ITM Campus 1 Norte cargada.",
      });
      return;
    }
    try {
      const res = await fetch(`${API_BASE}/api/calibracion/poligonos`, {
        headers: { Authorization: `Bearer ${session.access_token}` },
      });
      if (!res.ok) {
        throw new Error(`HTTP ${res.status}`);
      }
      const data = await res.json();
      setCalibration(data);
      setSavedCalibration(structuredClone(data));
      if (data.spots?.[0]) {
        setSelectedCalSpotId(data.spots[0].spot_id);
      }
      setCalFeedback({
        type: "ok",
        text: "Polígonos vigentes cargados desde /cv-service.",
      });
    } catch {
      setCalFeedback({
        type: "error",
        text: "No se pudo consultar /api/calibracion/poligonos (usa el preset local).",
      });
    }
  };

  const handleExportCalibrationJson = () => {
    const validation = validatePolygonCalibration(calibration);
    if (!validation.valid) {
      setCalFeedback({ type: "error", text: validation.errors[0] });
      return;
    }
    const blob = new Blob([JSON.stringify(calibration, null, 2)], {
      type: "application/json",
    });
    const url = URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = url;
    link.download = "polygons_itm_campus1.json";
    document.body.appendChild(link);
    link.click();
    document.body.removeChild(link);
    URL.revokeObjectURL(url);
    setCalFeedback({ type: "ok", text: "Archivo polygons_itm_campus1.json descargado." });
  };

  const handleHotReloadCalibration = async () => {
    if (!session || !canAccessPolygonCalibration(session.rol)) {
      return;
    }
    const validation = validatePolygonCalibration(calibration);
    if (!validation.valid) {
      setCalFeedback({ type: "error", text: validation.errors[0] });
      return;
    }

    let summary = null;
    let viaBackend = false;

    if (session.mode === "backend") {
      try {
        const res = await fetch(`${API_BASE}/api/calibracion/poligonos`, {
          method: "PUT",
          headers: {
            "Content-Type": "application/json",
            Authorization: `Bearer ${session.access_token}`,
          },
          body: JSON.stringify(calibration),
        });
        if (res.ok) {
          const data = await res.json();
          summary = data.recarga;
          viaBackend = true;
        }
      } catch {
        viaBackend = false;
      }
    }

    if (!summary) {
      summary = computeCalibrationDiff(savedCalibration, calibration);
    }

    setSavedCalibration(structuredClone(calibration));
    setCalSummary(summary);
    appendAudit(
      "CALIBRACION_POLIGONOS",
      `${calibration.parking_lot_id} · ${summary.cajones} cajones (+${summary.agregados.length}/-${summary.eliminados.length}/~${summary.modificados.length})`
    );
    setCalFeedback({
      type: "ok",
      text: viaBackend
        ? "Recarga en caliente aplicada en /cv-service sin cortar el stream RTSP."
        : "Recarga en caliente validada y aplicada en modo demostración local (PF-28).",
    });
  };

  return (
    <section
      className="pf-admin-shell"
      aria-label="Centro operativo, seguridad RBAC y calibración"
    >
      <div className="pf-analytics-head">
        <div>
          <span className="pf-analytics-eyebrow">
            <ShieldIcon size={13} />
            <span>RNF-02 · RF-03 · RF-06</span>
          </span>
          <h2 className="pf-analytics-title">
            Centro <em className="pf-italic-accent-dark">operativo</em>
          </h2>
          <p className="pf-analytics-subtitle">
            Autenticación institucional, sobrescritura manual y calibración de polígonos
          </p>
        </div>
        <button type="button" className="pf-back-btn" onClick={onBack}>
          <ArrowLeftIcon size={15} />
          <span>Monitor</span>
        </button>
      </div>

      {/* 1. Login institucional RNF-02 */}
      {!session ? (
        <div className="pf-auth-card">
          <div className="pf-auth-card-head">
            <LockIcon size={18} />
            <div>
              <strong>Acceso institucional ITM (RNF-02)</strong>
              <p>
                Restringido a cuentas <code>@morelia.tecnm.mx</code> con control RBAC.
              </p>
            </div>
          </div>

          <form className="pf-auth-form" onSubmit={handleLoginSubmit}>
            <label className="pf-field">
              <span>Correo institucional</span>
              <input
                type="email"
                required
                placeholder="admin@morelia.tecnm.mx"
                value={emailInput}
                onChange={(e) => setEmailInput(e.target.value)}
              />
            </label>

            <label className="pf-field">
              <span>Contraseña</span>
              <input
                type="password"
                required
                placeholder="••••••••"
                value={passwordInput}
                onChange={(e) => setPasswordInput(e.target.value)}
              />
            </label>

            {authError && (
              <div className="pf-admin-alert" data-tone="error" role="alert">
                <AlertTriangleIcon size={15} />
                <span>{authError}</span>
              </div>
            )}

            <button
              type="submit"
              className="pf-primary-btn"
              disabled={authLoading}
            >
              <LockIcon size={15} />
              <span>{authLoading ? "Verificando..." : "Iniciar sesión"}</span>
            </button>
          </form>

          <div className="pf-auth-quick-wrap">
            <span className="pf-auth-quick-label">
              Accesos rápidos para demostración:
            </span>
            <div className="pf-auth-quick-row">
              {DEMO_USERS.map((user) => (
                <button
                  key={user.correo}
                  type="button"
                  className="pf-filter-chip"
                  onClick={() => handleQuickDemoLogin(user)}
                >
                  {user.label}
                </button>
              ))}
            </div>
          </div>
        </div>
      ) : (
        <>
          {/* Sesión activa */}
          <div className="pf-session-bar">
            <div className="pf-session-info">
              <span className="pf-role-badge" data-role={session.rol}>
                {session.rol}
              </span>
              <div className="pf-session-meta">
                <strong>{session.correo}</strong>
                <span>
                  {session.mode === "backend"
                    ? "Sesión JWT en vivo (/api-backend)"
                    : "Sesión JWT simulada (modo demo local)"}
                </span>
              </div>
            </div>
            <button
              type="button"
              className="pf-back-btn"
              onClick={handleLogout}
              title="Cerrar sesión"
            >
              <LogOutIcon size={15} />
              <span>Salir</span>
            </button>
          </div>

          {/* Pestañas operativas */}
          <div className="pf-admin-tabs" role="tablist">
            <button
              type="button"
              role="tab"
              aria-selected={activeTab === "manual"}
              className="pf-admin-tab"
              onClick={() => setActiveTab("manual")}
            >
              Control manual (RF-03)
            </button>
            <button
              type="button"
              role="tab"
              aria-selected={activeTab === "reports"}
              className="pf-admin-tab"
              onClick={() => setActiveTab("reports")}
            >
              Reportes (RF-05)
            </button>
            <button
              type="button"
              role="tab"
              aria-selected={activeTab === "calibration"}
              className="pf-admin-tab"
              onClick={() => setActiveTab("calibration")}
            >
              Polígonos (RF-06)
            </button>
            <button
              type="button"
              role="tab"
              aria-selected={activeTab === "rbac"}
              className="pf-admin-tab"
              onClick={() => setActiveTab("rbac")}
            >
              Matriz RBAC
            </button>
          </div>

          {/* TAB 1: Control Manual + Barreras RF-03 */}
          {activeTab === "manual" && (
            <div className="pf-admin-panel">
              {!canAccessManualOverride(session.rol) ? (
                <div className="pf-admin-alert" data-tone="error" role="alert">
                  <AlertTriangleIcon size={16} />
                  <span>
                    HTTP 403 Forbidden: El rol <strong>{session.rol}</strong> no tiene
                    permisos para sobrescritura manual ni control de caseta (solo
                    Administrador o Vigilancia).
                  </span>
                </div>
              ) : (
                <>
                  <div className="pf-analytics-filters">
                    <label className="pf-field">
                      <span>Estacionamiento</span>
                      <select
                        value={selectedLotId}
                        onChange={(e) => setSelectedLotId(e.target.value)}
                      >
                        {lots.map((lot) => (
                          <option key={lot.id} value={lot.id}>
                            {lot.shortName}
                          </option>
                        ))}
                      </select>
                    </label>

                    <label className="pf-field">
                      <span>Cajón objetivo</span>
                      <select
                        value={activeSlotId}
                        onChange={(e) => setSelectedPolygonId(e.target.value)}
                      >
                        {lotSpots.map((spot) => (
                          <option key={spot.polygon_id} value={spot.polygon_id}>
                            {spot.slot_name} ({spot.state})
                          </option>
                        ))}
                      </select>
                    </label>

                    <label className="pf-field">
                      <span>Estado forzado (RF-03)</span>
                      <select
                        value={overrideState}
                        onChange={(e) => setOverrideState(e.target.value)}
                      >
                        {MANUAL_STATES.map((st) => (
                          <option key={st} value={st}>
                            {st}
                          </option>
                        ))}
                      </select>
                    </label>

                    <label className="pf-field">
                      <span>Placa (registro caseta)</span>
                      <input
                        type="text"
                        maxLength={20}
                        value={manualPlate}
                        onChange={(e) => setManualPlate(e.target.value)}
                      />
                    </label>
                  </div>

                  <label className="pf-field" style={{ marginBottom: "0.75rem" }}>
                    <span>Motivo de sobrescritura / lock</span>
                    <input
                      type="text"
                      value={overrideReason}
                      onChange={(e) => setOverrideReason(e.target.value)}
                    />
                  </label>

                  {currentManualLock && (
                    <div className="pf-admin-alert" data-tone="warn">
                      <LockIcon size={15} />
                      <span>
                        Lock manual activo en este cajón ({currentManualLock.state}):{" "}
                        {currentManualLock.lock_reason}. La inferencia CV queda
                        ignorada hasta liberarlo.
                      </span>
                    </div>
                  )}

                  <div className="pf-analytics-actions">
                    <button
                      type="button"
                      className="pf-primary-btn"
                      onClick={handleApplyManualLock}
                    >
                      <LockIcon size={15} />
                      <span>Forzar estado con Lock</span>
                    </button>
                    <button
                      type="button"
                      className="pf-secondary-btn"
                      onClick={handleReleaseLock}
                    >
                      <UnlockIcon size={15} />
                      <span>Liberar Lock a CV</span>
                    </button>
                    <button
                      type="button"
                      className="pf-secondary-btn"
                      onClick={() => handleManualPlateRegistry("Ocupado")}
                    >
                      <span>Entrada manual</span>
                    </button>
                    <button
                      type="button"
                      className="pf-secondary-btn"
                      onClick={() => handleManualPlateRegistry("Libre")}
                    >
                      <span>Salida manual</span>
                    </button>
                  </div>

                  {/* Sensores y barreras físicas INT-HW-02 */}
                  <div className="pf-barrier-box">
                    <div className="pf-barrier-info">
                      <RadioIcon size={16} />
                      <div>
                        <strong>Barreras físicas (INT-HW-02)</strong>
                        <span className="tabular-nums">
                          Flujo neto en caseta: {barrierNetFlow} vehículos
                        </span>
                      </div>
                    </div>
                    <div className="pf-barrier-actions">
                      <button
                        type="button"
                        className="pf-filter-chip"
                        onClick={() => handleBarrierPulse("ENTRADA")}
                      >
                        + Pulso ENTRADA
                      </button>
                      <button
                        type="button"
                        className="pf-filter-chip"
                        onClick={() => handleBarrierPulse("SALIDA")}
                      >
                        - Pulso SALIDA
                      </button>
                    </div>
                  </div>

                  {manualFeedback && (
                    <div className="pf-admin-alert" data-tone="ok" role="status">
                      <CheckCircleIcon size={15} />
                      <span>{manualFeedback}</span>
                    </div>
                  )}

                  {auditLog.length > 0 && (
                    <div className="pf-audit-box">
                      <h4>Bitácora de auditoría en sesión</h4>
                      <ul>
                        {auditLog.map((entry) => (
                          <li key={entry.id}>
                            <span className="tabular-nums">{entry.time}</span>
                            <strong>{entry.action}</strong>
                            <span>{entry.detail}</span>
                          </li>
                        ))}
                      </ul>
                    </div>
                  )}
                </>
              )}
            </div>
          )}

          {/* TAB 2: Reportes Analíticos RF-05 (solo Admin y Vigilancia) */}
          {activeTab === "reports" && (
            <div className="pf-admin-panel">
              {!canAccessAnalyticsReports(session.rol) ? (
                <div className="pf-admin-alert" data-tone="error" role="alert">
                  <AlertTriangleIcon size={16} />
                  <span>
                    HTTP 403 Forbidden: El rol <strong>{session.rol}</strong> no
                    puede ver ni descargar reportes analíticos (exclusivo{" "}
                    <strong>Administrador</strong> o <strong>Vigilancia</strong>).
                  </span>
                </div>
              ) : (
                <AnalyticsReportsView
                  embedded={true}
                  accessToken={session.access_token}
                  userRole={session.rol}
                />
              )}
            </div>
          )}

          {/* TAB 3: Editor Interactivo de Polígonos RF-06 */}
          {activeTab === "calibration" && (
            <div className="pf-admin-panel">
              {!canAccessPolygonCalibration(session.rol) ? (
                <div className="pf-admin-alert" data-tone="error" role="alert">
                  <AlertTriangleIcon size={16} />
                  <span>
                    HTTP 403 Forbidden: El rol <strong>{session.rol}</strong> no puede
                    calibrar polígonos. Exclusivo del rol <strong>Administrador</strong>{" "}
                    (RNF-02).
                  </span>
                </div>
              ) : (
                <>
                  <div className="pf-cal-toolbar">
                    <button
                      type="button"
                      className={drawingMode ? "pf-primary-btn" : "pf-secondary-btn"}
                      onClick={() => {
                        setDrawingMode((prev) => !prev);
                        setDraftVertices([]);
                      }}
                    >
                      <CrosshairIcon size={15} />
                      <span>
                        {drawingMode ? "Dibujando vértices..." : "Dibujar nuevo cajón"}
                      </span>
                    </button>

                    {drawingMode && (
                      <>
                        <button
                          type="button"
                          className="pf-primary-btn"
                          onClick={handleCompletePolygon}
                        >
                          <PlusIcon size={15} />
                          <span>Completar ({draftVertices.length} pts)</span>
                        </button>
                        <button
                          type="button"
                          className="pf-filter-chip"
                          onClick={() =>
                            setDraftVertices((prev) => prev.slice(0, -1))
                          }
                        >
                          Deshacer punto
                        </button>
                      </>
                    )}

                    <label className="pf-upload-btn">
                      <UploadIcon size={15} />
                      <span>Cargar frame local (OT-01)</span>
                      <input
                        type="file"
                        accept="image/*"
                        onChange={handleLoadFramePreview}
                        hidden
                      />
                    </label>
                  </div>

                  {/* Lienzo SVG 1280x720 */}
                  <div className="pf-cal-canvas-wrap">
                    <svg
                      ref={svgRef}
                      viewBox={`0 0 ${calibration.reference_width} ${calibration.reference_height}`}
                      className="pf-cal-svg"
                      data-drawing={String(drawingMode)}
                      onClick={handleSvgCanvasClick}
                    >
                      <rect
                        x="0"
                        y="0"
                        width={calibration.reference_width}
                        height={calibration.reference_height}
                        fill="#0f172a"
                      />
                      {cameraPreviewUrl ? (
                        <image
                          href={cameraPreviewUrl}
                          x="0"
                          y="0"
                          width={calibration.reference_width}
                          height={calibration.reference_height}
                          preserveAspectRatio="xMidYMid slice"
                          opacity="0.82"
                        />
                      ) : (
                        <g opacity="0.45">
                          <rect x="60" y="60" width="900" height="580" rx="16" fill="#1e293b" />
                          <line
                            x1="60"
                            y1="255"
                            x2="960"
                            y2="255"
                            stroke="#64748b"
                            strokeWidth="3"
                            strokeDasharray="16 12"
                          />
                          <line
                            x1="60"
                            y1="445"
                            x2="960"
                            y2="445"
                            stroke="#64748b"
                            strokeWidth="3"
                            strokeDasharray="16 12"
                          />
                          <text
                            x="990"
                            y="360"
                            fill="#94a3b8"
                            fontSize="24"
                            fontWeight="700"
                          >
                            CAM-NORTE (1280x720)
                          </text>
                        </g>
                      )}

                      {calibration.spots.map((spot) => {
                        const isSelected = spot.spot_id === selectedCalSpot?.spot_id;
                        const center = getPolygonCenter(spot.vertices);
                        return (
                          <g
                            key={spot.spot_id}
                            onClick={(e) => {
                              if (!drawingMode) {
                                e.stopPropagation();
                                setSelectedCalSpotId(spot.spot_id);
                              }
                            }}
                            style={{ cursor: drawingMode ? "crosshair" : "pointer" }}
                          >
                            <polygon
                              points={formatPolygonPoints(spot.vertices)}
                              fill={
                                isSelected
                                  ? "rgba(75, 131, 242, 0.36)"
                                  : "rgba(34, 197, 94, 0.22)"
                              }
                              stroke={isSelected ? "#60a5fa" : "#4ade80"}
                              strokeWidth={isSelected ? 4 : 2.5}
                            />
                            <text
                              x={center.x}
                              y={center.y + 6}
                              textAnchor="middle"
                              fill="#ffffff"
                              fontSize="22"
                              fontWeight="700"
                            >
                              {spot.slot_name}
                            </text>
                          </g>
                        );
                      })}

                      {draftVertices.length > 0 && (
                        <g>
                          <polyline
                            points={formatPolygonPoints(draftVertices)}
                            fill="rgba(245, 158, 11, 0.25)"
                            stroke="#fbbf24"
                            strokeWidth="3"
                            strokeDasharray="8 6"
                          />
                          {draftVertices.map(([vx, vy], idx) => (
                            <circle
                              key={`${vx}-${vy}-${idx}`}
                              cx={vx}
                              cy={vy}
                              r="7"
                              fill="#fbbf24"
                            />
                          ))}
                        </g>
                      )}
                    </svg>
                  </div>

                  {/* Inspector de polígono seleccionado */}
                  {selectedCalSpot && (
                    <div className="pf-cal-inspector">
                      <label className="pf-field">
                        <span>Etiqueta cajón</span>
                        <input
                          type="text"
                          value={selectedCalSpot.slot_name}
                          onChange={(e) =>
                            handleUpdateSelectedSpot({ slot_name: e.target.value })
                          }
                        />
                      </label>

                      <label className="pf-field">
                        <span>IoU Libre (&lt;)</span>
                        <input
                          type="number"
                          step="0.05"
                          min="0"
                          max="1"
                          value={selectedCalSpot.iou_free_threshold ?? 0.2}
                          onChange={(e) =>
                            handleUpdateSelectedSpot({
                              iou_free_threshold: Number(e.target.value),
                            })
                          }
                        />
                      </label>

                      <label className="pf-field">
                        <span>IoU Ocupado (≥)</span>
                        <input
                          type="number"
                          step="0.05"
                          min="0"
                          max="1"
                          value={selectedCalSpot.iou_occupied_threshold ?? 0.5}
                          onChange={(e) =>
                            handleUpdateSelectedSpot({
                              iou_occupied_threshold: Number(e.target.value),
                            })
                          }
                        />
                      </label>

                      <button
                        type="button"
                        className="pf-danger-btn"
                        onClick={handleDeleteSelectedSpot}
                      >
                        <TrashIcon size={15} />
                        <span>Eliminar</span>
                      </button>
                    </div>
                  )}

                  <div className="pf-analytics-actions">
                    <button
                      type="button"
                      className="pf-primary-btn"
                      onClick={handleHotReloadCalibration}
                    >
                      <CheckCircleIcon size={15} />
                      <span>Aplicar Hot-Reload (PF-28)</span>
                    </button>
                    <button
                      type="button"
                      className="pf-secondary-btn"
                      onClick={handleExportCalibrationJson}
                    >
                      <DownloadIcon size={15} />
                      <span>Exportar JSON</span>
                    </button>
                    <button
                      type="button"
                      className="pf-secondary-btn"
                      onClick={handleLoadFromBackend}
                    >
                      <span>Sincronizar / Restaurar ITM</span>
                    </button>
                  </div>

                  {calFeedback && (
                    <div
                      className="pf-admin-alert"
                      data-tone={calFeedback.type === "error" ? "error" : "ok"}
                      role="status"
                    >
                      {calFeedback.type === "error" ? (
                        <AlertTriangleIcon size={15} />
                      ) : (
                        <CheckCircleIcon size={15} />
                      )}
                      <span>{calFeedback.text}</span>
                    </div>
                  )}

                  {calSummary && (
                    <div className="pf-cal-summary tabular-nums">
                      <strong>Resumen Hot-Reload ({calSummary.cajones} cajones):</strong>
                      <span>+{calSummary.agregados.length} agregados</span>
                      <span>~{calSummary.modificados.length} modificados</span>
                      <span>-{calSummary.eliminados.length} eliminados</span>
                      <span>{calSummary.conservados.length} conservados</span>
                    </div>
                  )}
                </>
              )}
            </div>
          )}

          {/* TAB 3: Matriz RBAC RNF-02 */}
          {activeTab === "rbac" && (
            <div className="pf-admin-panel">
              <div className="pf-rbac-table-wrap">
                <table className="pf-rbac-table">
                  <thead>
                    <tr>
                      <th>Capacidad ERS</th>
                      <th>Admin</th>
                      <th>Vigilancia</th>
                      <th>Estudiante</th>
                    </tr>
                  </thead>
                  <tbody>
                    {RBAC_MATRIX.map((row) => (
                      <tr key={row.recurso}>
                        <td>
                          <strong>{row.recurso}</strong>
                          <small>{row.endpoint}</small>
                        </td>
                        <td>{row.Administrador ? "Permitido" : "403"}</td>
                        <td>{row.Vigilancia ? "Permitido" : "403"}</td>
                        <td>{row.Estudiante ? "Permitido" : "403"}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          )}
        </>
      )}
    </section>
  );
}
