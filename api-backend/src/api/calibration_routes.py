"""Endpoints de calibración (solo Administrador, RNF-02).

- `POST /api/calibracion/cajones`: umbrales de IoU de un cajón (PF-16).
- `GET/PUT /api/calibracion/poligonos`: polígonos dibujados en el Dashboard, recargados en
  caliente en `/cv-service` sin cortar el stream (PF-28, RF-06 / INT-UI-02).
"""

from __future__ import annotations

import hmac
import os
from shapely.geometry import Polygon

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.responses import JSONResponse

from src.models.usuario import RolEnum
from src.security.rbac import VerificadorRoles
from src.services.audit_service import auditoria_service
from src.services.calibracion_service import CalibracionService
from src.services.cv_control_client import CvControlClient, CvControlError
from src.services.parking_state_service import ParkingStateService
from src.validators.auth_schemas import UsuarioOut
from src.validators.operacion_schemas import (
    CalibracionCajonesRequest,
    CalibracionPoligonosRequest,
    PoligonosCalibracionRequest,
)


def _respuesta_de_error_cv(exc: CvControlError) -> JSONResponse:
    contenido = exc.detail if isinstance(exc.detail, dict) else {"detail": exc.detail}
    return JSONResponse(status_code=exc.status_code, content=contenido)


