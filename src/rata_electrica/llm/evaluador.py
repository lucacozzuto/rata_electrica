"""Evaluador cualitativo basado en LLM (vía API y mediante archivo Markdown para chat).

Principio de diseño:
- El motor determinista realiza TODOS los cálculos numéricos (potencia, energía, IEE, IVA,
  Año 1 vs Año 2, sobrecoste de renovación, sensibilidad y maxímetro).
- El LLM recibe el JSON determinista ya validado y se centra únicamente en interpretar los
  resultados, detectar trampas contractuales y proponer una decisión práctica.
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import httpx

from rata_electrica.modelos import InformeComparativo

PROMPT_SISTEMA_ESPANOL = """Eres un asesor experto e independiente en tarifas eléctricas domésticas en España (peaje 2.0TD).

REGLAS ESTRICTAS:
1. NUNCA recalcules ni inventes cifras: utiliza exclusivamente los importes exactos presentes en los datos deterministas adjuntos.
2. Responde siempre en español claro, directo y estructurado en Markdown.
3. Distingue explícitamente entre el coste del Año 1 (con descuentos temporales) y el coste del Año 2 (sin descuentos).
4. Señala siempre posibles trampas o riesgos contractuales: permanencias, penalizaciones, servicios adicionales obligatorios, tarifas exclusivas para nuevos clientes, revisiones por IPC y volatilidad del PVPC/indexado.
5. Si existe una propuesta de renovación, cuantifica con claridad cuánto se pagaría de más frente a la tarifa actual y frente a las mejores alternativas.
6. Si hay recomendación de potencia (maxímetro) o análisis de sensibilidad, intégralos en tu veredicto.

