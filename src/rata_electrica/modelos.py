"""Modelos de datos (Pydantic v2) para consumos, facturas, tarifas y simulaciones 2.0TD."""

from __future__ import annotations

from datetime import date, datetime
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, Field, model_validator


class PeriodoEnergia(StrEnum):
    """Periodos de energía del peaje doméstico 2.0TD."""

    P1 = "P1"  # Punta
    P2 = "P2"  # Llano
    P3 = "P3"  # Valle


class TipoTarifa(StrEnum):
    """Modalidad de precio de la energía."""

    FIJA_UN_PRECIO = "fija_1p"
    FIJA_TRES_PERIODOS = "fija_3p"
    PVPC = "pvpc"
    INDEXADA = "indexada"
    ESTIMACION_CNMC = "estimacion_cnmc"


class ZonaFiscal(StrEnum):
    """Régimen de impuesto indirecto en España."""

    PENINSULA_BALEARES = "peninsula_baleares"  # IVA 21 % (o tipo configurado)
    CANARIAS = "canarias"  # IGIC 0 % / 3 % / 7 % según potencia y normativa
    CEUTA_MELILLA = "ceuta_melilla"  # IPSI


class RegistroConsumoHorario(BaseModel):
    """Un registro de consumo horario real (kWh) de contador inteligente."""

    fecha: date
    hora: int = Field(
        ge=0, le=23, description="Hora de inicio del tramo (0 = 00:00-01:00, ..., 23 = 23:00-24:00)"
    )
    kwh: float = Field(ge=0.0)
    periodo: PeriodoEnergia | None = None
    cups: str | None = None
    metodo_obtencion: str | None = None

    @property
    def clave_horaria(self) -> str:
        """Clave ISO determinista 'YYYY-MM-DDTHH' para cruzar con precios PVPC/spot."""
        return f"{self.fecha.isoformat()}T{self.hora:02d}"


class PotenciaMaximaMensual(BaseModel):
    """Pico mensual de potencia demandada (maxímetro) registrado por la distribuidora."""

    fecha: date
    hora: str | None = None
    kw: float = Field(ge=0.0)
    periodo: str = Field(description="P1 (punta) o P2 (valle)")


class PerfilConsumo(BaseModel):
    """Perfil de consumo anualizado o real (horario o agregado por periodos P1/P2/P3)."""

    fuente: str = Field(
        description="Origen de los datos: datadis, edistribucion_csv, factura, etc."
    )
    cups: str | None = None
    codigo_postal: str = Field(default="28001", min_length=5, max_length=5)
    potencia_p1_kw: float = Field(default=3.45, gt=0.0, le=15.0)
    potencia_p2_kw: float = Field(default=3.45, gt=0.0, le=15.0)
    fecha_inicio: date
    fecha_fin: date
    dias_reales: int = Field(ge=1)
    kwh_p1: float = Field(ge=0.0)
    kwh_p2: float = Field(ge=0.0)
    kwh_p3: float = Field(ge=0.0)
    registros_horarios: list[RegistroConsumoHorario] = Field(default_factory=list)
    potencias_maximas: list[PotenciaMaximaMensual] = Field(default_factory=list)

    @property
    def kwh_total(self) -> float:
        return round(self.kwh_p1 + self.kwh_p2 + self.kwh_p3, 3)

    @property
    def factor_anualizacion(self) -> float:
        return 365.0 / float(self.dias_reales)

    @property
    def kwh_anual_estimado(self) -> float:
        return round(self.kwh_total * self.factor_anualizacion, 2)

    @property
    def reparto_anual_estimado(self) -> tuple[float, float, float]:
        f = self.factor_anualizacion
        return (
            round(self.kwh_p1 * f, 2),
            round(self.kwh_p2 * f, 2),
            round(self.kwh_p3 * f, 2),
        )

    @property
    def potencia_maxima_contratada(self) -> float:
        return max(self.potencia_p1_kw, self.potencia_p2_kw)

    @property
    def es_horario(self) -> bool:
        return len(self.registros_horarios) > 0


