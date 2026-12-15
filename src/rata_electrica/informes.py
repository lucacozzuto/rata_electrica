"""Presentación de informes en consola (Rich), Markdown y JSON."""

from __future__ import annotations

import json
from pathlib import Path

from rich.console import Console
from rich.markdown import Markdown
from rich.panel import Panel
from rich.table import Table

from rata_electrica.modelos import InformeComparativo


def imprimir_informe_consola(
    informe: InformeComparativo,
    *,
    top: int = 12,
    consola: Console | None = None,
) -> None:
    """Muestra un resumen claro y visual del informe determinista (y evaluación LLM) en consola."""
    c = consola or Console()
    p = informe.perfil
    reparto = p.reparto_anual_estimado

    resumen = (
        f"[bold]Fuente:[/bold] {p.fuente} ({p.fecha_inicio} a {p.fecha_fin}, {p.dias_reales} días)\n"
        f"[bold]Código postal:[/bold] {p.codigo_postal}  |  "
        f"[bold]Potencia contratada:[/bold] P1 {p.potencia_p1_kw:.2f} kW / P2 {p.potencia_p2_kw:.2f} kW\n"
        f"[bold]Consumo anual estimado:[/bold] {p.kwh_anual_estimado:.2f} kWh "
        f"(P1 Punta: {reparto[0]:.1f} | P2 Llano: {reparto[1]:.1f} | P3 Valle: {reparto[2]:.1f})"
    )
    c.print(Panel(resumen, title="Perfil de consumo 2.0TD", border_style="cyan"))

    if informe.impacto_renovacion is not None:
        ir = informe.impacto_renovacion
        color = "red" if ir.sobrecoste_anual_eur > 0 else "green"
        signo = "+" if ir.sobrecoste_anual_eur >= 0 else ""
        texto_ren = (
            f"[bold]Tarifa actual:[/bold] {ir.tarifa_actual.tarifa.comercializadora} — "
            f"{ir.tarifa_actual.tarifa.nombre} ([bold]{ir.tarifa_actual.anio_1.total_anual_eur:.2f} €/año[/bold])\n"
            f"[bold]Renovación propuesta:[/bold] {ir.tarifa_renovacion.tarifa.comercializadora} — "
            f"{ir.tarifa_renovacion.tarifa.nombre} ([bold]{ir.tarifa_renovacion.anio_1.total_anual_eur:.2f} €/año[/bold])\n"
            f"[bold]Impacto anual:[/bold] [{color}]{signo}{ir.sobrecoste_anual_eur:.2f} €/año "
            f"({signo}{ir.sobrecoste_mensual_eur:.2f} €/mes | {signo}{ir.sobrecoste_porcentaje:.1f} %)[/{color}]"
        )
        if (
            ir.mejor_alternativa is not None
            and ir.ahorro_cambiando_vs_renovacion_anio_1_eur is not None
        ):
            texto_ren += (
                f"\n[bold]Mejor alternativa vs renovación:[/bold] "
                f"{ir.mejor_alternativa.tarifa.comercializadora} — {ir.mejor_alternativa.tarifa.nombre} "
                f"([green]ahorro Año 1: {ir.ahorro_cambiando_vs_renovacion_anio_1_eur:.2f} €/año[/green])"
            )
        c.print(Panel(texto_ren, title="Simulación de renovación", border_style=color))

    tabla = Table(
        title=f"Comparativa determinista de tarifas (Top {min(top, len(informe.resultados))})"
    )
    tabla.add_column("#", justify="right", style="dim")
    tabla.add_column("Comercializadora", style="bold")
    tabla.add_column("Oferta")
    tabla.add_column("Tipo")
    tabla.add_column("Año 1 (€)", justify="right", style="green")
    tabla.add_column("€/mes", justify="right")
    tabla.add_column("Año 2 (€)", justify="right")
    tabla.add_column("vs Actual (€)", justify="right")
    tabla.add_column("Ahorro A1 (€)", justify="right")
    tabla.add_column("Perm.", justify="center")

    for idx, r in enumerate(informe.resultados[:top], start=1):
        vs_actual_str = (
            f"{r.diferencia_vs_actual_anio_1_eur:+.2f}"
            if r.diferencia_vs_actual_anio_1_eur is not None
            else "-"
        )
        ahorro_str = (
            f"{r.ahorro_vs_referencia_anio_1_eur:+.2f}"
            if r.ahorro_vs_referencia_anio_1_eur is not None
            else "-"
        )
        perm_str = "Sí" if r.tarifa.permanencia else "No"
        tabla.add_row(
            str(idx),
            r.tarifa.comercializadora,
            r.tarifa.nombre,
            str(r.tarifa.tipo),
            f"{r.anio_1.total_anual_eur:.2f}",
            f"{r.anio_1.media_mensual_eur:.2f}",
            f"{r.anio_2.total_anual_eur:.2f}",
            vs_actual_str,
            ahorro_str,
            perm_str,
        )
    c.print(tabla)

    if informe.recomendacion_potencia is not None:
        rp = informe.recomendacion_potencia
        c.print(
            Panel(
                rp.comentario, title="Optimización de potencia (maxímetro)", border_style="yellow"
            )
        )

    if informe.sensibilidad:
        ts = Table(title="Análisis de sensibilidad (coste Año 1 en €)")
        ts.add_column("Escenario", style="bold")
        claves = list(informe.sensibilidad[0].totales_por_tarifa_eur.keys())
        for clave in claves:
            ts.add_column(clave[:28], justify="right")
        for punto in informe.sensibilidad:
            ts.add_row(
                punto.etiqueta,
                *[f"{punto.totales_por_tarifa_eur.get(k, 0.0):.2f}" for k in claves],
            )
        c.print(ts)

    if informe.avisos:
        c.print(
            Panel(
                "\n".join(f"• {a}" for a in informe.avisos),
                title="Avisos importantes",
                border_style="magenta",
            )
        )

    if informe.evaluacion_llm:
        c.print(
            Panel(
                Markdown(informe.evaluacion_llm),
                title="Evaluación cualitativa (LLM)",
                border_style="blue",
            )
        )


