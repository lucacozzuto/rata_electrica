"""Simulador determinista de comparativas, renovaciones, potencia óptima y sensibilidad."""

from __future__ import annotations

import math
from datetime import UTC, datetime

from rata_electrica.calculo.motor import calcular_anio_tarifa, evaluar_tarifa
from rata_electrica.modelos import (
    ImpactoRenovacion,
    InformeComparativo,
    ParametrosFiscales,
    PerfilConsumo,
    PuntoSensibilidad,
    RecomendacionPotencia,
    ResultadoTarifa,
    Tarifa,
)


def comparar_tarifas(
    tarifas: list[Tarifa],
    perfil: PerfilConsumo,
    fiscal: ParametrosFiscales | None = None,
    *,
    precios_horarios_pvpc: dict[str, float] | None = None,
    referencia: ResultadoTarifa | None = None,
    referencia_actual: ResultadoTarifa | None = None,
    penalizacion_salida_actual_eur: float = 0.0,
    ordenar_por: str = "anio_1",
) -> list[ResultadoTarifa]:
    """Evalúa, calcula ahorros vs referencia y diferencia vs tarifa actual, y ordena candidatas."""
    resultados = [
        evaluar_tarifa(t, perfil, fiscal, precios_horarios_pvpc=precios_horarios_pvpc)
        for t in tarifas
    ]

    if referencia is not None or referencia_actual is not None:
        ref_a1 = referencia.anio_1.total_anual_eur if referencia is not None else None
        ref_a2 = referencia.anio_2.total_anual_eur if referencia is not None else None
        act_a1 = referencia_actual.anio_1.total_anual_eur if referencia_actual is not None else None
        act_a2 = referencia_actual.anio_2.total_anual_eur if referencia_actual is not None else None
        enriquecidos: list[ResultadoTarifa] = []
        for r in resultados:
            updates: dict[str, object] = {}
            if ref_a1 is not None and ref_a2 is not None:
                ahorro_1 = round(ref_a1 - r.anio_1.total_anual_eur, 2)
                ahorro_2 = round(ref_a2 - r.anio_2.total_anual_eur, 2)
                meses_break_even: float | None = None
                if penalizacion_salida_actual_eur > 0 and ahorro_1 > 0:
                    meses_break_even = round(penalizacion_salida_actual_eur / (ahorro_1 / 12.0), 1)
                updates["ahorro_vs_referencia_anio_1_eur"] = ahorro_1
                updates["ahorro_vs_referencia_anio_2_eur"] = ahorro_2
                updates["meses_amortizacion_permanencia"] = meses_break_even
            if act_a1 is not None and act_a2 is not None:
                updates["diferencia_vs_actual_anio_1_eur"] = round(
                    r.anio_1.total_anual_eur - act_a1, 2
                )
                updates["diferencia_vs_actual_anio_2_eur"] = round(
                    r.anio_2.total_anual_eur - act_a2, 2
                )
            enriquecidos.append(r.model_copy(update=updates))
        resultados = enriquecidos

    if ordenar_por == "media_2_anios":
        resultados.sort(key=lambda r: (r.coste_medio_2_anios_eur, r.anio_1.total_anual_eur))
    elif ordenar_por == "anio_2":
        resultados.sort(key=lambda r: (r.anio_2.total_anual_eur, r.anio_1.total_anual_eur))
    else:
        resultados.sort(key=lambda r: (r.anio_1.total_anual_eur, r.coste_medio_2_anios_eur))

    return resultados


