"""Motor determinista de cálculo 2.0TD y simulador de escenarios y renovaciones."""

from rata_electrica.calculo.escenarios import (
    analizar_renovacion,
    analizar_sensibilidad,
    comparar_tarifas,
    generar_informe_comparativo,
    optimizar_potencia,
)
from rata_electrica.calculo.motor import calcular_anio_tarifa, evaluar_tarifa

__all__ = [
    "analizar_renovacion",
    "analizar_sensibilidad",
    "calcular_anio_tarifa",
    "comparar_tarifas",
    "evaluar_tarifa",
    "generar_informe_comparativo",
    "optimizar_potencia",
]
