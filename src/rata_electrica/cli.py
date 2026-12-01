"""Interfaz de línea de comandos (CLI) en español para `rata-electrica`."""

from __future__ import annotations

import csv
import json
import os
from datetime import date
from pathlib import Path
from typing import Annotated

import typer
from dotenv import load_dotenv
from rich.console import Console

from rata_electrica.calculo import generar_informe_comparativo
from rata_electrica.consumos import (
    ClienteDatadis,
    ErrorDatadis,
    cargar_csvs_distribuidora,
    cargar_factura,
    perfil_desde_facturas,
    tarifa_actual_desde_factura,
)
from rata_electrica.informes import (
    exportar_informe_json,
    exportar_informe_markdown,
    imprimir_informe_consola,
)
from rata_electrica.llm import (
    ConfiguracionLLM,
    ErrorLLM,
    EvaluadorLLM,
    generar_archivo_prompt_chat,
)
from rata_electrica.modelos import InformeComparativo, PerfilConsumo, Tarifa
from rata_electrica.ofertas import (
    URL_CATALOGO_COMUNIDAD_DEFECTO,
    ClientePVPC,
    ErrorCatalogo,
    ErrorPVPC,
    cargar_catalogo_tarifas,
    cargar_escenario_yaml,
    consultar_ofertas_cnmc,
    crear_tarifa_pvpc_regulada,
)

app = typer.Typer(
    name="rata-electrica",
    help=(
        "Comparador y simulador de tarifas eléctricas domésticas 2.0TD en España "
        "(Datadis/e-distribución, CNMC, PVPC REE, motor determinista y evaluación LLM)."
    ),
    no_args_is_help=True,
)
consola = Console()


def _cargar_entorno() -> None:
    load_dotenv(override=False)


def _exportar_perfil_csv(perfil: PerfilConsumo, ruta: Path) -> None:
    ruta.parent.mkdir(parents=True, exist_ok=True)
    with ruta.open("w", encoding="utf-8", newline="") as fh:
        escritor = csv.writer(fh, delimiter=";")
        escritor.writerow(
            ["CUPS", "Fecha", "Hora", "Consumo_kWh", "Periodo_2TD", "Metodo_obtencion"]
        )
        for reg in perfil.registros_horarios:
            escritor.writerow(
                [
                    reg.cups or perfil.cups or "",
                    reg.fecha.strftime("%d/%m/%Y"),
                    reg.hora + 1,
                    f"{reg.kwh:.4f}".replace(".", ","),
                    str(reg.periodo or ""),
                    reg.metodo_obtencion or "Real",
                ]
            )


@app.command("descargar-datadis")
def cmd_descargar_datadis(
    cups: Annotated[
        str | None,
        typer.Option(
            "--cups", help="CUPS a consultar (si se omite, toma el primero de la cuenta)."
        ),
    ] = None,
    desde: Annotated[
        str | None,
        typer.Option("--desde", help="Fecha de inicio YYYY-MM-DD (por defecto: hace 12 meses)."),
    ] = None,
    hasta: Annotated[
        str | None,
        typer.Option("--hasta", help="Fecha de fin YYYY-MM-DD (por defecto: hoy)."),
    ] = None,
    salida_csv: Annotated[
        Path,
        typer.Option("--salida-csv", help="Archivo CSV local donde guardar los consumos horarios."),
    ] = Path("datos_privados/consumo_datadis.csv"),
    sin_cache: Annotated[
        bool,
        typer.Option(
            "--sin-cache", help="Ignora la caché local y consulta directamente a Datadis."
        ),
    ] = False,
) -> None:
    """Descarga el último año de consumos horarios y maxímetro desde la API oficial de Datadis."""
    _cargar_entorno()
    usuario = os.getenv("DATADIS_USERNAME", "").strip()
    clave = os.getenv("DATADIS_PASSWORD", "").strip()
    cups_obj = cups or os.getenv("DATADIS_CUPS", "").strip() or None

    if not usuario or not clave:
        consola.print(
            "[red]Faltan credenciales de Datadis.[/red] Define DATADIS_USERNAME (NIF/NIE) "
            "y DATADIS_PASSWORD en tu archivo .env."
        )
        raise typer.Exit(code=1)

    f_ini = date.fromisoformat(desde) if desde else None
    f_fin = date.fromisoformat(hasta) if hasta else None

    try:
        with ClienteDatadis(usuario, clave) as cliente:
            perfil = cliente.descargar_perfil_anual(
                cups=cups_obj,
                fecha_inicio=f_ini,
                fecha_fin=f_fin,
                usar_cache=not sin_cache,
            )
    except ErrorDatadis as exc:
        consola.print(f"[red]Error de Datadis:[/red] {exc}")
        raise typer.Exit(code=1) from exc

    _exportar_perfil_csv(perfil, salida_csv)
    consola.print(
        f"[green]Descarga completada:[/green] {len(perfil.registros_horarios)} horas "
        f"({perfil.fecha_inicio} a {perfil.fecha_fin}, {perfil.kwh_total:.2f} kWh) "
        f"guardadas en [bold]{salida_csv}[/bold]."
    )


