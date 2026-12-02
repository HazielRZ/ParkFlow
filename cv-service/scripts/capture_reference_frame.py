from __future__ import annotations

import argparse
from pathlib import Path

import cv2


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("rtsp_url")
    parser.add_argument("--parking-lot-id", default="ITM-CAMPUS1-EST-NORTE")
    parser.add_argument("--output", type=Path, default=None)
    parser.add_argument("--timeout", type=int, default=5000)
    args = parser.parse_args()

    output = args.output or Path("/reference") / f"{args.parking_lot_id}.jpg"
    output.parent.mkdir(parents=True, exist_ok=True)
    capture = cv2.VideoCapture(args.rtsp_url, cv2.CAP_FFMPEG)
    capture.set(cv2.CAP_PROP_BUFFERSIZE, 1)
    if not capture.isOpened():
        raise RuntimeError("No se pudo abrir el stream RTSP")

    ok, frame = capture.read()
    capture.release()
    if not ok or frame is None:
        raise RuntimeError("No se pudo capturar un frame")
    if not cv2.imwrite(str(output), frame):
        raise RuntimeError(f"No se pudo guardar el frame en {output}")
    print(output.resolve())


if __name__ == "__main__":
    main()
