from src.engine import PolygonInferenceEngine
from src.polygon_mapper.polygon_loader import load_polygon_calibration


def test_engine_recarga_geometria_y_reconstruye_fsm() -> None:
    calibration = load_polygon_calibration({
        "parking_lot_id": "ITM-CAMPUS1-EST-NORTE",
        "zone_id": "C1N-Z1",
        "camera_id": "e6f4776b-3122-4a0b-857e-3c22db92dcb1",
        "reference_width": 1280,
        "reference_height": 720,
        "normalized": True,
        "version": 1,
        "spots": [
            {
                "spot_id": "old",
                "slot_name": "A-01",
                "vertices": [[0.1, 0.1], [0.2, 0.1], [0.2, 0.2], [0.1, 0.2]],
                "normalized": True,
            }
        ],
    })
    engine = PolygonInferenceEngine(calibration)

    changed = engine.reload_calibration({
        "parking_lot_id": "ITM-CAMPUS1-EST-NORTE",
        "zone_id": "C1N-Z1",
        "camera_id": "e6f4776b-3122-4a0b-857e-3c22db92dcb1",
        "reference_width": 1280,
        "reference_height": 720,
        "normalized": True,
        "version": 2,
        "spots": [
            {
                "spot_id": "new",
                "slot_name": "B-01",
                "vertices": [[0.3, 0.3], [0.4, 0.3], [0.4, 0.4], [0.3, 0.4]],
                "normalized": True,
            }
        ],
    })

    assert changed is True
    assert engine.calibration_version == 2
    assert set(engine._fsms) == {"new"}
    assert engine.calibration.spots[0].spot_id == "new"
    assert engine.reload_calibration({
        "parking_lot_id": "ITM-CAMPUS1-EST-NORTE",
        "zone_id": "C1N-Z1",
        "camera_id": "e6f4776b-3122-4a0b-857e-3c22db92dcb1",
        "reference_width": 1280,
        "reference_height": 720,
        "normalized": True,
        "version": 2,
        "spots": [],
    }) is False
