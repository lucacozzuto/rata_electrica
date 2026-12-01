"""Lectura de archivos CSV horarios exportados por distribuidoras españolas.

Formatos soportados con autodetección:
- e-distribución (zonaprivada.edistribucion.com):
  `CUPS;Fecha;Hora;Consumo_kWh;Metodo_obtencion` o `Fecha;Hora;AE_kWh;...`
- Datadis (exportación CSV web):
  `CUPS;Fecha;Hora;Consumo_kWh;Metodo_obtencion` (`YYYY/MM/DD`, `01:00`..`24:00`)
- i-DE (Iberdrola Distribución) y UFD (Naturgy):
  separador `;` o `,`, decimales con `,` o `.`, horas `1..24`, `0..23` o `HH:MM`.
"""

from __future__ import annotations

import csv
from collections.abc import Sequence
from datetime import date, datetime, timedelta
from pathlib import Path

from rata_electrica.calendario import periodo_energia_2td
from rata_electrica.modelos import (
    PerfilConsumo,
    PeriodoEnergia,
    PotenciaMaximaMensual,
    RegistroConsumoHorario,
)

_COLUMNAS_FECHA = ("fecha", "date", "dia", "día")
_COLUMNAS_HORA = ("hora", "time", "periodo_horario", "tramo")
_COLUMNAS_KWH = (
    "consumo_kwh",
    "consumo",
    "ae_kwh",
    "consumo_wh",
    "kwh",
    "energia_activa_kwh",
    "consumptionkwh",
)
_COLUMNAS_CUPS = ("cups",)
_COLUMNAS_METODO = (
    "metodo_obtencion",
    "método_obtención",
    "metodo",
    "real_estimado",
    "real/estimado",
)


def _normalizar_cabecera(nombre: str) -> str:
    limpio = nombre.strip().lstrip("\ufeff").lower()
    reemplazos = {
        " ": "_",
        "(": "",
        ")": "",
        "ó": "o",
        "í": "i",
        "á": "a",
        "é": "e",
        "ú": "u",
    }
    for orig, dest in reemplazos.items():
        limpio = limpio.replace(orig, dest)
    return limpio


def _buscar_columna(cabeceras: dict[str, str], candidatas: tuple[str, ...]) -> str | None:
    for cand in candidatas:
        if cand in cabeceras:
            return cabeceras[cand]
    for norm, original in cabeceras.items():
        for cand in candidatas:
            if cand in norm:
                return original
    return None


def _parsear_fecha(valor: str) -> date:
    texto = valor.strip()
    for fmt in ("%d/%m/%Y", "%Y/%m/%d", "%Y-%m-%d", "%d-%m-%Y"):
        try:
            return datetime.strptime(texto, fmt).date()
        except ValueError:
            continue
    raise ValueError(f"Formato de fecha no reconocido en CSV: {valor!r}")


def _parsear_hora(valor: str) -> int:
    """Normaliza horas en formato '1'..'24', '01:00'..'24:00', '00:00'..'23:00' o '0'..'23' a 0..23."""
    texto = valor.strip()
    if "-" in texto and ":" in texto:
        # Ej: "00:00-01:00"
        texto = texto.split("-", maxsplit=1)[0].strip()
        hora = int(texto.split(":", maxsplit=1)[0])
        if 0 <= hora <= 23:
            return hora
    if ":" in texto:
        partes = texto.split(":")
        hora = int(partes[0])
        # Datadis usa 01:00..24:00 (fin de hora); otros usan 00:00..23:00
        if hora == 24:
            return 23
        if 1 <= hora <= 23 and partes[1].startswith("00"):
            # Si el archivo trae 24:00 lo ajustaremos abajo; devolvemos valor provisional
            return hora
        return max(0, min(23, hora))
    hora_int = int(texto)
    return hora_int


def _parsear_numero(valor: str) -> float:
    limpio = valor.strip().replace(" ", "")
    if "," in limpio and "." in limpio:
        # Formato español con miles: 1.234,56
        if limpio.rfind(",") > limpio.rfind("."):
            limpio = limpio.replace(".", "").replace(",", ".")
        else:
            limpio = limpio.replace(",", "")
    elif "," in limpio:
        limpio = limpio.replace(",", ".")
    return float(limpio)


def _detectar_delimitador(muestra: str) -> str:
    primera_linea = muestra.splitlines()[0] if muestra.splitlines() else ""
    if primera_linea.count(";") >= primera_linea.count(","):
        return ";"
    return ","


