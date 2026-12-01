"""Lectura de facturas eléctricas españolas desde QR CNMC, PDF o YAML/JSON."""

from __future__ import annotations

import json
import re
from datetime import date, datetime
from pathlib import Path
from typing import Any

import yaml
from comparador_luz_gas import desde_qr
from pypdf import PdfReader

from rata_electrica.modelos import DatosFactura, PerfilConsumo, Tarifa, TipoTarifa

_RE_URL_QR_CNMC = re.compile(r"https?://comparador\.cnmc\.gob\.es/[^\s\"'<>]+")
_RE_CUPS = re.compile(r"\bES\d{16}[A-Z]{2}\d?[A-Z]?\b")
_RE_CP = re.compile(r"\b(?:0[1-9]|[1-4]\d|5[0-2])\d{3}\b")


def _parsear_fecha_flexible(valor: str | date) -> date:
    if isinstance(valor, date):
        return valor
    texto = str(valor).strip()
    for fmt in ("%Y-%m-%d", "%d/%m/%Y", "%Y/%m/%d", "%d-%m-%Y"):
        try:
            return datetime.strptime(texto, fmt).date()
        except ValueError:
            continue
    raise ValueError(f"Fecha de factura no reconocida: {valor!r}")


def cargar_factura_desde_qr(url_qr: str) -> DatosFactura:
    """Decodifica la URL del código QR oficial de la CNMC presente en las facturas <15 kW."""
    fac = desde_qr(url_qr.strip())
    inicio = _parsear_fecha_flexible(fac.inicio_factura) if fac.inicio_factura else date.today()
    fin = _parsear_fecha_flexible(fac.fin_factura) if fac.fin_factura else inicio

    return DatosFactura(
        comercializadora=fac.comercializadora or "Desconocida",
        cups=fac.cups or None,
        codigo_postal=fac.codigo_postal or "28001",
        potencia_p1_kw=fac.potencia_p1,
        potencia_p2_kw=fac.potencia_p2,
        fecha_inicio=inicio,
        fecha_fin=fin,
        consumo_periodo_p1_kwh=fac.consumo_factura[0],
        consumo_periodo_p2_kwh=fac.consumo_factura[1],
        consumo_periodo_p3_kwh=fac.consumo_factura[2],
        consumo_anual_p1_kwh=fac.consumo_anual[0],
        consumo_anual_p2_kwh=fac.consumo_anual[1],
        consumo_anual_p3_kwh=fac.consumo_anual[2],
        precio_potencia_p1_anio=fac.precio_potencia[0] if fac.precio_potencia[0] > 0 else None,
        precio_potencia_p2_anio=fac.precio_potencia[1] if fac.precio_potencia[1] > 0 else None,
        precio_energia_p1_kwh=fac.precio_energia[0] if fac.precio_energia[0] > 0 else None,
        precio_energia_p2_kwh=fac.precio_energia[1] if fac.precio_energia[1] > 0 else None,
        precio_energia_p3_kwh=fac.precio_energia[2] if fac.precio_energia[2] > 0 else None,
        importe_total_eur=fac.importe if fac.importe > 0 else None,
        fin_contrato=fac.fin_contrato or None,
        url_qr=fac.url_qr,
    )


def cargar_factura_yaml(ruta: Path | str) -> DatosFactura:
    """Carga una factura estructurada desde YAML o JSON."""
    ruta_path = Path(ruta)
    if not ruta_path.exists():
        raise FileNotFoundError(f"No se encontró la factura: {ruta_path}")

    texto = ruta_path.read_text(encoding="utf-8")
    if ruta_path.suffix.lower() == ".json":
        crudo: dict[str, Any] = json.loads(texto)
    else:
        crudo = yaml.safe_load(texto) or {}

    if "url_qr" in crudo and crudo["url_qr"] and "potencia_p1_kw" not in crudo:
        return cargar_factura_desde_qr(str(crudo["url_qr"]))

    return DatosFactura.model_validate(crudo)


def _extraer_float_regex(patron: str, texto: str) -> float | None:
    m = re.search(patron, texto, flags=re.IGNORECASE)
    if not m:
        return None
    return (
        float(m.group(1).replace(".", "").replace(",", "."))
        if "," in m.group(1)
        else float(m.group(1))
    )


