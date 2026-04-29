# hospital_bosa_dashboard

Prototipo de **Dashboard Analítico – Hospital de Bosa** implementado con:

- **Django 4.2 LTS** + **Django REST Framework**
- **PostgreSQL** (Docker Compose)
- **ETL** desde Excel (`openpyxl`, `pandas`)
- **Dashboard** con Django Templates + **Bootstrap 5** + **Chart.js** (sin SPA)
- **Modelo dimensional tipo Kimball** con **versionamiento por hoja** (`dim_hoja_version`)

Este repositorio se construye a partir del **contrato técnico** incluido en la conversación (2026) y del archivo fuente:

- `uploads/Ficha Etapa Operativa del 3 de enero al 9 de enero de 2026.xlsx`

## Estructura

```
hospital_bosa_dashboard/
├── manage.py
├── requirements.txt
├── config/
├── apps/
│   ├── core/
│   ├── etl/
│   ├── api/
│   └── dashboard/
├── uploads/
├── tests/
└── docs/
```

## Arranque (desarrollo)

### 1) Levantar PostgreSQL (puerto 5433)

> Se usa **5433** para no colisionar con otros proyectos que usen 5432.

```bash
docker compose up -d
```

### 2) Entorno Python

```bash
python3 -m venv .venv
. .venv/bin/activate
pip install -r requirements.txt
```

### 3) Variables de entorno

Crear `.env` en la raíz a partir del ejemplo:

```bash
cp .env.example .env
```

### 4) Migraciones + usuario

```bash
python manage.py migrate
python manage.py createsuperuser
```

### 5) Cargar una ficha semanal (ETL)

```bash
python manage.py cargar_ficha_semanal \
  --xlsx "uploads/Ficha Etapa Operativa del 3 de enero al 9 de enero de 2026.xlsx" \
  --year 2026 \
  --semana-iso 1 \
  --fecha-inicio 2026-01-03 \
  --fecha-fin 2026-01-09
```

### 5b) Cargar todas las fichas del directorio `uploads/` (lote)

Deriva automáticamente `fecha_inicio/fecha_fin` y la semana ISO desde el nombre del archivo.

```bash
python manage.py cargar_fichas_lote --dir uploads
```

Con Adenda 01:

```bash
python manage.py cargar_fichas_lote --dir uploads --con-adenda
```

### 6) Ejecutar servidor

```bash
python manage.py runserver
```

## Dashboard (URLs)

- Ejecutivo: `http://127.0.0.1:8000/`
- Detalle: `http://127.0.0.1:8000/detalle/`
- Gráficos: `http://127.0.0.1:8000/graficos/`
- Prospección: `http://127.0.0.1:8000/prospeccion/`
- Login: `http://127.0.0.1:8000/accounts/login/`
- Admin: `http://127.0.0.1:8000/admin/`

## API (endpoints principales)

- `GET /api/dashboard/resumen/`
- `GET /api/ocupacion/`
- `GET /api/ocupacion/{id}/`
- `GET /api/avisos/por-origen/`
- `GET /api/graficos/`
- `GET /api/graficos/{codigo}/datos/`
- `GET /api/versiones/`
- `POST /api/simulacion/calcular/` (no persiste)
- `POST /api/cargar-ficha/`

## Definición: “camas censables” (criterio oficial del KPI)

Para el **Panel ejecutivo**, el KPI y el gráfico de torta se calculan con **camas censables** (capacidad hospitalaria de estancia), no con cualquier recurso que en el Excel aparezca como “cama/camilla/puesto”.

- **Qué se incluye (4 bloques / 4 dimensiones)**:
  - `U-2.4.2.` — Hospitalización adultos (medicina interna): **Unipersonales + Comunes + Aislados**
  - `U-2.4.4.` — Hospitalización adultos (cirugía): **Unipersonales + Comunes + Aislados**
  - `U-2.4.8.` — Cuidados intensivos adultos
  - `U-2.4.8.` — Cuidados intermedios adultos
- **Qué NO se incluye**:
  - Urgencias/observación/reanimación/procedimientos y otras áreas con “camas” de uso funcional/rotacional.
  - Recuperación, endoscopia, rehabilitación, curaciones, consultorios, puestos, etc.

### Fuente en Excel (validación)

La validación se hace con la hoja **`Cálculo`**, porque ahí están juntas las columnas:

- **`O` = Total** (camas habilitadas censables)
- **`P` = Ocupados**

La API `GET /api/dashboard/resumen/` prioriza estos valores (persistidos en `DimTiempo.metadata`) bajo el criterio `reps_4_bloques_desde_calculo`.

## Estado: Panel ejecutivo (implementado)

El **Panel ejecutivo** quedó alineado al criterio institucional de **camas censables** (4 bloques) y con consistencia visual/numérica.

