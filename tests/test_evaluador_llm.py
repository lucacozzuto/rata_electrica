"""Pruebas del evaluador LLM (API OpenAI/Anthropic + archivo chat) y flujo CLI end-to-end."""

from pathlib import Path

from pytest_httpx import HTTPXMock
from typer.testing import CliRunner

from rata_electrica.calculo import generar_informe_comparativo
from rata_electrica.cli import app
from rata_electrica.consumos.csv_distribuidoras import cargar_csv_distribuidora
from rata_electrica.llm import (
    ConfiguracionLLM,
    EvaluadorLLM,
    construir_contexto_determinista,
    generar_archivo_prompt_chat,
)
from rata_electrica.ofertas.catalogo import cargar_escenario_yaml


def _construir_informe_ejemplo():
    perfil = cargar_csv_distribuidora(
        Path("ejemplos/consumo_edistribucion.csv"),
        codigo_postal="08001",
        potencia_p1_kw=4.6,
        potencia_p2_kw=4.6,
    )
    esc = cargar_escenario_yaml(Path("ejemplos/contrato_y_renovacion.yaml"))
    informe = generar_informe_comparativo(
        perfil,
        esc.ofertas_personalizadas,
        tarifa_actual=esc.tarifa_actual,
        tarifa_renovacion=esc.tarifa_renovacion,
        fiscal=esc.parametros_fiscales,
    )
    return informe, esc.notas_usuario


def test_generar_archivo_prompt_chat_markdown(tmp_path: Path) -> None:
    informe, notas = _construir_informe_ejemplo()
    ctx = construir_contexto_determinista(informe, notas_usuario=notas)
    assert "ranking_tarifas" in ctx
    assert "impacto_renovacion" in ctx
    assert "registros_horarios" not in ctx["perfil_consumo"]

    ruta = generar_archivo_prompt_chat(
        informe,
        tmp_path / "prompt_para_llm.md",
        notas_usuario=notas,
    )
    contenido = ruta.read_text(encoding="utf-8")
    assert "NUNCA recalcules ni inventes cifras" in contenido
    assert "Impacto de la renovación propuesta" in contenido
    assert "```json" in contenido
    assert "Compañía Actual S.A." in contenido


def test_evaluador_llm_openai_compatible(httpx_mock: HTTPXMock) -> None:
    informe, notas = _construir_informe_ejemplo()
    httpx_mock.add_response(
        method="POST",
        url="https://api.ejemplo.test/v1/chat/completions",
        json={
            "choices": [
                {
                    "message": {
                        "content": "## Veredicto ejecutivo\nConviene cambiar de tarifa antes de la renovación."
                    }
                }
            ]
        },
    )

    cfg = ConfiguracionLLM(
        proveedor="openai_compatible",
        base_url="https://api.ejemplo.test/v1",
        modelo="modelo-test",
        api_key="clave-falsa",
    )
    with EvaluadorLLM(cfg) as ev:
        respuesta = ev.evaluar(informe, notas_usuario=notas)

    assert "Veredicto ejecutivo" in respuesta


def test_evaluador_llm_anthropic(httpx_mock: HTTPXMock) -> None:
    informe, notas = _construir_informe_ejemplo()
    httpx_mock.add_response(
        method="POST",
        url="https://api.anthropic.com/v1/messages",
        json={
            "content": [{"type": "text", "text": "## Veredicto ejecutivo\nEvita la renovación."}]
        },
    )

    cfg = ConfiguracionLLM(
        proveedor="anthropic",
        base_url="https://api.anthropic.com",
        modelo="claude-3-5-sonnet-latest",
        api_key="clave-anthropic",
    )
    with EvaluadorLLM(cfg) as ev:
        respuesta = ev.evaluar(informe, notas_usuario=notas)

    assert "Evita la renovación" in respuesta


def test_cli_comparar_y_evaluar_llm_solo_archivo(tmp_path: Path) -> None:
    runner = CliRunner()
    ruta_prompt = tmp_path / "prompt_chat.md"
    ruta_md = tmp_path / "informe.md"
    ruta_json = tmp_path / "informe.json"

    res = runner.invoke(
        app,
        [
            "comparar",
            "--csv",
            "ejemplos/consumo_edistribucion.csv",
            "--escenario",
            "ejemplos/contrato_y_renovacion.yaml",
            "--cp",
            "08001",
            "--potencia-p1",
            "4.6",
            "--potencia-p2",
            "4.6",
            "--exportar-prompt-llm",
            str(ruta_prompt),
            "--salida-md",
            str(ruta_md),
            "--salida-json",
            str(ruta_json),
        ],
    )
    assert res.exit_code == 0, res.output
    assert ruta_prompt.exists()
    assert ruta_md.exists()
    assert ruta_json.exists()

    # Re-generar prompt desde JSON determinista
    ruta_prompt_2 = tmp_path / "prompt_chat_2.md"
    res2 = runner.invoke(
        app,
        [
            "evaluar-llm",
            str(ruta_json),
            "--solo-archivo",
            "--salida-prompt",
            str(ruta_prompt_2),
            "--notas",
            "Prefiero tarifa fija sin permanencia.",
        ],
    )
    assert res2.exit_code == 0, res2.output
    assert ruta_prompt_2.exists()
    assert "Prefiero tarifa fija sin permanencia." in ruta_prompt_2.read_text(encoding="utf-8")
