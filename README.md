# ⚡ rata_electrica

Herramienta en Python para **analizar, comparar y simular tarifas eléctricas domésticas en España (peaje 2.0TD)** combinando:

1. **Datos reales de consumo horario** del último año (API oficial de **Datadis** —que cubre *e-distribución*, *i-DE*, *UFD*, *E-Redes* y *Viesgo*—, exportación **CSV de `zonaprivada.edistribucion.com` / i-DE / UFD / Datadis**, o **facturas** mediante código QR CNMC / PDF / YAML).
2. **Ofertas reales vía API** del **Comparador Oficial de la CNMC** y precios horarios oficiales **PVPC 2.0TD de Red Eléctrica de España (REE APIDatos / ESIOS)**.
3. **Motor de cálculo 100 % determinista**: calcula al céntimo potencia P1/P2, energía (1 precio, 3 periodos P1/P2/P3, o cruce horario exacto con PVPC), descuentos que caducan en el Año 2, alquiler de contador, bono social, IEE e IVA/IGIC/IPSI.
4. **Simulador de renovaciones y escenarios (*what-if*)**: cuantifica exactamente cuánto pagarías de más si aceptas una carta de renovación más cara, analiza sensibilidad (±15 % consumo, subida/bajada del PVPC) y revisa si te sobra potencia contratada según el *maxímetro*.
5. **Evaluación cualitativa mediante LLM (doble modo)**:
   - **Vía API** (`--llm`): compatible con OpenAI, Gemini, Anthropic o modelos locales (Ollama / LiteRT).
   - **Archivo listo para chat** (`--exportar-prompt-llm`): genera un Markdown autosuficiente (`prompt_para_llm.md`) para copiar/pegar o adjuntar directamente en ChatGPT, Claude o Gemini sin configurar ninguna API key.

> **Principio clave de diseño:** el LLM **nunca** hace cuentas. Todos los números los calcula el motor determinista; el LLM solo interpreta resultados, detecta trampas contractuales (permanencias, subidas en el Año 2, servicios añadidos, volatilidad) y redacta una recomendación práctica.

---

## Instalación