def analizar_renovacion(
    tarifa_actual: Tarifa,
    tarifa_renovacion: Tarifa,
    perfil: PerfilConsumo,
    fiscal: ParametrosFiscales | None = None,
    *,
    precios_horarios_pvpc: dict[str, float] | None = None,
    alternativas: list[ResultadoTarifa] | None = None,
) -> ImpactoRenovacion:
    """Cuantifica exactamente cuánto pagarías de más al aceptar una renovación más cara."""
    res_actual = evaluar_tarifa(
        tarifa_actual, perfil, fiscal, precios_horarios_pvpc=precios_horarios_pvpc
    )
    res_renov = evaluar_tarifa(
        tarifa_renovacion, perfil, fiscal, precios_horarios_pvpc=precios_horarios_pvpc
    )

    sobrecoste_anual = round(
        res_renov.anio_1.total_anual_eur - res_actual.anio_1.total_anual_eur, 2
    )
    sobrecoste_mensual = round(sobrecoste_anual / 12.0, 2)
    base = res_actual.anio_1.total_anual_eur
    sobrecoste_pct = round((sobrecoste_anual / base) * 100.0, 2) if base > 0 else 0.0
    sobrecoste_2_anios = round(
        (res_renov.anio_1.total_anual_eur + res_renov.anio_2.total_anual_eur)
        - (res_actual.anio_1.total_anual_eur + res_actual.anio_2.total_anual_eur),
        2,
    )

    mejor_alt: ResultadoTarifa | None = None
    ahorro_a1: float | None = None
    ahorro_a2: float | None = None
    if alternativas:
        candidatas = [
            r for r in alternativas if r.tarifa.id not in (tarifa_actual.id, tarifa_renovacion.id)
        ]
        if candidatas:
            mejor_alt = min(candidatas, key=lambda r: r.anio_1.total_anual_eur)
            ahorro_a1 = round(
                res_renov.anio_1.total_anual_eur - mejor_alt.anio_1.total_anual_eur, 2
            )
            ahorro_a2 = round(
                res_renov.anio_2.total_anual_eur - mejor_alt.anio_2.total_anual_eur, 2
            )

    return ImpactoRenovacion(
        tarifa_actual=res_actual,
        tarifa_renovacion=res_renov,
        sobrecoste_anual_eur=sobrecoste_anual,
        sobrecoste_mensual_eur=sobrecoste_mensual,
        sobrecoste_porcentaje=sobrecoste_pct,
        sobrecoste_acumulado_2_anios_eur=sobrecoste_2_anios,
        mejor_alternativa=mejor_alt,
        ahorro_cambiando_vs_renovacion_anio_1_eur=ahorro_a1,
        ahorro_cambiando_vs_renovacion_anio_2_eur=ahorro_a2,
    )


def _redondear_tramo_potencia(kw: float) -> float:
    """En España la potencia doméstica 2.0TD se contrata en múltiplos de 0,1 kW (mín. 1,0 kW)."""
    return max(1.0, round(math.ceil(kw * 10.0) / 10.0, 1))