def _leer_registros_csv(ruta_path: Path) -> tuple[list[RegistroConsumoHorario], str | None]:
    """Lee un único archivo CSV de distribuidora y devuelve registros horarios normalizados."""
    if not ruta_path.exists():
        raise FileNotFoundError(f"No se encontró el archivo CSV: {ruta_path}")

    contenido = ruta_path.read_text(encoding="utf-8-sig", errors="replace")
    delimitador = _detectar_delimitador(contenido)

    lector = csv.DictReader(contenido.splitlines(), delimiter=delimitador)
    if not lector.fieldnames:
        raise ValueError(f"El archivo CSV {ruta_path} no contiene cabecera.")

    cabeceras_norm = {_normalizar_cabecera(c): c for c in lector.fieldnames if c}
    col_fecha = _buscar_columna(cabeceras_norm, _COLUMNAS_FECHA)
    col_hora = _buscar_columna(cabeceras_norm, _COLUMNAS_HORA)
    col_kwh = _buscar_columna(cabeceras_norm, _COLUMNAS_KWH)
    col_cups = _buscar_columna(cabeceras_norm, _COLUMNAS_CUPS)
    col_metodo = _buscar_columna(cabeceras_norm, _COLUMNAS_METODO)

    if not (col_fecha and col_hora and col_kwh):
        raise ValueError(
            "No se reconocieron las columnas obligatorias (Fecha, Hora, Consumo_kWh) "
            f"en {ruta_path}. Cabeceras detectadas: {lector.fieldnames}"
        )

    es_wh = "wh" in _normalizar_cabecera(col_kwh) and "kwh" not in _normalizar_cabecera(col_kwh)

    filas_crudas: list[tuple[date, int, float, str | None, str | None]] = []
    horas_vistas: set[int] = set()
    cups_detectado: str | None = None

    for fila in lector:
        val_fecha = (fila.get(col_fecha) or "").strip()
        val_hora = (fila.get(col_hora) or "").strip()
        val_kwh = (fila.get(col_kwh) or "").strip()
        if not val_fecha or not val_hora or not val_kwh:
            continue

        fecha_reg = _parsear_fecha(val_fecha)
        hora_cruda = _parsear_hora(val_hora)
        horas_vistas.add(hora_cruda)

        kwh = _parsear_numero(val_kwh)
        if es_wh:
            kwh /= 1000.0

        cups_val = (fila.get(col_cups) or "").strip() if col_cups else None
        if cups_val and not cups_detectado:
            cups_detectado = cups_val
        metodo_val = (fila.get(col_metodo) or "").strip() if col_metodo else None

        filas_crudas.append(
            (fecha_reg, hora_cruda, max(0.0, kwh), cups_val or None, metodo_val or None)
        )

    if not filas_crudas:
        raise ValueError(f"El CSV {ruta_path} no contiene registros de consumo válidos.")

    # Si las horas van de 1 a 24 (estándar CNMC/e-distribución/Datadis), desplazamos a 0..23
    usa_base_1 = (0 not in horas_vistas) and (max(horas_vistas) == 24 or min(horas_vistas) == 1)

    registros: list[RegistroConsumoHorario] = []
    for fecha_reg, hora_cruda, kwh, cups_val, metodo_val in filas_crudas:
        hora_norm = hora_cruda - 1 if usa_base_1 else hora_cruda
        hora_norm = max(0, min(23, hora_norm))
        registros.append(
            RegistroConsumoHorario(
                fecha=fecha_reg,
                hora=hora_norm,
                kwh=round(kwh, 6),
                periodo=periodo_energia_2td(fecha_reg, hora_norm),
                cups=cups_val,
                metodo_obtencion=metodo_val,
            )
        )
    return registros, cups_detectado


def filtrar_ultimo_anio(
    registros: list[RegistroConsumoHorario],
    *,
    dias: int = 365,
) -> list[RegistroConsumoHorario]:
    """Recorta una serie horaria a los últimos `dias` (por defecto, los últimos 365 días)."""
    if not registros:
        return []
    fecha_max = max(r.fecha for r in registros)
    fecha_corte = fecha_max - timedelta(days=max(1, dias) - 1)
    return [r for r in registros if r.fecha >= fecha_corte]


