"""Descarga de precios horarios oficiales PVPC 2.0TD (REE APIDatos y ESIOS).

Por defecto utiliza la API pública y gratuita de Red Eléctrica de España (`apidatos.ree.es`),
que no requiere token ni registro y devuelve el indicador 1001 (PVPC) en €/MWh.
Si se configura `ESIOS_TOKEN`, también puede consultar directamente `api.esios.ree.es`.
"""

from __future__ import annotations

import calendar
import json
from datetime import date, datetime
from pathlib import Path
from typing import Any

import httpx

from rata_electrica.modelos import Tarifa, TipoTarifa

URL_APIDATOS_PVPC = "https://apidatos.ree.es/es/datos/mercados/precios-mercados-tiempo-real"
URL_ESIOS_INDICADOR_PVPC = "https://api.esios.ree.es/indicators/1001"


class ErrorPVPC(RuntimeError):
    """Error al obtener precios horarios PVPC desde REE/ESIOS."""


def _rangos_mensuales(fecha_inicio: date, fecha_fin: date) -> list[tuple[date, date]]:
    """Divide un rango de fechas en bloques mensuales para respetar los límites de APIDatos."""
    rangos: list[tuple[date, date]] = []
    anio, mes = fecha_inicio.year, fecha_inicio.month
    while (anio, mes) <= (fecha_fin.year, fecha_fin.month):
        ultimo_dia = calendar.monthrange(anio, mes)[1]
        inicio_mes = date(anio, mes, 1)
        fin_mes = date(anio, mes, ultimo_dia)
        rangos.append((max(inicio_mes, fecha_inicio), min(fin_mes, fecha_fin)))
        if mes == 12:
            anio += 1
            mes = 1
        else:
            mes += 1
    return rangos


def _clave_horaria_desde_iso(dt_str: str) -> str:
    """Convierte '2026-01-15T08:00:00.000+01:00' a clave local '2026-01-15T08'."""
    dt = datetime.fromisoformat(dt_str.replace("Z", "+00:00"))
    return f"{dt.date().isoformat()}T{dt.hour:02d}"


