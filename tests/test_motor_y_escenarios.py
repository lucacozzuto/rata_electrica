"""Pruebas del motor determinista 2.0TD, renovaciones, maxímetro y sensibilidad."""

from datetime import date

import pytest

from rata_electrica.calculo import (
    analizar_renovacion,
    calcular_anio_tarifa,
    evaluar_tarifa,
    generar_informe_comparativo,
    optimizar_potencia,
)
from rata_electrica.modelos import (
    DescuentoTarifa,
    ParametrosFiscales,
    PerfilConsumo,
    PeriodoEnergia,
    PotenciaMaximaMensual,
    RegistroConsumoHorario,
    Tarifa,
    TipoTarifa,
)


def _perfil_anual_fijo() -> PerfilConsumo:
    return PerfilConsumo(
        fuente="test",
        codigo_postal="08001",
        potencia_p1_kw=4.0,
        potencia_p2_kw=4.0,
        fecha_inicio=date(2025, 1, 1),
        fecha_fin=date(2025, 12, 31),
        dias_reales=365,
        kwh_p1=1000.0,
        kwh_p2=1000.0,
        kwh_p3=1500.0,
    )


def test_calculo_determinista_2td_exacto() -> None:
    perfil = _perfil_anual_fijo()
    fiscal = ParametrosFiscales(
        tipo_iee=0.05,
        tipo_iva=0.21,
        alquiler_contador_dia_eur=0.0,
        financiacion_bono_social_dia_eur=0.0,
    )
    tarifa = Tarifa(
        id="fija_test",
        comercializadora="TestLuz",
        nombre="Fija 24h",
        tipo=TipoTarifa.FIJA_UN_PRECIO,
        precio_potencia_p1_anio=30.0,
        precio_potencia_p2_anio=10.0,
        precio_energia_p1_kwh=0.10,
    )

    desg = calcular_anio_tarifa(tarifa, perfil, fiscal, numero_anio=1)
    # Potencia = 4*30 + 4*10 = 160 €
    # Energía = 3500 * 0.10 = 350 €
    # Subtotal = 510 € | IEE (5%) = 25.50 € | Base IVA = 535.50 € | IVA (21%) = 112.455 € -> Total = 647.96 €
    assert desg.termino_potencia_p1_eur == 120.0
    assert desg.termino_potencia_p2_eur == 40.0
    assert desg.subtotal_energia_potencia_eur == 510.0
    assert desg.iee_eur == 25.5
    assert desg.total_anual_eur == pytest.approx(647.96, abs=0.01)


def test_descuento_primer_anio_expira_en_anio_2() -> None:
    perfil = _perfil_anual_fijo()
    tarifa = Tarifa(
        id="promo_1a",
        comercializadora="Promo",
        nombre="Gancho 20%",
        tipo=TipoTarifa.FIJA_UN_PRECIO,
        precio_potencia_p1_anio=30.0,
        precio_potencia_p2_anio=10.0,
        precio_energia_p1_kwh=0.15,
        descuentos=[
            DescuentoTarifa(
                descripcion="20% energía primer año",
                porcentaje_energia=20.0,
                duracion_meses=12,
            )
        ],
    )
    res = evaluar_tarifa(tarifa, perfil)
    assert res.anio_1.descuentos_anual_eur > 0
    assert res.anio_2.descuentos_anual_eur == 0.0
    assert res.anio_2.total_anual_eur > res.anio_1.total_anual_eur
    assert any("Año 2" in nota for nota in res.notas)


def test_calculo_pvpc_horario_exacto() -> None:
    registros = [
        RegistroConsumoHorario(fecha=date(2026, 1, 12), hora=2, kwh=2.0, periodo=PeriodoEnergia.P3),
        RegistroConsumoHorario(
            fecha=date(2026, 1, 12), hora=11, kwh=1.0, periodo=PeriodoEnergia.P1
        ),
    ]
    perfil = PerfilConsumo(
        fuente="horario_test",
        codigo_postal="28013",
        potencia_p1_kw=3.45,
        potencia_p2_kw=3.45,
        fecha_inicio=date(2026, 1, 12),
        fecha_fin=date(2026, 1, 12),
        dias_reales=1,
        kwh_p1=1.0,
        kwh_p2=0.0,
        kwh_p3=2.0,
        registros_horarios=registros,
    )
    precios = {
        "2026-01-12T02": 0.08,
        "2026-01-12T11": 0.25,
    }
    pvpc = Tarifa(
        id="pvpc",
        comercializadora="COR",
        nombre="PVPC",
        tipo=TipoTarifa.PVPC,
        precio_potencia_p1_anio=28.08,
        precio_potencia_p2_anio=2.09,
    )
    desg = calcular_anio_tarifa(pvpc, perfil, precios_horarios_pvpc=precios)
    assert desg.calculo_exacto_horario is True
    # P3: 2.0 * 0.08 * 365 = 58.40 € | P1: 1.0 * 0.25 * 365 = 91.25 €
    assert desg.termino_energia_p3_eur == pytest.approx(58.40, abs=0.02)
    assert desg.termino_energia_p1_eur == pytest.approx(91.25, abs=0.02)


