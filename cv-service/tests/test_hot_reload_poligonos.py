"""Recarga en caliente de polígonos calibrados sin detener el stream (PF-28 · RF-06)."""

import json
import threading
import time
from typing import Dict, List, Set

import httpx
import numpy as np
import pytest

from src.capture.stream_reader import VideoSourceReader
from src.control.hot_reload_server import CalibrationControlServer
from src.detector.yolo_detector import YoloVehicleDetector
from src.engine import CalibracionIncompatibleError, PolygonInferenceEngine
from src.models import SlotState
from src.polygon_mapper.polygon_loader import load_polygon_calibration

CAMARA = "e6f4776b-3122-4a0b-857e-3c22db92dcb1"
LOTE = "ITM-CAMPUS1-EST-NORTE"
TOKEN = "secreto-interno"
FRAME = np.zeros((720, 1280, 3), dtype=np.uint8)
# Coche dentro del cajón A (IoU ≈ 0.82 con su polígono).
COCHE_EN_A = [{"class_id": 2, "confidence": 0.94, "bbox": [108, 96, 252, 224]}]


def _spot(spot_id: str, slot_name: str, x: int, **extra) -> dict:
    return {
        "spot_id": spot_id,
        "slot_name": slot_name,
        "vertices": [[x, 90], [x + 160, 90], [x + 160, 230], [x, 230]],
        **extra,
    }


A = _spot("poly-a", "A-01", 100)
B = _spot("poly-b", "A-02", 320)
C = _spot("poly-c", "A-03", 540)


def _calibracion(spots: List[dict], camera_id: str = CAMARA) -> dict:
    return {
        "parking_lot_id": LOTE,
        "camera_id": camera_id,
        "zone_id": "C1N-Z1",
        "reference_width": 1280,
        "reference_height": 720,
        "normalized": False,
        "spots": spots,
    }


def _motor(spots: List[dict]) -> PolygonInferenceEngine:
    return PolygonInferenceEngine(
        calibration=load_polygon_calibration(_calibracion(spots)),
        detector=YoloVehicleDetector(predictor=lambda frame: []),
        t_occupied_seconds=5.0,
        t_free_seconds=5.0,
        min_occupied_frames=1,
        min_free_frames=1,
    )


def _estados(engine: PolygonInferenceEngine, t: float, detecciones: List[dict]) -> Dict[str, SlotState]:
    batch = engine.process_frame(
        FRAME, frame_sequence=int(t * 10), monotonic_ts=t, raw_override_detections=detecciones
    )
    return {r.spot_id: r.status for r in batch.results}


def _ocupar_a(engine: PolygonInferenceEngine) -> None:
    """Mantiene un coche en A de t=0 a t=6 s para que pase a Ocupado (requiere 5 s)."""
    for t in range(7):
        estados = _estados(engine, float(t), COCHE_EN_A)
    assert estados["poly-a"] == SlotState.OCUPADO


# --- Motor -------------------------------------------------------------------


def test_cajon_conservado_sigue_ocupado_y_el_nuevo_empieza_libre() -> None:
    engine = _motor([A, B])
    _ocupar_a(engine)

    resumen = engine.recargar_calibracion(
        load_polygon_calibration(_calibracion([{**A, "slot_name": "A-01-bis"}, C]))
    )
    estados = _estados(engine, 6.5, COCHE_EN_A)
    batch = engine.process_frame(FRAME, frame_sequence=66, monotonic_ts=6.6, raw_override_detections=COCHE_EN_A)

    assert (resumen.agregados, resumen.eliminados, resumen.modificados) == (["poly-c"], ["poly-b"], ["poly-a"])
    assert estados == {"poly-a": SlotState.OCUPADO, "poly-c": SlotState.LIBRE}
    assert {r.spot_id: r.slot_name for r in batch.results}["poly-a"] == "A-01-bis"

    # Contraste: con un motor recién creado, A no estaría Ocupado sino en maniobra.
    nuevo = _motor([A, C])
    assert _estados(nuevo, 6.5, COCHE_EN_A)["poly-a"] == SlotState.EN_MANIOBRA


def test_recargar_la_misma_calibracion_conserva_todo() -> None:
    engine = _motor([A, B])

    resumen = engine.recargar_calibracion(load_polygon_calibration(_calibracion([A, B])))

    assert resumen.conservados == ["poly-a", "poly-b"]
    assert resumen.agregados == resumen.eliminados == resumen.modificados == []


def test_umbrales_nuevos_se_aplican_desde_el_siguiente_frame() -> None:
    engine = _motor([A])
    _ocupar_a(engine)

    engine.recargar_calibracion(load_polygon_calibration(_calibracion([{**A, "iou_occupied_threshold": 0.95}])))

    # IoU ≈ 0.82 ya no alcanza el umbral de Ocupado (0.95): queda en el rango de maniobra.
    assert _estados(engine, 7.0, COCHE_EN_A)["poly-a"] == SlotState.EN_MANIOBRA


@pytest.mark.parametrize(
    "calibracion",
    [_calibracion([A], camera_id="11111111-2222-3333-4444-555555555555"), {**_calibracion([A]), "parking_lot_id": "OTRO"}],
    ids=["otra-camara", "otro-estacionamiento"],
)
def test_calibracion_de_otra_camara_o_lote_se_rechaza_sin_cambios(calibracion: dict) -> None:
    engine = _motor([A, B])
    original = engine.calibration

    with pytest.raises(CalibracionIncompatibleError):
        engine.recargar_calibracion(load_polygon_calibration(calibracion))

    assert engine.calibration is original
    assert set(_estados(engine, 0.0, [])) == {"poly-a", "poly-b"}


