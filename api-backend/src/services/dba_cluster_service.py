""" Integración opcional con el clúster PostgreSQL de `/dba-lab` vía `DATABASE_URL` (Fase 3 ABD).

Opera exclusivamente con privilegios del rol `app_pf` (`SELECT`, `INSERT`, `UPDATE`)
a través de HAProxy (`localhost:5432`) sin interferir con el modo en memoria cuando
`DATABASE_URL` no está definida.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Dict, List, Optional
from zoneinfo import ZoneInfo

from sqlalchemy import Engine, text

from src.db.session import get_dba_engine
from src.models.entities import ParkingSlotRecord
from src.services.parking_state_service import ParkingStateService

ESTADOS_PERMITIDOS_INT_SW_01 = frozenset({"Libre", "Ocupado", "En maniobra"})
VEHICULOS_PERMITIDOS = frozenset({"car", "truck", "motorcycle", "bus"})
FUENTES_PERMITIDAS = frozenset({"cv", "manual", "simulador"})

# Subzonas visuales que `/client-app` renderiza en su croquis arquitectónico
_SUBZONAS_UI_POR_LOTE: Dict[str, tuple[str, ...]] = {
    "ITM-CAMPUS1-EST-NORTE": ("C1N-Z1", "C1N-Z2", "C1N-Z3", "C1N-Z4"),
    "ITM-CAMPUS1-EST-SUR": ("C1S-Z1", "C1S-Z2", "C1S-Z3"),
    "ITM-CAMPUS1-EST-EDIF-L": ("C1L-Z1", "C1L-Z2"),
    "ITM-CAMPUS2-EST-CENTRAL": ("C2C-Z1", "C2C-Z2", "C2C-Z3"),
}


class DbaSlotNotFoundError(LookupError):
    """El cajón solicitado no existe en `parkflow_prod`."""


class DbaInvalidStateError(ValueError):
    """El estado solicitado viola el contrato INT-SW-01 (`Libre`, `Ocupado`, `En maniobra`)."""


def _iso_utc(dt: datetime) -> str:
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def _franja_horaria_actual(momento: datetime) -> str:
    try:
        hora = momento.astimezone(ZoneInfo("America/Mexico_City")).hour
    except Exception:
        hora = momento.hour
    if 7 <= hora <= 13:
        return "Matutino"
    if 14 <= hora <= 20:
        return "Vespertino"
    return "Nocturno"


def _subzona_visual(parking_lot_id: str, indice_local: int, total_zona: int) -> Optional[str]:
    subzonas = _SUBZONAS_UI_POR_LOTE.get(parking_lot_id)
    if not subzonas or total_zona <= 0:
        return None
    bloque = max(1, (total_zona + len(subzonas) - 1) // len(subzonas))
    idx = min(len(subzonas) - 1, indice_local // bloque)
    return subzonas[idx]


class DbaClusterService:
    """Adaptador hacia `parkflow_prod` (HAProxy -> primario PostgreSQL activo)."""

    def __init__(
        self,
        state_service: ParkingStateService,
        engine: Optional[Engine] = None,
    ) -> None:
        self._state_service = state_service
        self._explicit_engine = engine
        self._frame_seq = 0

    def _resolve_engine(self) -> Optional[Engine]:
        if self._explicit_engine is not None:
            return self._explicit_engine
        return get_dba_engine()

    @property
    def enabled(self) -> bool:
        return self._resolve_engine() is not None

    def check_db_health(self) -> Dict[str, Any]:
        """Consulta el nodo conectado (`inet_server_addr`, `pg_is_in_recovery`) y libres por zona."""
        eng = self._resolve_engine()
        if eng is None:
            raise RuntimeError("La variable de entorno DATABASE_URL no está configurada.")

        sql_node = text(
            """
            SELECT
                COALESCE(host(inet_server_addr()), 'local-socket') AS db_node,
                inet_server_port() AS db_port,
                pg_is_in_recovery() AS in_recovery,
                current_user AS db_user,
                current_database() AS database_name,
                NOW() AS server_ts
            """
        )
        sql_zonas = text(
            """
            SELECT
                z.id,
                z.codigo,
                z.parking_lot_id,
                z.nombre,
                z.campus,
                z.capacidad_total,
                z.staff_only,
                COUNT(c.id) FILTER (WHERE c.estado = 'Libre') AS libres,
                COUNT(c.id) FILTER (WHERE c.estado = 'Ocupado') AS ocupados,
                COUNT(c.id) FILTER (WHERE c.estado = 'En maniobra') AS en_maniobra,
                COUNT(c.id) AS total_cajones
            FROM public.zonas z
            LEFT JOIN public.cajones c ON c.zona_id = z.id AND c.activo = TRUE
            WHERE z.activa = TRUE
            GROUP BY z.id, z.codigo, z.parking_lot_id, z.nombre, z.campus, z.capacidad_total, z.staff_only
            ORDER BY z.id
            """
        )

        with eng.connect() as conn:
            node_row = conn.execute(sql_node).mappings().one()
            zona_rows = conn.execute(sql_zonas).mappings().all()

        zonas_detalle = [
            {
                "zona_id": int(r["id"]),
                "codigo": r["codigo"],
                "parking_lot_id": r["parking_lot_id"],
                "nombre": r["nombre"],
                "campus": r["campus"],
                "staff_only": bool(r["staff_only"]),
                "free_spots": int(r["libres"]),
                "occupied_spots": int(r["ocupados"]),
                "maneuver_spots": int(r["en_maniobra"]),
                "total_spots": int(r["total_cajones"]),
            }
            for r in zona_rows
        ]
        libres_por_zona = {z["codigo"]: z["free_spots"] for z in zonas_detalle}

        return {
            "status": "ok",
            "db_node": node_row["db_node"],
            "db_port": int(node_row["db_port"]) if node_row["db_port"] is not None else 5432,
            "pg_is_in_recovery": bool(node_row["in_recovery"]),
            "role": "replica" if node_row["in_recovery"] else "primary",
            "db_user": node_row["db_user"],
            "database": node_row["database_name"],
            "timestamp": _iso_utc(node_row["server_ts"]),
            "total_free_spots": sum(libres_por_zona.values()),
            "free_spots_by_zone": libres_por_zona,
            "zones": zonas_detalle,
        }

    def fetch_zonas_y_cajones(self) -> List[Dict[str, Any]]:
        """Lee todas las zonas activas y sus cajones desde `parkflow_prod`."""
        eng = self._resolve_engine()
        if eng is None:
            raise RuntimeError("La variable de entorno DATABASE_URL no está configurada.")

        sql = text(
            """
            SELECT
                z.id AS zona_id,
                z.codigo AS zona_codigo,
                z.parking_lot_id,
                z.nombre AS zona_nombre,
                z.campus,
                z.capacidad_total,
                z.staff_only,
                z.camera_id::text AS camera_id,
                c.id AS cajon_id,
                c.codigo_cajon,
                c.polygon_id,
                c.estado,
                c.tipo_cajon,
                c.tipo_vehiculo,
                c.confianza,
                c.iou_ratio,
                c.ultimo_cambio
            FROM public.zonas z
            JOIN public.cajones c ON c.zona_id = z.id
            WHERE z.activa = TRUE AND c.activo = TRUE
            ORDER BY z.id, c.id
            """
        )

        with eng.connect() as conn:
            rows = conn.execute(sql).mappings().all()

        grouped: Dict[int, Dict[str, Any]] = {}
        for row in rows:
            zid = int(row["zona_id"])
            entry = grouped.get(zid)
            if entry is None:
                entry = {
                    "zona_id": zid,
                    "codigo": row["zona_codigo"],
                    "parking_lot_id": row["parking_lot_id"],
                    "nombre": row["zona_nombre"],
                    "campus": row["campus"],
                    "capacidad_total": int(row["capacidad_total"]),
                    "staff_only": bool(row["staff_only"]),
                    "camera_id": row["camera_id"] or "00000000-0000-0000-0000-000000000000",
                    "cajones": [],
                }
                grouped[zid] = entry
            entry["cajones"].append(
                {
                    "id": int(row["cajon_id"]),
                    "polygon_id": row["polygon_id"],
                    "slot_name": row["codigo_cajon"],
                    "state": row["estado"],
                    "tipo_cajon": row["tipo_cajon"],
                    "vehicle_type": row["tipo_vehiculo"],
                    "confidence": float(row["confianza"]),
                    "iou_ratio": float(row["iou_ratio"]),
                    "updated_at": _iso_utc(row["ultimo_cambio"]),
                    "_raw_updated_at": row["ultimo_cambio"],
                }
            )

        resultado: List[Dict[str, Any]] = []
        for entry in grouped.values():
            total = len(entry["cajones"])
            for idx, spot in enumerate(entry["cajones"]):
                spot["zone_id"] = _subzona_visual(entry["parking_lot_id"], idx, total)
            free_c = sum(1 for s in entry["cajones"] if s["state"] == "Libre")
            occ_c = sum(1 for s in entry["cajones"] if s["state"] == "Ocupado")
            man_c = sum(1 for s in entry["cajones"] if s["state"] == "En maniobra")
            entry["metrics"] = {
                "total_slots": total,
                "free": free_c,
                "occupied": occ_c,
                "in_maneuver": man_c,
                "occupancy_ratio": round(occ_c / total, 4) if total else 0.0,
                "high_occupancy_alert": (occ_c / total) >= 0.90 if total else False,
            }
            resultado.append(entry)
        return resultado

    def sync_into_state_service(
        self,
        zonas_preloaded: Optional[List[Dict[str, Any]]] = None,
    ) -> List[Dict[str, Any]]:
        """Hidrata `ParkingStateService` desde `parkflow_prod` y devuelve tramas WS iniciales."""
        if not self.enabled:
            return []

        zonas = zonas_preloaded if zonas_preloaded is not None else self.fetch_zonas_y_cajones()
        ws_frames: List[Dict[str, Any]] = []
        now_iso = _iso_utc(datetime.now(timezone.utc))

        for zona in zonas:
            lot_id = zona["parking_lot_id"]
            camera_id = zona["camera_id"]
            lot_map: Dict[str, ParkingSlotRecord] = {}
            ws_polygons: List[Dict[str, Any]] = []

            for spot in zona["cajones"]:
                raw_dt = spot.pop("_raw_updated_at", datetime.now(timezone.utc))
                if raw_dt.tzinfo is None:
                    raw_dt = raw_dt.replace(tzinfo=timezone.utc)
                lot_map[spot["polygon_id"]] = ParkingSlotRecord(
                    parking_lot_id=lot_id,
                    polygon_id=spot["polygon_id"],
                    slot_name=spot["slot_name"],
                    state=spot["state"],
                    confidence=spot["confidence"],
                    iou_ratio=spot["iou_ratio"],
                    vehicle_type=spot["vehicle_type"],
                    camera_id=camera_id,
                    frame_sequence=self._frame_seq,
                    updated_at=raw_dt,
                    zone_id=spot["zone_id"],
                )
                ws_polygons.append(
                    {
                        "polygon_id": spot["polygon_id"],
                        "slot_name": spot["slot_name"],
                        "state": spot["state"],
                        "confidence": spot["confidence"],
                        "iou_ratio": spot["iou_ratio"],
                        "vehicle_type": spot["vehicle_type"],
                        "zone_id": spot["zone_id"],
                    }
                )

            self._state_service._slots_by_lot[lot_id] = lot_map
            ws_frames.append(
                {
                    "event": "parking_state_updated",
                    "parking_lot_id": lot_id,
                    "camera_id": camera_id,
                    "timestamp": now_iso,
                    "frame_sequence": self._frame_seq,
                    "polygons": ws_polygons,
                    "metrics": self._state_service.get_lot_summary(lot_id),
                }
            )

        return ws_frames

    async def update_cajon_estado(
        self,
        cajon_ref: str,
        *,
        estado: str,
        confianza: Optional[float] = None,
        iou_ratio: Optional[float] = None,
        tipo_vehiculo: Optional[str] = None,
        fuente: str = "simulador",
    ) -> Dict[str, Any]:
        """Actualiza `public.cajones` e inserta en `public.historial_ocupacion` como `app_pf`."""
        if estado not in ESTADOS_PERMITIDOS_INT_SW_01:
            raise DbaInvalidStateError(
                f"Estado '{estado}' inválido. Valores permitidos (INT-SW-01): "
                "Libre, Ocupado, En maniobra."
            )

        eng = self._resolve_engine()
        if eng is None:
            raise RuntimeError("La variable de entorno DATABASE_URL no está configurada.")

        eff_conf = 0.95 if confianza is None else round(float(confianza), 3)
        if iou_ratio is None:
            if estado == "Libre":
                eff_iou = 0.03
            elif estado == "En maniobra":
                eff_iou = 0.35
            else:
                eff_iou = 0.82
        else:
            eff_iou = round(float(iou_ratio), 3)

        if not (0.0 <= eff_conf <= 1.0) or not (0.0 <= eff_iou <= 1.0):
            raise ValueError("confianza e iou_ratio deben encontrarse en el rango [0.0, 1.0].")

        if estado == "Libre":
            eff_vehiculo = None
        else:
            eff_vehiculo = tipo_vehiculo or "car"
            if eff_vehiculo not in VEHICULOS_PERMITIDOS:
                raise ValueError(f"tipo_vehiculo '{eff_vehiculo}' no soportado.")

        eff_fuente = fuente if fuente in FUENTES_PERMITIDAS else "simulador"

        is_numeric_id = cajon_ref.isdigit()
        lookup_sql = (
            text(
                """
                SELECT c.id, c.zona_id, c.polygon_id
                FROM public.cajones c
                WHERE c.id = :cid AND c.activo = TRUE
                FOR UPDATE
                """
            )
            if is_numeric_id
            else text(
                """
                SELECT c.id, c.zona_id, c.polygon_id
                FROM public.cajones c
                WHERE c.polygon_id = :poly AND c.activo = TRUE
                FOR UPDATE
                """
            )
        )

        update_sql = text(
            """
            UPDATE public.cajones
            SET estado = :estado,
                confianza = :confianza,
                iou_ratio = :iou_ratio,
                tipo_vehiculo = :tipo_vehiculo,
                ultimo_cambio = NOW()
            WHERE id = :cajon_id
            RETURNING
                id,
                zona_id,
                codigo_cajon,
                polygon_id,
                estado,
                confianza,
                iou_ratio,
                tipo_vehiculo,
                ultimo_cambio
            """
        )

        zona_stats_sql = text(
            """
            SELECT
                z.id,
                z.codigo,
                z.parking_lot_id,
                z.camera_id::text AS camera_id,
                z.capacidad_total,
                COUNT(c.id) FILTER (WHERE c.estado = 'Libre') AS libres,
                COUNT(c.id) FILTER (WHERE c.estado = 'Ocupado') AS ocupados,
                COUNT(c.id) FILTER (WHERE c.estado = 'En maniobra') AS en_maniobra,
                COUNT(c.id) AS total,
                (
                    SELECT COUNT(*)
                    FROM public.cajones c2
                    WHERE c2.zona_id = z.id AND c2.activo = TRUE AND c2.id < :cajon_id
                ) AS idx_local
            FROM public.zonas z
            JOIN public.cajones c ON c.zona_id = z.id AND c.activo = TRUE
            WHERE z.id = :zona_id
            GROUP BY z.id, z.codigo, z.parking_lot_id, z.camera_id, z.capacidad_total
            """
        )

        insert_hist_sql = text(
            """
            INSERT INTO public.historial_ocupacion (
                cajon_id,
                zona_id,
                estado,
                franja_horaria,
                porcentaje_zona,
                confianza,
                iou_ratio,
                tipo_vehiculo,
                fuente,
                registrado_en
            ) VALUES (
                :cajon_id,
                :zona_id,
                :estado,
                :franja_horaria,
                :porcentaje_zona,
                :confianza,
                :iou_ratio,
                :tipo_vehiculo,
                :fuente,
                NOW()
            )
            RETURNING id AS historial_id, registrado_en
            """
        )

        node_sql = text(
            """
            SELECT
                COALESCE(host(inet_server_addr()), 'local-socket') AS db_node,
                pg_is_in_recovery() AS in_recovery
            """
        )

        with eng.begin() as conn:
            params_lookup = {"cid": int(cajon_ref)} if is_numeric_id else {"poly": cajon_ref}
            found = conn.execute(lookup_sql, params_lookup).mappings().one_or_none()
            if found is None:
                raise DbaSlotNotFoundError(f"Cajón '{cajon_ref}' no encontrado en parkflow_prod.")

            updated = conn.execute(
                update_sql,
                {
                    "cajon_id": int(found["id"]),
                    "estado": estado,
                    "confianza": eff_conf,
                    "iou_ratio": eff_iou,
                    "tipo_vehiculo": eff_vehiculo,
                },
            ).mappings().one()

            zstats = conn.execute(
                zona_stats_sql,
                {"zona_id": int(updated["zona_id"]), "cajon_id": int(updated["id"])},
            ).mappings().one()

            total_z = max(1, int(zstats["total"]))
            pct_zona = round((int(zstats["ocupados"]) / total_z) * 100.0, 2)
            franja = _franja_horaria_actual(updated["ultimo_cambio"])

            hist = conn.execute(
                insert_hist_sql,
                {
                    "cajon_id": int(updated["id"]),
                    "zona_id": int(updated["zona_id"]),
                    "estado": estado,
                    "franja_horaria": franja,
                    "porcentaje_zona": pct_zona,
                    "confianza": eff_conf,
                    "iou_ratio": eff_iou,
                    "tipo_vehiculo": eff_vehiculo,
                    "fuente": eff_fuente,
                },
            ).mappings().one()

            node_info = conn.execute(node_sql).mappings().one()

        self._frame_seq += 1
        lot_id = zstats["parking_lot_id"]
        camera_id = zstats["camera_id"] or "00000000-0000-0000-0000-000000000000"
        ui_zone_id = _subzona_visual(lot_id, int(zstats["idx_local"]), int(zstats["total"]))
        committed_iso = _iso_utc(hist["registrado_en"])

        lot_map = self._state_service._slots_by_lot.setdefault(lot_id, {})
        lot_map[updated["polygon_id"]] = ParkingSlotRecord(
            parking_lot_id=lot_id,
            polygon_id=updated["polygon_id"],
            slot_name=updated["codigo_cajon"],
            state=updated["estado"],
            confidence=float(updated["confianza"]),
            iou_ratio=float(updated["iou_ratio"]),
            vehicle_type=updated["tipo_vehiculo"],
            camera_id=camera_id,
            frame_sequence=self._frame_seq,
            updated_at=updated["ultimo_cambio"],
            zone_id=ui_zone_id,
        )

        metrics = {
            "total_slots": int(zstats["total"]),
            "free": int(zstats["libres"]),
            "occupied": int(zstats["ocupados"]),
            "in_maneuver": int(zstats["en_maniobra"]),
            "occupancy_ratio": round(int(zstats["ocupados"]) / total_z, 4),
            "high_occupancy_alert": (int(zstats["ocupados"]) / total_z) >= 0.90,
        }

        poly_event = {
            "polygon_id": updated["polygon_id"],
            "slot_name": updated["codigo_cajon"],
            "state": updated["estado"],
            "confidence": float(updated["confianza"]),
            "iou_ratio": float(updated["iou_ratio"]),
            "vehicle_type": updated["tipo_vehiculo"],
            "zone_id": ui_zone_id,
        }

        await self._state_service._ws_gateway.broadcast_state_update(
            {
                "event": "parking_state_updated",
                "parking_lot_id": lot_id,
                "camera_id": camera_id,
                "timestamp": committed_iso,
                "frame_sequence": self._frame_seq,
                "polygons": [poly_event],
                "metrics": metrics,
            }
        )

        return {
            "status": "updated",
            "cajon_id": int(updated["id"]),
            "polygon_id": updated["polygon_id"],
            "slot_name": updated["codigo_cajon"],
            "zona_codigo": zstats["codigo"],
            "parking_lot_id": lot_id,
            "estado": updated["estado"],
            "confianza": float(updated["confianza"]),
            "iou_ratio": float(updated["iou_ratio"]),
            "tipo_vehiculo": updated["tipo_vehiculo"],
            "historial_id": int(hist["historial_id"]),
            "committed_at": committed_iso,
            "db_node": node_info["db_node"],
            "pg_is_in_recovery": bool(node_info["in_recovery"]),
            "metrics": metrics,
        }
