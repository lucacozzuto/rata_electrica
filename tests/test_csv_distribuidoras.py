"""Pruebas de lectura de CSV horarios de distribuidoras (e-distribución, Datadis, i-DE, UFD)."""

from pathlib import Path

from rata_electrica.consumos.csv_distribuidoras import cargar_csv_distribuidora


def test_cargar_csv_edistribucion_ejemplo() -> None:
    ruta = Path("ejemplos/consumo_edistribucion.csv")
    perfil = cargar_csv_distribuidora(
        ruta, codigo_postal="08001", potencia_p1_kw=4.6, potencia_p2_kw=4.6
    )

    assert perfil.cups == "ES0031000000000001AA0F"
    assert perfil.dias_reales == 14
    assert len(perfil.registros_horarios) == 336
    assert perfil.kwh_p1 > 0
    assert perfil.kwh_p2 > 0
    assert perfil.kwh_p3 > 0
    assert perfil.es_horario is True


def test_cargar_csv_formato_datadis_y_horas_01_24(tmp_path: Path) -> None:
    archivo = tmp_path / "datadis.csv"
    archivo.write_text(
        "CUPS;Fecha;Hora;Consumo_kWh;Metodo_obtencion\n"
        "ES0021000000000001BB0F;2026/01/12;01:00;0,500;Real\n"
        "ES0021000000000001BB0F;2026/01/12;11:00;1,250;Real\n"
        "ES0021000000000001BB0F;2026/01/12;16:00;0,750;Real\n"
        "ES0021000000000001BB0F;2026/01/12;24:00;0,400;Real\n",
        encoding="utf-8",
    )
    perfil = cargar_csv_distribuidora(archivo, codigo_postal="28013", potencia_p1_kw=3.45)

    assert perfil.cups == "ES0021000000000001BB0F"
    assert len(perfil.registros_horarios) == 4
    # 01:00 -> hora 0 (P3), 11:00 -> hora 10 (P1), 16:00 -> hora 15 (P2), 24:00 -> hora 23 (P2)
    assert perfil.kwh_p3 == 0.5
    assert perfil.kwh_p1 == 1.25
    assert perfil.kwh_p2 == 1.15


def test_cargar_csv_con_coma_y_wh(tmp_path: Path) -> None:
    archivo = tmp_path / "ide.csv"
    archivo.write_text(
        "Fecha,Hora,Consumo_Wh\n2026-01-12,0,300\n2026-01-12,10,1000\n",
        encoding="utf-8",
    )
    perfil = cargar_csv_distribuidora(archivo)
    assert perfil.kwh_p3 == 0.3
    assert perfil.kwh_p1 == 1.0