def cargar_factura_pdf(ruta: Path | str) -> DatosFactura:
    """Extrae datos de una factura PDF española.

    Si el PDF contiene la URL del QR CNMC como enlace o texto, la usa con máxima fidelidad.
    En caso contrario, intenta extraer CUPS, código postal, potencias y consumos del texto.
    """
    ruta_path = Path(ruta)
    if not ruta_path.exists():
        raise FileNotFoundError(f"No se encontró el PDF de la factura: {ruta_path}")

    lector = PdfReader(str(ruta_path))
    paginas_texto: list[str] = []
    urls_enlaces: list[str] = []

    for pagina in lector.pages:
        paginas_texto.append(pagina.extract_text() or "")
        anotaciones = pagina.get("/Annots") or []
        for anot in anotaciones:
            obj = anot.get_object()
            accion = obj.get("/A") if isinstance(obj, dict) else None
            if isinstance(accion, dict) and "/URI" in accion:
                urls_enlaces.append(str(accion["/URI"]))

    texto_completo = "\n".join(paginas_texto)

    # 1. Intentar enlace QR oficial de la CNMC
    for url in urls_enlaces:
        if "comparador.cnmc.gob.es" in url:
            return cargar_factura_desde_qr(url)
    m_qr = _RE_URL_QR_CNMC.search(texto_completo)
    if m_qr:
        return cargar_factura_desde_qr(m_qr.group(0))

    # 2. Fallback por extracción heurística de texto
    cups_m = _RE_CUPS.search(texto_completo)
    cp_m = _RE_CP.search(texto_completo)

    pot_p1 = _extraer_float_regex(r"potencia[^\n]*?p1[^\d]*(\d+[.,]\d+)\s*kw", texto_completo)
    pot_p2 = _extraer_float_regex(r"potencia[^\n]*?p2[^\d]*(\d+[.,]\d+)\s*kw", texto_completo)
    if pot_p1 is None:
        pot_p1 = (
            _extraer_float_regex(r"potencia\s+contratada[^\d]*(\d+[.,]\d+)\s*kw", texto_completo)
            or 3.45
        )
    if pot_p2 is None:
        pot_p2 = pot_p1

    kwh_p1 = (
        _extraer_float_regex(r"(?:punta|p1)[^\d]{1,25}(\d+(?:[.,]\d+)?)\s*kwh", texto_completo)
        or 0.0
    )
    kwh_p2 = (
        _extraer_float_regex(r"(?:llano|p2)[^\d]{1,25}(\d+(?:[.,]\d+)?)\s*kwh", texto_completo)
        or 0.0
    )
    kwh_p3 = (
        _extraer_float_regex(r"(?:valle|p3)[^\d]{1,25}(\d+(?:[.,]\d+)?)\s*kwh", texto_completo)
        or 0.0
    )
    if kwh_p1 == 0 and kwh_p2 == 0 and kwh_p3 == 0:
        kwh_total = (
            _extraer_float_regex(r"consumo\s+total[^\d]*(\d+(?:[.,]\d+)?)\s*kwh", texto_completo)
            or 0.0
        )
        # Reparto medio orientativo 2.0TD si la factura no desglosa por franjas
        kwh_p1 = round(kwh_total * 0.29, 2)
        kwh_p2 = round(kwh_total * 0.26, 2)
        kwh_p3 = round(kwh_total - kwh_p1 - kwh_p2, 2)

    importe = _extraer_float_regex(
        r"total\s+(?:factura|a\s+pagar)[^\d]*(\d+[.,]\d{2})\s*€?", texto_completo
    )

    fechas_encontradas = re.findall(r"\b(\d{2}/\d{2}/\d{4})\b", texto_completo)
    if len(fechas_encontradas) >= 2:
        f_ini = _parsear_fecha_flexible(fechas_encontradas[0])
        f_fin = _parsear_fecha_flexible(fechas_encontradas[1])
        if f_fin < f_ini:
            f_ini, f_fin = f_fin, f_ini
    else:
        f_fin = date.today()
        f_ini = date(f_fin.year, f_fin.month, 1)

    return DatosFactura(
        comercializadora="Extraída de PDF",
        cups=cups_m.group(0) if cups_m else None,
        codigo_postal=cp_m.group(0) if cp_m else "28001",
        potencia_p1_kw=pot_p1,
        potencia_p2_kw=pot_p2,
        fecha_inicio=f_ini,
        fecha_fin=f_fin,
        consumo_periodo_p1_kwh=kwh_p1,
        consumo_periodo_p2_kwh=kwh_p2,
        consumo_periodo_p3_kwh=kwh_p3,
        importe_total_eur=importe,
        notas=[
            "Datos extraídos mediante lectura de texto del PDF (sin URL QR CNMC embebida). "
            "Verifica los importes y franjas antes de tomar decisiones."
        ],
    )