def exportar_informe_json(
    informe: InformeComparativo,
    ruta: Path | str,
    *,
    incluir_horarios: bool = False,
) -> Path:
    """Exporta el informe determinista a JSON (sin los 8.760 registros horarios por defecto)."""
    destino = Path(ruta)
    destino.parent.mkdir(parents=True, exist_ok=True)
    datos = informe.model_dump(mode="json")
    if not incluir_horarios:
        datos["perfil"]["registros_horarios"] = []
    destino.write_text(json.dumps(datos, ensure_ascii=False, indent=2), encoding="utf-8")
    return destino


def exportar_informe_markdown(
    informe: InformeComparativo,
    ruta: Path | str,
    *,
    top: int = 15,
) -> Path:
    """Exporta el informe completo en formato Markdown legible."""
    destino = Path(ruta)
    destino.parent.mkdir(parents=True, exist_ok=True)
    p = informe.perfil
    reparto = p.reparto_anual_estimado

    lineas: list[str] = [
        "# Informe comparativo de tarifas eléctricas (2.0TD)",
        "",
        f"_Generado el {informe.generado_en.strftime('%Y-%m-%d %H:%M UTC')}_",
        "",
        "## 1. Perfil de consumo",
        "",
        f"- **Fuente:** `{p.fuente}`",
        f"- **Periodo analizado:** `{p.fecha_inicio.isoformat()}` a `{p.fecha_fin.isoformat()}` ({p.dias_reales} días)",
        f"- **Código postal:** `{p.codigo_postal}`",
        f"- **Potencia contratada:** P1 `{p.potencia_p1_kw:.2f} kW` / P2 `{p.potencia_p2_kw:.2f} kW`",
        f"- **Consumo anual estimado:** `{p.kwh_anual_estimado:.2f} kWh` "
        f"(P1 Punta: `{reparto[0]:.1f} kWh`, P2 Llano: `{reparto[1]:.1f} kWh`, P3 Valle: `{reparto[2]:.1f} kWh`)",
        "",
    ]

    if informe.impacto_renovacion is not None:
        ir = informe.impacto_renovacion
        signo = "+" if ir.sobrecoste_anual_eur >= 0 else ""
        lineas.extend(
            [
                "## 2. Impacto de la renovación",
                "",
                f"- **Tarifa actual:** {ir.tarifa_actual.tarifa.comercializadora} — {ir.tarifa_actual.tarifa.nombre} (`{ir.tarifa_actual.anio_1.total_anual_eur:.2f} €/año`)",
                f"- **Renovación propuesta:** {ir.tarifa_renovacion.tarifa.comercializadora} — {ir.tarifa_renovacion.tarifa.nombre} (`{ir.tarifa_renovacion.anio_1.total_anual_eur:.2f} €/año`)",
                f"- **Sobrecoste anual:** `{signo}{ir.sobrecoste_anual_eur:.2f} €/año` (`{signo}{ir.sobrecoste_mensual_eur:.2f} €/mes`, `{signo}{ir.sobrecoste_porcentaje:.1f} %`)",
                f"- **Sobrecoste acumulado 2 años:** `{signo}{ir.sobrecoste_acumulado_2_anios_eur:.2f} €`",
            ]
        )
        if (
            ir.mejor_alternativa is not None
            and ir.ahorro_cambiando_vs_renovacion_anio_1_eur is not None
        ):
            lineas.append(
                f"- **Mejor alternativa:** {ir.mejor_alternativa.tarifa.comercializadora} — "
                f"{ir.mejor_alternativa.tarifa.nombre} (ahorro Año 1 vs renovación: "
                f"`{ir.ahorro_cambiando_vs_renovacion_anio_1_eur:.2f} €/año`)"
            )
        lineas.append("")

    lineas.extend(
        [
            "## 3. Ranking determinista de tarifas",
            "",
            "| # | Comercializadora | Oferta | Tipo | Año 1 (€) | €/mes | Año 2 (€) | vs Actual (€) | Ahorro A1 (€) | Permanencia |",
            "|---:|---|---|---|---:|---:|---:|---:|---:|---|",
        ]
    )
    for idx, r in enumerate(informe.resultados[:top], start=1):
        vs_actual_str = (
            f"{r.diferencia_vs_actual_anio_1_eur:+.2f}"
            if r.diferencia_vs_actual_anio_1_eur is not None
            else "-"
        )
        ahorro_str = (
            f"{r.ahorro_vs_referencia_anio_1_eur:+.2f}"
            if r.ahorro_vs_referencia_anio_1_eur is not None
            else "-"
        )
        perm = (
            f"Sí ({r.tarifa.penalizacion_permanencia_eur:.0f} €)" if r.tarifa.permanencia else "No"
        )
        lineas.append(
            f"| {idx} | {r.tarifa.comercializadora} | {r.tarifa.nombre} | {r.tarifa.tipo} | "
            f"{r.anio_1.total_anual_eur:.2f} | {r.anio_1.media_mensual_eur:.2f} | "
            f"{r.anio_2.total_anual_eur:.2f} | {vs_actual_str} | {ahorro_str} | {perm} |"
        )

    if informe.recomendacion_potencia is not None:
        lineas.extend(
            [
                "",
                "## 4. Optimización de potencia (maxímetro)",
                "",
                informe.recomendacion_potencia.comentario,
            ]
        )

    if informe.sensibilidad:
        claves = list(informe.sensibilidad[0].totales_por_tarifa_eur.keys())
        cabecera = "| Escenario | " + " | ".join(claves) + " |"
        sep = "|---|" + "|".join(["---:"] * len(claves)) + "|"
        lineas.extend(["", "## 5. Análisis de sensibilidad (Año 1 en €)", "", cabecera, sep])
        for punto in informe.sensibilidad:
            vals = " | ".join(f"{punto.totales_por_tarifa_eur.get(k, 0.0):.2f}" for k in claves)
            lineas.append(f"| {punto.etiqueta} | {vals} |")

    if informe.avisos:
        lineas.extend(["", "## Avisos", ""])
        for aviso in informe.avisos:
            lineas.append(f"- {aviso}")

    if informe.evaluacion_llm:
        lineas.extend(["", "## Evaluación cualitativa (LLM)", "", informe.evaluacion_llm])

    destino.write_text("\n".join(lineas) + "\n", encoding="utf-8")
    return destino
