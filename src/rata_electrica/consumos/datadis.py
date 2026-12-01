"""Cliente para la API oficial de Datadis (plataforma unificada de distribuidoras en España).

Datadis agrupa oficialmente los datos de contador inteligente de e-distribución (Endesa),
i-DE (Iberdrola), UFD (Naturgy), E-Redes y Viesgo bajo una única API REST autenticada con
NIF/NIE y contraseña. Incluye caché local en disco para evitar límites 429 de Datadis.
"""

from __future__ import annotations

import json
from datetime import date, datetime
from pathlib import Path
from typing import Any

import httpx

from rata_electrica.calendario import periodo_energia_2td
from rata_electrica.consumos.csv_distribuidoras import construir_perfil_desde_horarios
from rata_electrica.modelos import (
    PerfilConsumo,
    PotenciaMaximaMensual,
    RegistroConsumoHorario,
)

URL_LOGIN_DATADIS = "https://datadis.es/nikola-auth/tokens/login"
URL_API_DATADIS = "https://datadis.es/api-private/api"


class ErrorDatadis(RuntimeError):
    """Error al comunicarse con la API oficial de Datadis."""


def _parsear_fecha_datadis(valor: str) -> date:
    limpio = valor.strip().replace("-", "/")
    for fmt in ("%Y/%m/%d", "%d/%m/%Y"):
        try:
            return datetime.strptime(limpio, fmt).date()
        except ValueError:
            continue
    raise ValueError(f"Formato de fecha de Datadis no reconocido: {valor!r}")


def _parsear_hora_datadis(valor: str | int) -> int:
    """Convierte formato Datadis ('01:00'..'24:00' o 1..24) a índice 0..23."""
    if isinstance(valor, int):
        return valor - 1 if 1 <= valor <= 24 else valor
    texto = valor.strip()
    if ":" in texto:
        hora = int(texto.split(":", maxsplit=1)[0])
    else:
        hora = int(texto)
    if 1 <= hora <= 24:
        return hora - 1
    if 0 <= hora <= 23:
        return hora
    raise ValueError(f"Hora de Datadis fuera de rango: {valor!r}")