- **Fuente única y consistente (KPI vs donut)**: el porcentaje mostrado y el gráfico de torta se derivan del mismo par \(`camas_disponibles`, `camas_ocupadas`\) bajo el criterio REPS; el porcentaje “PMA” de Excel se deja solo como **referencia**.
- **Ranking “Bloques más copados”**: muestra **solo 4 bloques censables** con sus nombres tal como en Excel, con tooltips ejecutivos \(ocupadas/habilitadas y libres\).
- **Centro del donut**: la “Tasa de ocupación” se muestra dentro del gráfico; cuando \(\(\ge 95%\)\) se activa un efecto visual de alerta (respetando `prefers-reduced-motion`).
- **Sugerencias operativas (modelo analítico)**:
  - Identifica bloques críticos \(\(\ge 95%\)\) y propone **movimientos balanceados** para aliviar saturación sin desatender donantes.
  - Aplica “colchón” mínimo en donantes (especialmente UCI/Intermedios) para no quedar sin cupos libres.
  - Presentación en formato de “tarjeticas” con jerarquía: **Acción / Urgente / Oportunidad**, con nombres de bloques en **negrita**.

## Validación del Excel vs gráficos (contrato R-02)

### Resultado (archivo 2026-01-03 a 2026-01-09)

- En `GRAFICAS ` se detectan **11 objetos chart** (`ws._charts`).
- Hay **10 títulos únicos** porque existen **2 gráficos con el mismo título**:
  - `CUIDADOS INTENSIVOS ADULTOS - CUIDADOS INTERMEDIOS ADULTOS` (dos instancias: “vista 1” y “vista 2”).

### Verificación de coherencia de datos

Elpython manage.py runserver extractor (`apps/etl/extractors.py`) lee para cada chart:

- `chart.title`
- series (`series.title`)
- referencias `cat`/`val` (`strRef`/`numRef`)

Luego el loader persiste las series tabulares en `dim_grafico.config` con:

```json
{
  "source": "excel_charts",
  "series": [
    { "label": "...", "data": [ { "x": "...", "y": 1.0 }, ... ] }
  ]
}
```

Se validó programáticamente que las series persistidas coinciden con las series extraídas desde Excel **(mismo orden y mismos pares {x,y})** para los gráficos persistidos.

> Nota: hoy se persisten **10** filas en `dim_grafico` por colisión de código cuando dos charts comparten título. El contrato exige 11 (G-01..G-11).

## Tests y cobertura

Ejecutar tests + cobertura (SQLite para tests):

```bash
. .venv/bin/activate
export DJANGO_SETTINGS_MODULE=config.settings
export DJANGO_TEST_USE_SQLITE=1
coverage run --source=apps manage.py test tests
coverage report -m
```

Objetivos de cobertura (según contrato):

- ETL ≥ 80%
- Total ≥ 70%

Documentación adicional: `docs/testing.md`.

## Gap analysis (estado actual vs contrato)

Este repo **ya** cumple funcionalmente:

- ETL desde Excel para `Cálculo Ocupación` y extracción de charts desde `GRAFICAS`.
- Versionamiento por hoja con `es_vigente`.
- API REST y dashboard server-rendered con prospección sin persistir.
- Tests y cobertura sobre umbrales.

Pendientes para cumplir **1:1** el contrato:

- **Gráficos G-01..G-11**:
  - El contrato exige **códigos fijos** `G-01..G-11` y persistir **11** configuraciones.
  - Hoy se generan códigos por normalización del título y se colapsan duplicados.
- **Aceptación CP-01..CP-12**:
  - El contrato fija KPIs (86.54%, 163 servicios, 131 al 100%, avisos 170, etc.).
  - La extracción actual de `Cálculo Ocupación` está a grano de subservicio y no reproduce aún las cifras de aceptación.
- **Staging `stg_hoja_celdas`**:
  - El contrato propone persistir staging crudo para auditoría; hoy no se está cargando.
- **Regla de rechazo por hash de archivo**:
  - El contrato indica rechazar carga de archivo repetido; hoy se reutiliza `dim_archivo` por `sha256` (no se rechaza).
- **Contrato JSON exacto**:
  - El contrato define un JSON específico para `/api/dashboard/resumen/`; hoy la forma es equivalente, pero no es idéntica.

## Conexión a DB

- Host: `127.0.0.1`
- Port: `5433`
- DB: `hospital_bosa_dashboard`
- User/Pass: `hospital_bosa_dashboard` / `hospital_bosa_dashboard`

Ejemplo `psql`:

```bash
psql "postgresql://hospital_bosa_dashboard:hospital_bosa_dashboard@127.0.0.1:5433/hospital_bosa_dashboard"
```
