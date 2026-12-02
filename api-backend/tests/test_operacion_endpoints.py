"""Pruebas de la lógica real de registro manual y calibración de cajones (PF-16, Tarea 1.4)."""

import asyncio
from typing import Any, List

import pytest
from fastapi.testclient import TestClient

from src.main import create_app
from src.services.audit_service import AuditoriaService, auditoria_service
from src.services.parking_state_service import ParkingStateService

LOTE = "ITM-CAMPUS1-EST-NORTE"
POLIGONO = "poly-itm-001"
CREDENCIALES_ADMIN = {"correo": "admin@morelia.tecnm.mx", "password": "Admin123*"}
CREDENCIALES_VIGILANCIA = {"correo": "vigilancia@morelia.tecnm.mx", "password": "Vigila123*"}
ID_VIGILANCIA = 2
ID_ADMIN = 1


def _payload_inferencia(estado: str) -> dict:
    return {
        "camera_id": "e6f4776b-3122-4a0b-857e-3c22db92dcb1",
        "parking_lot_id": LOTE,
        "timestamp": "2026-10-27T18:30:00Z",
        "frame_sequence": 1,
        "polygons": [
            {
                "polygon_id": POLIGONO,
                "slot_name": "C-01",
                "state": estado,
                "confidence": 0.9,
                "iou_ratio": 0.05,
                "vehicle_type": None,
            }
        ],
    }


def _cliente_con_cajon(estado: str = "Libre") -> TestClient:
    client = TestClient(create_app())
    respuesta = client.post("/api/v1/inference/states", json=_payload_inferencia(estado))
    assert respuesta.status_code == 202, respuesta.text
    return client


def _auth_header(client: TestClient, credenciales: dict) -> dict:
    respuesta = client.post("/api/auth/login", json=credenciales)
    assert respuesta.status_code == 200, respuesta.text
    return {"Authorization": f"Bearer {respuesta.json()['access_token']}"}


def _registro_manual(estado: str, polygon_id: str = POLIGONO) -> dict:
    return {"parking_lot_id": LOTE, "polygon_id": polygon_id, "placa": "PXK-123-A", "estado": estado}


def _calibracion(libre: float, ocupado: float, polygon_id: str = POLIGONO) -> dict:
    return {
        "parking_lot_id": LOTE,
        "polygon_id": polygon_id,
        "umbral_iou_libre": libre,
        "umbral_iou_ocupado": ocupado,
    }


# --- Registro manual -------------------------------------------------------


def test_registro_manual_cambia_el_estado_del_cajon_y_lo_audita_a_nombre_del_usuario() -> None:
    client = _cliente_con_cajon("Libre")
    headers = _auth_header(client, CREDENCIALES_VIGILANCIA)
    inicio = len(auditoria_service.registros)

    respuesta = client.post("/api/accesos/registro-manual", json=_registro_manual("Ocupado"), headers=headers)

    assert respuesta.status_code == 200, respuesta.text
    assert respuesta.json()["estado"] == "Ocupado"
    servicio = client.app.state.parking_state_service
    assert servicio.obtener_cajon(LOTE, POLIGONO).state == "Ocupado"
    assert servicio.get_lot_summary(LOTE)["occupied"] == 1

    nuevos = auditoria_service.registros[inicio:]
    assert [(r.id_usuario, r.accion) for r in nuevos] == [
        (ID_VIGILANCIA, f"CAMBIO_ESTADO_CAJON:lote={LOTE},poligono={POLIGONO},cajon=C-01,anterior=Libre,nuevo=Ocupado"),
        (ID_VIGILANCIA, f"REGISTRO_MANUAL_ACCESO:lote={LOTE},poligono={POLIGONO},placa=PXK-123-A,estado=Ocupado"),
    ]


def test_registro_manual_con_el_mismo_estado_no_genera_cambio_de_estado() -> None:
    client = _cliente_con_cajon("Ocupado")
    headers = _auth_header(client, CREDENCIALES_VIGILANCIA)
    inicio = len(auditoria_service.registros)

    respuesta = client.post("/api/accesos/registro-manual", json=_registro_manual("Ocupado"), headers=headers)

    assert respuesta.status_code == 200
    acciones = [r.accion for r in auditoria_service.registros[inicio:]]
    assert len(acciones) == 1
    assert acciones[0].startswith("REGISTRO_MANUAL_ACCESO")


def test_registro_manual_de_cajon_inexistente_retorna_404() -> None:
    client = _cliente_con_cajon("Libre")
    headers = _auth_header(client, CREDENCIALES_VIGILANCIA)
    inicio = len(auditoria_service.registros)

    respuesta = client.post(
        "/api/accesos/registro-manual", json=_registro_manual("Ocupado", polygon_id="no-existe"), headers=headers
    )

    assert respuesta.status_code == 404
    assert auditoria_service.registros[inicio:] == []


