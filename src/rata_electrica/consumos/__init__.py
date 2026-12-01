"""Módulos de ingestión de consumos horarios y facturas españolas."""

from rata_electrica.consumos.csv_distribuidoras import (
    cargar_csv_distribuidora,
    cargar_csvs_distribuidora,
    construir_perfil_desde_horarios,
    filtrar_ultimo_anio,
)
from rata_electrica.consumos.datadis import ClienteDatadis, ErrorDatadis
from rata_electrica.consumos.facturas import (
    cargar_factura,
    cargar_factura_desde_qr,
    cargar_factura_pdf,
    cargar_factura_yaml,
    perfil_desde_facturas,
    tarifa_actual_desde_factura,
)

__all__ = [
    "ClienteDatadis",
    "ErrorDatadis",
    "cargar_csv_distribuidora",
    "cargar_csvs_distribuidora",
    "cargar_factura",
    "cargar_factura_desde_qr",
    "cargar_factura_pdf",
    "cargar_factura_yaml",
    "construir_perfil_desde_horarios",
    "filtrar_ultimo_anio",
    "perfil_desde_facturas",
    "tarifa_actual_desde_factura",
]
