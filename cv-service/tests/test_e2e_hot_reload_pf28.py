"""Prueba end-to-end de PF-28: Dashboard → api-backend → cv-service → panel LED, solo por red (RNF-05).

1. Levanta `api-backend` real (uvicorn) apuntando al servidor de control de este `cv-service`.
2. Corre el stream sintético en un hilo con el motor real.
3. Un "panel LED" se suscribe por WebSocket a `/ws/campus/ITM-CAMPUS1`.
4. Un Administrador guarda polígonos nuevos con `PUT /api/calibracion/poligonos`.

Comprueba que el stream no se corta, que `cv-service` aplica los polígonos y que el panel
recibe `calibration_updated` con los contadores ya sin el cajón eliminado.
"""

from __future__ import annotations

import asyncio
import json
import os
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import List, Set

import httpx
import pytest
import websockets

from src.capture.stream_reader import VideoSourceReader
from src.control.hot_reload_server import CalibrationControlServer
from src.detector.yolo_detector import YoloVehicleDetector
from src.engine import PolygonInferenceEngine
from src.polygon_mapper.polygon_loader import load_polygon_calibration

CAMARA = "e6f4776b-3122-4a0b-857e-3c22db92dcb1"
LOTE = "ITM-CAMPUS1-EST-NORTE"
TOKEN = "token-interno-e2e"


def _puerto_libre() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _spot(spot_id: str, slot_name: str, x: int) -> dict:
    return {"spot_id": spot_id, "slot_name": slot_name, "vertices": [[x, 90], [x + 160, 90], [x + 160, 230], [x, 230]]}


def _calibracion(spots: List[dict]) -> dict:
    return {"parking_lot_id": LOTE, "camera_id": CAMARA, "zone_id": "C1N-Z1", "spots": spots}


A, B, C = _spot("poly-a", "A-01", 100), _spot("poly-b", "A-02", 320), _spot("poly-c", "A-03", 540)


@pytest.mark.asyncio
async def test_dashboard_recarga_poligonos_sin_cortar_el_stream_y_el_panel_led_se_entera(tmp_path) -> None:
    repo = Path(__file__).resolve().parents[2]
    engine = PolygonInferenceEngine(
        calibration=load_polygon_calibration(_calibracion([A, B])),
        detector=YoloVehicleDetector(predictor=lambda frame: []),
    )
    control = CalibrationControlServer(
        engine, polygons_path=tmp_path / "poligonos.json", host="127.0.0.1", port=0, token=TOKEN
    ).start()

    puerto = _puerto_libre()
    base = f"http://127.0.0.1:{puerto}"
    env = dict(os.environ)
    env.update(
        PARKFLOW_INFERENCE_SCHEMA_PATH=str(repo / "contracts" / "json-schema" / "inference-state.schema.json"),
        PARKFLOW_CV_SERVICE_URL=f"http://127.0.0.1:{control.puerto}",
        PARKFLOW_CV_CONTROL_TOKEN=TOKEN,
    )
    backend = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "src.main:app", "--host", "127.0.0.1", "--port", str(puerto),
         "--log-level", "warning"],
        cwd=str(repo / "api-backend"), env=env, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
    )

    secuencias: List[int] = []
    cajones: List[Set[str]] = []
    detener = threading.Event()

    def stream() -> None:
        with VideoSourceReader("synthetic:day", calibration=engine.calibration) as reader:
            for batch in engine.iter_stream(reader, max_frames=2000):
                secuencias.append(batch.frame_sequence)
                cajones.append({r.spot_id for r in batch.results})
                if detener.is_set():
                    break
                time.sleep(0.005)

    hilo = threading.Thread(target=stream)
    try:
        async with httpx.AsyncClient(base_url=base, timeout=10) as http:
            for _ in range(80):
                try:
                    if (await http.get("/health")).status_code == 200:
                        break
                except httpx.HTTPError:
                    pass
                await asyncio.sleep(0.15)
            else:
                pytest.fail("api-backend no arrancó a tiempo")

            # El backend ya conoce los cajones A y B (como si cv-service los hubiera publicado).
            semilla = await http.post("/api/v1/inference/states", json={
                "camera_id": CAMARA, "parking_lot_id": LOTE, "timestamp": "2026-12-01T18:00:00Z",
                "frame_sequence": 1,
                "polygons": [
                    {"polygon_id": s["spot_id"], "slot_name": s["slot_name"], "state": "Libre",
                     "confidence": 0.9, "iou_ratio": 0.0, "vehicle_type": None}
                    for s in (A, B)
                ],
            })
            assert semilla.status_code == 202, semilla.text
            login = await http.post("/api/auth/login", json={"correo": "admin@morelia.tecnm.mx", "password": "Admin123*"})
            admin = {"Authorization": f"Bearer {login.json()['access_token']}"}

            hilo.start()
            async with websockets.connect(f"ws://127.0.0.1:{puerto}/ws/campus/ITM-CAMPUS1") as panel_led:
                while len(secuencias) < 20:
                    await asyncio.sleep(0.02)
                frames_antes = len(secuencias)

                respuesta = await http.put("/api/calibracion/poligonos", json=_calibracion([A, C]), headers=admin)
                evento = json.loads(await asyncio.wait_for(panel_led.recv(), timeout=5))

                while len(secuencias) < frames_antes + 20:
                    await asyncio.sleep(0.02)
                detener.set()
                hilo.join(timeout=10)

            zona = (await http.get(f"/api/aforo/campus/ITM-CAMPUS1/zonas/{LOTE}")).json()
    finally:
        detener.set()
        if hilo.is_alive():
            hilo.join(timeout=10)
        backend.terminate()
        try:
            backend.wait(timeout=10)
        except subprocess.TimeoutExpired:
            backend.kill()
        control.stop()

    assert respuesta.status_code == 200, respuesta.text
    cuerpo = respuesta.json()
    assert (cuerpo["recarga"]["agregados"], cuerpo["recarga"]["eliminados"]) == (["poly-c"], ["poly-b"])
    assert cuerpo["eliminados_del_aforo"] == ["poly-b"]

    # cv-service aplicó los polígonos y el stream nunca se cortó ni reinició.
    assert [s.spot_id for s in engine.calibration.spots] == ["poly-a", "poly-c"]
    assert secuencias == list(range(secuencias[0], secuencias[0] + len(secuencias)))
    assert cajones[0] == {"poly-a", "poly-b"} and cajones[-1] == {"poly-a", "poly-c"}
    assert load_polygon_calibration(tmp_path / "poligonos.json").spots[1].spot_id == "poly-c"

    # El panel LED se enteró y sus contadores ya no cuentan el cajón eliminado.
    assert evento["event"] == "calibration_updated"
    assert evento["removed_polygons"] == ["poly-b"]
    assert evento["metrics"]["total_slots"] == 1
    assert evento["metrics"]["saturation_level"] == "normal"
    assert [p["polygon_id"] for p in zona["polygons"]] == ["poly-a"]
