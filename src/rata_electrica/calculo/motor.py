"""Motor determinista de cálculo de factura eléctrica doméstica 2.0TD en España.

Todos los cálculos son 100 % deterministas y reproducibles. El LLM nunca realiza cálculos:
solo interpreta los resultados generados por este módulo.
"""

from __future__ import annotations

from rata_electrica.calendario import periodo_energia_2td
from rata_electrica.modelos import (
    DescuentoTarifa,
    DesgloseAnual,
    ParametrosFiscales,
    PerfilConsumo,
    PeriodoEnergia,
    ResultadoTarifa,
    Tarifa,
    TipoTarifa,
)


def _fraccion_anio_descuento(descuento: DescuentoTarifa, numero_anio: int) -> float:
    """Calcula qué proporción del año `numero_anio` (1 o 2) disfruta el descuento."""
    if descuento.duracion_meses is None:
        return 1.0
    mes_inicio_anio = (numero_anio - 1) * 12
    mes_fin_anio = numero_anio * 12
    meses_activos = max(0, min(descuento.duracion_meses, mes_fin_anio) - mes_inicio_anio)
    return meses_activos / 12.0


def _calcular_energia_horaria(
    perfil: PerfilConsumo,
    precios_horarios_kwh: dict[str, float],
    *,
    margen_kwh: float = 0.0,
    factor_precio: float = 1.0,
    precio_fallback_kwh: float = 0.145,
) -> tuple[float, float, float, bool]:
    """Cruza consumos horarios reales con precios horarios (€/kWh) y anualiza a 365 días."""
    if not perfil.registros_horarios or not precios_horarios_kwh:
        return 0.0, 0.0, 0.0, False

    media_precios = sum(precios_horarios_kwh.values()) / len(precios_horarios_kwh)
    e_p1 = 0.0
    e_p2 = 0.0
    e_p3 = 0.0
    horas_con_precio = 0

    for reg in perfil.registros_horarios:
        precio_base = precios_horarios_kwh.get(reg.clave_horaria)
        if precio_base is not None:
            horas_con_precio += 1
        else:
            precio_base = media_precios if media_precios > 0 else precio_fallback_kwh

        coste = reg.kwh * max(0.0, (precio_base * factor_precio) + margen_kwh)
        periodo = reg.periodo or periodo_energia_2td(reg.fecha, reg.hora)
        if periodo == PeriodoEnergia.P1:
            e_p1 += coste
        elif periodo == PeriodoEnergia.P2:
            e_p2 += coste
        else:
            e_p3 += coste

    factor = perfil.factor_anualizacion
    cobertura_suficiente = horas_con_precio >= max(1, int(len(perfil.registros_horarios) * 0.5))
    return (
        round(e_p1 * factor, 4),
        round(e_p2 * factor, 4),
        round(e_p3 * factor, 4),
        cobertura_suficiente,
    )