def test_registro_manual_no_permite_marcar_en_maniobra() -> None:
    client = _cliente_con_cajon("Libre")
    headers = _auth_header(client, CREDENCIALES_VIGILANCIA)

    respuesta = client.post("/api/accesos/registro-manual", json=_registro_manual("En maniobra"), headers=headers)

    assert respuesta.status_code == 422
    assert client.app.state.parking_state_service.obtener_cajon(LOTE, POLIGONO).state == "Libre"


def test_registro_manual_rechaza_placa_con_separadores_de_bitacora() -> None:
    client = _cliente_con_cajon("Libre")
    headers = _auth_header(client, CREDENCIALES_VIGILANCIA)
    payload = {**_registro_manual("Ocupado"), "placa": "ABC,estado=Libre"}

    respuesta = client.post("/api/accesos/registro-manual", json=payload, headers=headers)

    assert respuesta.status_code == 422


def test_registro_manual_difunde_el_cambio_por_websocket() -> None:
    class GatewayFalso:
        def __init__(self) -> None:
            self.mensajes: List[dict[str, Any]] = []

        async def broadcast_state_update(self, message: dict[str, Any]) -> None:
            self.mensajes.append(message)

    gateway = GatewayFalso()
    servicio = ParkingStateService(ws_gateway=gateway, auditoria=AuditoriaService())
    asyncio.run(servicio.process_inference_event(_payload_inferencia("Libre")))

    asyncio.run(servicio.actualizar_estado_manual(LOTE, POLIGONO, "Ocupado", id_usuario=ID_VIGILANCIA))

    mensaje = gateway.mensajes[-1]
    assert mensaje["event"] == "parking_state_updated"
    assert mensaje["polygons"][0]["polygon_id"] == POLIGONO
    assert mensaje["polygons"][0]["state"] == "Ocupado"
    assert mensaje["metrics"]["occupied"] == 1


# --- Calibración -----------------------------------------------------------


def test_calibracion_persiste_los_umbrales_y_lo_audita() -> None:
    client = _cliente_con_cajon()
    headers = _auth_header(client, CREDENCIALES_ADMIN)
    inicio = len(auditoria_service.registros)

    respuesta = client.post("/api/calibracion/cajones", json=_calibracion(0.15, 0.55), headers=headers)

    assert respuesta.status_code == 200, respuesta.text
    guardada = client.app.state.calibracion_service.obtener(LOTE, POLIGONO)
    assert (guardada.umbral_iou_libre, guardada.umbral_iou_ocupado) == (0.15, 0.55)
    assert guardada.actualizado_por == ID_ADMIN
    assert [r.accion for r in auditoria_service.registros[inicio:]] == [
        f"CALIBRACION_CAJON:lote={LOTE},poligono={POLIGONO},umbral_iou_libre=0.15,umbral_iou_ocupado=0.55"
    ]


def test_calibracion_nueva_reemplaza_la_anterior() -> None:
    client = _cliente_con_cajon()
    headers = _auth_header(client, CREDENCIALES_ADMIN)
    client.post("/api/calibracion/cajones", json=_calibracion(0.15, 0.55), headers=headers)

    respuesta = client.post("/api/calibracion/cajones", json=_calibracion(0.25, 0.6), headers=headers)

    assert respuesta.status_code == 200
    guardada = client.app.state.calibracion_service.obtener(LOTE, POLIGONO)
    assert (guardada.umbral_iou_libre, guardada.umbral_iou_ocupado) == (0.25, 0.6)


def test_calibracion_de_cajon_inexistente_retorna_404_y_no_guarda() -> None:
    client = _cliente_con_cajon()
    headers = _auth_header(client, CREDENCIALES_ADMIN)

    respuesta = client.post(
        "/api/calibracion/cajones", json=_calibracion(0.2, 0.5, polygon_id="no-existe"), headers=headers
    )

    assert respuesta.status_code == 404
    assert client.app.state.calibracion_service.obtener(LOTE, "no-existe") is None


@pytest.mark.parametrize(
    ("libre", "ocupado"),
    [(0.6, 0.4), (0.5, 0.5), (-0.1, 0.5), (0.2, 1.5)],
    ids=["invertidos", "iguales", "libre-negativo", "ocupado-mayor-a-1"],
)
def test_calibracion_rechaza_umbrales_invalidos(libre: float, ocupado: float) -> None:
    client = _cliente_con_cajon()
    headers = _auth_header(client, CREDENCIALES_ADMIN)

    respuesta = client.post("/api/calibracion/cajones", json=_calibracion(libre, ocupado), headers=headers)

    assert respuesta.status_code == 422
    assert client.app.state.calibracion_service.obtener(LOTE, POLIGONO) is None


