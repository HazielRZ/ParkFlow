"""Servidor HTTP interno para recargar polígonos en caliente (PF-28 · RF-06 / INT-UI-02).

Corre en un hilo aparte junto al stream: aplicar una calibración nueva no detiene ni
reinicia la captura RTSP. Contrato: `contracts/openapi/calibracion-poligonos-spec.yaml`.

Rutas:
- `GET  /health`                 → estado del servidor.
- `GET  /calibracion/poligonos`  → calibración vigente.
- `PUT  /calibracion/poligonos`  → valida, aplica entre frames y guarda en el archivo de polígonos.

Si se define `PARKFLOW_CV_CONTROL_TOKEN`, las rutas de calibración exigen el encabezado
`X-ParkFlow-Token` con ese valor. El servidor está pensado para la red interna
`cv-ingestion-net`, que no expone puertos hacia fuera.
"""

from __future__ import annotations

import hmac
import json
import logging
import os
import tempfile
import threading
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Dict, Optional, Tuple

from pydantic import ValidationError

from src.engine import CalibracionIncompatibleError, PolygonInferenceEngine
from src.polygon_mapper.polygon_loader import ParkingZoneCalibration, load_polygon_calibration

logger = logging.getLogger("cv-service.control")

RUTA_CALIBRACION = "/calibracion/poligonos"
ENCABEZADO_TOKEN = "X-ParkFlow-Token"
TAMANO_MAXIMO_BYTES = 1_000_000
# Un cuerpo demasiado grande se lee y descarta (hasta este límite) antes de responder 413:
# si se cerrara la conexión a media subida, el cliente vería un reset en vez del 413.
LIMITE_DESCARTE_BYTES = 8_000_000

Respuesta = Tuple[int, Dict[str, Any]]


def guardar_calibracion_atomica(calibracion: ParkingZoneCalibration, ruta: Path) -> None:
    """Escribe el JSON en un temporal y lo renombra: el archivo nunca queda a medio escribir."""
    ruta.parent.mkdir(parents=True, exist_ok=True)
    contenido = json.dumps(calibracion.model_dump(mode="json"), ensure_ascii=False, indent=2)
    descriptor, temporal = tempfile.mkstemp(dir=ruta.parent, prefix=f".{ruta.name}.", suffix=".tmp")
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as archivo:
            archivo.write(contenido + "\n")
        os.replace(temporal, ruta)
    except BaseException:
        if os.path.exists(temporal):
            os.unlink(temporal)
        raise