def cargar_factura(entrada: Path | str) -> DatosFactura:
    """Detecta automáticamente si la entrada es una URL QR de CNMC, un PDF o un YAML/JSON."""
    texto = str(entrada).strip()
    if texto.startswith("http://") or texto.startswith("https://"):
        return cargar_factura_desde_qr(texto)

    ruta = Path(texto)
    sufijo = ruta.suffix.lower()
    if sufijo == ".pdf":
        return cargar_factura_pdf(ruta)
    if sufijo in (".yaml", ".yml", ".json"):
        return cargar_factura_yaml(ruta)
    raise ValueError(
        f"Formato de factura no soportado: {ruta.suffix}. Usa URL QR, .pdf, .yaml o .json."
    )


def perfil_desde_facturas(facturas: list[DatosFactura]) -> PerfilConsumo:
    """Construye un PerfilConsumo a partir de una o varias facturas.

    Si una factura incluye el consumo anual de los últimos 12 meses (como el QR oficial CNMC),
    lo prioriza porque evita distorsiones estacionales de una sola factura mensual.
    """
    if not facturas:
        raise ValueError("Se necesita al menos una factura para construir el perfil.")

    ultima = max(facturas, key=lambda f: f.fecha_fin)

    # Prioridad: consumo anual real de 12 meses presente en el QR CNMC
    if (
        len(facturas) == 1
        and ultima.consumo_anual_p1_kwh is not None
        and ultima.consumo_anual_p2_kwh is not None
        and ultima.consumo_anual_p3_kwh is not None
        and (
            ultima.consumo_anual_p1_kwh + ultima.consumo_anual_p2_kwh + ultima.consumo_anual_p3_kwh
        )
        > 0
    ):
        return PerfilConsumo(
            fuente="factura_qr_anual",
            cups=ultima.cups,
            codigo_postal=ultima.codigo_postal,
            potencia_p1_kw=ultima.potencia_p1_kw,
            potencia_p2_kw=ultima.potencia_p2_kw,
            fecha_inicio=date(
                ultima.fecha_fin.year - 1, ultima.fecha_fin.month, min(ultima.fecha_fin.day, 28)
            ),
            fecha_fin=ultima.fecha_fin,
            dias_reales=365,
            kwh_p1=round(ultima.consumo_anual_p1_kwh, 3),
            kwh_p2=round(ultima.consumo_anual_p2_kwh, 3),
            kwh_p3=round(ultima.consumo_anual_p3_kwh, 3),
        )

    # En caso contrario, agregamos las facturas recibidas
    dias_totales = sum(max(1, (f.fecha_fin - f.fecha_inicio).days + 1) for f in facturas)
    return PerfilConsumo(
        fuente=f"facturas:{len(facturas)}",
        cups=ultima.cups,
        codigo_postal=ultima.codigo_postal,
        potencia_p1_kw=ultima.potencia_p1_kw,
        potencia_p2_kw=ultima.potencia_p2_kw,
        fecha_inicio=min(f.fecha_inicio for f in facturas),
        fecha_fin=ultima.fecha_fin,
        dias_reales=dias_totales,
        kwh_p1=round(sum(f.consumo_periodo_p1_kwh for f in facturas), 3),
        kwh_p2=round(sum(f.consumo_periodo_p2_kwh for f in facturas), 3),
        kwh_p3=round(sum(f.consumo_periodo_p3_kwh for f in facturas), 3),
    )


def tarifa_actual_desde_factura(factura: DatosFactura) -> Tarifa | None:
    """Construye la Tarifa actual si la factura contiene precios de potencia y energía."""
    if factura.precio_potencia_p1_anio is None or factura.precio_energia_p1_kwh is None:
        return None

    p1 = factura.precio_energia_p1_kwh
    p2 = factura.precio_energia_p2_kwh if factura.precio_energia_p2_kwh is not None else p1
    p3 = factura.precio_energia_p3_kwh if factura.precio_energia_p3_kwh is not None else p1
    es_unico = abs(p1 - p2) < 1e-6 and abs(p1 - p3) < 1e-6

    return Tarifa(
        id="actual_factura",
        comercializadora=factura.comercializadora,
        nombre="Tarifa actual (extraída de factura)",
        tipo=TipoTarifa.FIJA_UN_PRECIO if es_unico else TipoTarifa.FIJA_TRES_PERIODOS,
        fuente="factura",
        precio_potencia_p1_anio=factura.precio_potencia_p1_anio,
        precio_potencia_p2_anio=factura.precio_potencia_p2_anio or factura.precio_potencia_p1_anio,
        precio_energia_p1_kwh=p1,
        precio_energia_p2_kwh=p2,
        precio_energia_p3_kwh=p3,
        validez=factura.fin_contrato,
    )
