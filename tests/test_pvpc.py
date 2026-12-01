"""Pruebas del cliente de precios horarios PVPC 2.0TD (REE APIDatos y ESIOS)."""

from datetime import date
from pathlib import Path

from pytest_httpx import HTTPXMock

from rata_electrica.ofertas.pvpc import URL_APIDATOS_PVPC, URL_ESIOS_INDICADOR_PVPC, ClientePVPC


def test_pvpc_apidatos_descarga_y_cachea(httpx_mock: HTTPXMock, tmp_path: Path) -> None:
    httpx_mock.add_response(
        method="GET",
        url=(
            f"{URL_APIDATOS_PVPC}"
            "?start_date=2026-01-10T00%3A00&end_date=2026-01-12T23%3A59&time_trunc=hour"
        ),
        json={
            "included": [
                {
                    "id": "1001",
                    "attributes": {
                        "title": "PVPC",
                        "values": [
                            {"value": 120.5, "datetime": "2026-01-10T00:00:00.000+01:00"},
                            {"value": 195.0, "datetime": "2026-01-10T10:00:00.000+01:00"},
                        ],
                    },
                }
            ]
        },
    )

    with ClientePVPC(directorio_cache=tmp_path) as cli:
        precios = cli.obtener_precios_horarios(date(2026, 1, 10), date(2026, 1, 12))

    assert precios["2026-01-10T00"] == 0.1205
    assert precios["2026-01-10T10"] == 0.195
    assert (tmp_path / "pvpc_2026-01.json").exists()

    # Segunda llamada usa caché en disco sin nueva petición HTTP
    with ClientePVPC(directorio_cache=tmp_path) as cli:
        precios_cache = cli.obtener_precios_horarios(date(2026, 1, 10), date(2026, 1, 12))
    assert precios_cache == precios


def test_pvpc_esios_con_token(httpx_mock: HTTPXMock, tmp_path: Path) -> None:
    httpx_mock.add_response(
        method="GET",
        url=(
            f"{URL_ESIOS_INDICADOR_PVPC}"
            "?start_date=2026-02-01T00%3A00%3A00&end_date=2026-02-02T23%3A59%3A59&geo_ids%5B%5D=8741"
        ),
        json={
            "indicator": {
                "values": [
                    {"value": 150.0, "datetime": "2026-02-01T12:00:00.000+01:00"},
                ]
            }
        },
    )

    with ClientePVPC(esios_token="mi-token-esios", directorio_cache=tmp_path) as cli:
        precios = cli.obtener_precios_horarios(date(2026, 2, 1), date(2026, 2, 2))

    assert precios["2026-02-01T12"] == 0.15