@app.command("leer-factura")
def cmd_leer_factura(
    entrada: Annotated[
        str,
        typer.Argument(
            help="Ruta a factura (.pdf, .yaml, .json) o URL del código QR oficial CNMC."
        ),
    ],
) -> None:
    """Extrae e imprime los datos estructurados de una factura eléctrica española."""
    try:
        factura = cargar_factura(entrada)
    except Exception as exc:
        consola.print(f"[red]No se pudo leer la factura:[/red] {exc}")
        raise typer.Exit(code=1) from exc

    consola.print_json(factura.model_dump_json(indent=2))


@app.command("ofertas-cnmc")
def cmd_ofertas_cnmc(
    codigo_postal: Annotated[
        str, typer.Option("--cp", help="Código postal (5 dígitos).")
    ] = "28013",
    consumo_anual: Annotated[
        float, typer.Option("--consumo", help="Consumo anual en kWh.")
    ] = 3000.0,
    potencia: Annotated[
        float, typer.Option("--potencia", help="Potencia contratada en kW.")
    ] = 3.45,
    sin_permanencia: Annotated[
        bool, typer.Option("--sin-permanencia", help="Filtrar solo tarifas sin permanencia.")
    ] = False,
    sin_servicios: Annotated[
        bool,
        typer.Option("--sin-servicios", help="Filtrar solo tarifas sin servicios adicionales."),
    ] = False,
    top: Annotated[int, typer.Option("--top", help="Número de ofertas a mostrar.")] = 10,
) -> None:
    """Consulta en directo el Comparador Oficial de la CNMC para un perfil básico."""
    perfil = PerfilConsumo(
        fuente="manual_cli",
        codigo_postal=codigo_postal,
        potencia_p1_kw=potencia,
        potencia_p2_kw=potencia,
        fecha_inicio=date(date.today().year - 1, 1, 1),
        fecha_fin=date(date.today().year - 1, 12, 31),
        dias_reales=365,
        kwh_p1=round(consumo_anual * 0.29, 2),
        kwh_p2=round(consumo_anual * 0.26, 2),
        kwh_p3=round(consumo_anual * 0.45, 2),
    )
    res_cnmc = consultar_ofertas_cnmc(
        perfil,
        sin_permanencia=sin_permanencia,
        sin_servicios_adicionales=sin_servicios,
        limite=top,
    )
    avisos = [res_cnmc.aviso_cobertura] if res_cnmc.aviso_cobertura else []
    if res_cnmc.grandes_ausentes:
        avisos.append(
            f"Grandes comercializadoras ausentes en este resultado CNMC: {', '.join(res_cnmc.grandes_ausentes)}"
        )
    informe = generar_informe_comparativo(perfil, res_cnmc.ofertas, avisos=avisos)
    imprimir_informe_consola(informe, top=top, consola=consola)