class CalibrationControlServer:
    """Expone la recarga de polígonos de un `PolygonInferenceEngine` por HTTP."""

    def __init__(
        self,
        engine: PolygonInferenceEngine,
        *,
        polygons_path: Optional[Path] = None,
        host: str = "0.0.0.0",
        port: int = 8100,
        token: Optional[str] = None,
    ) -> None:
        self.engine = engine
        self.polygons_path = polygons_path
        self._host = host
        self._port = port
        self._token = token or None
        self._httpd: Optional[ThreadingHTTPServer] = None
        self._thread: Optional[threading.Thread] = None
        # Una recarga a la vez: el archivo guardado siempre coincide con lo aplicado.
        self._lock_recarga = threading.Lock()

    @property
    def puerto(self) -> int:
        """Puerto real (útil con `port=0`, que elige uno libre)."""
        if self._httpd is None:
            return self._port
        return int(self._httpd.server_address[1])

    def start(self) -> "CalibrationControlServer":
        if self._httpd is not None:
            return self
        self._httpd = ThreadingHTTPServer((self._host, self._port), _crear_handler(self))
        self._httpd.daemon_threads = True
        self._thread = threading.Thread(
            target=self._httpd.serve_forever, name="cv-control-server", daemon=True
        )
        self._thread.start()
        logger.info("Servidor de control de polígonos escuchando en %s:%d", self._host, self.puerto)
        return self

    def stop(self) -> None:
        if self._httpd is None:
            return
        self._httpd.shutdown()
        self._httpd.server_close()
        if self._thread is not None:
            self._thread.join(timeout=5)
        self._httpd = None
        self._thread = None

    def __enter__(self) -> "CalibrationControlServer":
        return self.start()

    def __exit__(self, *exc: object) -> None:
        self.stop()

    # --- Lógica de cada ruta (independiente de HTTP para poder probarla) ---------

    def token_valido(self, recibido: Optional[str]) -> bool:
        if self._token is None:
            return True
        return recibido is not None and hmac.compare_digest(recibido, self._token)

    def obtener_calibracion(self) -> Respuesta:
        return HTTPStatus.OK, self.engine.calibration.model_dump(mode="json")

    def recargar(self, cuerpo: bytes) -> Respuesta:
        try:
            datos = json.loads(cuerpo.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            return HTTPStatus.BAD_REQUEST, {"detail": f"El cuerpo no es JSON válido: {exc}"}
        if not isinstance(datos, dict):
            return HTTPStatus.BAD_REQUEST, {"detail": "Se esperaba un objeto JSON con la calibración."}

        try:
            calibracion = load_polygon_calibration(datos)
        except ValidationError as exc:
            errores = [
                {"loc": list(error["loc"]), "msg": error["msg"]}
                for error in exc.errors(include_url=False, include_input=False)
            ]
            return HTTPStatus.UNPROCESSABLE_ENTITY, {"detail": "Calibración inválida", "errores": errores}

        with self._lock_recarga:
            try:
                resumen = self.engine.recargar_calibracion(calibracion)
            except CalibracionIncompatibleError as exc:
                return HTTPStatus.CONFLICT, {"detail": str(exc)}

            respuesta = resumen.a_dict()
            respuesta["persistido"] = False
            if self.polygons_path is not None:
                try:
                    guardar_calibracion_atomica(calibracion, self.polygons_path)
                    respuesta["persistido"] = True
                except OSError as exc:
                    # Ya se aplicó en memoria; se avisa que no sobrevivirá a un reinicio.
                    logger.error("No se pudo guardar %s: %s", self.polygons_path, exc)
                    respuesta["detalle_persistencia"] = f"No se pudo guardar el archivo: {exc}"
        return HTTPStatus.OK, respuesta


def _crear_handler(servidor: CalibrationControlServer) -> type:
    class _Handler(BaseHTTPRequestHandler):
        server_version = "ParkFlowCvControl/1.0"

        def log_message(self, formato: str, *args: Any) -> None:  # noqa: A003 - API de http.server
            logger.debug("%s - %s", self.address_string(), formato % args)

        def _responder(self, estado: int, cuerpo: Dict[str, Any]) -> None:
            datos = json.dumps(cuerpo, ensure_ascii=False).encode("utf-8")
            self.send_response(estado)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(datos)))
            self.end_headers()
            self.wfile.write(datos)

        def _autorizado(self) -> bool:
            if servidor.token_valido(self.headers.get(ENCABEZADO_TOKEN)):
                return True
            self._responder(HTTPStatus.UNAUTHORIZED, {"detail": f"Falta o es incorrecto {ENCABEZADO_TOKEN}"})
            return False

        def do_GET(self) -> None:  # noqa: N802 - API de http.server
            if self.path == "/health":
                self._responder(HTTPStatus.OK, {"status": "ok", "service": "cv-service-control"})
            elif self.path == RUTA_CALIBRACION:
                if self._autorizado():
                    self._responder(*servidor.obtener_calibracion())
            else:
                self._responder(HTTPStatus.NOT_FOUND, {"detail": "Ruta no encontrada"})

        def do_PUT(self) -> None:  # noqa: N802 - API de http.server
            if self.path != RUTA_CALIBRACION:
                self._responder(HTTPStatus.NOT_FOUND, {"detail": "Ruta no encontrada"})
                return
            if not self._autorizado():
                return
            try:
                largo = int(self.headers.get("Content-Length", ""))
            except ValueError:
                self._responder(HTTPStatus.LENGTH_REQUIRED, {"detail": "Falta Content-Length"})
                return
            if largo > TAMANO_MAXIMO_BYTES:
                pendiente = min(largo, LIMITE_DESCARTE_BYTES)
                while pendiente > 0:
                    leido = self.rfile.read(min(pendiente, 65_536))
                    if not leido:
                        break
                    pendiente -= len(leido)
                self._responder(HTTPStatus.REQUEST_ENTITY_TOO_LARGE, {"detail": "La calibración excede 1 MB"})
                return
            self._responder(*servidor.recargar(self.rfile.read(largo)))

    return _Handler
