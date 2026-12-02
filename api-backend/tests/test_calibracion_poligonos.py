"""Guardado de polígonos y recarga en caliente en /cv-service, vista desde el backend (PF-28)."""

import asyncio
from typing import Any, Dict, List, Optional

import httpx
import pytest
from fastapi.testclient import TestClient

from src.main import create_app
from src.services.audit_service import auditoria_service
from src.services.cv_control_client import CvControlClient, CvControlError

NORTE = "ITM-CAMPUS1-EST-NORTE"
CAMARA = "e6f4776b-3122-4a0b-857e-3c22db92dcb1"
ADMIN = {"correo": "admin@morelia.tecnm.mx", "password": "Admin123*"}
VIGILANCIA = {"correo": "vigilancia@morelia.tecnm.mx", "password": "Vigila123*"}


class CvControlFalso:
    """Doble de `CvControlClient`: guarda lo que recibe y responde lo que se le indique."""

    def __init__(self, error: Optional[CvControlError] = None) -> None:
        self.recibido: List[Dict[str, Any]] = []
        self.error = error

    async def obtener_poligonos(self) -> Dict[str, Any]:
        if self.error:
            raise self.error
        return {"parking_lot_id": NORTE, "camera_id": CAMARA, "spots": []}

    async def recargar_poligonos(self, calibracion: Dict[str, Any]) -> Dict[str, Any]:
        self.recibido.append(calibracion)
        if self.error:
            raise self.error
        return {
            "status": "recargado",
            "parking_lot_id": NORTE,
            "camera_id": CAMARA,
            "cajones": len(calibracion["spots"]),
            "agregados": ["poly-n-03"],
            "eliminados": ["poly-n-02"],
            "modificados": ["poly-n-01"],
            "conservados": [],
            "persistido": True,
        }


class SocketFalso:
    def __init__(self) -> None:
        self.mensajes: List[dict] = []

    async def accept(self) -> None:
        return None

    async def send_json(self, message: dict) -> None:
        self.mensajes.append(message)

    async def close(self, code: int = 1000) -> None:
        return None


def _spot(spot_id: str, slot_name: str, x: int) -> dict:
    return {"spot_id": spot_id, "slot_name": slot_name, "vertices": [[x, 90], [x + 160, 90], [x + 160, 230]]}


CALIBRACION = {
    "parking_lot_id": NORTE,
    "camera_id": CAMARA,
    "spots": [_spot("poly-n-01", "A-01-bis", 100), _spot("poly-n-03", "A-03", 540)],
}


def _cliente(cv: CvControlFalso) -> TestClient:
    """App con `cv-service` falso y una zona que ya reportó 2 cajones (A-01 libre, A-02 ocupado)."""
    client = TestClient(create_app(cv_control_client=cv))
    respuesta = client.post(
        "/api/v1/inference/states",
        json={
            "camera_id": CAMARA,
            "parking_lot_id": NORTE,
            "timestamp": "2026-12-01T18:00:00Z",
            "frame_sequence": 1,
            "polygons": [
                {"polygon_id": "poly-n-01", "slot_name": "A-01", "state": "Libre",
                 "confidence": 0.9, "iou_ratio": 0.05, "vehicle_type": None},
                {"polygon_id": "poly-n-02", "slot_name": "A-02", "state": "Ocupado",
                 "confidence": 0.9, "iou_ratio": 0.7, "vehicle_type": "car"},
            ],
        },
    )
    assert respuesta.status_code == 202, respuesta.text
    return client


def _token(client: TestClient, credenciales: dict) -> dict:
    respuesta = client.post("/api/auth/login", json=credenciales)
    return {"Authorization": f"Bearer {respuesta.json()['access_token']}"}


# --- PUT /api/calibracion/poligonos ----------------------------------------------


def test_admin_recarga_poligonos_y_los_contadores_se_sincronizan() -> None:
    cv = CvControlFalso()
    client = _cliente(cv)
    panel_led = SocketFalso()
    asyncio.run(client.app.state.connection_manager.connect(panel_led, campus="ITM-CAMPUS1"))
    inicio_bitacora = len(auditoria_service.registros)

    respuesta = client.put("/api/calibracion/poligonos", json=CALIBRACION, headers=_token(client, ADMIN))

    assert respuesta.status_code == 200, respuesta.text
    cuerpo = respuesta.json()
    assert cuerpo["eliminados_del_aforo"] == ["poly-n-02"]
    assert cuerpo["metrics"]["total_slots"] == 1
    assert cuerpo["recarga"]["agregados"] == ["poly-n-03"]

    # Se reenvió a cv-service en el formato del contrato (sin campos nulos, UUID como texto).
    enviado = cv.recibido[0]
    assert enviado["camera_id"] == CAMARA
    assert enviado["spots"][0] == {"spot_id": "poly-n-01", "slot_name": "A-01-bis",
                                   "vertices": [[100.0, 90.0], [260.0, 90.0], [260.0, 230.0]]}

    estado = client.app.state.parking_state_service
    assert estado.obtener_cajon(NORTE, "poly-n-02") is None
    assert estado.obtener_cajon(NORTE, "poly-n-01").slot_name == "A-01-bis"

    evento = panel_led.mensajes[-1]
    assert evento["event"] == "calibration_updated"
    assert evento["removed_polygons"] == ["poly-n-02"]
    assert evento["metrics"]["total_slots"] == 1
    assert "saturation_level" in evento["metrics"]

    acciones = [r.accion for r in auditoria_service.registros[inicio_bitacora:]]
    assert f"CALIBRACION_POLIGONOS:lote={NORTE},cajones=2,agregados=1,eliminados=1,modificados=1" in acciones


