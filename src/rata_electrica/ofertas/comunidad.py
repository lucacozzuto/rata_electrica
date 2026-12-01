"""Carga de catálogos comunitarios JSON de tarifas eléctricas 2.0TD (local o URL remota).

Soporta:
- El formato comunitario español `tarifas.json` (p. ej. `soker90/tarifas-luz`), con campos
  `datosGenerales` y `tarifas[].detalles.{potenciaPunta, potenciaValle, energiaPunta, ...}`.
- El formato nativo de `rata_electrica` (lista de `Tarifa` o clave `ofertas_personalizadas`).
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import httpx

from rata_electrica.modelos import DescuentoTarifa, Tarifa, TipoTarifa

URL_CATALOGO_COMUNIDAD_DEFECTO = (
    "https://raw.githubusercontent.com/soker90/tarifas-luz/master/tarifas.json"
)


class ErrorCatalogo(RuntimeError):
    """Error al descargar o interpretar un catálogo remoto/local de tarifas."""


@dataclass
class ResultadoCatalogo:
    """Ofertas normalizadas y metadatos de trazabilidad del catálogo cargado."""

    ofertas: list[Tarifa]
    origen: str
    actualizado_en: str | None = None


def _parsear_permanencia(valor: Any) -> bool:
    if isinstance(valor, bool):
        return valor
    texto = str(valor or "").strip().upper()
    if texto in ("", "NO", "FALSE", "0", "<10KW NO", "SIN PERMANENCIA"):
        return False
    return True


def _normalizar_item_comunidad(item: dict[str, Any], indice: int, origen: str) -> Tarifa | None:
    """Convierte una entrada del formato `tarifas.json` comunitario a nuestro modelo `Tarifa`."""
    det = item.get("detalles")
    if not isinstance(det, dict):
        return None

    nombre = str(det.get("nombreTarifa") or "Tarifa sin nombre").strip()
    # Evitar duplicar el PVPC estático porque rata_electrica ya lo calcula hora a hora desde REE
    if "PVPC" in nombre.upper():
        return None

    try:
        pot_p1 = float(det["potenciaPunta"])
        pot_p2 = float(det.get("potenciaValle", pot_p1))
        e_p1 = float(det["energiaPunta"])
        e_p2 = float(det.get("energiaLlana", e_p1))
        e_p3 = float(det.get("energiaValle", e_p1))
    except (KeyError, TypeError, ValueError):
        return None

    # Sanity check: descartar filas corruptas o fuera de rangos razonables en España
    if not (0.0 <= pot_p1 <= 1.0 and 0.0 <= pot_p2 <= 1.0):
        # Si ya viniera anualizado (> 1.0 €/kW·año) lo tratamos como anual
        pot_kwargs: dict[str, Any] = {
            "precio_potencia_p1_anio": pot_p1,
            "precio_potencia_p2_anio": pot_p2,
        }
    else:
        pot_kwargs = {
            "precio_potencia_p1_dia": pot_p1,
            "precio_potencia_p2_dia": pot_p2,
        }

    periodos = int(det.get("periodos") or 3)
    es_unico = periodos == 1 or (abs(e_p1 - e_p2) < 1e-6 and abs(e_p1 - e_p3) < 1e-6)

    descuentos: list[DescuentoTarifa] = []
    solo_nuevos = False
    desc_raw = det.get("descuento")
    if isinstance(desc_raw, dict):
        solo_nuevos = bool(desc_raw.get("soloNuevosClientes", False))
        tipo_desc = str(desc_raw.get("tipo") or "").lower()
        valor_desc = float(desc_raw.get("valor") or 0.0)
        meses_raw = desc_raw.get("meses")
        meses = int(meses_raw) if meses_raw else 12
        if valor_desc > 0:
            if tipo_desc == "fijo":
                descuentos.append(
                    DescuentoTarifa(
                        descripcion=f"Descuento fijo {valor_desc:.2f} €/mes ({meses} meses)",
                        abono_fijo_anual_eur=round(valor_desc * min(meses, 12), 2),
                        duracion_meses=meses,
                    )
                )
            elif tipo_desc in ("porcentaje", "porcentaje_energia"):
                descuentos.append(
                    DescuentoTarifa(
                        descripcion=f"Descuento {valor_desc:.1f} % ({meses} meses)",
                        porcentaje_energia=valor_desc,
                        duracion_meses=meses,
                    )
                )

    notas_partes = [
        str(det[k]).strip()
        for k in ("notaImportante", "nota")
        if det.get(k) and str(det[k]).strip()
    ]
    if det.get("ultimoCambio"):
        notas_partes.append(f"Último cambio registrado: {det['ultimoCambio']}.")

    return Tarifa(
        id=f"catalogo_{indice}",
        comercializadora=str(item.get("comercializadora") or "Desconocida").strip(),
        nombre=nombre,
        tipo=TipoTarifa.FIJA_UN_PRECIO if es_unico else TipoTarifa.FIJA_TRES_PERIODOS,
        fuente=f"catalogo:{origen}",
        **pot_kwargs,
        precio_energia_p1_kwh=e_p1,
        precio_energia_p2_kwh=e_p2,
        precio_energia_p3_kwh=e_p3,
        permanencia=_parsear_permanencia(det.get("permanencia")),
        solo_nuevos_clientes=solo_nuevos,
        descuentos=descuentos,
        condiciones_texto=" ".join(notas_partes),
    )


def cargar_catalogo_tarifas(
    origen: str | Path,
    *,
    timeout: float = 20.0,
    client: httpx.Client | None = None,
) -> ResultadoCatalogo:
    """Carga un catálogo JSON de tarifas desde una URL HTTP(S) o un archivo local."""
    origen_str = str(origen).strip()
    if origen_str.startswith(("http://", "https://")):
        cli = client or httpx.Client(timeout=timeout)
        try:
            resp = cli.get(origen_str, headers={"Accept": "application/json"})
        except httpx.HTTPError as exc:
            raise ErrorCatalogo(
                f"No se pudo descargar el catálogo desde {origen_str}: {exc}"
            ) from exc
        finally:
            if client is None:
                cli.close()
        if resp.status_code != 200:
            raise ErrorCatalogo(
                f"El catálogo remoto devolvió HTTP {resp.status_code}: {origen_str}"
            )
        crudo = resp.json()
        etiqueta = origen_str.rsplit("/", maxsplit=1)[-1]
    else:
        ruta = Path(origen_str)
        if not ruta.exists():
            raise FileNotFoundError(f"No se encontró el catálogo de tarifas: {ruta}")
        crudo = json.loads(ruta.read_text(encoding="utf-8"))
        etiqueta = ruta.name

    actualizado_en: str | None = None
    ofertas: list[Tarifa] = []

    if isinstance(crudo, dict) and "tarifas" in crudo and isinstance(crudo["tarifas"], list):
        datos_gen = crudo.get("datosGenerales")
        if isinstance(datos_gen, dict) and datos_gen.get("actualizadoEn"):
            actualizado_en = str(datos_gen["actualizadoEn"])
        for idx, item in enumerate(crudo["tarifas"]):
            if isinstance(item, dict):
                tarifa = _normalizar_item_comunidad(item, idx, etiqueta)
                if tarifa is not None:
                    ofertas.append(tarifa)
    elif isinstance(crudo, dict) and "ofertas_personalizadas" in crudo:
        actualizado_en = str(crudo["actualizado_en"]) if crudo.get("actualizado_en") else None
        for item in crudo["ofertas_personalizadas"]:
            ofertas.append(Tarifa.model_validate(item))
    elif isinstance(crudo, list):
        for item in crudo:
            ofertas.append(Tarifa.model_validate(item))
    else:
        raise ErrorCatalogo(
            f"Formato de catálogo no reconocido en {origen_str}. "
            "Se esperaba una lista de tarifas o un objeto con 'tarifas' / 'ofertas_personalizadas'."
        )

    return ResultadoCatalogo(
        ofertas=ofertas,
        origen=origen_str,
        actualizado_en=actualizado_en,
    )
