"""Endpoints de calibración (solo Administrador, RNF-02).

- `POST /api/calibracion/cajones`: umbrales de IoU de un cajón (PF-16).
- `GET/PUT /api/calibracion/poligonos`: polígonos dibujados en el Dashboard, recargados en
  caliente en `/cv-service` sin cortar el stream (PF-28, RF-06 / INT-UI-02).
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.responses import JSONResponse

from src.models.usuario import RolEnum
from src.security.rbac import VerificadorRoles
from src.services.audit_service import auditoria_service
from src.services.calibracion_service import CalibracionService
from src.services.cv_control_client import CvControlClient, CvControlError
from src.services.parking_state_service import ParkingStateService
from src.validators.auth_schemas import UsuarioOut
from src.validators.operacion_schemas import CalibracionCajonesRequest, PoligonosCalibracionRequest


def _respuesta_de_error_cv(exc: CvControlError) -> JSONResponse:
    """Reenvía el error de `/cv-service` (p. ej. la lista de errores de validación) tal cual."""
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

    return router
