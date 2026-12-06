#!/usr/bin/env python3
"""Simulador de tráfico continuo hacia ParkFlow (/api-backend -> HAProxy -> PostgreSQL).

Envía actualizaciones periódicas de ocupación cada 3 segundos (configurable) sobre los
240 cajones de `parkflow_prod` y registra cada intento/confirmación en un archivo CSV
para medir RTO (tiempo de interrupción hasta reconexión al nuevo primario) y RPO
(cotejo exacto de `historial_id` confirmados antes de un incidente o corte PITR).

No requiere paquetes externos: utiliza únicamente la biblioteca estándar de Python 3.
"""

from __future__ import annotations

import argparse
import csv
from datetime import datetime, timezone
import json
from pathlib import Path
import signal
import sys
import time
from typing import Any, Optional
import urllib.error
import urllib.request

SECUENCIA_ESTADOS = ("En maniobra", "Ocupado", "En maniobra", "Libre")
VEHICULOS_CICLO = ("car", "car", "truck", "motorcycle", "car", "bus")


def iso_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def build_payload(seq: int, cajon_id: int) -> dict[str, Any]:
    estado = SECUENCIA_ESTADOS[(seq + cajon_id) % len(SECUENCIA_ESTADOS)]
    if estado == "Libre":
        iou = round(0.02 + ((seq % 5) * 0.01), 3)
        vehiculo = None
    elif estado == "En maniobra":
        iou = round(0.28 + ((seq % 4) * 0.04), 3)
        vehiculo = VEHICULOS_CICLO[seq % len(VEHICULOS_CICLO)]
    else:
        iou = round(0.76 + ((seq % 5) * 0.03), 3)
        vehiculo = VEHICULOS_CICLO[seq % len(VEHICULOS_CICLO)]

    return {
        "estado": estado,
        "confianza": round(0.91 + ((seq % 8) * 0.01), 3),
        "iou_ratio": iou,
        "tipo_vehiculo": vehiculo,
        "fuente": "simulador",
    }


def parse_args() -> argparse.Namespace:
    script_dir = Path(__file__).resolve().parent
    default_evidencias = script_dir.parent / "evidencias"
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")

    parser = argparse.ArgumentParser(
        description="Simulador de tráfico ParkFlow ABD (medición de RTO y RPO en CSV)."
    )
    parser.add_argument(
        "--base-url",
        default="http://127.0.0.1:8000",
        help="URL base de /api-backend (default: http://127.0.0.1:8000)",
    )
    parser.add_argument(
        "--interval",
        type=float,
        default=3.0,
        help="Segundos entre actualizaciones (default: 3.0)",
    )
    parser.add_argument(
        "--max-events",
        type=int,
        default=0,
        help="Total de eventos a emitir (0 = continuo hasta Ctrl+C)",
    )
    parser.add_argument(
        "--timeout",
        type=float,
        default=2.5,
        help="Timeout HTTP por petición en segundos (default: 2.5)",
    )
    parser.add_argument(
        "--csv",
        type=Path,
        default=default_evidencias / f"traffic_rto_rpo_{stamp}.csv",
        help="Ruta del archivo CSV de salida",
    )
    return parser.parse_args()


def check_initial_health(base_url: str, timeout: float) -> None:
    url = f"{base_url.rstrip('/')}/api/health/db"
    req = urllib.request.Request(url, method="GET")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            print(
                f"[{iso_now()}] Health DB OK -> nodo={data.get('db_node')} "
                f"rol={data.get('role')} usuario={data.get('db_user')} "
                f"libres_totales={data.get('total_free_spots')}"
            )
    except Exception as exc:
        print(
            f"[{iso_now()}] AVISO: /api/health/db no respondió al inicio ({exc}). "
            "El simulador continuará intentando y registrando fallos."
        )