Requiere **Python >= 3.12** y [`uv`](https://docs.astral.sh/uv/) (recomendado):

```bash
git clone https://github.com/lucacozzuto/rata_electrica.git
cd rata_electrica
uv sync
```

Opcionalmente, crea tu archivo `.env` a partir de la plantilla si vas a usar la API de Datadis, un token de ESIOS o evaluación LLM por API:

```bash
cp .env.example .env
```

### Ejecución en contenedor (Apple `container` en macOS, Docker o Podman)

El repositorio incluye un [`Containerfile`](Containerfile) minimalista (sin interfaz web, usuario no-root y sin copiar tus datos privados en la imagen):

```bash
# 1. Construir la imagen con Apple container (macOS)
container build -t rata-electrica -f Containerfile .

# 2. Probar con los datos de ejemplo (montando tu carpeta local de salida)
mkdir -p salida
container run --rm \
  -v "$(pwd)/salida:/salida" \
  rata-electrica comparar \
    --csv ejemplos/consumo_edistribucion.csv \
    --escenario ejemplos/contrato_y_renovacion.yaml \
    --cp 08001 --potencia-p1 4.6 --potencia-p2 4.6 \
    --exportar-prompt-llm /salida/prompt_para_llm.md

# 3. Ejecutar con tus datos privados locales (últimos 365 días, CNMC + catálogo comunitario + PVPC)
mkdir -p datos_privados salida
container run --rm \
  --env-file .env \
  -v "$(pwd)/datos_privados:/datos:ro" \
  -v "$(pwd)/salida:/salida" \
  rata-electrica comparar \
    --csv /datos \
    --factura "/datos/tu_factura.pdf" \
    --escenario /datos/mi_renovacion.json \
    --cnmc --comunidad --pvpc \
    --exportar-prompt-llm /salida/prompt_para_llm.md \
    --salida-md /salida/informe.md
```

> **Nota:** por defecto `--solo-ultimo-anio` está activo, por lo que aunque exportes varios CSV o más de un año de histórico, la herramienta deduplica y toma únicamente los **últimos 365 días**. Si pasas una carpeta a `--csv` (por ejemplo `/datos`), combina automáticamente todos los `.csv` válidos (ignorando ficheros auxiliares como `No_hay_datos_*.csv`).
> - Con `--comunidad` se descarga el catálogo abierto actualizado (`soker90/tarifas-luz`), que cubre grandes comercializadoras frecuentemente ausentes en la CNMC (Iberdrola, Naturgy, Repsol, TotalEnergies, Gana Energía, etc.). También puedes pasar cualquier otro archivo o URL JSON con `--catalogo-url <ruta_o_url>`.
> - En el YAML/JSON de tarifas puedes indicar la potencia tanto en `precio_potencia_p1_anio` (`€/kW·año`) como en `precio_potencia_p1_dia` (`€/kW·día`, formato habitual en facturas españolas).

---

## Cómo descargar tu histórico de consumos del último año

Para una comparativa fiel necesitas los **últimos 365 días de consumo horario** (~8.760 filas). Guarda los archivos descargados dentro de `datos_privados/` (carpeta excluida en `.gitignore`).

### Opción 1 — Desde `zonaprivada.edistribucion.com` (Endesa Distribución)

1. Entra en [zonaprivada.edistribucion.com](https://zonaprivada.edistribucion.com) con tu DNI/NIE y contraseña (si es tu primera vez, regístrate con el código **CUPS** que aparece en tu factura).
2. Ve al menú **"Mi consumo"** y selecciona tu suministro (CUPS / dirección).
3. Para obtener los últimos 12 meses de una vez, utiliza **"Descarga masiva de curvas"** (si no te aparece o prefieres hacerlo por tramos, en **"Consulta avanzada"** puedes exportar bloques de hasta 60 días):
   - Selecciona tu **CUPS**.
   - Elige el rango de fechas de los **últimos 12 meses** (por ejemplo, desde hace 1 año hasta ayer).
   - Pulsa **"Solicitar descarga"**.
4. Espera unos minutos hasta que aparezca el aviso en el **icono de la campana** (notificaciones, arriba a la derecha) y descarga el archivo (suele venir en `.zip`).
5. Descomprime el/los archivos `.csv` dentro de `datos_privados/`.
   - *Si descargaste varios bloques (p. ej. 2 semestres o varios CSV de 60 días)*, mételos todos en `datos_privados/`: al pasar `--csv datos_privados`, la herramienta los **combina, deduplica y recorta automáticamente a los últimos 365 días**.

### Opción 2 — Desde `datadis.es` (válido para *e-distribución*, *i-DE*, *UFD*, *E-Redes* y *Viesgo*)

**Datadis** es la plataforma oficial conjunta de todas las distribuidoras españolas. Permite descargar el año completo tanto por web (CSV) como por API.

#### 2a. Descarga manual de CSV desde la web de Datadis
1. Entra en [datadis.es](https://datadis.es) → **Área privada** (si no tienes cuenta, regístrate como particular con tu NIF/NIE).
2. Ve a **Mis suministros** y localiza tu contrato (CUPS).
3. Pulsa el botón **Descargar** de ese suministro y configura:
   - **Tipo de datos:** Consumo (kWh)
   - **Formato:** `CSV`
   - **Rango de fechas:** los últimos 12 meses (en los que seas titular del contrato)
4. Pulsa **Preparar descarga** y, cuando esté listo (te llegará aviso por correo), recógelo en el **Centro de descargas** y guarda el `.csv` en `datos_privados/`.

#### 2b. Descarga automática vía API oficial de Datadis (incluye *maxímetro*)
1. Añade `DATADIS_USERNAME` (tu NIF/NIE) y `DATADIS_PASSWORD` en `.env`.
2. Descarga los últimos 365 días directamente (se cachea localmente para evitar límites `429`):

```bash
# En local con uv:
uv run rata-electrica descargar-datadis --salida-csv datos_privados/mi_consumo.csv

# O con Apple container:
container run --rm \
  --env-file .env \
  -v "$(pwd)/datos_privados:/datos" \
  rata-electrica descargar-datadis --salida-csv /datos/mi_consumo.csv
```

### Opción 3 — Otras distribuidoras (`i-de.es`, `ufd.es`)

Descarga el CSV horario de los últimos 12 meses desde el área privada de tu distribuidora y guárdalo en `datos_privados/`. El parser detecta automáticamente delimitador (`;` o `,`), decimales con coma o punto, unidades (`kWh` o `Wh`) y formato de hora (`1..24`, `01:00..24:00` o `0..23`), clasificando cada hora en `P1/P2/P3` con el calendario oficial 2.0TD (fines de semana y festivos nacionales).

### Opción 4 — A partir de una factura española (código QR oficial CNMC, PDF o YAML)

Todas las facturas españolas `<15 kW` incluyen un código QR oficial de la CNMC con tus consumos anuales P1/P2/P3, potencias contratadas y precios actuales:

```bash
uv run rata-electrica leer-factura "https://comparador.cnmc.gob.es/comparador/QRE?..."
# o bien con un archivo PDF o YAML:
uv run rata-electrica leer-factura ejemplos/factura_ejemplo.yaml
```

---

## Uso rápido (prueba inmediata con los datos de ejemplo)

### 1. Comparativa determinista + impacto de renovación + archivo para chat LLM (sin API keys)

```bash
uv run rata-electrica comparar \
  --csv ejemplos/consumo_edistribucion.csv \
  --escenario ejemplos/contrato_y_renovacion.yaml \
  --cp 08001 --potencia-p1 4.6 --potencia-p2 4.6 \
  --exportar-prompt-llm salida/prompt_para_llm.md \
  --salida-md salida/informe.md \
  --salida-json salida/informe.json
```

Esto genera:
- Tabla comparativa e impacto de renovación en la terminal.
- `salida/informe.md` y `salida/informe.json` con todos los cálculos deterministas.
- `salida/prompt_para_llm.md`: archivo listo para adjuntar o pegar directamente en ChatGPT, Claude o Gemini.

### 2. Comparativa completa con APIs reales (CNMC Comparador + PVPC horario REE + LLM vía API)

```bash
uv run rata-electrica comparar \
  --csv datos_privados/mi_consumo.csv \
  --escenario mi_escenario.yaml \
  --cnmc \
  --pvpc \
  --sin-permanencia \
  --ordenar-por media_2_anios \
  --llm \
  --exportar-prompt-llm salida/prompt_para_llm.md
```

### 3. Consulta rápida al Comparador Oficial de la CNMC

```bash
uv run rata-electrica ofertas-cnmc --cp 08001 --consumo 3400 --potencia 4.6 --sin-permanencia --top 10
```

### 4. Re-evaluar un informe determinista ya guardado (API y/o archivo para chat)

```bash
uv run rata-electrica evaluar-llm salida/informe.json --solo-archivo --salida-prompt salida/prompt_para_llm.md
```

---

## Simular una renovación más cara

Define tu contrato actual y la carta de renovación en un archivo YAML (ver [`ejemplos/contrato_y_renovacion.yaml`](ejemplos/contrato_y_renovacion.yaml)):

- **`tarifa_actual`**: lo que pagas hoy (incluyendo descuentos del primer año que estén a punto de caducar).
- **`tarifa_renovacion`**: las nuevas condiciones que te propone tu compañía (subida de €/kWh, potencia o servicios adicionales).
- **`ofertas_personalizadas`** *(opcional)*: ofertas concretas que quieras comparar junto a las del Comparador CNMC y PVPC.

El motor calcula automáticamente:
- **Sobrecoste anual y mensual** (€ y %) de aceptar la renovación.
- **Sobrecoste acumulado a 2 años**.
- **Ahorro real cambiando** a la mejor alternativa (Año 1 y Año 2).
- **Meses de amortización** si tu contrato actual tuviera penalización por permanencia.

---

## Configuración de proveedores LLM (`.env`)

| Proveedor | `LLM_PROVIDER` | `LLM_BASE_URL` | Ejemplo `LLM_MODEL` |
|---|---|---|---|
| OpenAI | `openai_compatible` | `https://api.openai.com/v1` | `gpt-4o-mini` |
| Google Gemini | `openai_compatible` | `https://generativelanguage.googleapis.com/v1beta/openai` | `gemini-2.5-flash` |
| Ollama (local, gratis) | `openai_compatible` | `http://127.0.0.1:11434/v1` | `qwen2.5:14b` |
| Anthropic Claude | `anthropic` | `https://api.anthropic.com` | `claude-3-5-sonnet-latest` |

Si prefieres **no usar ninguna API**, utiliza `--exportar-prompt-llm salida/prompt_para_llm.md` y sube ese archivo directamente a cualquier chat LLM.

---

## Privacidad

El archivo `.gitignore` excluye por defecto `.env`, `datos_privados/`, `facturas/`, `.rata_cache/`, `salida/` y archivos `*.pdf` para evitar publicar accidentalmente facturas reales, CUPS o credenciales de Datadis.

---

## Desarrollo y pruebas

```bash
uv sync --extra dev
uv run ruff check src tests
uv run pytest -v
```

## Licencia

[MIT](LICENSE)
