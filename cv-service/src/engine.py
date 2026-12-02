"""Motor de inferencia YOLO + OpenCV por polígonos de estacionamiento (PF-14)."""

from __future__ import annotations

import argparse
import logging
import os
import threading
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, Iterator, List, Optional, Tuple

import numpy as np

from src.capture.stream_reader import CapturedFrame, VideoSourceReader
from src.detector.yolo_detector import FramePreprocessor, YoloVehicleDetector
from src.models import FrameInferenceBatch, SpotInferenceResult
from src.polygon_mapper.iou_evaluator import PolygonIoUEvaluator
from src.polygon_mapper.polygon_loader import (
    CalibratedSpotPolygon,
    ParkingZoneCalibration,
    default_polygons_config_path,
    load_polygon_calibration,
)
from src.state_machine.temporal_fsm import SlotTemporalStateMachine

logger = logging.getLogger("cv-service.engine")


class CalibracionIncompatibleError(ValueError):
    """Se intenta aplicar una calibración de otra cámara o estacionamiento."""


@dataclass
class ResumenRecarga:
    parking_lot_id: str
    camera_id: str
    cajones: int
    agregados: List[str] = field(default_factory=list)
    eliminados: List[str] = field(default_factory=list)
    modificados: List[str] = field(default_factory=list)
    conservados: List[str] = field(default_factory=list)

    def a_dict(self) -> Dict[str, Any]:
        return {
            "status": "recargado",
            "parking_lot_id": self.parking_lot_id,
            "camera_id": self.camera_id,
            "cajones": self.cajones,
            "agregados": self.agregados,
            "eliminados": self.eliminados,
            "modificados": self.modificados,
            "conservados": self.conservados,
        }


class CalibrationPoller:
    """Consulta la calibración publicada y reconstruye el engine al cambiar de versión."""

    def __init__(
        self,
        engine: "PolygonInferenceEngine",
        *,
        parking_lot_id: str,
        poll_seconds: Optional[float] = None,
    ) -> None:
        self.engine = engine
        self.parking_lot_id = parking_lot_id
        self.poll_seconds = poll_seconds or float(
            os.getenv("PARKFLOW_CALIBRATION_POLL_S", "10")
        )
        self.backend_url = os.getenv("PARKFLOW_BACKEND_URL", "http://localhost:8000").rstrip("/")
        self.api_key = os.getenv("PARKFLOW_INTERNAL_API_KEY", "").strip()
        self._running = False

    def start(self) -> None:
        self._running = True
        import threading

        thread = threading.Thread(target=self._loop, name="calibration-poller", daemon=True)
        thread.start()

    def stop(self) -> None:
        self._running = False

    def _loop(self) -> None:
        import httpx

        while self._running:
            try:
                headers = {"X-Internal-API-Key": self.api_key} if self.api_key else {}
                response = httpx.get(
                    (
                        f"{self.backend_url}/api/v1/internal/calibration/"
                        f"{self.parking_lot_id}"
                    ),
                    params={"since_version": self.engine.calibration_version},
                    headers=headers,
                    timeout=5.0,
                )
                if response.status_code == 200:
                    payload = response.json()
                    self.engine.reload_calibration(payload)
                elif response.status_code not in (304, 404):
                    logger.warning(
                        "No se pudo sincronizar calibración: HTTP %s",
                        response.status_code,
                    )
            except Exception as exc:  # noqa: BLE001
                logger.warning("Error consultando calibración: %s", exc)

            time.sleep(self.poll_seconds)


