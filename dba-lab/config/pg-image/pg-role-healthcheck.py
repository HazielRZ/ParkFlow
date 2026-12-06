#!/usr/bin/env python3
"""Micro-agente HTTP para inspección de rol de PostgreSQL (HAProxy check)."""

from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import os
import subprocess


PG_USER = os.environ.get("POSTGRES_USER", "postgres")
LISTEN_PORT = int(os.environ.get("PG_ROLE_CHECK_PORT", "8008"))


def query_recovery_state() -> str | None:
    """Devuelve 'f' (primario), 't' (réplica) o None si PostgreSQL no responde."""
    try:
        result = subprocess.run(
            [
                "psql",
                "-U",
                PG_USER,
                "-d",
                "postgres",
                "-h",
                "/var/run/postgresql",
                "-Atqc",
                "SELECT pg_is_in_recovery();",
            ],
            capture_output=True,
            text=True,
            timeout=2,
            check=False,
        )
        if result.returncode != 0:
            return None
        state = result.stdout.strip()
        if state in ("f", "t"):
            return state
        return None
    except Exception:
        return None


class RoleHealthHandler(BaseHTTPRequestHandler):
    def _send(self, code: int, body: str) -> None:
        payload = (body + "\n").encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "text/plain; charset=utf-8")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def do_GET(self) -> None:
        state = query_recovery_state()
        if state is None:
            self._send(503, "unavailable")
            return

        if self.path == "/primary":
            if state == "f":
                self._send(200, "primary")
            else:
                self._send(503, "standby")
        elif self.path == "/replica":
            if state == "t":
                self._send(200, "replica")
            else:
                self._send(503, "primary")
        elif self.path == "/health":
            self._send(200, "primary" if state == "f" else "replica")
        else:
            self._send(404, "not_found")

    def log_message(self, format: str, *args: object) -> None:
        # Silenciar logs HTTP frecuentes de HAProxy para mantener limpios los logs de Postgres.
        return


class ReusableHTTPServer(ThreadingHTTPServer):
    allow_reuse_address = True


if __name__ == "__main__":
    server = ReusableHTTPServer(("0.0.0.0", LISTEN_PORT), RoleHealthHandler)
    server.serve_forever()