@app.command("comparar")
def cmd_comparar(
    csv_consumo: Annotated[
        list[Path] | None,
        typer.Option(
            "--csv",
            help="Uno o varios CSV horarios (o carpeta) de e-distribución, Datadis, i-DE o UFD.",
        ),
    ] = None,
    solo_ultimo_anio: Annotated[
        bool,
        typer.Option(
            "--solo-ultimo-anio/--todo-historico",
            help="Toma únicamente los últimos 365 días del histórico (por defecto activo).",
        ),
    ] = True,
    usar_datadis: Annotated[
        bool,
        typer.Option(
            "--datadis", help="Descarga el consumo horario directamente desde Datadis API."
        ),
    ] = False,
    facturas: Annotated[
        list[str] | None,
        typer.Option(
            "--factura",
            help="Ruta a factura (.pdf/.yaml/.json) o URL QR CNMC (puede repetirse).",
        ),
    ] = None,
    escenario: Annotated[
        Path | None,
        typer.Option(
            "--escenario",
            help="Archivo YAML con tarifa actual, propuesta de renovación y ofertas personalizadas.",
        ),
    ] = None,
    codigo_postal: Annotated[
        str | None,
        typer.Option("--cp", help="Sobrescribe el código postal (5 dígitos)."),
    ] = None,
    potencia_p1: Annotated[
        float | None,
        typer.Option("--potencia-p1", help="Sobrescribe la potencia contratada P1 (kW)."),
    ] = None,
    potencia_p2: Annotated[
        float | None,
        typer.Option("--potencia-p2", help="Sobrescribe la potencia contratada P2 (kW)."),
    ] = None,
    consultar_cnmc: Annotated[
        bool,
        typer.Option("--cnmc/--sin-cnmc", help="Incluye ofertas en directo del Comparador CNMC."),
    ] = False,
    incluir_pvpc: Annotated[
        bool,
        typer.Option("--pvpc/--sin-pvpc", help="Incluye simulación PVPC 2.0TD con precios REE."),
    ] = False,
    incluir_comunidad: Annotated[
        bool,
        typer.Option(
            "--comunidad/--sin-comunidad",
            help="Incluye el catálogo JSON comunitario actualizado (grandes ausentes de la CNMC).",
        ),
    ] = False,
    catalogo_url: Annotated[
        list[str] | None,
        typer.Option(
            "--catalogo-url",
            help="URL remota o archivo JSON local de catálogo de tarifas (puede repetirse).",
        ),
    ] = None,
    sin_permanencia: Annotated[
        bool,
        typer.Option("--sin-permanencia", help="Filtra en CNMC solo ofertas sin permanencia."),
    ] = False,
    ordenar_por: Annotated[
        str,
        typer.Option("--ordenar-por", help="Criterio de orden: anio_1, anio_2 o media_2_anios."),
    ] = "anio_1",
    top: Annotated[int, typer.Option("--top", help="Número de ofertas a mostrar.")] = 12,
    usar_llm: Annotated[
        bool,
        typer.Option("--llm", help="Evalúa los resultados deterministas vía API del LLM (.env)."),
    ] = False,
    exportar_prompt_llm: Annotated[
        Path | None,
        typer.Option(
            "--exportar-prompt-llm",
            help="Genera un archivo Markdown autosuficiente para pegar o subir a un chat LLM.",
        ),
    ] = None,
    salida_md: Annotated[
        Path | None,
        typer.Option("--salida-md", help="Guarda el informe completo en Markdown."),
    ] = None,
    salida_json: Annotated[
        Path | None,
        typer.Option("--salida-json", help="Guarda el informe determinista en JSON."),
    ] = None,
) -> None:
    """Ejecuta la comparativa determinista, simulación de renovación y evaluación LLM."""
    _cargar_entorno()
    avisos: list[str] = []
    tarifa_actual: Tarifa | None = None
    tarifa_renovacion: Tarifa | None = None
    ofertas_candidatas: list[Tarifa] = []
    parametros_fiscales = None
    notas_usuario = ""

    # 1. Cargar escenario YAML (actual, renovación, ofertas custom, impuestos)
    if escenario is not None:
        cfg_esc = cargar_escenario_yaml(escenario)
        tarifa_actual = cfg_esc.tarifa_actual
        tarifa_renovacion = cfg_esc.tarifa_renovacion
        ofertas_candidatas.extend(cfg_esc.ofertas_personalizadas)
        parametros_fiscales = cfg_esc.parametros_fiscales
        notas_usuario = cfg_esc.notas_usuario

    # 2. Cargar facturas (si se proporcionan) para perfil o para extraer tarifa actual
    facturas_cargadas = [cargar_factura(f) for f in (facturas or [])]
    if facturas_cargadas and tarifa_actual is None:
        tarifa_actual = tarifa_actual_desde_factura(facturas_cargadas[-1])

    # 3. Construir perfil de consumo (prioridad: Datadis > CSV horario > Facturas)
    perfil: PerfilConsumo | None = None
    if usar_datadis:
        usuario = os.getenv("DATADIS_USERNAME", "").strip()
        clave = os.getenv("DATADIS_PASSWORD", "").strip()
        cups_env = os.getenv("DATADIS_CUPS", "").strip() or None
        if not usuario or not clave:
            consola.print("[red]Faltan DATADIS_USERNAME / DATADIS_PASSWORD en .env.[/red]")
            raise typer.Exit(code=1)
        try:
            with ClienteDatadis(usuario, clave) as cliente:
                perfil = cliente.descargar_perfil_anual(cups=cups_env)
        except ErrorDatadis as exc:
            consola.print(f"[red]Error de Datadis:[/red] {exc}")
            raise typer.Exit(code=1) from exc
    elif csv_consumo:
        cp_base = codigo_postal or (
            facturas_cargadas[-1].codigo_postal if facturas_cargadas else "28001"
        )
        p1_base = potencia_p1 or (
            facturas_cargadas[-1].potencia_p1_kw if facturas_cargadas else 3.45
        )
        p2_base = potencia_p2 or (
            facturas_cargadas[-1].potencia_p2_kw if facturas_cargadas else p1_base
        )
        perfil = cargar_csvs_distribuidora(
            csv_consumo,
            codigo_postal=cp_base,
            potencia_p1_kw=p1_base,
            potencia_p2_kw=p2_base,
            solo_ultimo_anio=solo_ultimo_anio,
        )
    elif facturas_cargadas:
        perfil = perfil_desde_facturas(facturas_cargadas)
    else:
        consola.print(
            "[red]Debes indicar una fuente de consumo:[/red] --csv, --datadis o --factura."
        )
        raise typer.Exit(code=1)

    # Sobrescrituras explícitas de CP / potencias
    updates: dict[str, object] = {}
    if codigo_postal:
        updates["codigo_postal"] = codigo_postal
    if potencia_p1 is not None:
        updates["potencia_p1_kw"] = potencia_p1
    if potencia_p2 is not None:
        updates["potencia_p2_kw"] = potencia_p2
    if updates:
        perfil = perfil.model_copy(update=updates)

    # 4. Ofertas oficiales CNMC (si se activa --cnmc)
    if consultar_cnmc:
        try:
            res_cnmc = consultar_ofertas_cnmc(
                perfil,
                sin_permanencia=sin_permanencia,
                limite=max(top, 15),
            )
            ofertas_candidatas.extend(res_cnmc.ofertas)
            if res_cnmc.grandes_ausentes:
                avisos.append(
                    "Grandes comercializadoras ausentes en el resultado de la CNMC: "
                    + ", ".join(res_cnmc.grandes_ausentes)
                )
        except Exception as exc:
            avisos.append(f"No se pudo consultar la API del Comparador CNMC: {exc}")

    # 4b. Catálogos comunitarios o personalizados (--comunidad / --catalogo-url)
    catalogos_a_cargar = list(catalogo_url or [])
    if incluir_comunidad and URL_CATALOGO_COMUNIDAD_DEFECTO not in catalogos_a_cargar:
        catalogos_a_cargar.append(URL_CATALOGO_COMUNIDAD_DEFECTO)

    for origen_cat in catalogos_a_cargar:
        try:
            res_cat = cargar_catalogo_tarifas(origen_cat)
            ofertas_cat = (
                [o for o in res_cat.ofertas if not o.permanencia]
                if sin_permanencia
                else res_cat.ofertas
            )
            ofertas_candidatas.extend(ofertas_cat)
            if res_cat.actualizado_en:
                avisos.append(
                    f"Catálogo comunitario ({len(ofertas_cat)} ofertas) actualizado el {res_cat.actualizado_en}."
                )
        except (ErrorCatalogo, FileNotFoundError, ValueError) as exc:
            avisos.append(f"No se pudo cargar el catálogo '{origen_cat}': {exc}")

    # 5. Precios horarios PVPC desde REE/ESIOS (si se activa --pvpc o hay tarifa PVPC/indexada)
    precios_pvpc: dict[str, float] | None = None
    necesita_pvpc = incluir_pvpc or any(
        t.tipo in ("pvpc", "indexada")
        for t in [
            *ofertas_candidatas,
            *([tarifa_actual] if tarifa_actual else []),
            *([tarifa_renovacion] if tarifa_renovacion else []),
        ]
    )
    if incluir_pvpc and not any(t.id == "pvpc_regulada_2td" for t in ofertas_candidatas):
        ofertas_candidatas.append(crear_tarifa_pvpc_regulada())

    if necesita_pvpc:
        esios_token = os.getenv("ESIOS_TOKEN", "").strip() or None
        try:
            with ClientePVPC(esios_token=esios_token) as cli_pvpc:
                precios_pvpc = cli_pvpc.obtener_precios_horarios(
                    perfil.fecha_inicio,
                    perfil.fecha_fin,
                )
        except ErrorPVPC as exc:
            avisos.append(
                f"No se pudieron descargar precios horarios PVPC de REE ({exc}); "
                "se usa precio medio de referencia."
            )

    if not ofertas_candidatas and tarifa_actual is None and tarifa_renovacion is None:
        consola.print("[red]No hay tarifas para evaluar.[/red] Añade --escenario, --cnmc o --pvpc.")
        raise typer.Exit(code=1)

    # 6. Motor determinista completo
    informe = generar_informe_comparativo(
        perfil,
        ofertas_candidatas,
        tarifa_actual=tarifa_actual,
        tarifa_renovacion=tarifa_renovacion,
        fiscal=parametros_fiscales,
        precios_horarios_pvpc=precios_pvpc,
        ordenar_por=ordenar_por,
        avisos=avisos,
    )

    # 7. Evaluación opcional vía API del LLM
    if usar_llm:
        cfg_llm = ConfiguracionLLM.desde_entorno()
        try:
            with EvaluadorLLM(cfg_llm) as evaluador:
                texto_llm = evaluador.evaluar(informe, top_n=top, notas_usuario=notas_usuario)
                informe = informe.model_copy(update={"evaluacion_llm": texto_llm})
        except ErrorLLM as exc:
            consola.print(f"[yellow]Aviso LLM:[/yellow] {exc}")

    # 8. Salidas (consola, archivo prompt chat LLM, Markdown, JSON)
    imprimir_informe_consola(informe, top=top, consola=consola)

    if exportar_prompt_llm is not None:
        ruta_prompt = generar_archivo_prompt_chat(
            informe,
            exportar_prompt_llm,
            top_n=top,
            notas_usuario=notas_usuario,
        )
        consola.print(
            f"[green]Archivo para chat LLM guardado en:[/green] [bold]{ruta_prompt}[/bold] "
            "(listo para subir o copiar/pegar en ChatGPT, Claude o Gemini)."
        )

    if salida_md is not None:
        ruta_md = exportar_informe_markdown(informe, salida_md, top=top)
        consola.print(f"[green]Informe Markdown guardado en:[/green] [bold]{ruta_md}[/bold]")

    if salida_json is not None:
        ruta_json = exportar_informe_json(informe, salida_json)
        consola.print(f"[green]Informe JSON guardado en:[/green] [bold]{ruta_json}[/bold]")


