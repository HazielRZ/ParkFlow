"""Pruebas unitarias para el perfil opcional DATABASE_URL y rutas de Fase 3 ABD."""

from __future__ import annotations

from typing import Any, Dict, List

from fastapi.testclient import TestClient

from src.db.session import normalize_pg_sqlalchemy_url
from src.main import create_app


class _FakeDbaClusterService:
    enabled = True

    def check_db_health(self) -> Dict[str, Any]:
        return {
            "status": "ok",
            "db_node": "172.28.0.10",
            "db_port": 5432,
            "pg_is_in_recovery": False,
            "role": "primary",
            "db_user": "app_pf",
            "database": "parkflow_prod",
            "timestamp": "2026-12-05T21:25:00Z",
            "total_free_spots": 96,
            "free_spots_by_zone": {
                "C1-NORTE": 32,
                "C1-SUR": 24,
                "C1-EDIF-L": 16,
                "C2-CENTRAL": 24,
            },
            "zones": [],
        }

    def fetch_zonas_y_cajones(self) -> List[Dict[str, Any]]:
        return [
            {
                "zona_id": 1,
                "codigo": "C1-NORTE",
                "parking_lot_id": "ITM-CAMPUS1-EST-NORTE",
                "nombre": "Campus 1 — Estacionamiento Norte",
                "campus": "Campus 1",
                "capacidad_total": 80,
                "staff_only": False,
                "camera_id": "e6f4776b-3122-4a0b-857e-3c22db92dcb1",
                "cajones": [
                    {
                        "id": 1,
                        "polygon_id": "poly-c1-norte-001",
                        "slot_name": "N-001",
                        "state": "Libre",
                        "tipo_cajon": "accesible",
                        "vehicle_type": None,
                        "confidence": 0.95,
                        "iou_ratio": 0.02,
                        "updated_at": "2026-12-05T21:25:00Z",
                        "zone_id": "C1N-Z1",
                    }
                ],
                "metrics": {
                    "total_slots": 1,
                    "free": 1,
                    "occupied": 0,
                    "in_maneuver": 0,
                    "occupancy_ratio": 0.0,
                    "high_occupancy_alert": False,
                },
            }
        ]

    def sync_into_state_service(self, zonas_preloaded: Any = None) -> List[Dict[str, Any]]:
        return []

    async def update_cajon_estado(self, cajon_ref: str, **kwargs: Any) -> Dict[str, Any]:
        return {
            "status": "updated",
            "cajon_id": int(cajon_ref) if cajon_ref.isdigit() else 1,
            "polygon_id": "poly-c1-norte-001",
            "slot_name": "N-001",
            "zona_codigo": "C1-NORTE",
            "parking_lot_id": "ITM-CAMPUS1-EST-NORTE",
            "estado": kwargs["estado"],
            "confianza": 0.95,
            "iou_ratio": 0.82,
            "tipo_vehiculo": "car",
            "historial_id": 100001,
            "committed_at": "2026-12-05T21:25:03Z",
            "db_node": "172.28.0.10",
            "pg_is_in_recovery": False,
            "metrics": {
                "total_slots": 80,
                "free": 31,
                "occupied": 41,
                "in_maneuver": 8,
                "occupancy_ratio": 0.5125,
                "high_occupancy_alert": False,
            },
        }


def test_normalize_pg_sqlalchemy_url_convierte_esquema_a_psycopg3() -> None:
    assert (
        normalize_pg_sqlalchemy_url("postgresql://app_pf:secreto@localhost:5432/parkflow_prod")
        == "postgresql+psycopg://app_pf:secreto@localhost:5432/parkflow_prod"
    )
    assert (
        normalize_pg_sqlalchemy_url("postgres://app_pf:secreto@localhost:5432/parkflow_prod")
        == "postgresql+psycopg://app_pf:secreto@localhost:5432/parkflow_prod"
    )


def test_health_db_retorna_503_limpio_cuando_database_url_no_esta_definida(monkeypatch) -> None:
    monkeypatch.delenv("DATABASE_URL", raising=False)
    client = TestClient(create_app())

    resp = client.get("/api/health/db")

    assert resp.status_code == 503
    assert resp.json()["status"] == "disabled"


def test_post_cajon_estado_rechaza_con_422_estados_fuera_de_int_sw_01(monkeypatch) -> None:
    monkeypatch.delenv("DATABASE_URL", raising=False)
    client = TestClient(create_app())

    resp = client.post("/api/cajones/1/estado", json={"estado": "BloqueadoInvalido"})

    assert resp.status_code == 422
    assert resp.json()["error"] == "UnsupportedSlotStateError"


def test_endpoints_dba_con_perfil_activo() -> None:
    client = TestClient(create_app(dba_service=_FakeDbaClusterService()))  # type: ignore[arg-type]

    health = client.get("/api/health/db")
    assert health.status_code == 200
    assert health.json()["db_node"] == "172.28.0.10"
    assert health.json()["free_spots_by_zone"]["C1-NORTE"] == 32

    zonas = client.get("/api/zonas")
    assert zonas.status_code == 200
    assert zonas.json()["total_zonas"] == 1

    upd = client.post("/api/cajones/1/estado", json={"estado": "Ocupado"})
    assert upd.status_code == 200
    assert upd.json()["historial_id"] == 100001
    assert upd.json()["db_node"] == "172.28.0.10"