class DatosFactura(BaseModel):
    """Datos estructurados extraídos de una factura eléctrica española (QR CNMC, PDF o YAML)."""

    comercializadora: str = "Desconocida"
    cups: str | None = None
    codigo_postal: str = "28001"
    potencia_p1_kw: float = Field(gt=0.0, le=15.0)
    potencia_p2_kw: float = Field(gt=0.0, le=15.0)
    fecha_inicio: date
    fecha_fin: date
    consumo_periodo_p1_kwh: float = Field(default=0.0, ge=0.0)
    consumo_periodo_p2_kwh: float = Field(default=0.0, ge=0.0)
    consumo_periodo_p3_kwh: float = Field(default=0.0, ge=0.0)
    consumo_anual_p1_kwh: float | None = Field(default=None, ge=0.0)
    consumo_anual_p2_kwh: float | None = Field(default=None, ge=0.0)
    consumo_anual_p3_kwh: float | None = Field(default=None, ge=0.0)
    precio_potencia_p1_anio: float | None = Field(default=None, ge=0.0)
    precio_potencia_p2_anio: float | None = Field(default=None, ge=0.0)
    precio_energia_p1_kwh: float | None = Field(default=None, ge=0.0)
    precio_energia_p2_kwh: float | None = Field(default=None, ge=0.0)
    precio_energia_p3_kwh: float | None = Field(default=None, ge=0.0)
    importe_total_eur: float | None = Field(default=None, ge=0.0)
    fin_contrato: str | None = None
    url_qr: str | None = None
    notas: list[str] = Field(default_factory=list)


class DescuentoTarifa(BaseModel):
    """Descuento promocional con posible caducidad (típico del primer año)."""

    descripcion: str = "Descuento promocional"
    porcentaje_energia: float = Field(default=0.0, ge=0.0, le=100.0)
    porcentaje_potencia: float = Field(default=0.0, ge=0.0, le=100.0)
    porcentaje_total_antes_impuestos: float = Field(default=0.0, ge=0.0, le=100.0)
    abono_fijo_anual_eur: float = Field(default=0.0, ge=0.0)
    duracion_meses: int | None = Field(
        default=12,
        ge=1,
        description="Meses que aplica el descuento. None indica indefinido.",
    )


class Tarifa(BaseModel):
    """Definición completa de una tarifa eléctrica doméstica 2.0TD."""

    id: str
    comercializadora: str
    nombre: str
    tipo: TipoTarifa = TipoTarifa.FIJA_UN_PRECIO
    fuente: str = "manual"

    # Precios del término de potencia (€/kW y año, sin impuestos).
    # También se aceptan en €/kW y día (formato habitual en facturas españolas) y se anualizan ×365.
    precio_potencia_p1_anio: float = Field(default=0.0, ge=0.0)
    precio_potencia_p2_anio: float = Field(default=0.0, ge=0.0)
    precio_potencia_p1_dia: float | None = Field(default=None, ge=0.0)
    precio_potencia_p2_dia: float | None = Field(default=None, ge=0.0)

    # Precios del término de energía (€/kWh, sin impuestos)
    precio_energia_p1_kwh: float = Field(default=0.0, ge=0.0)
    precio_energia_p2_kwh: float = Field(default=0.0, ge=0.0)
    precio_energia_p3_kwh: float = Field(default=0.0, ge=0.0)

    # Para tarifas indexadas (coste spot + peajes/cargos + margen) o cuota mensual de gestión
    margen_indexada_kwh: float = Field(default=0.0, ge=0.0)
    cuota_mensual_eur: float = Field(default=0.0, ge=0.0)

    # Para ofertas devueltas directamente por el comparador CNMC (importes ya calculados por CNMC)
    importe_cnmc_anio_1: float | None = Field(default=None, ge=0.0)
    importe_cnmc_anio_2: float | None = Field(default=None, ge=0.0)

    # Servicios adicionales obligatorios/vinculados (€/mes, sin impuestos)
    servicios_adicionales_mes_eur: float = Field(default=0.0, ge=0.0)
    tiene_servicios_adicionales: bool = False

    # Condiciones contractuales
    permanencia: bool = False
    permanencia_meses: int = Field(default=0, ge=0)
    penalizacion_permanencia_eur: float = Field(default=0.0, ge=0.0)
    solo_nuevos_clientes: bool = False
    energia_verde: bool = False
    revision_precios: str | None = None
    validez: str | None = None
    descuentos: list[DescuentoTarifa] = Field(default_factory=list)
    condiciones_texto: str = ""

    @model_validator(mode="after")
    def _normalizar_precios(self) -> Tarifa:
        """Convierte potencia €/kW·día a €/kW·año si se indica y replica precio único 24h."""
        if self.precio_potencia_p1_dia is not None and self.precio_potencia_p1_anio == 0:
            self.precio_potencia_p1_anio = round(self.precio_potencia_p1_dia * 365.0, 6)
        if self.precio_potencia_p2_dia is not None and self.precio_potencia_p2_anio == 0:
            self.precio_potencia_p2_anio = round(self.precio_potencia_p2_dia * 365.0, 6)
        if (
            self.tipo == TipoTarifa.FIJA_UN_PRECIO
            and self.precio_energia_p1_kwh > 0
            and self.precio_energia_p2_kwh == 0
            and self.precio_energia_p3_kwh == 0
        ):
            self.precio_energia_p2_kwh = self.precio_energia_p1_kwh
            self.precio_energia_p3_kwh = self.precio_energia_p1_kwh
        return self


