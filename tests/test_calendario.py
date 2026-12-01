"""Pruebas del calendario oficial español 2.0TD (P1 Punta, P2 Llano, P3 Valle)."""

from datetime import date

import pytest

from rata_electrica.calendario import (
    es_dia_valle,
    festivos_nacionales_2td,
    periodo_energia_2td,
    periodo_potencia_2td,
)
from rata_electrica.modelos import PeriodoEnergia


def test_festivos_nacionales_incluyen_fijos_y_viernes_santo() -> None:
    festivos_2026 = festivos_nacionales_2td(2026)
    assert date(2026, 1, 1) in festivos_2026
    assert date(2026, 12, 25) in festivos_2026
    assert date(2026, 4, 3) in festivos_2026  # Viernes Santo 2026


def test_fin_de_semana_y_festivo_son_siempre_valle() -> None:
    sabado = date(2026, 1, 3)
    navidad = date(2026, 12, 25)
    assert es_dia_valle(sabado)
    assert es_dia_valle(navidad)
    for hora in range(24):
        assert periodo_energia_2td(sabado, hora) == PeriodoEnergia.P3
        assert periodo_energia_2td(navidad, hora) == PeriodoEnergia.P3
        assert periodo_potencia_2td(sabado, hora) == "P2"


def test_franjas_dia_laborable() -> None:
    lunes = date(2026, 1, 12)
    assert not es_dia_valle(lunes)

    # 00:00 - 07:59 -> P3 Valle
    for h in range(0, 8):
        assert periodo_energia_2td(lunes, h) == PeriodoEnergia.P3
        assert periodo_potencia_2td(lunes, h) == "P2"

    # 08:00 - 09:59, 14:00 - 17:59, 22:00 - 23:59 -> P2 Llano
    for h in (*range(8, 10), *range(14, 18), *range(22, 24)):
        assert periodo_energia_2td(lunes, h) == PeriodoEnergia.P2
        assert periodo_potencia_2td(lunes, h) == "P1"

    # 10:00 - 13:59, 18:00 - 21:59 -> P1 Punta
    for h in (*range(10, 14), *range(18, 22)):
        assert periodo_energia_2td(lunes, h) == PeriodoEnergia.P1
        assert periodo_potencia_2td(lunes, h) == "P1"


def test_hora_fuera_de_rango_lanza_error() -> None:
    with pytest.raises(ValueError):
        periodo_energia_2td(date(2026, 1, 12), 24)
