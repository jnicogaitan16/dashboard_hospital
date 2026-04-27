# Informe de Auditoría Técnica — Dashboard Hospital de Bosa

**Fecha:** 2026-04-27  
**Auditor:** Cursor (agente automatizado) — ejecución del prompt `PROMPT_AUDITORIA_CLAUDE_CODE.md`  
**Repositorio (commit):** `5ee367cd9e4da81646ad6229f24b2d864ad9ab31`  
**Archivo fuente:** `uploads/Ficha Etapa Operativa del 3 de enero al 9 de enero de 2026.xlsx`  
**SHA-256 (archivo completo):** `60360536775cb552aae63ed3bc0c29c401bc8b59096e879573ce8f87ac84a785`  
**Nota:** existe además un archivo de bloqueo de Excel `~$Ficha Etapa Operativa del 3 de enero al 9 de enero de 2026.xlsx` (165 bytes); **no** es el libro de datos.

---

## Resumen ejecutivo

- **Estado general:** **RECHAZADO** (respecto al contrato CP-01..CP-12 y JSON literal del prompt; varias verificaciones no alcanzan la definición de “aprobado”).
- **Casos de prueba pasados (evidencia directa Excel → BD → API → Dashboard):** **0 de 12** en el sentido estricto del contrato (varios CP no tienen extracción automatizada completa desde la misma celda/hoja que declara el contrato, y/o divergen en BD/API).
- **Hallazgos críticos:** **6**
- **Hallazgos mayores:** **5**
- **Hallazgos menores:** **4**
- **Cobertura de pruebas (ejecución local):** **ETL 87 %** / **Total 67 %** (objetivo contrato: ETL ≥ 80 % ✅; Total ≥ 70 % ❌)

**Comandos ejecutados (trazabilidad):**

- `shasum -a 256 uploads/Ficha…xlsx`
- Script `openpyxl` (listado de hojas, charts en `GRAFICAS ` con `read_only=False`)
- Búsqueda de `0.8654442148760332` en `Cálculo Ocupación` (celda observada)
- `coverage run --source=apps manage.py test tests` + `coverage report -m` con `DJANGO_TEST_USE_SQLITE=1`
- `python manage.py shell` contra PostgreSQL (conteos) y `APIClient` autenticado (respuestas API)
- `curl` sin credenciales (comportamiento 403)

---

## Tabla consolidada de casos de prueba

Leyenda de columnas “Excel/BD/API/Dashboard”: valor **medido** en la capa o **N/E** si no se pudo medir con el método del contrato sin inferencia adicional.

| CP | Indicador | Valor esperado (contrato) | Valor en Excel (medido) | Valor en BD (Postgres vía ORM) | Valor en API | Valor en Dashboard | Estado |
|----|-----------|---------------------------|-------------------------|--------------------------------|--------------|----------------------|--------|
| CP-01 | % global operación PMA | 86,54 % | `Cálculo Ocupación!F256 = 0.8654442148760332` → **86.54442148760332 %** | **N/E** (no existe `pct_operacion` como columna en `fact_ocupacion_semanal`) | **N/E** en forma contrato; `GET /api/dashboard/resumen/` expone otro JSON (ver Fase D) | **N/E** (no hay tarjeta “86,54%” literal en plantillas revisadas) | ❌ |
| CP-02 | Total de servicios | 163 | **N/E** en `Cálculo Ocupación` (no aparece el entero `163` en escaneo básico 1..1000 cols 1..18) | `DimServicio.objects.count()` = **4**; `FactOcupacionSemanal` filas = **32** | `GET /api/ocupacion/` devuelve **32** ítems (hechos), no 163 “servicios” contrato | **N/E** | ❌ |
| CP-03 | Servicios al 100 % | 131 | **N/E** (sin localización automática) | **N/E** (no hay agregación equivalente sin SQL ad-hoc) | **N/E** | **N/E** | ❌ |
| CP-04 | Servicios parciales | 14 | **N/E** | **N/E** | **N/E** | **N/E** | ❌ |
| CP-05 | Servicios al 0 % | 18 | **N/E** | **N/E** | **N/E** | **N/E** | ❌ |
| CP-06 | Total de avisos | 170 | aparece `170` en filas de ejemplo (`Cálculo Ocupación` ~fila 250, bloque “Parqueaderos”) | `FactAvisosSemanal.objects.count()` = **0** | `GET /api/dashboard/resumen/` → `avisos.total` = **0**; `GET /api/avisos/por-origen/` → **[]** | **N/E** | ❌ |
| CP-07 | Avisos por origen | Subred 51 / Promotora 4 / Interventoría 115 | **N/E** (enteros `51/115` no encontrados en escaneo simple de `Cálculo Ocupación`) | sin filas de hechos de avisos | `[]` | **N/E** | ❌ |
| CP-08 | Hospitalización adultos cirugía | 100 % (60 habilitadas) | ETL `ExtractorCalculoOcupacion` → `U-2.4.4.` **60/60**; `ocupacion_pct` transformado **100.000** | consistente con ETL (60/60) | consistente con BD | **N/E** | ⚠️ (coincide **60** y 100%, pero **no** validado como “misma definición” del CP si el contrato usa otra celda) |
| CP-09 | Hospitalización adultos MI | **81,17 %** (101/135) | ETL → `U-2.4.2.` **138 hab / 104 ocup**; `ocupacion_pct` **100.000** (inconsistente con 104/138) | mismos números en hechos cargados (32 filas totales en BD) | KPI REPS distinto del CP | **N/E** | ❌ |
| CP-10 | UCI adultos | **50,0000 %** (6/12) | **N/E** sin cruzar manualmente celda exacta; desde `dim_grafico` (inferencia) se observó terna coherente **8 disp / 6 ocup** (75%) en categoría “Camas Cuidados Intensivos Adultos” | **N/E** como fila `FactOcupacionSemanal` dedicada | `GET /api/dashboard/resumen/` incluye UCI inferida **8/6** dentro del mix REPS | **N/E** | ❌ |
| CP-11 | Cirugía general y ambulatoria | 64,3 % (4/7) | **N/E** (requiere mapeo explícito chart/serie) | **N/E** | **N/E** | **N/E** | ❌ |
| CP-12 | Gráficos persistidos `dim_grafico` | 11 (G-01..G-11) | **11** charts en `GRAFICAS ` (`ws._charts`) | `DimGrafico.objects.count()` = **11** | `GET /api/graficos/` lista 11 | `graficos.html` espera 11 (mensaje si faltan) | ⚠️ **Parcial**: cantidad **11** ✅; códigos **no** son `G-01..G-11` ❌ |

