"""Pruebas del cargador de catálogos comunitarios JSON (local y URL remota)."""

import json
from pathlib import Path

import pytest
from pytest_httpx import HTTPXMock

from rata_electrica.modelos import TipoTarifa
from rata_electrica.ofertas.comunidad import cargar_catalogo_tarifas

_MUESTRA_COMUNIDAD = {
    "datosGenerales": {"actualizadoEn": "2026-11-24"},
    "tarifas": [
        {
            "comercializadora": "ENI PLENITUDE",
            "detalles": {
                "nombreTarifa": "FÁCIL PLUS 36 MESES",
                "permanencia": "NO",
                "potenciaPunta": 0.112498,
                "potenciaValle": 0.112498,
                "periodos": 1,
                "energiaPunta": 0.089992,
                "energiaLlana": 0.089992,
                "energiaValle": 0.089992,
                "ultimoCambio": "2026-11-10",
                "nota": "Sin permanencia",
                "descuento": None,
            },
        },
        {
            "comercializadora": "CHC",
            "detalles": {
                "nombreTarifa": "PLAN Estrella dúo (5 meses)",
                "permanencia": "no",
                "potenciaPunta": 0.108533,
                "potenciaValle": 0.083248,
                "periodos": 1,
                "energiaPunta": 0.139,
                "energiaLlana": 0.139,
                "energiaValle": 0.139,
                "descuento": {
                    "tipo": "fijo",
                    "valor": 10,
                    "meses": 5,
                    "soloNuevosClientes": True,
                },
            },
        },
        {
            "comercializadora": "COR",
            "detalles": {
                "nombreTarifa": "PVPC-REGULADO (semiindexada horaria)",
                "permanencia": "NO",
                "potenciaPunta": 0.0844,
                "potenciaValle": 0.002,
                "periodos": 3,
                "energiaPunta": 0.2,
                "energiaLlana": 0.15,
                "energiaValle": 0.1,
            },
        },
    ],
}


def test_cargar_catalogo_remoto_formato_comunidad(httpx_mock: HTTPXMock) -> None:
    url = "https://ejemplo.test/tarifas.json"
    httpx_mock.add_response(method="GET", url=url, json=_MUESTRA_COMUNIDAD)

    res = cargar_catalogo_tarifas(url)
    assert res.actualizado_en == "2026-11-24"
    # La entrada PVPC estática se omite porque se calcula con REE
    assert len(res.ofertas) == 2

    plen = res.ofertas[0]
    assert plen.comercializadora == "ENI PLENITUDE"
    assert plen.tipo == TipoTarifa.FIJA_UN_PRECIO
    assert plen.permanencia is False
    assert plen.precio_potencia_p1_anio == pytest.approx(0.112498 * 365.0, abs=0.001)

    chc = res.ofertas[1]
    assert chc.solo_nuevos_clientes is True
    assert len(chc.descuentos) == 1
    assert chc.descuentos[0].abono_fijo_anual_eur == 50.0
    assert chc.descuentos[0].duracion_meses == 5


def test_cargar_catalogo_local_json(tmp_path: Path) -> None:
    ruta = tmp_path / "tarifas.json"
    ruta.write_text(json.dumps(_MUESTRA_COMUNIDAD), encoding="utf-8")

    res = cargar_catalogo_tarifas(ruta)
    assert len(res.ofertas) == 2
    assert res.actualizado_en == "2026-11-24"