def calcular_anio_tarifa(
    tarifa: Tarifa,
    perfil: PerfilConsumo,
    fiscal: ParametrosFiscales | None = None,
    *,
    numero_anio: int = 1,
    precios_horarios_pvpc: dict[str, float] | None = None,
    factor_consumo: float = 1.0,
    factor_pvpc: float = 1.0,
) -> DesgloseAnual:
    """Calcula el coste anual completo (365 días, impuestos incluidos) para una tarifa 2.0TD."""
    param = fiscal or ParametrosFiscales()

    # Caso 1: Oferta procedente del Comparador CNMC (importes ya calculados con impuestos)
    if tarifa.tipo == TipoTarifa.ESTIMACION_CNMC:
        total_base = (
            tarifa.importe_cnmc_anio_1
            if numero_anio == 1
            else (tarifa.importe_cnmc_anio_2 or tarifa.importe_cnmc_anio_1)
        )
        if total_base is None:
            raise ValueError(f"La tarifa CNMC '{tarifa.nombre}' no incluye importe anual.")
        # En sensibilidad de consumo escalamos de forma conservadora la parte variable (~70%)
        if abs(factor_consumo - 1.0) > 1e-9:
            total = total_base * (0.30 + 0.70 * factor_consumo)
        else:
            total = total_base
        total = round(total, 2)
        return DesgloseAnual(
            total_anual_eur=total,
            media_mensual_eur=round(total / 12.0, 2),
            calculo_exacto_horario=False,
            metodo="cnmc_oficial_impuestos_incluidos",
        )

    # Caso 2: Cálculo determinista completo línea a línea (tarifa fija 1P, fija 3P, PVPC o indexada)
    pot_p1 = tarifa.precio_potencia_p1_anio * perfil.potencia_p1_kw
    pot_p2 = tarifa.precio_potencia_p2_anio * perfil.potencia_p2_kw

    kwh_p1, kwh_p2, kwh_p3 = perfil.reparto_anual_estimado
    kwh_p1 *= factor_consumo
    kwh_p2 *= factor_consumo
    kwh_p3 *= factor_consumo

    calculo_horario = False
    if tarifa.tipo in (TipoTarifa.PVPC, TipoTarifa.INDEXADA):
        if precios_horarios_pvpc and perfil.es_horario:
            e_p1, e_p2, e_p3, exacto = _calcular_energia_horaria(
                perfil,
                precios_horarios_pvpc,
                margen_kwh=tarifa.margen_indexada_kwh,
                factor_precio=factor_pvpc,
                precio_fallback_kwh=tarifa.precio_energia_p1_kwh or 0.145,
            )
            e_p1 *= factor_consumo
            e_p2 *= factor_consumo
            e_p3 *= factor_consumo
            calculo_horario = exacto
        else:
            # Fallback usando media de precios descargados o precio de referencia de la tarifa
            if precios_horarios_pvpc:
                precio_medio = sum(precios_horarios_pvpc.values()) / len(precios_horarios_pvpc)
            else:
                precio_medio = tarifa.precio_energia_p1_kwh or 0.145
            precio_eff = max(0.0, precio_medio * factor_pvpc + tarifa.margen_indexada_kwh)
            e_p1 = kwh_p1 * precio_eff
            e_p2 = kwh_p2 * precio_eff
            e_p3 = kwh_p3 * precio_eff
    else:
        e_p1 = kwh_p1 * tarifa.precio_energia_p1_kwh
        e_p2 = kwh_p2 * tarifa.precio_energia_p2_kwh
        e_p3 = kwh_p3 * tarifa.precio_energia_p3_kwh

    energia_total = e_p1 + e_p2 + e_p3
    potencia_total = pot_p1 + pot_p2
    cuota_fija_anual = tarifa.cuota_mensual_eur * 12.0
    servicios_anual = tarifa.servicios_adicionales_mes_eur * 12.0
    bono_social_anual = param.financiacion_bono_social_dia_eur * 365.0

    # Aplicación de descuentos activos en este año (1 o 2)
    descuento_total = 0.0
    for desc in tarifa.descuentos:
        frac = _fraccion_anio_descuento(desc, numero_anio)
        if frac <= 0:
            continue
        desc_energia = energia_total * (desc.porcentaje_energia / 100.0) * frac
        desc_potencia = potencia_total * (desc.porcentaje_potencia / 100.0) * frac
        base_antes_desc = potencia_total + energia_total + cuota_fija_anual
        desc_global = base_antes_desc * (desc.porcentaje_total_antes_impuestos / 100.0) * frac
        desc_abono = desc.abono_fijo_anual_eur * frac
        descuento_total += desc_energia + desc_potencia + desc_global + desc_abono

    subtotal_ep = max(
        0.0,
        potencia_total + energia_total + cuota_fija_anual + bono_social_anual - descuento_total,
    )
    iee = subtotal_ep * param.tipo_iee
    alquiler_anual = param.alquiler_contador_dia_eur * 365.0
    base_iva = subtotal_ep + iee + alquiler_anual + servicios_anual
    iva = base_iva * param.tipo_iva
    total = base_iva + iva

    return DesgloseAnual(
        termino_potencia_p1_eur=round(pot_p1, 2),
        termino_potencia_p2_eur=round(pot_p2, 2),
        termino_energia_p1_eur=round(e_p1, 2),
        termino_energia_p2_eur=round(e_p2, 2),
        termino_energia_p3_eur=round(e_p3, 2),
        cuota_fija_anual_eur=round(cuota_fija_anual, 2),
        servicios_adicionales_anual_eur=round(servicios_anual, 2),
        descuentos_anual_eur=round(descuento_total, 2),
        bono_social_anual_eur=round(bono_social_anual, 2),
        subtotal_energia_potencia_eur=round(subtotal_ep, 2),
        iee_eur=round(iee, 2),
        alquiler_contador_anual_eur=round(alquiler_anual, 2),
        base_imponible_iva_eur=round(base_iva, 2),
        iva_eur=round(iva, 2),
        total_anual_eur=round(total, 2),
        media_mensual_eur=round(total / 12.0, 2),
        calculo_exacto_horario=calculo_horario,
        metodo="horario_pvpc_2_0_td" if calculo_horario else "determinista_2_0_td",
    )


def evaluar_tarifa(
    tarifa: Tarifa,
    perfil: PerfilConsumo,
    fiscal: ParametrosFiscales | None = None,
    *,
    precios_horarios_pvpc: dict[str, float] | None = None,
) -> ResultadoTarifa:
    """Evalúa una tarifa en Año 1 y Año 2 para detectar saltos tras fin de descuentos."""
    anio_1 = calcular_anio_tarifa(
        tarifa,
        perfil,
        fiscal,
        numero_anio=1,
        precios_horarios_pvpc=precios_horarios_pvpc,
    )
    anio_2 = calcular_anio_tarifa(
        tarifa,
        perfil,
        fiscal,
        numero_anio=2,
        precios_horarios_pvpc=precios_horarios_pvpc,
    )
    media_2_anios = round((anio_1.total_anual_eur + anio_2.total_anual_eur) / 2.0, 2)

    notas: list[str] = []
    salto = round(anio_2.total_anual_eur - anio_1.total_anual_eur, 2)
    if salto > 1.0:
        notas.append(f"Sube +{salto:.2f} €/año en el Año 2 al finalizar descuentos promocionales.")
    if tarifa.permanencia:
        notas.append(
            f"Con permanencia (penalización estimada: {tarifa.penalizacion_permanencia_eur:.2f} €)."
        )
    if tarifa.tiene_servicios_adicionales or tarifa.servicios_adicionales_mes_eur > 0:
        notas.append("Incluye servicios adicionales vinculados.")
    if tarifa.solo_nuevos_clientes:
        notas.append("Solo válida para nuevos clientes de esta comercializadora.")
    if tarifa.tipo == TipoTarifa.PVPC and anio_1.calculo_exacto_horario:
        notas.append("Calculada cruzando tus consumos horarios reales con precios oficiales PVPC.")

    return ResultadoTarifa(
        tarifa=tarifa,
        anio_1=anio_1,
        anio_2=anio_2,
        coste_medio_2_anios_eur=media_2_anios,
        notas=notas,
    )
