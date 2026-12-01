"""Módulos de obtención de ofertas eléctricas (CNMC, REE/PVPC y catálogo YAML)."""

from rata_electrica.ofertas.catalogo import ConfiguracionEscenario, cargar_escenario_yaml
from rata_electrica.ofertas.cnmc import ResultadoCNMC, consultar_ofertas_cnmc
from rata_electrica.ofertas.comunidad import (
    URL_CATALOGO_COMUNIDAD_DEFECTO,
    ErrorCatalogo,
    ResultadoCatalogo,
    cargar_catalogo_tarifas,
)
from rata_electrica.ofertas.pvpc import (
    ClientePVPC,
    ErrorPVPC,
    crear_tarifa_pvpc_regulada,
)

__all__ = [
    "ClientePVPC",
    "ConfiguracionEscenario",
    "ErrorCatalogo",
    "ErrorPVPC",
    "ResultadoCNMC",
    "ResultadoCatalogo",
    "URL_CATALOGO_COMUNIDAD_DEFECTO",
    "cargar_catalogo_tarifas",
    "cargar_escenario_yaml",
    "consultar_ofertas_cnmc",
    "crear_tarifa_pvpc_regulada",
]