def cargar_csvs_distribuidora(
    rutas: Sequence[Path | str],
    *,
    codigo_postal: str = "28001",
    potencia_p1_kw: float = 3.45,
    potencia_p2_kw: float | None = None,
    fuente: str | None = None,
    solo_ultimo_anio: bool = True,
) -> PerfilConsumo:
    """Carga y combina uno o varios CSV (o carpetas con CSV) deduplicando por fecha y hora."""
    archivos: list[Path] = []
    desde_directorio = False
    for entrada in rutas:
        p = Path(entrada)
        if p.is_dir():
            desde_directorio = True
            for cand in sorted(p.glob("*.csv")):
                if cand.name.lower().startswith("no_hay_datos"):
                    continue
                archivos.append(cand)
        else:
            archivos.append(p)

    if not archivos:
        raise FileNotFoundError("No se encontró ningún archivo CSV válido en las rutas indicadas.")

    por_hora: dict[tuple[date, int], RegistroConsumoHorario] = {}
    cups_detectado: str | None = None
    archivos_leidos = 0
    for archivo in archivos:
        try:
            regs, cups_arch = _leer_registros_csv(archivo)
        except ValueError:
            # Al leer una carpeta descomprimida de distribuidora, omitir CSV auxiliares sin columnas de consumo
            if desde_directorio:
                continue
            raise
        archivos_leidos += 1
        if cups_arch and not cups_detectado:
            cups_detectado = cups_arch
        for reg in regs:
            por_hora[(reg.fecha, reg.hora)] = reg

    if not por_hora:
        raise ValueError(
            "No se encontraron registros horarios válidos en los archivos CSV indicados."
        )

    registros = sorted(por_hora.values(), key=lambda r: (r.fecha, r.hora))
    if solo_ultimo_anio:
        registros = filtrar_ultimo_anio(registros, dias=365)

    etiqueta_fuente = fuente or (
        f"csv:{archivos[0].name}" if archivos_leidos == 1 else f"csv:{archivos_leidos}_archivos"
    )
    return construir_perfil_desde_horarios(
        registros,
        fuente=etiqueta_fuente,
        cups=cups_detectado,
        codigo_postal=codigo_postal,
        potencia_p1_kw=potencia_p1_kw,
        potencia_p2_kw=potencia_p2_kw if potencia_p2_kw is not None else potencia_p1_kw,
    )


def cargar_csv_distribuidora(
    ruta: Path | str,
    *,
    codigo_postal: str = "28001",
    potencia_p1_kw: float = 3.45,
    potencia_p2_kw: float | None = None,
    fuente: str | None = None,
    solo_ultimo_anio: bool = True,
) -> PerfilConsumo:
    """Carga un CSV de consumos horarios (e-distribución, Datadis, i-DE o UFD)."""
    return cargar_csvs_distribuidora(
        [ruta],
        codigo_postal=codigo_postal,
        potencia_p1_kw=potencia_p1_kw,
        potencia_p2_kw=potencia_p2_kw,
        fuente=fuente,
        solo_ultimo_anio=solo_ultimo_anio,
    )


def construir_perfil_desde_horarios(
    registros: list[RegistroConsumoHorario],
    *,
    fuente: str,
    cups: str | None = None,
    codigo_postal: str = "28001",
    potencia_p1_kw: float = 3.45,
    potencia_p2_kw: float = 3.45,
    potencias_maximas: list[PotenciaMaximaMensual] | None = None,
) -> PerfilConsumo:
    """Agrega una lista de consumos horarios en un PerfilConsumo con reparto P1/P2/P3 exacto."""
    if not registros:
        raise ValueError("Se necesita al menos un registro horario para construir el perfil.")

    kwh_p1 = 0.0
    kwh_p2 = 0.0
    kwh_p3 = 0.0
    fechas: set[date] = set()
    registros_clasificados: list[RegistroConsumoHorario] = []

    for reg in registros:
        periodo = reg.periodo or periodo_energia_2td(reg.fecha, reg.hora)
        if periodo == PeriodoEnergia.P1:
            kwh_p1 += reg.kwh
        elif periodo == PeriodoEnergia.P2:
            kwh_p2 += reg.kwh
        else:
            kwh_p3 += reg.kwh
        fechas.add(reg.fecha)
        if reg.periodo is None:
            registros_clasificados.append(reg.model_copy(update={"periodo": periodo}))
        else:
            registros_clasificados.append(reg)

    fecha_inicio = min(fechas)
    fecha_fin = max(fechas)
    dias_reales = max(1, (fecha_fin - fecha_inicio).days + 1)

    return PerfilConsumo(
        fuente=fuente,
        cups=cups or next((r.cups for r in registros_clasificados if r.cups), None),
        codigo_postal=codigo_postal,
        potencia_p1_kw=potencia_p1_kw,
        potencia_p2_kw=potencia_p2_kw,
        fecha_inicio=fecha_inicio,
        fecha_fin=fecha_fin,
        dias_reales=dias_reales,
        kwh_p1=round(kwh_p1, 3),
        kwh_p2=round(kwh_p2, 3),
        kwh_p3=round(kwh_p3, 3),
        registros_horarios=registros_clasificados,
        potencias_maximas=potencias_maximas or [],
    )
