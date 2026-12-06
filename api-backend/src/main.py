"""Punto de entrada principal de `/api-backend` (FastAPI)."""

from __future__ import annotations

from pathlib import Path
from typing import Optional

from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles

from src.api.access_routes import build_access_router
from src.api.aforo_routes import build_aforo_router
from src.api.auth_routes import build_auth_router
from src.api.calibration_routes import build_calibration_router
from src.api.dba_routes import build_dba_router
from src.api.inference_routes import build_inference_router
from src.api.analytics_routes import build_analytics_router
from src.services.analytics_service import AnalyticsService
from src.models.campus import campus_configurados
from src.services.aforo_service import AforoService
from src.services.audit_service import auditoria_service
from src.services.calibracion_service import CalibracionService
from src.services.cv_control_client import CvControlClient
from src.services.dba_cluster_service import DbaClusterService
from src.services.parking_state_service import ParkingStateService
from src.validators.schema_validator import InferenceSchemaValidator
from src.websocket.gateway import ConnectionManager


def create_app(
    schema_path: Optional[Path] = None,
    cv_control_client: Optional[CvControlClient] = None,
    dba_service: Optional[DbaClusterService] = None,
) -> FastAPI:
    """Inicializa la aplicación FastAPI con validación de contratos INT-SW-01."""
    app = FastAPI(
        title="ParkFlow CV to Backend Ingestion API",
        version="1.0.0",
        description=(
            "Orquestador de negocio, validación de estados de estacionamiento, "
            "autenticación institucional con RBAC y difusión de aforo en tiempo real "
            "(RNF-05 / INT-SW-01 / RNF-02 / INT-COM-01 / RNF-01)."
        ),
        license_info={
            "name": "PolyForm Noncommercial License 1.0.0",
            "url": "https://polyformproject.org/licenses/noncommercial/1.0.0/",
        },
    )

    reference_directory = Path("/reference")
    if reference_directory.is_dir():
        app.mount(
            "/reference",
            StaticFiles(directory=str(reference_directory)),
            name="reference-frames",
        )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    validator = InferenceSchemaValidator(schema_path=schema_path)
    campus = campus_configurados()
    ws_gateway = ConnectionManager(campus_conocidos=campus)
    state_service = ParkingStateService(ws_gateway=ws_gateway, auditoria=auditoria_service)
    calibracion_service = CalibracionService()
    aforo_service = AforoService(state_service=state_service, campus_conocidos=campus)
    analytics_service = AnalyticsService(state_service=state_service)
    dba_service = dba_service or DbaClusterService(state_service=state_service)
    # Expuestos para inspección en pruebas de integración.
    app.state.parking_state_service = state_service
    app.state.calibracion_service = calibracion_service
    app.state.connection_manager = ws_gateway
    app.state.dba_cluster_service = dba_service

    app.include_router(
        build_inference_router(validator=validator, state_service=state_service)
    )
    app.include_router(build_auth_router())
    app.include_router(
        build_calibration_router(
            state_service=state_service,
            calibracion_service=calibracion_service,
            cv_control=cv_control_client or CvControlClient.from_env(),
        )
    )
    app.include_router(build_access_router(state_service=state_service))
    app.include_router(
        build_aforo_router(
            aforo_service=aforo_service,
            manager=ws_gateway,
            dba_service=dba_service,
        )
    )
    app.include_router(build_analytics_router(analytics_service=analytics_service))
    app.include_router(build_dba_router(dba_service=dba_service))

    @app.get("/health", tags=["System"])
    async def health_check() -> dict[str, str]:
        return {"status": "ok", "service": "api-backend"}

    @app.websocket("/ws/parking-states")
    async def parking_states_ws(websocket: WebSocket) -> None:
        await ws_gateway.connect(websocket)
        if dba_service.enabled:
            try:
                for initial_frame in dba_service.sync_into_state_service():
                    await websocket.send_json(initial_frame)
            except Exception:
                pass
        try:
            while True:
                await websocket.receive_text()
        except WebSocketDisconnect:
            ws_gateway.disconnect(websocket)

    return app


app = create_app()
