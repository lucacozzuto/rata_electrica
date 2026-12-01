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
