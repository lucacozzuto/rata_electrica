"""Pruebas del cliente de API oficial de Datadis con mocks HTTP."""

from datetime import date
from pathlib import Path

import pytest
from pytest_httpx import HTTPXMock

from rata_electrica.consumos.datadis import (
    URL_API_DATADIS,
    URL_LOGIN_DATADIS,
    ClienteDatadis,
    ErrorDatadis,
)


def test_datadis_descargar_perfil_anual_y_cache(httpx_mock: HTTPXMock, tmp_path: Path) -> None:
    httpx_mock.add_response(method="POST", url=URL_LOGIN_DATADIS, text="token-falso-123")
    httpx_mock.add_response(
        method="GET",
        url=f"{URL_API_DATADIS}/get-supplies",
        json=[
            {
                "cups": "ES0031000000000001AA0F",
                "distributor": "e-distribución",
                "distributorCode": "2",
                "postalCode": "08001",
                "pointType": 5,
            }
        ],
    )
    httpx_mock.add_response(
        method="GET",
        url=f"{URL_API_DATADIS}/get-contract-detail?cups=ES0031000000000001AA0F&distributorCode=2",
        json=[{"contractedPowerkW": [4.6, 4.6]}],
    )
    httpx_mock.add_response(
        method="GET",
        url=(
            f"{URL_API_DATADIS}/get-consumption-data"
            "?cups=ES0031000000000001AA0F&distributorCode=2"
            "&startDate=2026%2F01&endDate=2026%2F01&measurementType=0&pointType=5"
        ),
        json=[
            {
                "cups": "ES0031000000000001AA0F",
                "date": "2026/01/12",
                "time": "01:00",
                "consumptionKWh": 0.4,
                "obtainMethod": "Real",
            },
            {
                "cups": "ES0031000000000001AA0F",
                "date": "2026/01/12",
                "time": "11:00",
                "consumptionKWh": 1.1,
                "obtainMethod": "Real",
            },
        ],
    )
    httpx_mock.add_response(
        method="GET",
        url=(
            f"{URL_API_DATADIS}/get-max-power"
            "?cups=ES0031000000000001AA0F&distributorCode=2&startDate=2026%2F01&endDate=2026%2F01"
        ),
        json=[
            {"date": "2026/01/12", "time": "20:00", "maxPower": 2.9, "period": "P1"},
            {"date": "2026/01/12", "time": "03:00", "maxPower": 2.4, "period": "P2"},
        ],
    )

    with ClienteDatadis("12345678A", "secreto", directorio_cache=tmp_path) as cli:
        perfil = cli.descargar_perfil_anual(
            fecha_inicio=date(2026, 1, 1),
            fecha_fin=date(2026, 1, 31),
        )

    assert perfil.cups == "ES0031000000000001AA0F"
    assert perfil.codigo_postal == "08001"
    assert perfil.potencia_p1_kw == 4.6
    assert perfil.kwh_p3 == 0.4
    assert perfil.kwh_p1 == 1.1
    assert len(perfil.potencias_maximas) == 2
    assert (tmp_path / "consumo_ES0031000000000001AA0F_202601_202601.json").exists()


def test_datadis_error_429_informa_claramente(httpx_mock: HTTPXMock, tmp_path: Path) -> None:
    httpx_mock.add_response(method="POST", url=URL_LOGIN_DATADIS, text="token-falso-123")
    httpx_mock.add_response(method="GET", url=f"{URL_API_DATADIS}/get-supplies", status_code=429)

    with ClienteDatadis("12345678A", "secreto", directorio_cache=tmp_path) as cli:
        with pytest.raises(ErrorDatadis, match="429"):
            cli.listar_suministros()
