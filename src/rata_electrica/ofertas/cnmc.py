"""Cliente para el Comparador Oficial de Ofertas de la CNMC (mercado libre y regulado)."""

from __future__ import annotations

from dataclasses import dataclass, field

from comparador_luz_gas import Consulta, comparar

from rata_electrica.modelos import PerfilConsumo, Tarifa, TipoTarifa


@dataclass
class ResultadoCNMC:
    """Resultado normalizado de la consulta al Comparador Oficial de la CNMC."""

    ofertas: list[Tarifa]
    comercializadoras: list[str] = field(default_factory=list)
    grandes_ausentes: list[str] = field(default_factory=list)
    aviso_cobertura: str = ""


def consultar_ofertas_cnmc(
    perfil: PerfilConsumo,
    *,
    sin_permanencia: bool = False,
    sin_servicios_adicionales: bool = False,
    sin_revision_precios: bool = False,
    limite: int = 20,
    timeout: float = 90.0,
) -> ResultadoCNMC:
    """Consulta el comparador oficial de la CNMC usando el reparto real P1/P2/P3 del perfil."""
    reparto_raw = perfil.reparto_anual_estimado
    # La API de la CNMC exige enteros exactos cuya suma coincida con consumo_anual_luz (si no, devuelve HTTP 400)
    consumo_int = max(1, round(perfil.kwh_anual_estimado))
    p1_int = round(reparto_raw[0])
    p2_int = round(reparto_raw[1])
    p3_int = max(0, consumo_int - p1_int - p2_int)
    if p1_int + p2_int > consumo_int:
        p1_int = round(consumo_int * (reparto_raw[0] / max(1e-9, sum(reparto_raw))))
        p2_int = max(0, consumo_int - p1_int)
        p3_int = 0

    consulta = Consulta(
        codigo_postal=perfil.codigo_postal,
        consumo_anual_luz=consumo_int,
        potencia=round(perfil.potencia_maxima_contratada, 2),
        suministro="luz",
        franjas=(p1_int, p2_int, p3_int),
        vivienda=True,
        tarifa=4,  # Peaje 2.0TD doméstico
        permanencia=1 if sin_permanencia else 2,
        servicios_adicionales=1 if sin_servicios_adicionales else 2,
        revision_precios=1 if sin_revision_precios else 2,
    )

    res = comparar(consulta, timeout=timeout)

    ofertas_norm: list[Tarifa] = []
    for o in res.ofertas[:limite]:
        notas_condiciones: list[str] = []
        if o.permanencia:
            notas_condiciones.append(
                f"Con permanencia (penalización estimada CNMC: {o.penalizacion_estimada:.2f} €)."
            )
        else:
            notas_condiciones.append("Sin permanencia.")
        if o.servicios_adicionales:
            notas_condiciones.append("Incluye servicios adicionales vinculados.")
        if o.solo_nuevos_clientes:
            notas_condiciones.append("Promoción restringida a nuevos clientes.")
        if o.verde:
            notas_condiciones.append("Energía 100 % renovable con Garantía de Origen.")
        if o.importe_segundo_anio > o.importe_primer_anio + 1.0:
            salto = o.importe_segundo_anio - o.importe_primer_anio
            notas_condiciones.append(
                f"Sube {salto:.2f} €/año en el segundo año (fin de descuento promocional)."
            )

        ofertas_norm.append(
            Tarifa(
                id=f"cnmc_{o.id_oferta}",
                comercializadora=o.comercializadora,
                nombre=o.oferta,
                tipo=TipoTarifa.ESTIMACION_CNMC,
                fuente="cnmc_comparador",
                importe_cnmc_anio_1=round(float(o.importe_primer_anio), 2),
                importe_cnmc_anio_2=round(float(o.importe_segundo_anio), 2),
                permanencia=bool(o.permanencia),
                penalizacion_permanencia_eur=round(float(o.penalizacion_estimada), 2),
                tiene_servicios_adicionales=bool(o.servicios_adicionales),
                solo_nuevos_clientes=bool(o.solo_nuevos_clientes),
                energia_verde=bool(o.verde),
                validez=o.validez,
                condiciones_texto=" ".join(notas_condiciones),
            )
        )

    return ResultadoCNMC(
        ofertas=ofertas_norm,
        comercializadoras=list(res.comercializadoras),
        grandes_ausentes=list(res.grandes_ausentes),
        aviso_cobertura=res.aviso_cobertura,
    )