class ClienteDatadis:
    """Cliente síncrono para Datadis con caché local en disco."""

    def __init__(
        self,
        username: str,
        password: str,
        *,
        directorio_cache: Path | None = None,
        timeout: float = 30.0,
        client: httpx.Client | None = None,
    ) -> None:
        self.username = username
        self.password = password
        self.directorio_cache = directorio_cache or Path(".rata_cache/datadis")
        self.timeout = timeout
        self._client_externo = client is not None
        self._client = client or httpx.Client(timeout=timeout)
        self._token: str | None = None

    def __enter__(self) -> ClienteDatadis:
        return self

    def __exit__(self, *_: object) -> None:
        self.cerrar()

    def cerrar(self) -> None:
        if not self._client_externo:
            self._client.close()

    def autenticar(self) -> str:
        """Obtiene el token Bearer mediante /nikola-auth/tokens/login."""
        resp = self._client.post(
            URL_LOGIN_DATADIS,
            data={"username": self.username, "password": self.password},
        )
        if resp.status_code != 200 or not resp.text.strip():
            raise ErrorDatadis(
                f"Error de autenticación en Datadis (HTTP {resp.status_code}): "
                "revisa DATADIS_USERNAME (NIF/NIE) y DATADIS_PASSWORD."
            )
        self._token = resp.text.strip()
        return self._token

    def _cabeceras(self) -> dict[str, str]:
        if not self._token:
            self.autenticar()
        return {
            "Authorization": f"Bearer {self._token}",
            "Accept": "application/json",
        }

    def _get_json(self, endpoint: str, params: dict[str, Any] | None = None) -> Any:
        url = f"{URL_API_DATADIS}/{endpoint.lstrip('/')}"
        resp = self._client.get(url, params=params, headers=self._cabeceras())
        if resp.status_code == 429:
            raise ErrorDatadis(
                "Datadis devolvió HTTP 429 (límite de peticiones alcanzado). "
                "Usa la caché local o espera unos minutos antes de reintentar."
            )
        if resp.status_code == 401:
            # Reintento único renovando token
            self.autenticar()
            resp = self._client.get(url, params=params, headers=self._cabeceras())
        if resp.status_code != 200:
            raise ErrorDatadis(
                f"Error en Datadis ({endpoint}, HTTP {resp.status_code}): {resp.text[:250]}"
            )
        return resp.json()

    def listar_suministros(self, nif_autorizado: str | None = None) -> list[dict[str, Any]]:
        """Devuelve la lista de CUPS asociados a la cuenta en Datadis."""
        params: dict[str, Any] = {}
        if nif_autorizado:
            params["authorizedNif"] = nif_autorizado
        datos = self._get_json("get-supplies", params=params or None)
        return list(datos) if isinstance(datos, list) else []

    def detalle_contrato(self, cups: str, codigo_distribuidora: str) -> dict[str, Any]:
        """Devuelve detalles del contrato activo (potencias contratadas P1/P2, tarifa, comercializadora)."""
        datos = self._get_json(
            "get-contract-detail",
            params={"cups": cups, "distributorCode": codigo_distribuidora},
        )
        if isinstance(datos, list) and datos:
            return dict(datos[0])
        if isinstance(datos, dict):
            return datos
        return {}

    def obtener_consumo_horario(
        self,
        cups: str,
        codigo_distribuidora: str,
        fecha_inicio: date,
        fecha_fin: date,
        *,
        tipo_punto: int = 5,
        tipo_medida: int = 0,
        usar_cache: bool = True,
    ) -> list[RegistroConsumoHorario]:
        """Descarga la curva horaria de consumo (kWh) entre fecha_inicio y fecha_fin.

        `tipo_medida=0` corresponde a datos horarios; `tipo_punto=5` es doméstico (<15 kW).
        """
        desde = fecha_inicio.strftime("%Y/%m")
        hasta = fecha_fin.strftime("%Y/%m")
        clave_cache = f"consumo_{cups}_{desde.replace('/', '')}_{hasta.replace('/', '')}.json"
        ruta_cache = self.directorio_cache / clave_cache

        if usar_cache and ruta_cache.exists():
            crudo = json.loads(ruta_cache.read_text(encoding="utf-8"))
        else:
            crudo = self._get_json(
                "get-consumption-data",
                params={
                    "cups": cups,
                    "distributorCode": codigo_distribuidora,
                    "startDate": desde,
                    "endDate": hasta,
                    "measurementType": tipo_medida,
                    "pointType": tipo_punto,
                },
            )
            if usar_cache:
                self.directorio_cache.mkdir(parents=True, exist_ok=True)
                ruta_cache.write_text(
                    json.dumps(crudo, ensure_ascii=False, indent=2),
                    encoding="utf-8",
                )

        registros: list[RegistroConsumoHorario] = []
        for fila in crudo or []:
            kwh_val = fila.get("consumptionKWh")
            if kwh_val is None:
                continue
            fecha_reg = _parsear_fecha_datadis(str(fila["date"]))
            if not (fecha_inicio <= fecha_reg <= fecha_fin):
                continue
            hora_reg = _parsear_hora_datadis(fila["time"])
            registros.append(
                RegistroConsumoHorario(
                    fecha=fecha_reg,
                    hora=hora_reg,
                    kwh=max(0.0, float(kwh_val)),
                    periodo=periodo_energia_2td(fecha_reg, hora_reg),
                    cups=str(fila.get("cups") or cups),
                    metodo_obtencion=fila.get("obtainMethod"),
                )
            )
        registros.sort(key=lambda r: (r.fecha, r.hora))
        return registros

    def obtener_potencia_maxima(
        self,
        cups: str,
        codigo_distribuidora: str,
        fecha_inicio: date,
        fecha_fin: date,
        *,
        usar_cache: bool = True,
    ) -> list[PotenciaMaximaMensual]:
        """Descarga los picos de potencia demandada (maxímetro) del periodo indicado."""
        desde = fecha_inicio.strftime("%Y/%m")
        hasta = fecha_fin.strftime("%Y/%m")
        clave_cache = f"maxpower_{cups}_{desde.replace('/', '')}_{hasta.replace('/', '')}.json"
        ruta_cache = self.directorio_cache / clave_cache

        if usar_cache and ruta_cache.exists():
            crudo = json.loads(ruta_cache.read_text(encoding="utf-8"))
        else:
            crudo = self._get_json(
                "get-max-power",
                params={
                    "cups": cups,
                    "distributorCode": codigo_distribuidora,
                    "startDate": desde,
                    "endDate": hasta,
                },
            )
            if usar_cache:
                self.directorio_cache.mkdir(parents=True, exist_ok=True)
                ruta_cache.write_text(
                    json.dumps(crudo, ensure_ascii=False, indent=2),
                    encoding="utf-8",
                )

        picos: list[PotenciaMaximaMensual] = []
        for fila in crudo or []:
            kw_val = fila.get("maxPower")
            if kw_val is None:
                continue
            fecha_reg = _parsear_fecha_datadis(str(fila["date"]))
            periodo_raw = str(fila.get("period") or "P1").upper()
            periodo = "P2" if "2" in periodo_raw or "VALLE" in periodo_raw else "P1"
            picos.append(
                PotenciaMaximaMensual(
                    fecha=fecha_reg,
                    hora=str(fila.get("time")) if fila.get("time") else None,
                    kw=round(float(kw_val), 3),
                    periodo=periodo,
                )
            )
        return picos

    def descargar_perfil_anual(
        self,
        *,
        cups: str | None = None,
        fecha_inicio: date | None = None,
        fecha_fin: date | None = None,
        usar_cache: bool = True,
    ) -> PerfilConsumo:
        """Descarga suministro, contrato, curva horaria y maxímetro de los últimos 12 meses."""
        suministros = self.listar_suministros()
        if not suministros:
            raise ErrorDatadis(
                "No se encontró ningún punto de suministro (CUPS) en tu cuenta de Datadis."
            )

        suministro = None
        if cups:
            for s in suministros:
                if str(s.get("cups", "")).upper().startswith(cups.strip().upper()):
                    suministro = s
                    break
            if suministro is None:
                disponibles = [s.get("cups") for s in suministros]
                raise ErrorDatadis(
                    f"CUPS {cups} no encontrado en Datadis. Disponibles: {disponibles}"
                )
        else:
            suministro = suministros[0]

        cups_real = str(suministro["cups"])
        cod_dist = str(suministro["distributorCode"])
        cp = str(suministro.get("postalCode") or "28001").zfill(5)[:5]
        tipo_punto = int(suministro.get("pointType") or 5)

        hoy = fecha_fin or date.today()
        inicio = fecha_inicio or date(hoy.year - 1, hoy.month, min(hoy.day, 28))

        contrato = self.detalle_contrato(cups_real, cod_dist)
        potencias = contrato.get("contractedPowerkW") or []
        pot_p1 = float(potencias[0]) if len(potencias) >= 1 else 3.45
        pot_p2 = float(potencias[1]) if len(potencias) >= 2 else pot_p1

        registros = self.obtener_consumo_horario(
            cups=cups_real,
            codigo_distribuidora=cod_dist,
            fecha_inicio=inicio,
            fecha_fin=hoy,
            tipo_punto=tipo_punto,
            usar_cache=usar_cache,
        )
        if not registros:
            raise ErrorDatadis(
                f"Datadis no devolvió lecturas horarias para {cups_real} entre {inicio} y {hoy}."
            )

        picos: list[PotenciaMaximaMensual] = []
        try:
            picos = self.obtener_potencia_maxima(
                cups=cups_real,
                codigo_distribuidora=cod_dist,
                fecha_inicio=inicio,
                fecha_fin=hoy,
                usar_cache=usar_cache,
            )
        except ErrorDatadis:
            # Algunas distribuidoras no devuelven maxímetro para todos los periodos
            picos = []

        return construir_perfil_desde_horarios(
            registros,
            fuente=f"datadis:{suministro.get('distributor', cod_dist)}",
            cups=cups_real,
            codigo_postal=cp,
            potencia_p1_kw=pot_p1,
            potencia_p2_kw=pot_p2,
            potencias_maximas=picos,
        )