class PolygonInferenceEngine:
    """Orquesta captura en RAM, preprocesamiento, detección YOLO, IoU y FSM temporal."""

    def __init__(
        self,
        calibration: ParkingZoneCalibration,
        *,
        detector: Optional[YoloVehicleDetector] = None,
        preprocessor: Optional[FramePreprocessor] = None,
        iou_free_threshold: Optional[float] = None,
        iou_occupied_threshold: Optional[float] = None,
        t_free_seconds: Optional[float] = None,
        t_occupied_seconds: Optional[float] = None,
        min_occupied_frames: Optional[int] = None,
        min_free_frames: Optional[int] = None,
        maneuver_debounce_frames: Optional[int] = None,
        iou_smoothing_alpha: Optional[float] = None,
        on_batch: Optional[Callable[[FrameInferenceBatch], None]] = None,
    ) -> None:
        self.calibration = calibration
        self.calibration_version = getattr(calibration, "version", 1)
        self.detector = detector or YoloVehicleDetector.from_env()
        self.preprocessor = preprocessor or FramePreprocessor.from_env()
        self.on_batch = on_batch

        default_iou_free = (
            iou_free_threshold
            if iou_free_threshold is not None
            else float(os.getenv("PARKFLOW_IOU_FREE_THRESHOLD", "0.20"))
        )
        default_iou_occ = (
            iou_occupied_threshold
            if iou_occupied_threshold is not None
            else float(os.getenv("PARKFLOW_IOU_OCCUPIED_THRESHOLD", "0.50"))
        )
        default_t_free = (
            t_free_seconds
            if t_free_seconds is not None
            else float(os.getenv("PARKFLOW_T_FREE_SECONDS", "2.0"))
        )
        default_t_occ = (
            t_occupied_seconds
            if t_occupied_seconds is not None
            else float(os.getenv("PARKFLOW_T_OCCUPIED_SECONDS", "3.0"))
        )
        default_min_occ_frames = (
            min_occupied_frames
            if min_occupied_frames is not None
            else int(os.getenv("PARKFLOW_MIN_OCCUPIED_FRAMES", "2"))
        )
        default_min_free_frames = (
            min_free_frames
            if min_free_frames is not None
            else int(os.getenv("PARKFLOW_MIN_FREE_FRAMES", "2"))
        )
        default_debounce = (
            maneuver_debounce_frames
            if maneuver_debounce_frames is not None
            else int(os.getenv("PARKFLOW_MANEUVER_DEBOUNCE_FRAMES", "1"))
        )
        default_smoothing_alpha = (
            float(iou_smoothing_alpha)
            if iou_smoothing_alpha is not None
            else float(os.getenv("PARKFLOW_IOU_SMOOTHING_ALPHA", "1.0"))
        )

        # Se guardan para crear las máquinas de estados de cajones agregados en una recarga.
        self._iou_free_default = default_iou_free
        self._iou_occupied_default = default_iou_occ
        self._parametros_fsm: Dict[str, Any] = {
            "t_free_seconds": default_t_free,
            "t_occupied_seconds": default_t_occ,
            "min_occupied_frames": default_min_occ_frames,
            "min_free_frames": default_min_free_frames,
            "maneuver_debounce_frames": default_debounce,
        }
        # Protege `calibration` y `_fsms`: una recarga solo se aplica entre dos frames.
        self._lock = threading.Lock()
        self._fsms: dict[str, SlotTemporalStateMachine] = {
            spot.spot_id: self._crear_fsm(spot) for spot in calibration.spots
        }

    def _umbrales(self, spot: CalibratedSpotPolygon) -> Tuple[float, float]:
        libre = spot.iou_free_threshold if spot.iou_free_threshold is not None else self._iou_free_default
        ocupado = (
            spot.iou_occupied_threshold
            if spot.iou_occupied_threshold is not None
            else self._iou_occupied_default
        )
        return libre, ocupado

    def _crear_fsm(self, spot: CalibratedSpotPolygon) -> SlotTemporalStateMachine:
        libre, ocupado = self._umbrales(spot)
        return SlotTemporalStateMachine(
            polygon_id=spot.spot_id,
            slot_name=spot.slot_name,
            iou_free_threshold=libre,
            iou_occupied_threshold=ocupado,
            **self._parametros_fsm,
        )

    def recargar_calibracion(self, nueva: ParkingZoneCalibration) -> ResumenRecarga:
        """Reemplaza los polígonos en caliente, entre un frame y el siguiente (PF-28).

        El stream de video no se toca: solo cambia qué polígonos se evalúan desde el
        siguiente frame. Los cajones que siguen existiendo conservan su máquina de estados
        (un cajón Ocupado sigue Ocupado aunque cambien sus vértices o umbrales); los nuevos
        empiezan en Libre y los eliminados dejan de evaluarse.

        Lanza `CalibracionIncompatibleError` si la calibración es de otra cámara o de otro
        estacionamiento; en ese caso no cambia nada.
        """
        with self._lock:
            actual = self.calibration
            if (
                nueva.camera_id != actual.camera_id
                or nueva.parking_lot_id != actual.parking_lot_id
            ):
                raise CalibracionIncompatibleError(
                    f"La calibración es de '{nueva.parking_lot_id}' / cámara {nueva.camera_id}, "
                    f"pero este proceso atiende '{actual.parking_lot_id}' / cámara {actual.camera_id}."
                )

            previos = {spot.spot_id: spot for spot in actual.spots}
            resumen = ResumenRecarga(
                parking_lot_id=nueva.parking_lot_id,
                camera_id=str(nueva.camera_id),
                cajones=len(nueva.spots),
            )
            fsms: dict[str, SlotTemporalStateMachine] = {}
            for spot in nueva.spots:
                previo = previos.get(spot.spot_id)
                if previo is None:
                    fsms[spot.spot_id] = self._crear_fsm(spot)
                    resumen.agregados.append(spot.spot_id)
                    continue
                fsm = self._fsms[spot.spot_id]
                fsm.slot_name = spot.slot_name
                fsm.iou_free_threshold, fsm.iou_occupied_threshold = self._umbrales(spot)
                fsms[spot.spot_id] = fsm
                if previo.model_dump() == spot.model_dump():
                    resumen.conservados.append(spot.spot_id)
                else:
                    resumen.modificados.append(spot.spot_id)
            resumen.eliminados = [spot_id for spot_id in previos if spot_id not in fsms]

            self.calibration = nueva
            self._fsms = fsms

        logger.info(
            "Polígonos recargados en caliente para %s: %d cajones (+%d / -%d / ~%d)",
            nueva.parking_lot_id,
            resumen.cajones,
            len(resumen.agregados),
            len(resumen.eliminados),
            len(resumen.modificados),
        )
        return resumen

    @classmethod
    def from_env(
        cls,
        *,
        polygons_path: Optional[Path] = None,
        detector: Optional[YoloVehicleDetector] = None,
        on_batch: Optional[Callable[[FrameInferenceBatch], None]] = None,
    ) -> "PolygonInferenceEngine":
        calibration = load_polygon_calibration(polygons_path)
        return cls(calibration=calibration, detector=detector, on_batch=on_batch)

    def reload_calibration(self, payload: dict) -> bool:
        """Reemplaza geometría y máquinas FSM bajo un bloque de reconstrucción."""
        import threading

        lock = getattr(self, "_reload_lock", None)
        if lock is None:
            lock = threading.Lock()
            self._reload_lock = lock
        with lock:
            version = int(payload.get("version", 0))
            if version <= self.calibration_version:
                return False

            normalized_payload = dict(payload)
            normalized_payload["spots"] = [
                {
                    "spot_id": spot["spot_id"],
                    "slot_name": spot["slot_name"],
                    "zone_id": spot.get("zone_id"),
                    "vertices": spot["vertices"],
                    "normalized": spot.get("normalized", payload.get("normalized", True)),
                }
                for spot in payload["spots"]
            ]
            new_calibration = load_polygon_calibration(normalized_payload)

            old_defaults = {
                "iou_free": float(os.getenv("PARKFLOW_IOU_FREE_THRESHOLD", "0.20")),
                "iou_occupied": float(os.getenv("PARKFLOW_IOU_OCCUPIED_THRESHOLD", "0.50")),
                "t_free": float(os.getenv("PARKFLOW_T_FREE_SECONDS", "2.0")),
                "t_occupied": float(os.getenv("PARKFLOW_T_OCCUPIED_SECONDS", "3.0")),
                "min_free": int(os.getenv("PARKFLOW_MIN_FREE_FRAMES", "2")),
                "min_occupied": int(os.getenv("PARKFLOW_MIN_OCCUPIED_FRAMES", "2")),
                "debounce": int(os.getenv("PARKFLOW_MANEUVER_DEBOUNCE_FRAMES", "1")),
            }
            new_fsms: dict[str, SlotTemporalStateMachine] = {}
            for spot in new_calibration.spots:
                new_fsms[spot.spot_id] = SlotTemporalStateMachine(
                    polygon_id=spot.spot_id,
                    slot_name=spot.slot_name,
                    iou_free_threshold=(
                        spot.iou_free_threshold
                        if spot.iou_free_threshold is not None
                        else old_defaults["iou_free"]
                    ),
                    iou_occupied_threshold=(
                        spot.iou_occupied_threshold
                        if spot.iou_occupied_threshold is not None
                        else old_defaults["iou_occupied"]
                    ),
                    t_free_seconds=old_defaults["t_free"],
                    t_occupied_seconds=old_defaults["t_occupied"],
                    min_occupied_frames=old_defaults["min_occupied"],
                    min_free_frames=old_defaults["min_free"],
                    maneuver_debounce_frames=old_defaults["debounce"],
                )

            self.calibration = new_calibration
            self._fsms = new_fsms
            self.calibration_version = version
            logger.info(
                "Calibración recargada: versión=%s, cajones=%s",
                version,
                len(new_calibration.spots),
            )
            return True

    def process_frame(
        self,
        frame: np.ndarray,
        *,
        frame_sequence: int,
        detected_at: Optional[datetime] = None,
        monotonic_ts: Optional[float] = None,
        raw_override_detections: Optional[List[dict]] = None,
    ) -> FrameInferenceBatch:
        """Procesa un frame BGR en memoria RAM y devuelve resultados tipados por cajón."""
        t0 = time.perf_counter()
        if frame is None or frame.size == 0:
            raise ValueError("El frame de entrada está vacío.")

        height, width = frame.shape[:2]
        processed_frame = self.preprocessor.process(frame)

        if raw_override_detections is not None:
            detections = self.detector.filter_raw_detections(raw_override_detections)
        else:
            detections = self.detector.detect(processed_frame)

        ts_utc = detected_at or datetime.now(timezone.utc)
        ts_mono = monotonic_ts if monotonic_ts is not None else time.monotonic()

        results: List[SpotInferenceResult] = []
        # Todo el frame se evalúa con una sola versión de los polígonos (PF-28).
        with self._lock:
            calibration = self.calibration
            for spot in calibration.spots:
                vertices = spot.resolve_pixels(width, height)
                overlap = PolygonIoUEvaluator.evaluate_spot(vertices, detections)
                state = self._fsms[spot.spot_id].evaluate(overlap.iou_ratio, ts_mono)
                results.append(
                    SpotInferenceResult(
                        spot_id=spot.spot_id,
                        slot_name=spot.slot_name,
                        zone_id=spot.zone_id,
                        status=state,
                        iou=overlap.iou_ratio,
                        coverage=overlap.coverage_ratio,
                        confidence=overlap.confidence,
                        vehicle_class=overlap.vehicle_type,
                        detected_at=ts_utc,
                        frame_sequence=frame_sequence,
                    )
                )

        elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 3)
        batch = FrameInferenceBatch(
            camera_id=calibration.camera_id,
            parking_lot_id=calibration.parking_lot_id,
            zone_id=calibration.zone_id,
            frame_sequence=frame_sequence,
            detected_at=ts_utc,
            results=results,
            processing_ms=elapsed_ms,
        )
        if self.on_batch is not None:
            self.on_batch(batch)
        return batch

    def iter_stream(
        self,
        reader: VideoSourceReader,
        *,
        max_frames: Optional[int] = None,
    ) -> Iterator[FrameInferenceBatch]:
        """Itera sobre frames de un VideoSourceReader sin persistir imágenes en disco."""
        for captured in reader.frames(max_frames=max_frames):
            yield self.process_frame(
                captured.image,
                frame_sequence=captured.frame_sequence,
                monotonic_ts=captured.monotonic_ts,
                raw_override_detections=captured.synthetic_detections,
            )