@app.command("evaluar-llm")
def cmd_evaluar_llm(
    informe_json: Annotated[
        Path,
        typer.Argument(
            help="Ruta al archivo JSON generado previamente por `comparar --salida-json`."
        ),
    ],
    invocar_api: Annotated[
        bool,
        typer.Option("--api/--solo-archivo", help="Invoca la API del LLM configurado en .env."),
    ] = True,
    salida_prompt: Annotated[
        Path | None,
        typer.Option(
            "--salida-prompt",
            help="Genera también el archivo Markdown listo para leer/subir en un chat LLM.",
        ),
    ] = Path("salida/prompt_para_llm.md"),
    notas: Annotated[
        str,
        typer.Option("--notas", help="Contexto personal adicional para el LLM."),
    ] = "",
) -> None:
    """Evalúa un informe determinista existente vía API y/o genera el archivo para chat LLM."""
    _cargar_entorno()
    if not informe_json.exists():
        consola.print(f"[red]No existe el archivo:[/red] {informe_json}")
        raise typer.Exit(code=1)

    informe = InformeComparativo.model_validate(
        json.loads(informe_json.read_text(encoding="utf-8"))
    )

    if salida_prompt is not None:
        ruta_p = generar_archivo_prompt_chat(informe, salida_prompt, notas_usuario=notas)
        consola.print(f"[green]Prompt para chat LLM generado en:[/green] [bold]{ruta_p}[/bold]")

    if invocar_api:
        cfg_llm = ConfiguracionLLM.desde_entorno()
        try:
            with EvaluadorLLM(cfg_llm) as evaluador:
                texto = evaluador.evaluar(informe, notas_usuario=notas)
        except ErrorLLM as exc:
            consola.print(f"[red]Error al llamar al LLM:[/red] {exc}")
            raise typer.Exit(code=1) from exc
        informe = informe.model_copy(update={"evaluacion_llm": texto})
        imprimir_informe_consola(informe, consola=consola)


if __name__ == "__main__":
    app()
