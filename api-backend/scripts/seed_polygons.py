from __future__ import annotations

import json
import os
from pathlib import Path
from uuid import UUID

from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from src.db.models import Campus, ParkingSpot, Zone


PARKING_LOT_ID = "ITM-CAMPUS1-EST-NORTE"
CONFIG_PATH = Path(os.getenv(
    "PARKFLOW_POLYGONS_PATH",
    "/contracts/cv-service/config/polygons_itm_campus1.json",
))


def normalize_config(config: dict) -> dict:
    width = int(config["reference_width"])
    height = int(config["reference_height"])
    normalized = True
    spots = []
    for spot in config["spots"]:
        vertices = [
            [float(x) / width, float(y) / height]
            for x, y in spot["vertices"]
        ]
        spots.append({
            "spot_id": spot["spot_id"],
            "slot_name": spot["slot_name"],
            "zone_id": spot.get("zone_id"),
            "normalized": True,
            "vertices": vertices,
        })
    return {
        "parking_lot_id": config["parking_lot_id"],
        "zone_id": config.get("zone_id"),
        "camera_id": config["camera_id"],
        "reference_width": width,
        "reference_height": height,
        "normalized": normalized,
        "spots": spots,
    }


def main() -> None:
    database_url = os.environ["PARKFLOW_DATABASE_URL"]
    engine = create_engine(database_url)
    with CONFIG_PATH.open("r", encoding="utf-8") as handle:
        config = normalize_config(json.load(handle))
    UUID(config["camera_id"])

    with Session(engine) as session:
        zone = session.scalar(select(Zone).where(Zone.code == PARKING_LOT_ID))
        if zone is None:
            campus = session.scalar(select(Campus).where(Campus.code == "ITM-CAMPUS1"))
            if campus is None:
                raise RuntimeError("Ejecute primero la migración y el seed de campus")
            zone = Zone(
                campus_id=campus.id,
                code=PARKING_LOT_ID,
                name="Estacionamiento Norte",
                camera_id=config["camera_id"],
            )
            session.add(zone)
            session.flush()

        zone.reference_width = config["reference_width"]
        zone.reference_height = config["reference_height"]
        zone.normalized = True

        existing = {
            spot.polygon_key: spot
            for spot in session.scalars(
                select(ParkingSpot).where(ParkingSpot.zone_id == zone.id)
            )
        }
        incoming_ids = set()
        for spot_data in config["spots"]:
            spot_id = spot_data["spot_id"]
            incoming_ids.add(spot_id)
            spot = existing.get(spot_id)
            if spot is None:
                session.add(ParkingSpot(
                    zone_id=zone.id,
                    polygon_key=spot_id,
                    slot_name=spot_data["slot_name"],
                    polygon=spot_data["vertices"],
                    normalized=True,
                ))
            else:
                spot.slot_name = spot_data["slot_name"]
                spot.polygon = spot_data["vertices"]
                spot.normalized = True
                spot.is_active = True

        for spot_id, spot in existing.items():
            if spot_id not in incoming_ids:
                spot.is_active = False
        session.commit()


if __name__ == "__main__":
    main()