def _run_cli(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        description="ParkFlow Motor de Inferencia YOLO + OpenCV por Polígonos (PF-14)"
    )
    parser.add_argument(
        "--source",
        default=os.getenv("PARKFLOW_VIDEO_SOURCE", "synthetic:day"),
        help="Fuente de video: rtsp://..., ruta .mp4, índice de cámara o synthetic:day|synthetic:night_rain",
    )
    parser.add_argument("--polygons", type=Path, default=None, help="Ruta a JSON de polígonos")
    parser.add_argument(
        "--frames",
        type=int,
        default=10,
        help="Número máximo de frames a procesar (0 = continuo, sin límite)",
    )
    parser.add_argument(
        "--control-port",
        type=int,
        default=int(os.getenv("PARKFLOW_CV_CONTROL_PORT", "0") or 0),
        help="Puerto del servidor de recarga en caliente de polígonos (PF-28); 0 = desactivado",
    )
    parser.add_argument(
        "--control-host",
        default=os.getenv("PARKFLOW_CV_CONTROL_HOST", "0.0.0.0"),
        help="Interfaz del servidor de recarga en caliente",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Ejecuta en consola sin enviar eventos HTTP al backend",
    )
    parser.add_argument(
        "--publish",
        action="store_true",
        help="Publica deltas JSON asíncronos hacia /api-backend (PF-15)",
    )
    args = parser.parse_args(argv)

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    calibration = load_polygon_calibration(args.polygons)
    is_adverse = "night" in args.source or "rain" in args.source
    engine = PolygonInferenceEngine(
        calibration=calibration,
        t_free_seconds=0.5 if args.source.startswith("synthetic") else None,
        t_occupied_seconds=0.5 if args.source.startswith("synthetic") else None,
        min_occupied_frames=2 if args.source.startswith("synthetic") else None,
        min_free_frames=2 if args.source.startswith("synthetic") else None,
        iou_smoothing_alpha=0.70 if is_adverse else None,
    )

    publisher_runner = None
    calibration_poller = None
    if not args.dry_run:
        calibration_poller = CalibrationPoller(
            engine,
            parking_lot_id=calibration.parking_lot_id,
        )
        calibration_poller.start()

    if args.publish and not args.dry_run:
        from src.client.async_publisher import ThreadedAsyncPublisherRunner

        publisher_runner = ThreadedAsyncPublisherRunner.from_env()
        publisher_runner.start()

    control_server = None
    if args.control_port:
        from src.control.hot_reload_server import CalibrationControlServer

        control_server = CalibrationControlServer(
            engine,
            polygons_path=args.polygons or default_polygons_config_path(),
            host=args.control_host,
            port=args.control_port,
            token=os.getenv("PARKFLOW_CV_CONTROL_TOKEN"),
        ).start()

    try:
        with VideoSourceReader(args.source, calibration=calibration) as reader:
            for batch in engine.iter_stream(reader, max_frames=args.frames or None):
                if publisher_runner is not None:
                    publisher_runner.submit(batch)
                summary = ", ".join(
                    f"{r.slot_name}={r.status.value}(iou={r.iou:.2f})"
                    for r in batch.results[:4]
                )
                print(
                    f"[frame={batch.frame_sequence:03d}] {batch.parking_lot_id} "
                    f"({batch.processing_ms:.2f} ms) | {summary} ..."
                )
    finally:
        if calibration_poller is not None:
            calibration_poller.stop()
        if publisher_runner is not None:
            metrics = publisher_runner.stop(drain_timeout=5.0)
            print(
                f"[PF-15] Publicados={metrics.batches_sent} | "
                f"Fallos={metrics.batches_failed} | "
                f"Reintentos={metrics.retries}"
            )
    return 0


if __name__ == "__main__":
    raise SystemExit(_run_cli())
