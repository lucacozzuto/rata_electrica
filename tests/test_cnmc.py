"""Pruebas del adaptador del Comparador Oficial de Ofertas de la CNMC."""

from datetime import date

from comparador_luz_gas.cnmc import Oferta, Resultado

from rata_electrica.modelos import PerfilConsumo, TipoTarifa
from rata_electrica.ofertas import cnmc


def test_consultar_ofertas_cnmc_normaliza_resultados(monkeypatch) -> None:
    oferta_falsa = Oferta(
        comercializadora="Energía Ejemplo",
        oferta="Plan Ahorro 2.0TD",
        importe_primer_anio=620.50,
        importe_segundo_anio=710.00,
        permanencia=True,
        servicios_adicionales=False,
        verde=True,
        validez="2026-12-31",
        precio_unico=True,
        id_oferta=12345,
        penalizacion_estimada=45.0,
        solo_nuevos_clientes=True,
    )
    resultado_falso = Resultado(
        consulta={"codigo_postal": "08001"},
        ofertas=[oferta_falsa],
        comercializadoras=["Energía Ejemplo"],
        grandes_ausentes=["Octopus Energy"],
    )

    monkeypatch.setattr(cnmc, "comparar", lambda consulta, timeout=90.0: resultado_falso)

    perfil = PerfilConsumo(
        fuente="test",
        codigo_postal="08001",
        potencia_p1_kw=4.6,
        potencia_p2_kw=4.6,
        fecha_inicio=date(2025, 1, 1),
        fecha_fin=date(2025, 12, 31),
        dias_reales=365,
        kwh_p1=900.0,
        kwh_p2=800.0,
        kwh_p3=1500.0,
    )

    res = cnmc.consultar_ofertas_cnmc(perfil, sin_permanencia=False, limite=10)
    assert len(res.ofertas) == 1
    tarifa = res.ofertas[0]
    assert tarifa.id == "cnmc_12345"
    assert tarifa.tipo == TipoTarifa.ESTIMACION_CNMC
    assert tarifa.importe_cnmc_anio_1 == 620.5
    assert tarifa.importe_cnmc_anio_2 == 710.0
    assert tarifa.permanencia is True
    assert tarifa.penalizacion_permanencia_eur == 45.0
    assert tarifa.solo_nuevos_clientes is True
    assert "Octopus Energy" in res.grandes_ausentes