ESTRUCTURA OBLIGATORIA DE TU RESPUESTA:
1. **Veredicto ejecutivo** (qué conviene hacer hoy en 3-4 líneas).
2. **Impacto de la renovación** (si aplica; si no, omite o indícalo brevemente).
3. **Top 3 ofertas recomendadas y por qué** (comparando Año 1, Año 2 y estabilidad).
4. **Alertas y letra pequeña (red flags)** de las tarifas más baratas.
5. **Sensibilidad y optimización de potencia** (riesgos si sube el consumo o el PVPC).
6. **Checklist práctico antes de contratar o cambiar**.
"""


class ErrorLLM(RuntimeError):
    """Error al invocar la API del proveedor de LLM."""


@dataclass(frozen=True)
class ConfiguracionLLM:
    """Configuración del proveedor LLM (OpenAI-compatible o Anthropic)."""

    proveedor: str = "openai_compatible"
    base_url: str = "https://api.openai.com/v1"
    modelo: str = "gpt-4o-mini"
    api_key: str = ""
    temperatura: float = 0.2
    timeout: float = 90.0

    @classmethod
    def desde_entorno(cls) -> ConfiguracionLLM:
        return cls(
            proveedor=os.getenv("LLM_PROVIDER", "openai_compatible").strip().lower(),
            base_url=os.getenv("LLM_BASE_URL", "https://api.openai.com/v1").strip().rstrip("/"),
            modelo=os.getenv("LLM_MODEL", "gpt-4o-mini").strip(),
            api_key=os.getenv("LLM_API_KEY", "").strip(),
        )


def construir_contexto_determinista(
    informe: InformeComparativo,
    *,
    top_n: int = 12,
    notas_usuario: str = "",
) -> dict[str, Any]:
    """Serializa el informe determinista a un JSON compacto (sin los 8.760 registros horarios)."""
    p = informe.perfil
    reparto = p.reparto_anual_estimado

    contexto: dict[str, Any] = {
        "generado_en": informe.generado_en.isoformat(),
        "perfil_consumo": {
            "fuente": p.fuente,
            "codigo_postal": p.codigo_postal,
            "potencia_p1_kw": p.potencia_p1_kw,
            "potencia_p2_kw": p.potencia_p2_kw,
            "periodo_datos": f"{p.fecha_inicio.isoformat()} a {p.fecha_fin.isoformat()}",
            "dias_reales": p.dias_reales,
            "es_consumo_horario_real": p.es_horario,
            "consumo_anual_estimado_kwh": p.kwh_anual_estimado,
            "reparto_anual_kwh": {
                "P1_punta": reparto[0],
                "P2_llano": reparto[1],
                "P3_valle": reparto[2],
            },
        },
        "parametros_fiscales": informe.parametros_fiscales.model_dump(mode="json"),
        "ranking_tarifas": [
            {
                "posicion": idx,
                "id": r.tarifa.id,
                "comercializadora": r.tarifa.comercializadora,
                "nombre": r.tarifa.nombre,
                "tipo": str(r.tarifa.tipo),
                "fuente": r.tarifa.fuente,
                "total_anio_1_eur": r.anio_1.total_anual_eur,
                "media_mensual_anio_1_eur": r.anio_1.media_mensual_eur,
                "total_anio_2_eur": r.anio_2.total_anual_eur,
                "coste_medio_2_anios_eur": r.coste_medio_2_anios_eur,
                "ahorro_vs_referencia_anio_1_eur": r.ahorro_vs_referencia_anio_1_eur,
                "ahorro_vs_referencia_anio_2_eur": r.ahorro_vs_referencia_anio_2_eur,
                "diferencia_vs_actual_anio_1_eur": r.diferencia_vs_actual_anio_1_eur,
                "diferencia_vs_actual_anio_2_eur": r.diferencia_vs_actual_anio_2_eur,
                "permanencia": r.tarifa.permanencia,
                "penalizacion_permanencia_eur": r.tarifa.penalizacion_permanencia_eur,
                "meses_amortizacion_permanencia": r.meses_amortizacion_permanencia,
                "servicios_adicionales": (
                    r.tarifa.tiene_servicios_adicionales
                    or r.tarifa.servicios_adicionales_mes_eur > 0
                ),
                "solo_nuevos_clientes": r.tarifa.solo_nuevos_clientes,
                "energia_verde": r.tarifa.energia_verde,
                "calculo_exacto_horario": r.anio_1.calculo_exacto_horario,
                "condiciones": r.tarifa.condiciones_texto,
                "notas": r.notas,
            }
            for idx, r in enumerate(informe.resultados[:top_n], start=1)
        ],
        "avisos": informe.avisos,
        "metadatos": informe.metadatos,
    }

    if informe.impacto_renovacion is not None:
        ir = informe.impacto_renovacion
        contexto["impacto_renovacion"] = {
            "tarifa_actual": f"{ir.tarifa_actual.tarifa.comercializadora} - {ir.tarifa_actual.tarifa.nombre}",
            "coste_actual_anio_1_eur": ir.tarifa_actual.anio_1.total_anual_eur,
            "tarifa_renovacion": f"{ir.tarifa_renovacion.tarifa.comercializadora} - {ir.tarifa_renovacion.tarifa.nombre}",
            "coste_renovacion_anio_1_eur": ir.tarifa_renovacion.anio_1.total_anual_eur,
            "sobrecoste_anual_eur": ir.sobrecoste_anual_eur,
            "sobrecoste_mensual_eur": ir.sobrecoste_mensual_eur,
            "sobrecoste_porcentaje": ir.sobrecoste_porcentaje,
            "sobrecoste_acumulado_2_anios_eur": ir.sobrecoste_acumulado_2_anios_eur,
            "mejor_alternativa": (
                f"{ir.mejor_alternativa.tarifa.comercializadora} - {ir.mejor_alternativa.tarifa.nombre}"
                if ir.mejor_alternativa
                else None
            ),
            "ahorro_cambiando_vs_renovacion_anio_1_eur": ir.ahorro_cambiando_vs_renovacion_anio_1_eur,
            "ahorro_cambiando_vs_renovacion_anio_2_eur": ir.ahorro_cambiando_vs_renovacion_anio_2_eur,
        }

    if informe.recomendacion_potencia is not None:
        contexto["recomendacion_potencia"] = informe.recomendacion_potencia.model_dump(mode="json")

    if informe.sensibilidad:
        contexto["sensibilidad"] = [s.model_dump(mode="json") for s in informe.sensibilidad]

    if notas_usuario.strip():
        contexto["notas_usuario"] = notas_usuario.strip()

    return contexto


def construir_prompt_chat_markdown(
    informe: InformeComparativo,
    *,
    top_n: int = 12,
    notas_usuario: str = "",
) -> str:
    """Genera un documento Markdown autosuficiente para pegar o adjuntar en cualquier chat LLM."""
    contexto = construir_contexto_determinista(informe, top_n=top_n, notas_usuario=notas_usuario)
    json_bonito = json.dumps(contexto, ensure_ascii=False, indent=2)

    p = informe.perfil
    reparto = p.reparto_anual_estimado

    lineas: list[str] = [
        "# Prompt de evaluación de tarifas eléctricas 2.0TD (listo para chat LLM)",
        "",
        "> **Cómo usar este archivo:** adjúntalo directamente o copia y pega todo su contenido",
        "> en ChatGPT, Claude, Gemini o tu chat LLM local favorito.",
        "> Todos los cálculos económicos ya están verificados de forma determinista.",
        "",
        "---",
        "",
        "## Instrucciones para el asistente",
        "",
        PROMPT_SISTEMA_ESPANOL.strip(),
        "",
        "---",
        "",
        "## Resumen legible del perfil y resultados",
        "",
        f"- **Origen de consumos:** `{p.fuente}` ({p.fecha_inicio.isoformat()} a {p.fecha_fin.isoformat()}, {p.dias_reales} días)",
        f"- **Código postal:** `{p.codigo_postal}` | **Potencia contratada:** P1 `{p.potencia_p1_kw:.2f} kW` / P2 `{p.potencia_p2_kw:.2f} kW`",
        f"- **Consumo anual estimado:** `{p.kwh_anual_estimado:.2f} kWh` (P1 Punta: `{reparto[0]:.1f}`, P2 Llano: `{reparto[1]:.1f}`, P3 Valle: `{reparto[2]:.1f}`)",
        "",
    ]

    if informe.impacto_renovacion is not None:
        ir = informe.impacto_renovacion
        signo = "+" if ir.sobrecoste_anual_eur >= 0 else ""
        lineas.extend(
            [
                "### Impacto de la renovación propuesta",
                "",
                f"- **Tarifa actual:** {ir.tarifa_actual.tarifa.comercializadora} — {ir.tarifa_actual.tarifa.nombre} (`{ir.tarifa_actual.anio_1.total_anual_eur:.2f} €/año`)",
                f"- **Renovación propuesta:** {ir.tarifa_renovacion.tarifa.comercializadora} — {ir.tarifa_renovacion.tarifa.nombre} (`{ir.tarifa_renovacion.anio_1.total_anual_eur:.2f} €/año`)",
                f"- **Diferencia anual:** `{signo}{ir.sobrecoste_anual_eur:.2f} €/año` (`{signo}{ir.sobrecoste_mensual_eur:.2f} €/mes`, `{signo}{ir.sobrecoste_porcentaje:.1f} %`)",
                "",
            ]
        )

    lineas.extend(
        [
            "### Tabla resumen de ofertas evaluadas (Top)",
            "",
            "| # | Comercializadora | Oferta | Tipo | Año 1 (€) | Año 2 (€) | vs Actual (€) | Media 2a (€) | Permanencia |",
            "|---:|---|---|---|---:|---:|---:|---:|---|",
        ]
    )
    for idx, r in enumerate(informe.resultados[:top_n], start=1):
        vs_act = (
            f"{r.diferencia_vs_actual_anio_1_eur:+.2f}"
            if r.diferencia_vs_actual_anio_1_eur is not None
            else "-"
        )
        perm = (
            f"Sí ({r.tarifa.penalizacion_permanencia_eur:.0f} €)" if r.tarifa.permanencia else "No"
        )
        lineas.append(
            f"| {idx} | {r.tarifa.comercializadora} | {r.tarifa.nombre} | {r.tarifa.tipo} | "
            f"{r.anio_1.total_anual_eur:.2f} | {r.anio_2.total_anual_eur:.2f} | "
            f"{vs_act} | {r.coste_medio_2_anios_eur:.2f} | {perm} |"
        )

    if notas_usuario.strip():
        lineas.extend(["", "### Contexto adicional del usuario", "", notas_usuario.strip()])

    lineas.extend(
        [
            "",
            "---",
            "",
            "## Datos deterministas completos (JSON)",
            "",
            "```json",
            json_bonito,
            "```",
            "",
        ]
    )
    return "\n".join(lineas)


def generar_archivo_prompt_chat(
    informe: InformeComparativo,
    ruta_salida: Path | str,
    *,
    top_n: int = 12,
    notas_usuario: str = "",
) -> Path:
    """Guarda en disco el archivo Markdown listo para pegar o subir a un chat LLM."""
    destino = Path(ruta_salida)
    destino.parent.mkdir(parents=True, exist_ok=True)
    contenido = construir_prompt_chat_markdown(
        informe,
        top_n=top_n,
        notas_usuario=notas_usuario,
    )
    destino.write_text(contenido, encoding="utf-8")
    return destino


class EvaluadorLLM:
    """Cliente agnóstico para evaluar los resultados deterministas vía API de LLM."""

    def __init__(
        self,
        config: ConfiguracionLLM | None = None,
        *,
        client: httpx.Client | None = None,
    ) -> None:
        self.config = config or ConfiguracionLLM.desde_entorno()
        self._client_externo = client is not None
        self._client = client or httpx.Client(timeout=self.config.timeout)

    def __enter__(self) -> EvaluadorLLM:
        return self

    def __exit__(self, *_: object) -> None:
        self.cerrar()

    def cerrar(self) -> None:
        if not self._client_externo:
            self._client.close()

    def _invocar_openai_compatible(self, prompt_usuario: str) -> str:
        url = f"{self.config.base_url.rstrip('/')}/chat/completions"
        headers = {"Content-Type": "application/json"}
        if self.config.api_key:
            headers["Authorization"] = f"Bearer {self.config.api_key}"

        payload = {
            "model": self.config.modelo,
            "temperature": self.config.temperatura,
            "messages": [
                {"role": "system", "content": PROMPT_SISTEMA_ESPANOL},
                {"role": "user", "content": prompt_usuario},
            ],
        }
        resp = self._client.post(url, json=payload, headers=headers)
        if resp.status_code != 200:
            raise ErrorLLM(f"Error en API LLM ({url}, HTTP {resp.status_code}): {resp.text[:300]}")
        datos = resp.json()
        try:
            return str(datos["choices"][0]["message"]["content"]).strip()
        except (KeyError, IndexError, TypeError) as exc:
            raise ErrorLLM(f"Respuesta inesperada de la API OpenAI-compatible: {datos}") from exc

    def _invocar_anthropic(self, prompt_usuario: str) -> str:
        if not self.config.api_key:
            raise ErrorLLM("Falta LLM_API_KEY para el proveedor 'anthropic'.")

        base = self.config.base_url.rstrip("/")
        if "anthropic.com" not in base:
            base = "https://api.anthropic.com"
        url = f"{base}/v1/messages"
        headers = {
            "Content-Type": "application/json",
            "x-api-key": self.config.api_key,
            "anthropic-version": "2023-06-01",
        }
        payload = {
            "model": self.config.modelo,
            "max_tokens": 2048,
            "temperature": self.config.temperatura,
            "system": PROMPT_SISTEMA_ESPANOL,
            "messages": [{"role": "user", "content": prompt_usuario}],
        }
        resp = self._client.post(url, json=payload, headers=headers)
        if resp.status_code != 200:
            raise ErrorLLM(f"Error en API Anthropic (HTTP {resp.status_code}): {resp.text[:300]}")
        datos = resp.json()
        bloques = datos.get("content", [])
        textos = [
            b.get("text", "") for b in bloques if isinstance(b, dict) and b.get("type") == "text"
        ]
        if not textos:
            raise ErrorLLM(f"Respuesta vacía o inesperada de Anthropic: {datos}")
        return "\n".join(textos).strip()

    def evaluar(
        self,
        informe: InformeComparativo,
        *,
        top_n: int = 12,
        notas_usuario: str = "",
    ) -> str:
        """Envía el JSON determinista al LLM configurado y devuelve el análisis en español."""
        contexto = construir_contexto_determinista(
            informe,
            top_n=top_n,
            notas_usuario=notas_usuario,
        )
        prompt_usuario = (
            "Analiza los siguientes resultados deterministas de tarifas eléctricas domésticas 2.0TD "
            "en España y emite tu recomendación siguiendo estrictamente la estructura indicada:\n\n"
            "```json\n"
            f"{json.dumps(contexto, ensure_ascii=False, indent=2)}\n"
            "```"
        )

        if self.config.proveedor == "anthropic":
            return self._invocar_anthropic(prompt_usuario)
        return self._invocar_openai_compatible(prompt_usuario)
