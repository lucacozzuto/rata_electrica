"""Carga de escenarios, tarifa actual, propuestas de renovación y ofertas desde YAML/JSON."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel, Field

from rata_electrica.modelos import ParametrosFiscales, Tarifa


class ConfiguracionEscenario(BaseModel):
    """Archivo declarativo del usuario con contrato actual, renovación y ofertas custom."""

    tarifa_actual: Tarifa | None = None
    tarifa_renovacion: Tarifa | None = None
    ofertas_personalizadas: list[Tarifa] = Field(default_factory=list)
    parametros_fiscales: ParametrosFiscales = Field(default_factory=ParametrosFiscales)
    notas_usuario: str = ""


def cargar_escenario_yaml(ruta: Path | str) -> ConfiguracionEscenario:
    """Lee un archivo YAML o JSON con tarifa actual, propuesta de renovación y ofertas extra."""
    ruta_path = Path(ruta)
    if not ruta_path.exists():
        raise FileNotFoundError(f"No se encontró el archivo de escenario/tarifas: {ruta_path}")

    contenido = ruta_path.read_text(encoding="utf-8")
    if ruta_path.suffix.lower() == ".json":
        crudo: dict[str, Any] = json.loads(contenido)
    else:
        crudo = yaml.safe_load(contenido) or {}

    return ConfiguracionEscenario.model_validate(crudo)