def optimizar_potencia(
    perfil: PerfilConsumo,
    tarifa_referencia: Tarifa | None = None,
    fiscal: ParametrosFiscales | None = None,
    *,
    margen_seguridad_pct: float = 15.0,
) -> RecomendacionPotencia | None:
    """Evalúa si la potencia contratada (P1/P2) está sobredimensionada según el maxímetro."""
    if not perfil.potencias_maximas:
        return None

    picos_p1 = [p.kw for p in perfil.potencias_maximas if p.periodo.upper() == "P1"]
    picos_p2 = [p.kw for p in perfil.potencias_maximas if p.periodo.upper() == "P2"]
    if not picos_p1 and not picos_p2:
        return None

    pico_p1 = max(picos_p1) if picos_p1 else max(picos_p2)
    pico_p2 = max(picos_p2) if picos_p2 else pico_p1

    factor = 1.0 + (margen_seguridad_pct / 100.0)
    rec_p1 = min(perfil.potencia_p1_kw, _redondear_tramo_potencia(pico_p1 * factor))
    rec_p2 = min(perfil.potencia_p2_kw, _redondear_tramo_potencia(pico_p2 * factor))

    # Precio de potencia de referencia (si la tarifa es CNMC sin desglose, usamos referencia regulada)
    precio_p1 = (
        tarifa_referencia.precio_potencia_p1_anio
        if tarifa_referencia and tarifa_referencia.precio_potencia_p1_anio > 0
        else 30.0
    )
    precio_p2 = (
        tarifa_referencia.precio_potencia_p2_anio
        if tarifa_referencia and tarifa_referencia.precio_potencia_p2_anio > 0
        else 4.0
    )

    param = fiscal or ParametrosFiscales()
    mult_impuestos = (1.0 + param.tipo_iee) * (1.0 + param.tipo_iva)
    ahorro_sin_imp = (perfil.potencia_p1_kw - rec_p1) * precio_p1 + (
        perfil.potencia_p2_kw - rec_p2
    ) * precio_p2
    ahorro_anual = round(max(0.0, ahorro_sin_imp * mult_impuestos), 2)

    if ahorro_anual >= 5.0:
        comentario = (
            f"Tus picos reales de maxímetro son {pico_p1:.2f} kW (P1) y {pico_p2:.2f} kW (P2). "
            f"Con un margen de seguridad del {margen_seguridad_pct:.0f} %, podrías ajustar a "
            f"{rec_p1:.1f} kW / {rec_p2:.1f} kW y ahorrar ~{ahorro_anual:.2f} €/año."
        )
    else:
        comentario = (
            f"Tu potencia contratada ({perfil.potencia_p1_kw:.2f} / {perfil.potencia_p2_kw:.2f} kW) "
            f"ya está bien ajustada a tus picos máximos ({pico_p1:.2f} / {pico_p2:.2f} kW)."
        )

    return RecomendacionPotencia(
        potencia_contratada_p1_kw=perfil.potencia_p1_kw,
        potencia_contratada_p2_kw=perfil.potencia_p2_kw,
        pico_maximo_p1_kw=round(pico_p1, 3),
        pico_maximo_p2_kw=round(pico_p2, 3),
        potencia_recomendada_p1_kw=rec_p1,
        potencia_recomendada_p2_kw=rec_p2,
        margen_seguridad_pct=margen_seguridad_pct,
        ahorro_anual_estimado_eur=ahorro_anual,
        comentario=comentario,
    )


def analizar_sensibilidad(
    tarifas_clave: list[Tarifa],
    perfil: PerfilConsumo,
    fiscal: ParametrosFiscales | None = None,
    *,
    precios_horarios_pvpc: dict[str, float] | None = None,
) -> list[PuntoSensibilidad]:
    """Ejecuta escenarios deterministas de sensibilidad sobre consumo y precio PVPC."""
    escenarios = [
        ("Consumo -15 %", 0.85, 1.0),
        ("Escenario base", 1.0, 1.0),
        ("Consumo +15 %", 1.15, 1.0),
        ("PVPC/indexado -15 %", 1.0, 0.85),
        ("PVPC/indexado +20 %", 1.0, 1.20),
    ]
    puntos: list[PuntoSensibilidad] = []
    for etiqueta, f_cons, f_pvpc in escenarios:
        totales: dict[str, float] = {}
        for t in tarifas_clave:
            desg = calcular_anio_tarifa(
                t,
                perfil,
                fiscal,
                numero_anio=1,
                precios_horarios_pvpc=precios_horarios_pvpc,
                factor_consumo=f_cons,
                factor_pvpc=f_pvpc,
            )
            clave = f"{t.comercializadora} - {t.nombre}"
            totales[clave] = desg.total_anual_eur
        puntos.append(
            PuntoSensibilidad(
                etiqueta=etiqueta,
                factor_consumo=f_cons,
                factor_pvpc=f_pvpc,
                totales_por_tarifa_eur=totales,
            )
        )
    return puntos