@pytest.mark.parametrize(
    ("credenciales", "esperado"),
    [(VIGILANCIA, 403), (None, 401)],
    ids=["vigilancia", "sin-token"],
)
def test_solo_el_administrador_puede_recargar(credenciales: Optional[dict], esperado: int) -> None:
    cv = CvControlFalso()
    client = _cliente(cv)
    headers = _token(client, credenciales) if credenciales else {}

    respuesta = client.put("/api/calibracion/poligonos", json=CALIBRACION, headers=headers)

    assert respuesta.status_code == esperado
    assert cv.recibido == []


@pytest.mark.parametrize(
    ("error", "esperado"),
    [
        (CvControlError(422, {"detail": "Calibración inválida", "errores": [{"loc": ["spots", 0], "msg": "área cero"}]}), 422),
        (CvControlError(409, {"detail": "Otra cámara"}), 409),
        (CvControlError(503, "cv-service no está disponible"), 503),
    ],
    ids=["invalida-en-cv", "otra-camara", "cv-caido"],
)
def test_si_cv_service_rechaza_no_se_toca_el_aforo(error: CvControlError, esperado: int) -> None:
    cv = CvControlFalso(error=error)
    client = _cliente(cv)
    panel_led = SocketFalso()
    asyncio.run(client.app.state.connection_manager.connect(panel_led, campus="ITM-CAMPUS1"))

    respuesta = client.put("/api/calibracion/poligonos", json=CALIBRACION, headers=_token(client, ADMIN))

    assert respuesta.status_code == esperado
    if isinstance(error.detail, dict):
        assert respuesta.json() == error.detail
    estado = client.app.state.parking_state_service
    assert estado.obtener_cajon(NORTE, "poly-n-02") is not None
    assert panel_led.mensajes == []


@pytest.mark.parametrize(
    "cambio",
    [
        {"spots": [_spot("poly-n-01", "A-01", 100) | {"vertices": [[0, 0], [1, 1]]}]},
        {"spots": [_spot("poly-n-01", "A-01", 100), _spot("poly-n-01", "A-02", 300)]},
        {"parking_lot_id": "ITM,lote=falso"},
        {"camera_id": "no-es-uuid"},
        {"spots": []},
    ],
    ids=["dos-vertices", "ids-repetidos", "lote-con-separadores", "camara-invalida", "sin-cajones"],
)
def test_cuerpo_invalido_se_rechaza_sin_llamar_a_cv_service(cambio: dict) -> None:
    cv = CvControlFalso()
    client = _cliente(cv)

    respuesta = client.put(
        "/api/calibracion/poligonos", json={**CALIBRACION, **cambio}, headers=_token(client, ADMIN)
    )

    assert respuesta.status_code == 422
    assert cv.recibido == []


# --- GET /api/calibracion/poligonos ----------------------------------------------


def test_get_devuelve_la_calibracion_de_cv_service() -> None:
    client = _cliente(CvControlFalso())

    respuesta = client.get("/api/calibracion/poligonos", headers=_token(client, ADMIN))

    assert respuesta.status_code == 200
    assert respuesta.json()["parking_lot_id"] == NORTE


def test_get_con_cv_service_caido_responde_503() -> None:
    client = _cliente(CvControlFalso(error=CvControlError(503, "cv-service no está disponible")))

    respuesta = client.get("/api/calibracion/poligonos", headers=_token(client, ADMIN))

    assert respuesta.status_code == 503


# --- CvControlClient (HTTP real contra un transporte simulado) ---------------------


def _cliente_http(responder, base_url: Optional[str] = "http://cv-service:8100") -> CvControlClient:
    return CvControlClient(base_url, token="secreto", transport=httpx.MockTransport(responder))


def test_cliente_envia_token_y_cuerpo_y_devuelve_el_resumen() -> None:
    vistos = []

    def responder(request: httpx.Request) -> httpx.Response:
        vistos.append(request)
        return httpx.Response(200, json={"status": "recargado"})

    resultado = asyncio.run(_cliente_http(responder).recargar_poligonos({"spots": []}))

    assert resultado == {"status": "recargado"}
    peticion = vistos[0]
    assert (peticion.method, str(peticion.url)) == ("PUT", "http://cv-service:8100/calibracion/poligonos")
    assert peticion.headers["X-ParkFlow-Token"] == "secreto"


@pytest.mark.parametrize(
    ("cv_status", "esperado"),
    [(400, 400), (409, 409), (422, 422), (401, 502), (500, 502)],
)
def test_cliente_traduce_los_errores_de_cv_service(cv_status: int, esperado: int) -> None:
    cliente = _cliente_http(lambda request: httpx.Response(cv_status, json={"detail": "x"}))

    with pytest.raises(CvControlError) as exc:
        asyncio.run(cliente.recargar_poligonos({}))

    assert exc.value.status_code == esperado


def test_cliente_sin_conexion_o_sin_url_responde_503() -> None:
    def sin_red(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("conexión rechazada", request=request)

    for cliente in (_cliente_http(sin_red), _cliente_http(sin_red, base_url=None)):
        with pytest.raises(CvControlError) as exc:
            asyncio.run(cliente.obtener_poligonos())
        assert exc.value.status_code == 503