---

## Hallazgos por fase

### Fase A — Excel

1. **[CRÍTICO — trazabilidad CP en una sola hoja]** El prompt exige extraer CP-01..CP-12 “directamente desde `Cálculo Ocupación`”. Se verificó `0.8654442148760332` en **`Cálculo Ocupación!F256`**, coherente con CP-01 (86.5444%). Sin embargo, enteros clave del contrato (**163, 131, 18, 51, 115**) **no** aparecieron en un escaneo directo (filas 1..1000, cols 1..18). Esto impide completar la tabla A.3 “tal cual” sin un mapa de celdas adicional o sin ampliar el alcance a otras hojas.
2. **[MAYOR — lectura de charts]** Con `read_only=True`, `ws._charts` apareció como **0**; con `read_only=False` apareció **11**. Cualquier auditoría/automatización debe fijar el modo correcto (coherente con el extractor del repo).
3. **[MENOR — orden/nombres vs lista G-01..G-11]** El orden real de títulos extraídos por `openpyxl` difiere del orden enumerado en el prompt (aunque el conjunto es cercano: urgencias/cirugía/UCI duplicado/consultas externas).
4. **[MENOR — archivo temporal Excel]** Presencia de `~$...xlsx` (lock). Riesgo operativo si se intenta cargar por error.

### Fase B — ETL

1. **[CRÍTICO — `ocupacion_pct` vs ocupación real]** Para `U-2.4.2.` y `U-2.4.4.`, `transform_ocupacion` produce **`ocupacion_pct = 100.000`** aunque `camas_ocupadas < camas_disponibles` en MI (**104/138**). Divergencia introducida en **ETL/transformación** (prioriza porcentaje del Excel o agregación que no recalcula).
2. **[CRÍTICO — cobertura de avisos]** No se observó población de `fact_avisos_semanal` en la BD auditada (**0** filas), incompatible con CP-06/CP-07 si deben salir del pipeline actual.
3. **[MAYOR — “rechazo por hash duplicado”]** El README declara pendiente; la prueba `tests/test_etl_integration.py` documenta explícitamente que **no** se garantiza rechazo (solo que no falle). En auditoría: **no cumple** el criterio del prompt B.6 tal cual.
4. **[MENOR — hash archivo]** Sí existe SHA-256 de archivo en `dim_archivo` (modelo) y el loader calcula `sha256_file` (ver `apps/etl/loaders.py`).

### Fase C — Base de datos (PostgreSQL, vía Django ORM en entorno auditado)

1. **[CRÍTICO — CP-12 códigos]** Existen **11** gráficos, pero los códigos son slugs (`servicio_urgencias`, etc.), **no** `G-01..G-11` como exige el prompt.
2. **[CRÍTICO — cardinalidad “163 servicios”]** `DimServicio` contó **4** y `FactOcupacionSemanal` **32** filas: incompatible con el contrato de “163 servicios” como granularidad de listado API.
3. **[MAYOR — múltiples archivos/hojas versionadas]** `DimArchivo` = **8**, `DimHojaVersion` = **48**: sugiere múltiples cargas/iteraciones; requiere auditoría SQL de `es_vigente` por `(archivo_id, nombre_hoja)` para confirmar invariante (no ejecutado vía `psql` en esta corrida).
4. **[MENOR — `stg_hoja_celdas`**] Tabla existe en modelo, pero el README indica que el staging no se está cargando (pendiente contractual).