def generar_informe_comparativo(
    perfil: PerfilConsumo,
    tarifas_candidatas: list[Tarifa],
    *,
    tarifa_actual: Tarifa | None = None,
    tarifa_renovacion: Tarifa | None = None,
    fiscal: ParametrosFiscales | None = None,
    precios_horarios_pvpc: dict[str, float] | None = None,
    ordenar_por: str = "anio_1",
    avisos: list[str] | None = None,
) -> InformeComparativo:
    """Ensambla el informe determinista completo listo para consola, Markdown, JSON y LLM."""
    param = fiscal or ParametrosFiscales()
    lista_avisos = list(avisos or [])

    if perfil.dias_reales < 300:
        lista_avisos.append(
            f"El perfil cubre {perfil.dias_reales} días y se ha anualizado a 365 días "
            f"(factor x{perfil.factor_anualizacion:.2f}). Para máxima precisión usa 12 meses completos."
        )

    # Referencia para ahorros: prioridad a la renovación propuesta (si existe), si no la tarifa actual
    actual_eval = (
        evaluar_tarifa(tarifa_actual, perfil, param, precios_horarios_pvpc=precios_horarios_pvpc)
        if tarifa_actual is not None
        else None
    )
    ref_tarifa = tarifa_renovacion or tarifa_actual
    ref_eval = (
        actual_eval
        if ref_tarifa is tarifa_actual
        else (
            evaluar_tarifa(ref_tarifa, perfil, param, precios_horarios_pvpc=precios_horarios_pvpc)
            if ref_tarifa is not None
            else None
        )
    )
    penalizacion_salida = tarifa_actual.penalizacion_permanencia_eur if tarifa_actual else 0.0

    # Evitar duplicados por id manteniendo orden
    por_id: dict[str, Tarifa] = {}
    for t in [
        *([tarifa_actual] if tarifa_actual else []),
        *([tarifa_renovacion] if tarifa_renovacion else []),
        *tarifas_candidatas,
    ]:
        por_id[t.id] = t

    resultados = comparar_tarifas(
        list(por_id.values()),
        perfil,
        param,
        precios_horarios_pvpc=precios_horarios_pvpc,
        referencia=ref_eval,
        referencia_actual=actual_eval,
        penalizacion_salida_actual_eur=penalizacion_salida,
        ordenar_por=ordenar_por,
    )

    impacto: ImpactoRenovacion | None = None
    if tarifa_actual is not None and tarifa_renovacion is not None:
        impacto = analizar_renovacion(
            tarifa_actual,
            tarifa_renovacion,
            perfil,
            param,
            precios_horarios_pvpc=precios_horarios_pvpc,
            alternativas=resultados,
        )

    rec_potencia = optimizar_potencia(perfil, tarifa_referencia=ref_tarifa, fiscal=param)

    # Sensibilidad sobre el top 3 + actual + renovación (sin duplicados)
    clave_ids: list[str] = []
    tarifas_sens: list[Tarifa] = []
    for cand in [
        *([tarifa_actual] if tarifa_actual else []),
        *([tarifa_renovacion] if tarifa_renovacion else []),
        *[r.tarifa for r in resultados[:3]],
    ]:
        if cand.id not in clave_ids:
            clave_ids.append(cand.id)
            tarifas_sens.append(cand)

    sensibilidad = analizar_sensibilidad(
        tarifas_sens,
        perfil,
        param,
        precios_horarios_pvpc=precios_horarios_pvpc,
    )

    return InformeComparativo(
        generado_en=datetime.now(UTC),
        perfil=perfil,
        parametros_fiscales=param,
        resultados=resultados,
        impacto_renovacion=impacto,
        recomendacion_potencia=rec_potencia,
        sensibilidad=sensibilidad,
        avisos=lista_avisos,
        metadatos={
            "ordenado_por": ordenar_por,
            "total_tarifas_evaluadas": len(resultados),
            "usa_consumo_horario": perfil.es_horario,
            "usa_precios_horarios_pvpc": bool(precios_horarios_pvpc),
        },
    )