class ClientePVPC:
    """Cliente de precios horarios PVPC 2.0TD (€/kWh) con caché mensual en disco."""

    def __init__(
        self,
        *,
        esios_token: str | None = None,
        directorio_cache: Path | None = None,
        timeout: float = 25.0,
        client: httpx.Client | None = None,
    ) -> None:
        self.esios_token = (esios_token or "").strip() or None
        self.directorio_cache = directorio_cache or Path(".rata_cache/pvpc")
        self.timeout = timeout
        self._client_externo = client is not None
        self._client = client or httpx.Client(timeout=timeout)

    def __enter__(self) -> ClientePVPC:
        return self

    def __exit__(self, *_: object) -> None:
        self.cerrar()

    def cerrar(self) -> None:
        if not self._client_externo:
            self._client.close()

    def _descargar_mes_apidatos(self, inicio: date, fin: date) -> dict[str, float]:
        params = {
            "start_date": f"{inicio.isoformat()}T00:00",
            "end_date": f"{fin.isoformat()}T23:59",
            "time_trunc": "hour",
        }
        resp = self._client.get(
            URL_APIDATOS_PVPC,
            params=params,
            headers={"Accept": "application/json"},
        )
        if resp.status_code != 200:
            raise ErrorPVPC(
                f"REE APIDatos devolvió HTTP {resp.status_code} para {inicio}..{fin}: "
                f"{resp.text[:200]}"
            )
        datos: dict[str, Any] = resp.json()
        precios: dict[str, float] = {}
        for serie in datos.get("included", []):
            serie_id = str(serie.get("id", ""))
            titulo = str(serie.get("attributes", {}).get("title", "")).upper()
            if serie_id == "1001" or "PVPC" in titulo:
                for punto in serie.get("attributes", {}).get("values", []):
                    valor_mwh = punto.get("value")
                    dt_str = punto.get("datetime")
                    if valor_mwh is None or not dt_str:
                        continue
                    clave = _clave_horaria_desde_iso(str(dt_str))
                    precios[clave] = round(float(valor_mwh) / 1000.0, 6)
                break
        return precios

    def _descargar_mes_esios(self, inicio: date, fin: date) -> dict[str, float]:
        headers = {
            "Accept": "application/json; application/vnd.esios-api-v1+json",
            "x-api-key": self.esios_token or "",
        }
        params = {
            "start_date": f"{inicio.isoformat()}T00:00:00",
            "end_date": f"{fin.isoformat()}T23:59:59",
            "geo_ids[]": 8741,  # Península
        }
        resp = self._client.get(URL_ESIOS_INDICADOR_PVPC, params=params, headers=headers)
        if resp.status_code != 200:
            raise ErrorPVPC(
                f"ESIOS devolvió HTTP {resp.status_code} para {inicio}..{fin}: {resp.text[:200]}"
            )
        datos: dict[str, Any] = resp.json()
        precios: dict[str, float] = {}
        for punto in datos.get("indicator", {}).get("values", []):
            valor_mwh = punto.get("value")
            dt_str = punto.get("datetime")
            if valor_mwh is None or not dt_str:
                continue
            clave = _clave_horaria_desde_iso(str(dt_str))
            precios[clave] = round(float(valor_mwh) / 1000.0, 6)
        return precios

    def obtener_precios_horarios(
        self,
        fecha_inicio: date,
        fecha_fin: date,
        *,
        usar_cache: bool = True,
    ) -> dict[str, float]:
        """Devuelve un diccionario `{ 'YYYY-MM-DDTHH': €/kWh }` con los precios PVPC 2.0TD."""
        resultado: dict[str, float] = {}
        for inicio_mes, fin_mes in _rangos_mensuales(fecha_inicio, fecha_fin):
            etiqueta_mes = f"{inicio_mes.year:04d}-{inicio_mes.month:02d}"
            ruta_cache = self.directorio_cache / f"pvpc_{etiqueta_mes}.json"

            # Solo cachear meses pasados/completos para evitar datos parciales del mes en curso
            es_mes_completo = fin_mes < date.today()
            if usar_cache and es_mes_completo and ruta_cache.exists():
                mes_precios: dict[str, float] = json.loads(ruta_cache.read_text(encoding="utf-8"))
            else:
                if self.esios_token:
                    mes_precios = self._descargar_mes_esios(inicio_mes, fin_mes)
                else:
                    mes_precios = self._descargar_mes_apidatos(inicio_mes, fin_mes)
                if usar_cache and es_mes_completo and mes_precios:
                    self.directorio_cache.mkdir(parents=True, exist_ok=True)
                    ruta_cache.write_text(
                        json.dumps(mes_precios, ensure_ascii=False, indent=2),
                        encoding="utf-8",
                    )

            for clave, precio in mes_precios.items():
                fecha_punto = date.fromisoformat(clave[:10])
                if fecha_inicio <= fecha_punto <= fecha_fin:
                    resultado[clave] = precio

        return resultado


def crear_tarifa_pvpc_regulada(
    *,
    precio_potencia_p1_anio: float = 28.08,
    precio_potencia_p2_anio: float = 2.09,
    precio_medio_fallback_kwh: float = 0.145,
) -> Tarifa:
    """Crea la definición de la tarifa regulada PVPC 2.0TD (peajes+cargos+margen regulado).

    Los términos de potencia regulados 2.0TD aproximados (~28,08 €/kW·año en P1 incluyendo
    margen de comercialización de 3,113 €/kW·año y ~2,09 €/kW·año en P2) pueden ajustarse
    según la resolución vigente del BOE.
    """
    return Tarifa(
        id="pvpc_regulada_2td",
        comercializadora="Mercado Regulado (COR)",
        nombre="PVPC 2.0TD (Tarifa Regulada)",
        tipo=TipoTarifa.PVPC,
        fuente="ree_pvpc",
        precio_potencia_p1_anio=precio_potencia_p1_anio,
        precio_potencia_p2_anio=precio_potencia_p2_anio,
        precio_energia_p1_kwh=precio_medio_fallback_kwh,
        precio_energia_p2_kwh=precio_medio_fallback_kwh,
        precio_energia_p3_kwh=precio_medio_fallback_kwh,
        permanencia=False,
        condiciones_texto=(
            "Tarifa regulada oficial PVPC 2.0TD sin permanencia ni servicios adicionales. "
            "Precio indexado horario (mix spot + futuros según RD 446/2023): puede variar mes a mes."
        ),
    )
