"""Rutas REST para integración con el clúster PostgreSQL de `/dba-lab` (Fase 3 ABD)."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Optional

from fastapi import APIRouter, HTTPException, Response, status
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from sqlalchemy.exc import SQLAlchemyError

from src.services.dba_cluster_service import (
    DbaClusterService,
    DbaInvalidStateError,
    DbaSlotNotFoundError,
)


class ActualizarEstadoCajonRequest(BaseModel):
    """Carga útil para actualizar el estado de un cajón en `parkflow_prod` (INT-SW-01)."""

    estado: str
    confianza: Optional[float] = None
    iou_ratio: Optional[float] = None
    tipo_vehiculo: Optional[str] = None
    fuente: str = "simulador"


def build_dba_router(dba_service: DbaClusterService) -> APIRouter:
    """Construye los endpoints `/api/health/db`, `/api/zonas` y `/api/cajones/{id}/estado`."""
    router = APIRouter(tags=["DBA Cluster"])

    @router.get(
        "/api/health/db",
        summary="Estado de conexión al clúster PostgreSQL a través de HAProxy",
        operation_id="getDatabaseClusterHealth",
    )
    def health_db(response: Response) -> Any:
        response.headers["Cache-Control"] = "no-store"
        if not dba_service.enabled:
            return JSONResponse(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                content={
                    "status": "disabled",
                    "detail": (
                        "Perfil opcional DATABASE_URL no configurado. "
                        "Defina DATABASE_URL=postgresql://app_pf:<pass>@localhost:5432/parkflow_prod"
                    ),
                    "timestamp": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
                },
            )
        try:
            return dba_service.check_db_health()
        except SQLAlchemyError as exc:
            return JSONResponse(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                content={
                    "status": "error",
                    "detail": f"Clúster PostgreSQL no disponible temporalmente: {exc.__class__.__name__}",
                    "timestamp": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
                },
            )

    @router.get(
        "/api/zonas",
        summary="Lectura directa de zonas y cajones desde parkflow_prod (rol app_pf)",
        operation_id="listarZonasYCajonesDb",
    )
    def listar_zonas(response: Response) -> dict[str, Any]:
        response.headers["Cache-Control"] = "no-store"
        if not dba_service.enabled:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Perfil DATABASE_URL no activo en /api-backend.",
            )
        try:
            zonas = dba_service.fetch_zonas_y_cajones()
            dba_service.sync_into_state_service(zonas_preloaded=zonas)
            for z in zonas:
                for c in z["cajones"]:
                    c.pop("_raw_updated_at", None)
            return {
                "generado_en": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
                "total_zonas": len(zonas),
                "total_cajones": sum(len(z["cajones"]) for z in zonas),
                "zonas": zonas,
            }
        except SQLAlchemyError as exc:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail=f"Error al consultar parkflow_prod: {exc.__class__.__name__}",
            ) from exc

    @router.post(
        "/api/cajones/{cajon_id}/estado",
        summary="Actualizar estado de cajón en parkflow_prod y difundir por WebSocket",
        operation_id="actualizarEstadoCajonDb",
    )
    async def actualizar_estado_cajon(
        cajon_id: str,
        payload: ActualizarEstadoCajonRequest,
    ) -> Any:
        # Validar frontera INT-SW-01 antes de tocar red/BD (HTTP 422 obligatorio en AGENTS.md)
        if payload.estado not in ("Libre", "Ocupado", "En maniobra"):
            return JSONResponse(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                content={
                    "error": "UnsupportedSlotStateError",
                    "detail": (
                        f"Estado '{payload.estado}' fuera del contrato INT-SW-01 "
                        "(permitidos: Libre, Ocupado, En maniobra)."
                    ),
                },
            )

        if not dba_service.enabled:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Perfil DATABASE_URL no activo en /api-backend.",
            )

        try:
            return await dba_service.update_cajon_estado(
                cajon_id,
                estado=payload.estado,
                confianza=payload.confianza,
                iou_ratio=payload.iou_ratio,
                tipo_vehiculo=payload.tipo_vehiculo,
                fuente=payload.fuente,
            )
        except DbaInvalidStateError as exc:
            return JSONResponse(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                content={"error": "UnsupportedSlotStateError", "detail": str(exc)},
            )
        except DbaSlotNotFoundError as exc:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=str(exc),
            ) from exc
        except ValueError as exc:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=str(exc),
            ) from exc
        except SQLAlchemyError as exc:
            return JSONResponse(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                content={
                    "error": "DatabaseUnavailable",
                    "detail": f"Error de escritura en parkflow_prod: {exc.__class__.__name__}",
                    "timestamp": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
                },
            )

    return router
