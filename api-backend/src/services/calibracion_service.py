"""Persistencia de umbrales de calibración por cajón (PF-16)."""

from __future__ import annotations

from datetime import datetime, timezone
import json
import os
from pathlib import Path
from typing import Dict, Optional, Tuple
from uuid import UUID

from src.models.entities import CalibracionCajonRecord, CalibracionZonaRecord

__all__ = ["CalibracionService"]


class CalibracionService:
    """Guarda la última calibración de cada cajón. Mock en memoria; sustituir por una tabla en PostgreSQL."""

    def __init__(self, source: Optional[str | Path] = None) -> None:
        self._por_cajon: Dict[Tuple[str, str], CalibracionCajonRecord] = {}
        self._por_zona: Dict[str, CalibracionZonaRecord] = {}
        self._cargar_configuracion_inicial(source)

    def _cargar_configuracion_inicial(self, source: Optional[str | Path]) -> None:
        path_value = (
            source
            or os.getenv("PARKFLOW_POLYGONS_PATH")
            or "/contracts/cv-service/config/polygons_itm_campus1.json"
        )
        path = Path(path_value)
        if not path.is_file():
            return
        try:
            with path.open("r", encoding="utf-8") as handle:
                payload = json.load(handle)
            width = int(payload["reference_width"])
            height = int(payload["reference_height"])
            normalized = bool(payload.get("normalized", False))
            spots = []
            for spot in payload["spots"]:
                vertices = [
                    [float(x), float(y)]
                    for x, y in spot["vertices"]
                ]
                if not normalized:
                    vertices = [
                        [
                            float(x) / float(width),
                            float(y) / float(height),
                        ]
                        for x, y in vertices
                    ]
                spots.append({
                    "spot_id": spot["spot_id"],
                    "slot_name": spot["slot_name"],
                    "zone_id": spot.get("zone_id"),
                    "normalized": True,
                    "vertices": vertices,
                })
            now = datetime.now(timezone.utc)
            parking_lot_id = payload["parking_lot_id"]
            self._por_zona[parking_lot_id] = CalibracionZonaRecord(
                parking_lot_id=parking_lot_id,
                zone_id=payload.get("zone_id", "C1N-Z1"),
                camera_id=str(payload["camera_id"]),
                version=1,
                base_version=1,
                reference_width=width,
                reference_height=height,
                normalized=True,
                spots=spots,
                actualizado_por=0,
                actualizado_en=now,
            )
        except (KeyError, TypeError, ValueError, json.JSONDecodeError):
            return

    def guardar(
        self,
        parking_lot_id: str,
        polygon_id: str,
        umbral_iou_libre: float,
        umbral_iou_ocupado: float,
        actualizado_por: int,
    ) -> CalibracionCajonRecord:
        registro = CalibracionCajonRecord(
            parking_lot_id=parking_lot_id,
            polygon_id=polygon_id,
            umbral_iou_libre=umbral_iou_libre,
            umbral_iou_ocupado=umbral_iou_ocupado,
            actualizado_por=actualizado_por,
            actualizado_en=datetime.now(timezone.utc),
        )
        self._por_cajon[(parking_lot_id, polygon_id)] = registro
        return registro

    def obtener(self, parking_lot_id: str, polygon_id: str) -> Optional[CalibracionCajonRecord]:
        return self._por_cajon.get((parking_lot_id, polygon_id))

    def obtener_zona(self, parking_lot_id: str) -> Optional[CalibracionZonaRecord]:
        return self._por_zona.get(parking_lot_id)

    def guardar_zona(
        self,
        parking_lot_id: str,
        datos: dict,
        actualizado_por: int,
    ) -> CalibracionZonaRecord:
        actual = self._por_zona.get(parking_lot_id)
        base_version = datos["base_version"]
        if actual is not None and base_version != actual.version:
            raise ValueError(
                f"La versión base {base_version} está desactualizada; "
                f"la versión actual es {actual.version}"
            )

        UUID(datos["camera_id"])
        version = 1 if actual is None else actual.version + 1
        spot_ids = [spot["spot_id"] for spot in datos["spots"]]
        if len(set(spot_ids)) != len(spot_ids):
            raise ValueError("No se permiten spot_id duplicados")

        registro = CalibracionZonaRecord(
            parking_lot_id=parking_lot_id,
            zone_id=datos["zone_id"],
            camera_id=datos["camera_id"],
            version=version,
            base_version=base_version,
            reference_width=datos["reference_width"],
            reference_height=datos["reference_height"],
            normalized=datos["normalized"],
            spots=[dict(spot) for spot in datos["spots"]],
            actualizado_por=actualizado_por,
            actualizado_en=datetime.now(timezone.utc),
        )
        self._por_zona[parking_lot_id] = registro
        return registro