def build_calibration_router(
    state_service: ParkingStateService,
    calibracion_service: CalibracionService,
    cv_control: CvControlClient,
) -> APIRouter:
    """Construye el router de calibración de cajones y polígonos."""
    router = APIRouter(prefix="/api/calibracion", tags=["Calibracion"])
    requiere_administrador = VerificadorRoles([RolEnum.ADMINISTRADOR])

    def _serializar_zona(calibracion) -> dict:
        return {
            "parking_lot_id": calibracion.parking_lot_id,
            "zone_id": calibracion.zone_id,
            "camera_id": calibracion.camera_id,
            "version": calibracion.version,
            "base_version": calibracion.base_version,
            "reference_width": calibracion.reference_width,
            "reference_height": calibracion.reference_height,
            "normalized": calibracion.normalized,
            "spots": calibracion.spots,
        }

    @router.get(
        "/poligonos",
        summary="Calibración de polígonos vigente en /cv-service (para cargar el editor)",
        operation_id="obtenerPoligonosCalibrados",
    )
    async def obtener_poligonos(
        usuario_actual: UsuarioOut = Depends(requiere_administrador),
    ):
        try:
            return await cv_control.obtener_poligonos()
        except CvControlError as exc:
            return _respuesta_de_error_cv(exc)

    @router.put(
        "/poligonos",
        summary="Guardar polígonos y recargarlos en caliente en /cv-service",
        operation_id="recargarPoligonosCalibrados",
    )
    async def recargar_poligonos(
        datos: PoligonosCalibracionRequest,
        usuario_actual: UsuarioOut = Depends(requiere_administrador),
    ):
        try:
            recarga = await cv_control.recargar_poligonos(
                datos.model_dump(mode="json", exclude_none=True)
            )
        except CvControlError as exc:
            # cv-service no aplicó nada: los contadores se quedan como estaban.
            return _respuesta_de_error_cv(exc)

        eliminados = await state_service.sincronizar_calibracion(
            datos.parking_lot_id, [(spot.spot_id, spot.slot_name) for spot in datos.spots]
        )
        auditoria_service.registrar(
            id_usuario=usuario_actual.id_usuario,
            accion=(
                f"CALIBRACION_POLIGONOS:lote={datos.parking_lot_id},cajones={len(datos.spots)},"
                f"agregados={len(recarga.get('agregados', []))},"
                f"eliminados={len(recarga.get('eliminados', []))},"
                f"modificados={len(recarga.get('modificados', []))}"
            ),
        )
        return {
            "mensaje": "Polígonos recargados en caliente",
            "parking_lot_id": datos.parking_lot_id,
            "recarga": recarga,
            "eliminados_del_aforo": eliminados,
            "metrics": state_service.get_lot_summary(datos.parking_lot_id),
            "actualizado_por": usuario_actual.correo,
        }

    @router.post(
        "/cajones",
        summary="Guardar los umbrales de IoU de un cajón",
        operation_id="calibrarCajones",
    )
    def calibrar_cajones(
        datos: CalibracionCajonesRequest,
        usuario_actual: UsuarioOut = Depends(requiere_administrador),
    ) -> dict:
        if state_service.obtener_cajon(datos.parking_lot_id, datos.polygon_id) is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=(
                    f"Cajón '{datos.polygon_id}' no encontrado en el estacionamiento "
                    f"'{datos.parking_lot_id}'"
                ),
            )

        calibracion = calibracion_service.guardar(
            parking_lot_id=datos.parking_lot_id,
            polygon_id=datos.polygon_id,
            umbral_iou_libre=datos.umbral_iou_libre,
            umbral_iou_ocupado=datos.umbral_iou_ocupado,
            actualizado_por=usuario_actual.id_usuario,
        )
        auditoria_service.registrar(
            id_usuario=usuario_actual.id_usuario,
            accion=(
                f"CALIBRACION_CAJON:lote={calibracion.parking_lot_id},"
                f"poligono={calibracion.polygon_id},"
                f"umbral_iou_libre={calibracion.umbral_iou_libre},"
                f"umbral_iou_ocupado={calibracion.umbral_iou_ocupado}"
            ),
        )
        return {
            "mensaje": "Calibración guardada",
            "parking_lot_id": calibracion.parking_lot_id,
            "polygon_id": calibracion.polygon_id,
            "umbral_iou_libre": calibracion.umbral_iou_libre,
            "umbral_iou_ocupado": calibracion.umbral_iou_ocupado,
            "actualizado_por": usuario_actual.correo,
            "actualizado_en": calibracion.actualizado_en.isoformat().replace("+00:00", "Z"),
        }

    @router.get(
        "/zones/{parking_lot_id}/polygons",
        summary="Consultar polígonos de calibración publicados",
        operation_id="getZonePolygons",
    )
    def obtener_poligonos(
        parking_lot_id: str,
        usuario_actual: UsuarioOut = Depends(requiere_administrador),
    ) -> dict:
        calibracion = calibracion_service.obtener_zona(parking_lot_id)
        if calibracion is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"No existe una calibración publicada para '{parking_lot_id}'",
            )
        return _serializar_zona(calibracion)

    @router.put(
        "/zones/{parking_lot_id}/polygons",
        summary="Publicar una nueva versión de polígonos normalizados",
        operation_id="putZonePolygons",
    )
    def publicar_poligonos(
        parking_lot_id: str,
        datos: CalibracionPoligonosRequest,
        usuario_actual: UsuarioOut = Depends(requiere_administrador),
    ) -> dict:
        polygons = [
            Polygon([(float(x), float(y)) for x, y in spot.vertices])
            for spot in datos.spots
        ]
        for index, polygon in enumerate(polygons):
            for other_index in range(index + 1, len(polygons)):
                if polygon.intersects(polygons[other_index]):
                    overlap = polygon.intersection(polygons[other_index])
                    if overlap.area > 1e-8:
                        raise HTTPException(
                            status_code=422,
                            detail=(
                                f"Cajones '{datos.spots[index].spot_id}' y "
                                f"'{datos.spots[other_index].spot_id}' se solapan"
                            ),
                        )
        try:
            calibracion = calibracion_service.guardar_zona(
                parking_lot_id=parking_lot_id,
                datos=datos.model_dump(),
                actualizado_por=usuario_actual.id_usuario,
            )
        except ValueError as exc:
            actual = calibracion_service.obtener_zona(parking_lot_id)
            code = status.HTTP_409_CONFLICT if actual is not None and (
                "desactualizada" in str(exc)
            ) else status.HTTP_422_UNPROCESSABLE_ENTITY
            raise HTTPException(status_code=code, detail=str(exc)) from exc
        # La nueva configuración ya reemplazó el set completo. Eliminar estados
        # conocidos que hayan dejado de pertenecer a esta zona.
        incoming_ids = {spot.spot_id for spot in datos.spots}
        state_service.eliminar_poligonos_faltantes(
            parking_lot_id,
            incoming_ids,
        )
        auditoria_service.registrar(
            id_usuario=usuario_actual.id_usuario,
            accion=(
                f"CALIBRACION_ZONA:lote={parking_lot_id},"
                f"version={calibracion.version},cajones={len(datos.spots)}"
            ),
        )
        return _serializar_zona(calibracion)

    @router.get(
        "/zones/{parking_lot_id}/frame",
        summary="Entregar los metadatos de frame y geometría publicados",
        operation_id="getCalibrationFrame",
    )
    def obtener_frame(
        parking_lot_id: str,
        usuario_actual: UsuarioOut = Depends(requiere_administrador),
    ) -> dict:
        calibracion = calibracion_service.obtener_zona(parking_lot_id)
        if calibracion is None:
            raise HTTPException(status_code=404, detail="No existe calibración publicada")
        return {
            "parking_lot_id": parking_lot_id,
            "camera_id": calibracion.camera_id,
            "zone_id": calibracion.zone_id,
            "reference_width": calibracion.reference_width,
            "reference_height": calibracion.reference_height,
        }

    internal_router = APIRouter(prefix="/api/v1/internal", tags=["InternalCalibration"])

    @internal_router.get(
        "/calibration/{parking_lot_id}",
        summary="Consultar calibración incremental desde /cv-service",
        operation_id="getInternalCalibration",
        response_model=None,
    )
    def obtener_calibracion_interna(
        parking_lot_id: str,
        request: Request,
        since_version: int = 0,
    ) -> JSONResponse | dict:
        expected_key = os.getenv("PARKFLOW_INTERNAL_API_KEY", "").strip()
        if not expected_key:
            raise HTTPException(
                status_code=503,
                detail="PARKFLOW_INTERNAL_API_KEY no está configurada",
            )
        provided_key = request.headers.get("X-Internal-API-Key", "")
        if not hmac.compare_digest(provided_key, expected_key):
            raise HTTPException(status_code=401, detail="X-Internal-API-Key inválida")

        calibracion = calibracion_service.obtener_zona(parking_lot_id)
        if calibracion is None:
            raise HTTPException(status_code=404, detail="Calibración no encontrada")
        if since_version >= calibracion.version:
            return JSONResponse(status_code=304, content=None)
        return _serializar_zona(calibracion)

    router.routes.extend(internal_router.routes)

    return router