def test_impacto_renovacion_y_optimizacion_potencia() -> None:
    perfil = _perfil_anual_fijo().model_copy(
        update={
            "potencia_p1_kw": 5.75,
            "potencia_p2_kw": 5.75,
            "potencias_maximas": [
                PotenciaMaximaMensual(fecha=date(2025, 1, 15), kw=3.1, periodo="P1"),
                PotenciaMaximaMensual(fecha=date(2025, 7, 15), kw=2.8, periodo="P2"),
            ],
        }
    )
    actual = Tarifa(
        id="actual",
        comercializadora="MiCompañia",
        nombre="Actual",
        tipo=TipoTarifa.FIJA_UN_PRECIO,
        precio_potencia_p1_anio=29.0,
        precio_potencia_p2_anio=10.0,
        precio_energia_p1_kwh=0.12,
    )
    renovacion = Tarifa(
        id="renov",
        comercializadora="MiCompañia",
        nombre="Renovación cara",
        tipo=TipoTarifa.FIJA_UN_PRECIO,
        precio_potencia_p1_anio=36.0,
        precio_potencia_p2_anio=16.0,
        precio_energia_p1_kwh=0.18,
    )
    alternativa = Tarifa(
        id="alt",
        comercializadora="Barata",
        nombre="Fija 125",
        tipo=TipoTarifa.FIJA_UN_PRECIO,
        precio_potencia_p1_anio=29.5,
        precio_potencia_p2_anio=9.0,
        precio_energia_p1_kwh=0.125,
    )

    informe = generar_informe_comparativo(
        perfil,
        [alternativa],
        tarifa_actual=actual,
        tarifa_renovacion=renovacion,
    )
    assert informe.impacto_renovacion is not None
    assert informe.impacto_renovacion.sobrecoste_anual_eur > 200.0
    assert informe.impacto_renovacion.sobrecoste_porcentaje > 20.0
    assert informe.impacto_renovacion.mejor_alternativa is not None
    assert informe.impacto_renovacion.mejor_alternativa.tarifa.id == "alt"
    assert informe.impacto_renovacion.ahorro_cambiando_vs_renovacion_anio_1_eur > 200.0
    # Comprobar que cada resultado incluye también la diferencia frente a la tarifa actual
    por_id = {r.tarifa.id: r for r in informe.resultados}
    assert por_id["actual"].diferencia_vs_actual_anio_1_eur == 0.0
    assert por_id["renov"].diferencia_vs_actual_anio_1_eur == pytest.approx(
        informe.impacto_renovacion.sobrecoste_anual_eur, abs=0.01
    )
    assert por_id["alt"].diferencia_vs_actual_anio_1_eur is not None

    rec = optimizar_potencia(perfil, tarifa_referencia=renovacion)
    assert rec is not None
    assert rec.potencia_recomendada_p1_kw == 3.6  # ceil(3.1 * 1.15 * 10) / 10 = 3.6
    assert rec.ahorro_anual_estimado_eur > 50.0
    assert len(informe.sensibilidad) == 5

    # Comprobación directa de analizar_renovacion
    directo = analizar_renovacion(actual, renovacion, perfil)
    assert directo.sobrecoste_mensual_eur == pytest.approx(
        directo.sobrecoste_anual_eur / 12.0, abs=0.02
    )


def test_precio_potencia_diario_se_convierte_a_anual() -> None:
    tarifa = Tarifa(
        id="pot_diaria",
        comercializadora="Test",
        nombre="Potencia diaria",
        tipo=TipoTarifa.FIJA_UN_PRECIO,
        precio_potencia_p1_dia=0.08,
        precio_potencia_p2_dia=0.02,
        precio_energia_p1_kwh=0.12,
    )
    assert tarifa.precio_potencia_p1_anio == pytest.approx(29.2, abs=0.001)
    assert tarifa.precio_potencia_p2_anio == pytest.approx(7.3, abs=0.001)
