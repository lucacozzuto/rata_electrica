"""Clasificación horaria oficial 2.0TD (P1 Punta, P2 Llano, P3 Valle) en España.

Según la Circular 3/2020 de la CNMC:
- Sábados, domingos y festivos nacionales no sustituibles de fecha fija + Viernes Santo:
  las 24 horas son P3 (Valle).
- Días laborables (lunes a viernes no festivos):
  - P3 (Valle): 00:00-08:00 (horas 0..7)
  - P2 (Llano): 08:00-10:00 (horas 8..9), 14:00-18:00 (horas 14..17), 22:00-24:00 (horas 22..23)
  - P1 (Punta): 10:00-14:00 (horas 10..13), 18:00-22:00 (horas 18..21)
"""

from __future__ import annotations

from datetime import date, timedelta
from functools import lru_cache

from rata_electrica.modelos import PeriodoEnergia

# Festivos nacionales de fecha fija en España con consideración de P3 Valle (24h).
# Incluye los 8 festivos nacionales no sustituibles de fecha fija; Reyes (6 enero)
# suele ser festivo común en toda España aunque formalmente sustituible.
_FESTIVOS_FIJOS_ESPANA: tuple[tuple[int, int], ...] = (
    (1, 1),  # Año Nuevo
    (1, 6),  # Epifanía del Señor (Reyes)
    (5, 1),  # Fiesta del Trabajo
    (8, 15),  # Asunción de la Virgen
    (10, 12),  # Fiesta Nacional de España
    (11, 1),  # Todos los Santos
    (12, 6),  # Día de la Constitución Española
    (12, 8),  # Inmaculada Concepción
    (12, 25),  # Natividad del Señor
)


def _domingo_pascua(anio: int) -> date:
    """Calcula la fecha del Domingo de Pascua (algoritmo gregoriano de Butcher/Meeus)."""
    a = anio % 19
    b = anio // 100
    c = anio % 100
    d = b // 4
    e = b % 4
    f = (b + 8) // 25
    g = (b - f + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i = c // 4
    k = c % 4
    l_val = (32 + 2 * e + 2 * i - h - k) % 7
    m = (a + 11 * h + 22 * l_val) // 451
    mes = (h + l_val - 7 * m + 114) // 31
    dia = ((h + l_val - 7 * m + 114) % 31) + 1
    return date(anio, mes, dia)


@lru_cache(maxsize=32)
def festivos_nacionales_2td(anio: int) -> frozenset[date]:
    """Devuelve el conjunto de festivos nacionales considerados Valle (P3) en 2.0TD."""
    festivos = {date(anio, mes, dia) for mes, dia in _FESTIVOS_FIJOS_ESPANA}
    viernes_santo = _domingo_pascua(anio) - timedelta(days=2)
    festivos.add(viernes_santo)
    return frozenset(festivos)


def es_dia_valle(fecha: date) -> bool:
    """Devuelve True si la fecha es fin de semana o festivo nacional 2.0TD."""
    if fecha.weekday() >= 5:  # 5 = sábado, 6 = domingo
        return True
    return fecha in festivos_nacionales_2td(fecha.year)


def periodo_energia_2td(fecha: date, hora: int) -> PeriodoEnergia:
    """Devuelve el periodo 2.0TD (P1, P2 o P3) para una fecha y hora (0..23)."""
    if not 0 <= hora <= 23:
        raise ValueError(f"La hora debe estar entre 0 y 23, recibido: {hora}")

    if es_dia_valle(fecha):
        return PeriodoEnergia.P3

    if hora < 8:
        return PeriodoEnergia.P3
    if (10 <= hora < 14) or (18 <= hora < 22):
        return PeriodoEnergia.P1
    return PeriodoEnergia.P2


def periodo_potencia_2td(fecha: date, hora: int) -> str:
    """Devuelve el periodo de potencia 2.0TD: P1 (punta/llano) o P2 (valle)."""
    if es_dia_valle(fecha) or hora < 8:
        return "P2"
    return "P1"