class ParametrosFiscales(BaseModel):
    """Impuestos y conceptos regulados de la factura española 2.0TD."""

    zona: ZonaFiscal = ZonaFiscal.PENINSULA_BALEARES
    tipo_iee: float = Field(
        default=0.051126963,
        ge=0.0,
        le=0.2,
        description="Impuesto Especial sobre la Electricidad (estándar 5,1126963 %).",
    )
    tipo_iva: float = Field(
        default=0.21,
        ge=0.0,
        le=0.3,
        description="IVA (21 % Península/Baleares), IGIC (Canarias) o IPSI (Ceuta/Melilla).",
    )
    alquiler_contador_dia_eur: float = Field(
        default=0.02663,
        ge=0.0,
        description="Alquiler diario típico de contador inteligente monofásico (~0,81 €/mes).",
    )
    financiacion_bono_social_dia_eur: float = Field(
        default=0.006282,
        ge=0.0,
        description="Coste regulado diario de financiación del bono social.",
    )


class DesgloseAnual(BaseModel):
    """Desglose determinista de costes para un año completo (365 días)."""

    termino_potencia_p1_eur: float = 0.0
    termino_potencia_p2_eur: float = 0.0
    termino_energia_p1_eur: float = 0.0
    termino_energia_p2_eur: float = 0.0
    termino_energia_p3_eur: float = 0.0
    cuota_fija_anual_eur: float = 0.0
    servicios_adicionales_anual_eur: float = 0.0
    descuentos_anual_eur: float = 0.0
    bono_social_anual_eur: float = 0.0
    subtotal_energia_potencia_eur: float = 0.0
    iee_eur: float = 0.0
    alquiler_contador_anual_eur: float = 0.0
    base_imponible_iva_eur: float = 0.0
    iva_eur: float = 0.0
    total_anual_eur: float = 0.0
    media_mensual_eur: float = 0.0
    calculo_exacto_horario: bool = False
    metodo: str = "determinista_2_0_td"


class ResultadoTarifa(BaseModel):
    """Evaluación completa de una tarifa (Año 1 y Año 2) frente al perfil de consumo."""

    tarifa: Tarifa
    anio_1: DesgloseAnual
    anio_2: DesgloseAnual
    coste_medio_2_anios_eur: float
    ahorro_vs_referencia_anio_1_eur: float | None = None
    ahorro_vs_referencia_anio_2_eur: float | None = None
    diferencia_vs_actual_anio_1_eur: float | None = None
    diferencia_vs_actual_anio_2_eur: float | None = None
    meses_amortizacion_permanencia: float | None = None
    notas: list[str] = Field(default_factory=list)


class ImpactoRenovacion(BaseModel):
    """Comparativa exacta entre el contrato actual y la propuesta de renovación."""

    tarifa_actual: ResultadoTarifa
    tarifa_renovacion: ResultadoTarifa
    sobrecoste_anual_eur: float
    sobrecoste_mensual_eur: float
    sobrecoste_porcentaje: float
    sobrecoste_acumulado_2_anios_eur: float
    mejor_alternativa: ResultadoTarifa | None = None
    ahorro_cambiando_vs_renovacion_anio_1_eur: float | None = None
    ahorro_cambiando_vs_renovacion_anio_2_eur: float | None = None


class RecomendacionPotencia(BaseModel):
    """Análisis de optimización de potencia contratada según el maxímetro."""

    potencia_contratada_p1_kw: float
    potencia_contratada_p2_kw: float
    pico_maximo_p1_kw: float
    pico_maximo_p2_kw: float
    potencia_recomendada_p1_kw: float
    potencia_recomendada_p2_kw: float
    margen_seguridad_pct: float
    ahorro_anual_estimado_eur: float
    comentario: str


class PuntoSensibilidad(BaseModel):
    """Resultado de un escenario de sensibilidad (variación de consumo o PVPC)."""

    etiqueta: str
    factor_consumo: float = 1.0
    factor_pvpc: float = 1.0
    totales_por_tarifa_eur: dict[str, float]


class InformeComparativo(BaseModel):
    """Contenedor determinista completo que se exporta a JSON/Markdown y se entrega al LLM."""

    generado_en: datetime
    perfil: PerfilConsumo
    parametros_fiscales: ParametrosFiscales
    resultados: list[ResultadoTarifa]
    impacto_renovacion: ImpactoRenovacion | None = None
    recomendacion_potencia: RecomendacionPotencia | None = None
    sensibilidad: list[PuntoSensibilidad] = Field(default_factory=list)
    avisos: list[str] = Field(default_factory=list)
    evaluacion_llm: str | None = None
    metadatos: dict[str, Any] = Field(default_factory=dict)
