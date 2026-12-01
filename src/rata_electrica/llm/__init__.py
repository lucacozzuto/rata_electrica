"""Evaluación cualitativa mediante API de LLM y exportación de archivo listo para chat."""

from rata_electrica.llm.evaluador import (
    ConfiguracionLLM,
    ErrorLLM,
    EvaluadorLLM,
    construir_contexto_determinista,
    construir_prompt_chat_markdown,
    generar_archivo_prompt_chat,
)

__all__ = [
    "ConfiguracionLLM",
    "ErrorLLM",
    "EvaluadorLLM",
    "construir_contexto_determinista",
    "construir_prompt_chat_markdown",
    "generar_archivo_prompt_chat",
]