def _payload_poligonos(base_version: int = 1) -> dict:
    return {
        "base_version": base_version,
        "camera_id": "e6f4776b-3122-4a0b-857e-3c22db92dcb1",
        "zone_id": "C1N-Z1",
        "reference_width": 1280,
        "reference_height": 720,
        "normalized": True,
        "spots": [
            {
                "spot_id": "poly-itm-a01",
                "slot_name": "A-01",
                "zone_id": "C1N-Z1",
                "normalized": True,
                "vertices": [[0.078, 0.125], [0.203, 0.125], [0.203, 0.319], [0.078, 0.319]],
            }
        ],
    }


def test_poligonos_publican_version_normalizada_y_rechazan_version_base_antigua() -> None:
    client = TestClient(create_app())
    headers = _auth_header(client, CREDENCIALES_ADMIN)

    publicada = client.put(
        f"/api/calibracion/zones/{LOTE}/polygons",
        json=_payload_poligonos(base_version=1),
        headers=headers,
    )
    assert publicada.status_code == 200, publicada.text
    assert publicada.json()["version"] == 1
    assert publicada.json()["normalized"] is True

    desactualizada = client.put(
        f"/api/calibracion/zones/{LOTE}/polygons",
        json=_payload_poligonos(base_version=1),
        headers=headers,
    )
    assert desactualizada.status_code == 200
    assert desactualizada.json()["version"] == 2

    conflicto = client.put(
        f"/api/calibracion/zones/{LOTE}/polygons",
        json=_payload_poligonos(base_version=1),
        headers=headers,
    )
    assert conflicto.status_code == 409
    assert "desactualizada" in conflicto.json()["detail"]


def test_poligonos_normalizados_rechazan_coordenadas_fuera_de_rango() -> None:
    client = TestClient(create_app())
    headers = _auth_header(client, CREDENCIALES_ADMIN)
    payload = _payload_poligonos()
    payload["spots"][0]["vertices"][0][0] = 1.2

    respuesta = client.put(
        f"/api/calibracion/zones/{LOTE}/polygons",
        json=payload,
        headers=headers,
    )

    assert respuesta.status_code == 422


def test_calibracion_interna_devuelve_cambios_y_304_si_ya_esta_actualizada(monkeypatch) -> None:
    client = TestClient(create_app())
    monkeypatch.setenv("PARKFLOW_INTERNAL_API_KEY", "internal-test-key")
    admin_headers = _auth_header(client, CREDENCIALES_ADMIN)

    publicada = client.put(
        f"/api/calibracion/zones/{LOTE}/polygons",
        json=_payload_poligonos(base_version=1),
        headers=admin_headers,
    )
    assert publicada.status_code == 200

    actualizada = client.get(
        f"/api/v1/internal/calibration/{LOTE}?since_version=0",
        headers={"X-Internal-API-Key": "internal-test-key"},
    )
    assert actualizada.status_code == 200
    assert actualizada.json()["version"] == 1

    sin_cambios = client.get(
        f"/api/v1/internal/calibration/{LOTE}?since_version=1",
        headers={"X-Internal-API-Key": "internal-test-key"},
    )
    assert sin_cambios.status_code == 304


def test_poligonos_rechazan_geometria_auto_intersectada() -> None:
    client = TestClient(create_app())
    headers = _auth_header(client, CREDENCIALES_ADMIN)
    payload = _payload_poligonos()
    payload["spots"][0]["vertices"] = [
        [0.1, 0.1],
        [0.4, 0.4],
        [0.1, 0.4],
        [0.4, 0.1],
    ]

    respuesta = client.put(
        f"/api/calibracion/zones/{LOTE}/polygons",
        json=payload,
        headers=headers,
    )

    assert respuesta.status_code == 422


def test_poligonos_rechazan_solapamiento_entre_cajones() -> None:
    client = TestClient(create_app())
    headers = _auth_header(client, CREDENCIALES_ADMIN)
    payload = _payload_poligonos()
    payload["spots"].append({
        "spot_id": "poly-itm-a02",
        "slot_name": "A-02",
        "zone_id": "C1N-Z1",
        "normalized": True,
        "vertices": [[0.15, 0.15], [0.25, 0.15], [0.25, 0.25], [0.15, 0.25]],
    })

    respuesta = client.put(
        f"/api/calibracion/zones/{LOTE}/polygons",
        json=payload,
        headers=headers,
    )

    assert respuesta.status_code == 422
    assert "se solapan" in respuesta.json()["detail"]


def test_calibracion_elimina_del_estado_cajones_faltantes() -> None:
    client = _cliente_con_cajon("Libre")
    headers = _auth_header(client, CREDENCIALES_ADMIN)
    payload = _payload_poligonos()
    payload["spots"][0]["spot_id"] = "poly-nuevo"
    payload["spots"][0]["slot_name"] = "X-01"

    respuesta = client.put(
        f"/api/calibracion/zones/{LOTE}/polygons",
        json=payload,
        headers=headers,
    )

    assert respuesta.status_code == 200
    servicio = client.app.state.parking_state_service
    assert servicio.obtener_cajon(LOTE, POLIGONO) is None
