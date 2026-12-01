"""Regla única de saturación `saturation_level` para móvil y paneles LED (RF-04 / PF-28)."""

import pytest
from fastapi.testclient import TestClient

from src.main import create_app
from src.services.saturacion import nivel_saturacion

NORTE = "ITM-CAMPUS1-EST-NORTE"


@pytest.mark.parametrize(
    ("ratio", "total", "esperado"),
    [
        (0.0, 0, "normal"),
        (0.8999, 10, "normal"),
        (0.90, 10, "casi_lleno"),
        (0.9999, 10, "casi_lleno"),
        (1.0, 10, "lleno"),
        (1.2, 10, "lleno"),  # las barreras pueden contar más vehículos que cajones
    ],
)
def test_nivel_saturacion_en_los_limites(ratio: float, total: int, esperado: str) -> None:
    assert nivel_saturacion(ratio, total) == esperado


def _publicar(client: TestClient, ocupados: int, total: int = 10) -> dict:
    respuesta = client.post(
        "/api/v1/inference/states",
        json={
            "camera_id": "e6f4776b-3122-4a0b-857e-3c22db92dcb1",
            "parking_lot_id": NORTE,
            "timestamp": "2026-12-01T18:00:00Z",
            "frame_sequence": 1,
            "polygons": [
                {
                    "polygon_id": f"poly-{i:02d}",
                    "slot_name": f"A-{i:02d}",
                    "state": "Ocupado" if i < ocupados else "Libre",
                    "confidence": 0.9,
                    "iou_ratio": 0.6 if i < ocupados else 0.05,
                    "vehicle_type": "car" if i < ocupados else None,
                }
                for i in range(total)
            ],
        },
    )
    assert respuesta.status_code == 202, respuesta.text
    return client.app.state.parking_state_service.get_lot_summary(NORTE)


@pytest.mark.parametrize(
    ("ocupados", "nivel"),
    [(8, "normal"), (9, "casi_lleno"), (10, "lleno")],
)
def test_metricas_de_zona_y_campus_traen_el_mismo_nivel(ocupados: int, nivel: str) -> None:
    client = TestClient(create_app())

    metricas = _publicar(client, ocupados)
    campus = client.get("/api/aforo/campus/ITM-CAMPUS1").json()

    assert metricas["saturation_level"] == nivel
    assert metricas["high_occupancy_alert"] is (nivel != "normal")
    assert campus["totales"]["saturation_level"] == nivel
    assert campus["zonas"][0]["metrics"]["saturation_level"] == nivel


def test_zona_sin_cajones_es_normal() -> None:
    client = TestClient(create_app())

    assert client.app.state.parking_state_service.get_lot_summary(NORTE)["saturation_level"] == "normal"
