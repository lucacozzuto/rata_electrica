"""Pruebas de carga de facturas españolas (YAML, QR CNMC y conversión a perfil/tarifa)."""

from pathlib import Path

from rata_electrica.consumos.facturas import (
    cargar_factura,
    perfil_desde_facturas,
    tarifa_actual_desde_factura,
)


def test_cargar_factura_yaml_ejemplo() -> None:
    factura = cargar_factura(Path("ejemplos/factura_ejemplo.yaml"))
    assert factura.cups == "ES0031000000000001AA0F"
    assert factura.codigo_postal == "08001"
    assert factura.potencia_p1_kw == 4.6

    perfil = perfil_desde_facturas([factura])
    # Prioriza el consumo anual real de 12 meses cuando existe en la factura
    assert perfil.dias_reales == 365
    assert perfil.kwh_anual_estimado == 3350.0

    tarifa = tarifa_actual_desde_factura(factura)
    assert tarifa is not None
    assert tarifa.precio_potencia_p1_anio == 29.5
    assert tarifa.precio_energia_p1_kwh == 0.125


def test_cargar_factura_desde_url_qr_cnmc() -> None:
    url = (
        "https://comparador.cnmc.gob.es/comparador/QRE?"
        "cups=ES0031000000000001AA0F&cp=08001&pP1=4.6&pP2=4.6"
        "&cfP1=80&cfP2=70&cfP3=150&caP1=900&caP2=800&caP3=1600"
        "&iniF=2026-01-01&finF=2026-01-31&fechF=2026-02-02&imp=65.40"
        "&prPot1=30.0&prPot2=10.0&prE1=0.13&prE2=0.13&prE3=0.13"
    )
    factura = cargar_factura(url)
    assert factura.cups == "ES0031000000000001AA0F"
    assert factura.codigo_postal == "08001"
    assert factura.potencia_p1_kw == 4.6
    assert factura.consumo_anual_p1_kwh == 900.0
    assert factura.precio_energia_p1_kwh == 0.13


def test_extraer_factura_desde_texto_pdf_formato_espanol() -> None:
    import pytest

    from rata_electrica.consumos.facturas import _extraer_factura_desde_texto

    texto = """
    ENERGIA EJEMPLO S.L.U.
    CUPS: ES0031000000000001AA0F
    Código postal: 08019
    Periodo de Consumo: 16/10/2026 - 13/11/2026
    Potencia Contratada (kW): P1 6,000 kW P3 6,000 kW
    Término Potencia
    P1 6,000 kW x 29 Días x 0,09453300 €/kW día 16,45 €
    P3 6,000 kW x 29 Días x 0,04637100 €/kW día 8,07 €
    Término Energía Libre
    P1 66,003 kWh x 0,168687 €/kWh 11,13 €
    P2 124,333 kWh x 0,093465 €/kWh 11,62 €
    P3 207,830 kWh x 0,059869 €/kWh 12,44 €
    IMPORTE TOTAL 77,79 €
    """
    fac = _extraer_factura_desde_texto(texto)
    assert fac.comercializadora == "ENERGIA EJEMPLO S.L.U."
    assert fac.codigo_postal == "08019"
    assert fac.potencia_p1_kw == 6.0
    assert fac.potencia_p2_kw == 6.0
    assert fac.precio_potencia_p1_anio == pytest.approx(0.094533 * 365.0, abs=0.001)
    assert fac.precio_potencia_p2_anio == pytest.approx(0.046371 * 365.0, abs=0.001)
    assert fac.precio_energia_p1_kwh == pytest.approx(0.168687, abs=1e-6)
    assert fac.precio_energia_p2_kwh == pytest.approx(0.093465, abs=1e-6)
    assert fac.precio_energia_p3_kwh == pytest.approx(0.059869, abs=1e-6)
    assert fac.importe_total_eur == 77.79

    tarifa = tarifa_actual_desde_factura(fac)
    assert tarifa is not None
    assert tarifa.comercializadora == "ENERGIA EJEMPLO S.L.U."


def test_qr_con_precio_potencia_diario_se_anualiza() -> None:
    import pytest

    url = (
        "https://comparador.cnmc.gob.es/comparador/QRE?"
        "cups=ES0031000000000001AA0F&cp=08019&pP1=6.0&pP2=6.0"
        "&cfP1=66&cfP2=124&cfP3=208&caP1=969&caP2=1470&caP3=2306"
        "&iniF=2026-10-15&finF=2026-11-13&fFact=2026-11-17&imp=77.79"
        "&prP1=0.094533&prP2=0.046371&prE1=0.168687&prE2=0.093465&prE3=0.059869"
    )
    fac = cargar_factura(url)
    assert fac.precio_potencia_p1_anio == pytest.approx(0.094533 * 365.0, abs=0.001)
    assert fac.precio_potencia_p2_anio == pytest.approx(0.046371 * 365.0, abs=0.001)
