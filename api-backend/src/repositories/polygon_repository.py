from __future__ import annotations

from typing import Protocol

from sqlalchemy.orm import Session

from src.db.models import ParkingSpot, Zone


class PolygonRepository(Protocol):
    def get_zone(self, parking_lot_id: str) -> dict | None: ...
    def replace_zone(self, parking_lot_id: str, calibration: dict, user_id: int) -> dict: ...


class SQLAlchemyPolygonRepository:
    def __init__(self, session: Session) -> None:
        self.session = session

    def get_zone(self, parking_lot_id: str) -> dict | None:
        zone = self.session.query(Zone).filter(Zone.code == parking_lot_id).one_or_none()
        if zone is None:
            return None
        spots = self.session.query(ParkingSpot).filter(
            ParkingSpot.zone_id == zone.id,
            ParkingSpot.is_active.is_(True),
        ).all()
        return {
            "parking_lot_id": parking_lot_id,
            "zone_id": zone.code,
            "camera_id": str(zone.camera_id) if zone.camera_id else "",
            "version": zone.calibration_version,
            "base_version": zone.calibration_version,
            "reference_width": zone.reference_width,
            "reference_height": zone.reference_height,
            "normalized": zone.normalized,
            "spots": [
                {
                    "spot_id": spot.polygon_key,
                    "slot_name": spot.slot_name,
                    "zone_id": zone.code,
                    "normalized": spot.normalized,
                    "vertices": spot.polygon,
                }
                for spot in spots
            ],
        }

    def replace_zone(self, parking_lot_id: str, calibration: dict, user_id: int) -> dict:
        zone = self.session.query(Zone).filter(Zone.code == parking_lot_id).with_for_update().one_or_none()
        if zone is None:
            raise ValueError("La zona no existe")
        if calibration["base_version"] != zone.calibration_version:
            raise ValueError(
                f"La versión base {calibration['base_version']} está desactualizada; "
                f"la versión actual es {zone.calibration_version}"
            )

        zone.camera_id = calibration["camera_id"]
        zone.reference_width = calibration["reference_width"]
        zone.reference_height = calibration["reference_height"]
        zone.normalized = calibration["normalized"]
        zone.calibration_version += 1

        existing = {
            spot.polygon_key: spot
            for spot in self.session.query(ParkingSpot).filter(ParkingSpot.zone_id == zone.id).all()
        }
        incoming_ids = {spot["spot_id"] for spot in calibration["spots"]}
        for spot_id, spot in existing.items():
            if spot_id not in incoming_ids:
                spot.is_active = False

        for incoming in calibration["spots"]:
            spot = existing.get(incoming["spot_id"])
            if spot is None:
                spot = ParkingSpot(
                    zone_id=zone.id,
                    polygon_key=incoming["spot_id"],
                    slot_name=incoming["slot_name"],
                    polygon=incoming["vertices"],
                    normalized=calibration["normalized"],
                )
                self.session.add(spot)
            else:
                spot.slot_name = incoming["slot_name"]
                spot.polygon = incoming["vertices"]
                spot.normalized = incoming.get("normalized", calibration["normalized"])
                spot.is_active = True

        self.session.commit()
        return self.get_zone(parking_lot_id)


class InMemoryPolygonRepository:
    def __init__(self) -> None:
        self._zones: dict[str, dict] = {}

    def get_zone(self, parking_lot_id: str) -> dict | None:
        zone = self._zones.get(parking_lot_id)
        return dict(zone) if zone is not None else None

    def replace_zone(self, parking_lot_id: str, calibration: dict, user_id: int) -> dict:
        actual = self._zones.get(parking_lot_id)
        if actual is not None and calibration["base_version"] != actual["version"]:
            raise ValueError(
                f"La versión base {calibration['base_version']} está desactualizada; "
                f"la versión actual es {actual['version']}"
            )
        version = 1 if actual is None else actual["version"] + 1
        zone = {
            "parking_lot_id": parking_lot_id,
            "zone_id": calibration["zone_id"],
            "camera_id": calibration["camera_id"],
            "version": version,
            "base_version": version,
            "reference_width": calibration["reference_width"],
            "reference_height": calibration["reference_height"],
            "normalized": calibration["normalized"],
            "spots": calibration["spots"],
        }
        self._zones[parking_lot_id] = zone
        return dict(zone)