def main() -> int:
    args = parse_args()
    args.csv.parent.mkdir(parents=True, exist_ok=True)
    base_url = args.base_url.rstrip("/")

    stop_requested = False

    def _handle_stop(signum: int, _frame: Any) -> None:
        nonlocal stop_requested
        stop_requested = True
        print(f"\n[{iso_now()}] Señal {signum} recibida; cerrando simulador de forma limpia...")

    signal.signal(signal.SIGINT, _handle_stop)
    signal.signal(signal.SIGTERM, _handle_stop)

    print("========================================================================")
    print(" ParkFlow ABD — Simulador de Tráfico y Medición RTO / RPO")
    print(f" Destino API : {base_url}")
    print(f" Intervalo   : {args.interval:.2f} s")
    print(f" Archivo CSV : {args.csv}")
    print("========================================================================")

    check_initial_health(base_url, args.timeout)

    fieldnames = [
        "seq",
        "client_sent_iso",
        "client_ack_iso",
        "latency_ms",
        "http_status",
        "confirmed",
        "historial_id",
        "cajon_id",
        "polygon_id",
        "zona_codigo",
        "estado",
        "db_node",
        "server_committed_at",
        "rto_window_s",
        "error",
    ]

    seq = 0
    confirmed_count = 0
    failed_count = 0
    last_confirmed_hist_id: Optional[int] = None
    first_confirmed_hist_id: Optional[int] = None
    last_db_node: Optional[str] = None

    outage_start_mono: Optional[float] = None
    outage_start_iso: Optional[str] = None
    pre_outage_hist_id: Optional[int] = None
    measured_rtos: list[float] = []

    with args.csv.open("w", newline="", encoding="utf-8") as csv_fh:
        writer = csv.DictWriter(csv_fh, fieldnames=fieldnames)
        writer.writeheader()
        csv_fh.flush()

        while not stop_requested:
            seq += 1
            cajon_id = ((seq - 1) % 240) + 1
            payload = build_payload(seq, cajon_id)
            body_bytes = json.dumps(payload).encode("utf-8")
            url = f"{base_url}/api/cajones/{cajon_id}/estado"

            sent_iso = iso_now()
            t0 = time.monotonic()

            http_status = 0
            confirmed = 0
            hist_id: Optional[int] = None
            polygon_id = ""
            zona_codigo = ""
            db_node = ""
            committed_at = ""
            rto_window_str = ""
            err_msg = ""

            req = urllib.request.Request(
                url,
                data=body_bytes,
                headers={"Content-Type": "application/json"},
                method="POST",
            )

            try:
                with urllib.request.urlopen(req, timeout=args.timeout) as resp:
                    http_status = resp.status
                    resp_data = json.loads(resp.read().decode("utf-8"))
                    if http_status == 200 and "historial_id" in resp_data:
                        confirmed = 1
                        hist_id = int(resp_data["historial_id"])
                        polygon_id = str(resp_data.get("polygon_id", ""))
                        zona_codigo = str(resp_data.get("zona_codigo", ""))
                        db_node = str(resp_data.get("db_node", ""))
                        committed_at = str(resp_data.get("committed_at", ""))
            except urllib.error.HTTPError as exc:
                http_status = exc.code
                try:
                    err_body = exc.read().decode("utf-8", errors="replace")
                    err_msg = f"HTTP {exc.code}: {err_body[:140]}"
                except Exception:
                    err_msg = f"HTTP {exc.code}"
            except Exception as exc:
                err_msg = f"{exc.__class__.__name__}: {exc}"

            t1 = time.monotonic()
            ack_iso = iso_now()
            latency_ms = round((t1 - t0) * 1000.0, 2)

            if confirmed == 1 and hist_id is not None:
                confirmed_count += 1
                if first_confirmed_hist_id is None:
                    first_confirmed_hist_id = hist_id

                if outage_start_mono is not None:
                    rto_s = round(t1 - outage_start_mono, 3)
                    rto_window_str = f"{rto_s:.3f}"
                    measured_rtos.append(rto_s)
                    print(
                        f"[{ack_iso}] *** RECUPERACION CONFIRMADA *** "
                        f"RTO={rto_s:.3f}s (inicio={outage_start_iso}) | "
                        f"nodo={db_node} | ultimo_id_pre_fallo={pre_outage_hist_id} -> "
                        f"primer_id_post_fallo={hist_id}"
                    )
                    outage_start_mono = None
                    outage_start_iso = None

                if last_db_node is not None and db_node and db_node != last_db_node:
                    print(
                        f"[{ack_iso}] [CAMBIO DE NODO PRIMARIO] "
                        f"{last_db_node} -> {db_node} (historial_id={hist_id})"
                    )

                last_confirmed_hist_id = hist_id
                if db_node:
                    last_db_node = db_node

                print(
                    f"[{ack_iso}] #{seq:04d} OK | cajon={cajon_id:03d} ({zona_codigo}) "
                    f"-> {payload['estado']:<11} | hist_id={hist_id} | "
                    f"nodo={db_node} | {latency_ms:.1f} ms"
                )
            else:
                failed_count += 1
                if outage_start_mono is None:
                    outage_start_mono = t0
                    outage_start_iso = sent_iso
                    pre_outage_hist_id = last_confirmed_hist_id
                    print(
                        f"[{ack_iso}] !!! INCIDENTE DETECTADO !!! "
                        f"ultimo_historial_id_confirmado={last_confirmed_hist_id} | "
                        f"causa={err_msg}"
                    )
                else:
                    print(
                        f"[{ack_iso}] #{seq:04d} FALLO ({latency_ms:.1f} ms) | {err_msg}"
                    )

            writer.writerow(
                {
                    "seq": seq,
                    "client_sent_iso": sent_iso,
                    "client_ack_iso": ack_iso,
                    "latency_ms": latency_ms,
                    "http_status": http_status,
                    "confirmed": confirmed,
                    "historial_id": hist_id if hist_id is not None else "",
                    "cajon_id": cajon_id,
                    "polygon_id": polygon_id,
                    "zona_codigo": zona_codigo,
                    "estado": payload["estado"],
                    "db_node": db_node,
                    "server_committed_at": committed_at,
                    "rto_window_s": rto_window_str,
                    "error": err_msg,
                }
            )
            csv_fh.flush()

            if args.max_events > 0 and seq >= args.max_events:
                break

            elapsed = time.monotonic() - t0
            sleep_for = max(0.0, args.interval - elapsed)
            # Espera fraccionada para responder rápido a Ctrl+C
            end_sleep = time.monotonic() + sleep_for
            while not stop_requested and time.monotonic() < end_sleep:
                time.sleep(min(0.2, max(0.0, end_sleep - time.monotonic())))

    print("\n========================================================================")
    print(" Resumen de Ejecución — simulate_traffic.py")
    print(f" Eventos emitidos               : {seq}")
    print(f" Escrituras confirmadas (RPO)   : {confirmed_count}")
    print(f" Peticiones fallidas            : {failed_count}")
    print(f" Rango historial_id confirmado  : {first_confirmed_hist_id} .. {last_confirmed_hist_id}")
    print(f" Último nodo PostgreSQL activo  : {last_db_node}")
    if measured_rtos:
        print(f" Ventanas RTO medidas (s)       : {', '.join(f'{v:.3f}' for v in measured_rtos)}")
    elif outage_start_mono is not None:
        print(f" Incidente aún abierto desde    : {outage_start_iso}")
    print(f" Evidencia CSV guardada en      : {args.csv}")
    print("========================================================================")
    return 0


if __name__ == "__main__":
    sys.exit(main())