### Fase D — API

1. **[CRÍTICO — JSON literal del contrato]** `GET /api/dashboard/resumen/` **no** coincide con el JSON del prompt (campos `periodo`, `kpis_globales`, `avisos_por_origen`, `semaforos`). Respuesta observada (ORM): incluye `tiempo`, `ocupacion{...}`, `avisos{total}` y, en modo por defecto, `ocupacion.meta` con desglose REPS.
2. **[CRÍTICO — autenticación obligatoria]** `REST_FRAMEWORK` usa `IsAuthenticated`. `curl` sin credenciales devolvió **403** en todos los endpoints probados. El prompt D.2 asume peticiones HTTP “directas”; en este sistema requien sesión/token (comportamiento a documentar en el contrato operativo).
3. **[MAYOR — endpoint documentado vs implementado]** El prompt lista `GET /api/ocupacion/{servicio_id}/`, pero `apps/api/urls.py` expone `ocupacion/<uuid:pk>/` (**PK del hecho**, no `servicio_id`).
4. **[MAYOR — KPI global vs REPS 215]** En BD auditada, `GET /api/dashboard/resumen/` (default `kpi=reps`) reportó **`camas_disponibles=226`**, distinto del desglose REPS del prompt (**215**), por composición inferida (facts + UCI desde `dim_grafico`).
5. **[MENOR — tiempos]** Latencias aproximadas con `APIClient` local: `resumen` ~**135 ms**, demás endpoints ~**2–8 ms** (entorno dev; no benchmark de carga).

**Evidencia API (`/api/dashboard/resumen/`, usuario autenticado):** `camas_disponibles=226`, `camas_ocupadas=182`, `ocupacion_pct=80.531`, `fuente=reps_mixto_fact_dim_grafico`, `meta.componentes` incluye `U-2.4.2.` 138/104, `U-2.4.4.` 60/60, `U-2.4.8.` 20/12 y UCI inferida **8/6**.

### Fase E — Frontend (Dashboard)

1. **[CRÍTICO — ausencia de KPIs CP en UI]** Las plantillas bajo `apps/dashboard/templates/dashboard/` implementan vistas (`ejecutivo`, `detalle`, `graficos`, `prospeccion`) pero **no** se encontraron los archivos JS citados en el prompt (`kpi_cards.js`, `graficos_espejo.js`, `prospeccion.js`); la lógica está **inline** en templates.
2. **[MAYOR — semáforos]** No se evidenció implementación de semáforos del contrato (verde/amarillo/rojo) en las plantillas revisadas.
3. **[MENOR — `localStorage` en prospección]** `prospeccion.html` usa `localStorage` para preferencias (documentado en el propio template).

### Fase F — Pruebas y cobertura

1. **[CRÍTICO — umbral total cobertura]** Cobertura total medida: **67 %** (< **70 %** requerido por el contrato en el prompt).
2. **[MAYOR — aceptación CP deshabilitada por defecto]** `tests/test_acceptance.py` hace `skipTest` salvo `HB_ACCEPTANCE_STRICT=1`; por tanto **no** valida CP de forma continua en CI.
3. **[MENOR — ETL threshold]** ETL ~**87 %** cumple ≥ 80 %.

---

## Trazabilidad de un dato (ejemplo): % operación PMA (CP-01)

- **En Excel:** hoja `Cálculo Ocupación`, celda **`F256 = 0.8654442148760332`** → **86.54442148760332 %** (coincide con el valor esperado **86,54 %** si se redondea a 2 decimales).
- **En ETL:** no se identificó en esta auditoría una columna dedicada persistida como “PMA global” en `fact_ocupacion_semanal` (modelo actual guarda `camas_*` y `ocupacion_pct` por hecho de subservicio).
- **En BD:** **N/E** como campo único equivalente sin consulta SQL explícita a una celda staging.
- **En API:** `GET /api/dashboard/resumen/` **no** devuelve `pct_operacion_global`; devuelve ocupación agregada bajo criterio `reps_*` / `fuente`.
- **En Dashboard:** **N/E** como texto literal “86,54%” en la vista ejecutiva actual.

**Estado:** ❌ **Discrepancia de forma contrato** (aunque el número existe en Excel).

---

## Conclusiones (solo diagnóstico)

El repositorio **sí** contiene el Excel de referencia y el ETL puede extraer ocupación y 11 charts, pero **el sistema actual no cumple** el contrato del prompt en puntos centrales: forma del JSON de `resumen`, granularidad/semántica de “163 servicios”, KPIs CP-03..CP-07, CP-09/CP-10, códigos `G-01..G-11`, cobertura total (< 70 %) y fidelidad estricta Excel→BD para porcentajes de algunos subservicios.

No se elaboran propuestas de remediación en este informe, conforme a las reglas del prompt de auditoría.