# --- Servidor HTTP de control -------------------------------------------------


@pytest.fixture
def servidor(tmp_path):
    engine = _motor([A, B])
    archivo = tmp_path / "poligonos.json"
    with CalibrationControlServer(engine, polygons_path=archivo, host="127.0.0.1", port=0, token=TOKEN) as srv:
        yield srv, engine, archivo, f"http://127.0.0.1:{srv.puerto}"


def _put(url: str, cuerpo, token: str = TOKEN) -> httpx.Response:
    datos = cuerpo if isinstance(cuerpo, (bytes, str)) else json.dumps(cuerpo)
    return httpx.put(
        f"{url}/calibracion/poligonos",
        content=datos,
        headers={"X-ParkFlow-Token": token, "Content-Type": "application/json"},
        timeout=10,
    )


def test_health_no_requiere_token(servidor) -> None:
    _, _, _, url = servidor

    assert httpx.get(f"{url}/health", timeout=10).json()["status"] == "ok"


def test_get_devuelve_la_calibracion_vigente_y_exige_token(servidor) -> None:
    _, _, _, url = servidor

    assert httpx.get(f"{url}/calibracion/poligonos", timeout=10).status_code == 401
    respuesta = httpx.get(f"{url}/calibracion/poligonos", headers={"X-ParkFlow-Token": TOKEN}, timeout=10)

    assert respuesta.status_code == 200
    assert [s["spot_id"] for s in respuesta.json()["spots"]] == ["poly-a", "poly-b"]


def test_put_valido_aplica_y_guarda_el_archivo(servidor) -> None:
    _, engine, archivo, url = servidor

    respuesta = _put(url, _calibracion([A, C]))

    assert respuesta.status_code == 200, respuesta.text
    cuerpo = respuesta.json()
    assert (cuerpo["agregados"], cuerpo["eliminados"], cuerpo["persistido"]) == (["poly-c"], ["poly-b"], True)
    assert [s.spot_id for s in engine.calibration.spots] == ["poly-a", "poly-c"]
    guardada = load_polygon_calibration(archivo)
    assert [s.spot_id for s in guardada.spots] == ["poly-a", "poly-c"]


@pytest.mark.parametrize(
    ("cuerpo", "token", "esperado"),
    [
        (_calibracion([A, C]), "token-incorrecto", 401),
        (b"{esto no es json", TOKEN, 400),
        (_calibracion([{**A, "vertices": [[0, 0], [10, 0]]}]), TOKEN, 422),
        (_calibracion([{**A, "vertices": [[0, 0], [10, 0], [20, 0]]}]), TOKEN, 422),
        (_calibracion([A, A]), TOKEN, 422),
        (_calibracion([A], camera_id="11111111-2222-3333-4444-555555555555"), TOKEN, 409),
        (b"x" * 1_000_001, TOKEN, 413),
    ],
    ids=["token-incorrecto", "json-invalido", "dos-vertices", "area-cero", "ids-repetidos", "otra-camara", "muy-grande"],
)
def test_put_invalido_no_cambia_nada(servidor, cuerpo, token: str, esperado: int) -> None:
    _, engine, archivo, url = servidor
    original = engine.calibration

    respuesta = _put(url, cuerpo, token=token)

    assert respuesta.status_code == esperado, respuesta.text
    assert engine.calibration is original
    assert not archivo.exists()


def test_sin_token_configurado_no_se_exige_encabezado(tmp_path) -> None:
    engine = _motor([A])
    with CalibrationControlServer(engine, host="127.0.0.1", port=0) as srv:
        respuesta = httpx.put(
            f"http://127.0.0.1:{srv.puerto}/calibracion/poligonos", json=_calibracion([A, B]), timeout=10
        )

    assert respuesta.status_code == 200
    assert respuesta.json()["persistido"] is False


# --- Recarga con el stream corriendo -------------------------------------------


def test_recarga_por_http_con_el_stream_corriendo_no_lo_detiene(servidor) -> None:
    _, engine, _, url = servidor
    secuencias: List[int] = []
    cajones_por_frame: List[Set[str]] = []
    listo_para_recargar = threading.Event()
    recargado = threading.Event()

    def stream() -> None:
        with VideoSourceReader("synthetic:day", calibration=engine.calibration) as reader:
            for batch in engine.iter_stream(reader, max_frames=60):
                secuencias.append(batch.frame_sequence)
                cajones_por_frame.append({r.spot_id for r in batch.results})
                if len(secuencias) == 10:
                    listo_para_recargar.set()
                    recargado.wait(timeout=10)  # el stream sigue abierto mientras llega la recarga
                time.sleep(0.002)

    hilo = threading.Thread(target=stream)
    hilo.start()
    assert listo_para_recargar.wait(timeout=10)
    respuesta = _put(url, _calibracion([A, C]))
    recargado.set()
    hilo.join(timeout=30)

    assert respuesta.status_code == 200, respuesta.text
    assert len(secuencias) == 60
    assert secuencias == list(range(secuencias[0], secuencias[0] + 60)), "el stream se cortó o reinició"
    assert cajones_por_frame[0] == {"poly-a", "poly-b"}
    assert cajones_por_frame[-1] == {"poly-a", "poly-c"}
