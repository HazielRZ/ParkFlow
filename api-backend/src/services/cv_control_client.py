"""Cliente de la API interna de control de `/cv-service` (PF-28).

Solo habla por red con `/cv-service` (contrato `contracts/openapi/calibracion-poligonos-spec.yaml`);
no importa código de esa capa (RNF-05).
"""

from __future__ import annotations

import os
from typing import Any, Dict, Optional

import httpx

__all__ = ["CvControlClient", "CvControlError"]

RUTA_CALIBRACION = "/calibracion/poligonos"
ENCABEZADO_TOKEN = "X-ParkFlow-Token"


class CvControlError(Exception):
    """Fallo al hablar con `/cv-service`, con el código HTTP que debe ver el cliente."""

    def __init__(self, status_code: int, detail: Any) -> None:
        super().__init__(str(detail))
        self.status_code = status_code
        self.detail = detail


class CvControlClient:
    """Lee y recarga en caliente los polígonos de `/cv-service`."""

    def __init__(
        self,
        base_url: Optional[str],
        token: Optional[str] = None,
        timeout_s: float = 5.0,
        transport: Optional[httpx.AsyncBaseTransport] = None,
    ) -> None:
        self._base_url = base_url.rstrip("/") if base_url else None
        self._token = token or None
        self._timeout_s = timeout_s
        self._transport = transport

    @classmethod
    def from_env(cls) -> "CvControlClient":
        return cls(
            base_url=os.getenv("PARKFLOW_CV_SERVICE_URL", "http://cv-service:8100"),
            token=os.getenv("PARKFLOW_CV_CONTROL_TOKEN"),
            timeout_s=float(os.getenv("PARKFLOW_CV_CONTROL_TIMEOUT_SECONDS", "5")),
        )

    async def obtener_poligonos(self) -> Dict[str, Any]:
        return await self._solicitar("GET")

    async def recargar_poligonos(self, calibracion: Dict[str, Any]) -> Dict[str, Any]:
        return await self._solicitar("PUT", calibracion)

    async def _solicitar(self, metodo: str, cuerpo: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        if not self._base_url:
            raise CvControlError(503, "cv-service no está configurado (PARKFLOW_CV_SERVICE_URL)")
        headers = {ENCABEZADO_TOKEN: self._token} if self._token else {}
        try:
            async with httpx.AsyncClient(timeout=self._timeout_s, transport=self._transport) as cliente:
                respuesta = await cliente.request(
                    metodo, f"{self._base_url}{RUTA_CALIBRACION}", json=cuerpo, headers=headers
                )
        except httpx.HTTPError as exc:
            raise CvControlError(503, f"cv-service no está disponible: {exc}") from exc

        if respuesta.status_code == 200:
            return respuesta.json()
        try:
            detalle: Any = respuesta.json()
        except ValueError:
            detalle = respuesta.text
        if respuesta.status_code in (400, 409, 422):
            # Errores de la calibración: se le muestran tal cual al Dashboard.
            raise CvControlError(respuesta.status_code, detalle)
        # 401 (token interno mal configurado), 5xx, etc.: es un problema entre servicios.
        raise CvControlError(502, {"detail": "cv-service respondió con error", "cv_status": respuesta.status_code})
