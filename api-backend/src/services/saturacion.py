"""Regla única de saturación del estacionamiento (RF-04 / PF-28).

La calcula solo el backend y viaja en las métricas como `saturation_level`, para que la
app móvil y los paneles LED muestren exactamente lo mismo.
"""

from __future__ import annotations

UMBRAL_CASI_LLENO = 0.90
UMBRAL_LLENO = 1.0

NIVEL_NORMAL = "normal"
NIVEL_CASI_LLENO = "casi_lleno"  # "ESTACIONAMIENTO CASI LLENO"
NIVEL_LLENO = "lleno"  # "ESTACIONAMIENTO LLENO"


def nivel_saturacion(occupancy_ratio: float, total_slots: int) -> str:
    """`normal` (< 90 % o sin cajones), `casi_lleno` (90 % a < 100 %) o `lleno` (≥ 100 %)."""
    if total_slots <= 0:
        return NIVEL_NORMAL
    if occupancy_ratio >= UMBRAL_LLENO:
        return NIVEL_LLENO
    if occupancy_ratio >= UMBRAL_CASI_LLENO:
        return NIVEL_CASI_LLENO
    return NIVEL_NORMAL
