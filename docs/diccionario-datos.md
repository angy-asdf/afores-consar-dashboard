# Diccionario de datos — base `afores`

Base de datos MySQL 8.4 alimentada por el contenedor `ingest` desde la API
pública `https://api.datosmexico.org` (fuente: CONSAR). Todos los datos
llegan por HTTP GET y se guardan con upserts idempotentes sobre llaves
naturales: re-correr la ingesta nunca duplica filas.

Versión CSV equivalente de este documento: [`diccionario/`](diccionario/)
(un archivo por tabla, con las descripciones en comentarios `#`).

Conteos actuales (dic-2026):

| Tabla | Filas | Rol |
|---|---|---|
| afores | 11 | Catálogo de administradoras |
| siefores | 9 | Catálogo de fondos generacionales |
| comisiones | 2 071 | Serie mensual de comisión por AFORE |
| rendimientos | 6 600 | Snapshots mensuales de rendimiento neto |
| fetch_log | ~10/ciclo | Bitácora del pipeline |
| model_runs | 1/ejecución | Metadata de cada experimento de clasificación |
| model_eval | 2/ejecución | Métricas por modelo dentro de cada run |
| predicciones | ~270/modelo/corte (últimos 3 cortes por serie) | Pronóstico a 3 meses desde cada corte de emisión |
| model_monitor | 1/cohorte madura | Desempeño realizado: predicho vs. real en producción |
| data_quality | ~24/ciclo | Resultados de las validaciones de calidad |

---

## Tabla `afores`

Catálogo de Administradoras de Fondos para el Retiro.
Origen: `GET /api/v1/consar/afores` (1 llamada por ciclo).

| Columna | Tipo | Llave | Descripción | Ejemplo |
|---|---|---|---|---|
| id | INT | PK | Identificador de la AFORE en la API | 1 |
| codigo | VARCHAR(40) | UNIQUE | Slug usado en las demás tablas y en los parámetros de la API | `profuturo` |
| nombre_corto | VARCHAR(80) | | Nombre comercial para mostrar | `Profuturo` |
| tipo_pension | VARCHAR(20) | | Régimen: `privada`, `publica` o `bienestar` | `privada` |
| activa | BOOLEAN | | Si la AFORE está operando | `1` |

Notas: `pensionissste` es la única `publica`; `pension_bienestar` no cobra
comisión (régimen sin comisión sobre saldo, desde jul-2024).

## Tabla `siefores`

Catálogo de Sociedades de Inversión Especializadas en Fondos para el Retiro
generacionales (cada trabajador cotiza en la SIEFORE de su rango de año de
nacimiento). Origen: se deriva de las filas de
`GET /api/v1/consar/rendimientos/snapshot`.

| Columna | Tipo | Llave | Descripción | Ejemplo |
|---|---|---|---|---|
| slug | VARCHAR(40) | PK | Identificador de la SIEFORE | `sb 85-89` |
| nombre | VARCHAR(120) | | Nombre oficial | `Siefore Básica 85-89` |
| categoria | VARCHAR(40) | | Clasificación (`basica_edad`, etc.) | `basica_edad` |

Slugs almacenados (solo las 9 generacionales por año de nacimiento; se
filtran pensiones y subcuentas SAC/SIAV/SPS en la ingesta):

| slug | Cohorte |
|---|---|
| `sb 1000` | SB Inicial — nacidos 2000+ |
| `sb 95-99` … `sb 60-64` | nacidos 1995-99 … 1960-64 |

## Tabla `comisiones`

Serie mensual de la comisión que cobra cada AFORE, en porcentaje anual
sobre el saldo administrado. Origen:
`GET /api/v1/consar/comisiones/serie?afore_codigo=X` (1 llamada por
AFORE por ciclo; devuelve la historia completa).

| Columna | Tipo | Llave | Descripción | Ejemplo |
|---|---|---|---|---|
| afore_codigo | VARCHAR(40) | PK → `afores.codigo` | AFORE que cobra | `profuturo` |
| fecha | DATE | PK | Mes del dato (siempre día 1) | `2025-06-01` |
| comision_pct | DOUBLE | | % anual sobre saldo administrado | `0.55` |

Cobertura: 2008-03 → 2025-06 (fin de la serie publicada). Valores
observados: 0.52 % a 3.3 %. Contexto CONSAR: el tope regulatorio bajó de
~1.96 % (2008) a ~0.55 % (2025), lo que explica la tendencia descendente
de todas las curvas.

## Tabla `rendimientos`

Rendimiento neto anualizado por AFORE y SIEFORE, por mes de corte y plazo
de cálculo. Origen:
`GET /api/v1/consar/rendimientos/snapshot?fecha=YYYY-MM&plazo=P`
(1 llamada por mes y por plazo; cada respuesta trae todas las AFOREs y
SIEFOREs).

| Columna | Tipo | Llave | Descripción | Ejemplo |
|---|---|---|---|---|
| afore_codigo | VARCHAR(40) | PK → `afores.codigo` | AFORE | `profuturo` |
| siefore_slug | VARCHAR(40) | PK → `siefores.slug` | SIEFORE | `sb 85-89` |
| plazo | VARCHAR(20) | PK | Ventana de cálculo del indicador: `12_meses`, `24_meses`, `36_meses`, `5_anios` | `12_meses` |
| fecha | DATE | PK | Mes de corte (siempre día 1) | `2025-12-01` |
| rendimiento_pct | DOUBLE | | Rendimiento neto anualizado (%) en la ventana `plazo` terminando en `fecha` | `17.45` |

Clave para interpretar: cada fila es UN número — "el rendimiento neto
anualizado de los últimos `plazo` meses terminando en `fecha`". El plazo
no cambia cuántas filas hay, cambia su significado; la dimensión temporal
de la serie se obtiene con una llamada por `fecha`.

- Índice adicional: `idx_rend (siefore_slug, plazo, fecha)`.
- Historia mensual almacenada: `12_meses` y `36_meses` (24 meses hacia
  atrás por ciclo); `24_meses` y `5_anios` conservan solo el mes más
  reciente de cada ciclo.
- Cobertura almacenada: 2023-12 → 2025-12. Valores observados: 1.24 % a
  23.21 %.

## Tabla `fetch_log`

Bitácora de ejecución del pipeline — evidencia de cada ciclo de ingesta.

| Columna | Tipo | Llave | Descripción | Ejemplo |
|---|---|---|---|---|
| id | BIGINT UNSIGNED | PK AUTO_INCREMENT | Consecutivo | 10 |
| ts | DATETIME | | Momento del evento (hora del contenedor) | `2026-10-16 20:24:14` |
| componente | VARCHAR(40) | | Etapa del pipeline: `afores`, `comisiones`, `rendimientos` | `rendimientos` |
| detalle | VARCHAR(255) | | Descripción / conteo de errores | `snapshots; errores=0` |
| filas | INT | | Filas escritas en ese evento | `4520` |

## Tablas del servicio `model`

Las crea `model/train.py` con `CREATE TABLE IF NOT EXISTS` (no están en
`01-init.sql`, que solo corre con el volumen vacío). Detalle del objetivo
y la evaluación en [modelo-clasificacion.md](modelo-clasificacion.md).

### Tabla `model_runs`

Encabezado de cada experimento — qué se entrenó y con qué datos.

| Columna | Tipo | Llave | Descripción | Ejemplo |
|---|---|---|---|---|
| run_id | BIGINT UNSIGNED | PK AUTO_INCREMENT | Identificador del experimento | 1 |
| ts | DATETIME | | Momento de la ejecución | `2026-12-02 22:52:23` |
| horizonte_meses | INT | | Meses futuros promediados en el objetivo | `3` |
| plazos | VARCHAR(80) | | Plazos incluidos en el dataset | `12_meses,24_meses,36_meses` |
| fecha_min | DATE | | Primer corte usado en train | `2023-12-01` |
| fecha_max | DATE | | Último corte usado en test | `2025-09-01` |
| split_fecha | DATE | | Corte límite train/test (temporal) | `2025-06-01` |
| n_train | INT | | Muestras de entrenamiento | `4890` |
| n_test | INT | | Muestras de prueba | `1080` |
| features | TEXT | | Lista JSON de features del modelo | `["rend_t", ...]` |
| seed | INT | | Semilla de aleatoriedad | `42` |

### Tabla `model_eval`

Métricas de cada modelo dentro de un `run_id` — cómo se evaluó y qué
obtuvo.

| Columna | Tipo | Llave | Descripción | Ejemplo |
|---|---|---|---|---|
| id | BIGINT UNSIGNED | PK AUTO_INCREMENT | Consecutivo | 1 |
| run_id | BIGINT UNSIGNED | → `model_runs` | Experimento al que pertenece | `1` |
| modelo | VARCHAR(60) | | Identificador del modelo | `random_forest` |
| hiperparametros | TEXT | | JSON de hiperparámetros | `{"max_depth": 6, ...}` |
| accuracy | DOUBLE | | Exactitud en test | `0.807` |
| balanced_accuracy | DOUBLE | | Exactitud balanceada por clase | `0.801` |
| f1_macro | DOUBLE | | F1 promedio entre clases | `0.801` |
| f1_por_clase | TEXT | | JSON `{clase: f1}` | `{"superior": 0.82, ...}` |
| matriz_confusion | TEXT | | JSON de la matriz (orden inferior, intermedio, superior) | `[[287,...],...]` |
| n_train | INT | | Muestras de entrenamiento | `4890` |
| n_test | INT | | Muestras de prueba | `1080` |

### Tabla `predicciones`

Pronóstico por AFORE de los últimos 3 cortes por serie — la aplicación
del modelo. Mantener cortes pasados permite evaluarlos en
`model_monitor` cuando sus datos futuros ya llegaron.

| Columna | Tipo | Llave | Descripción | Ejemplo |
|---|---|---|---|---|
| id | BIGINT UNSIGNED | PK AUTO_INCREMENT | Consecutivo | 1 |
| run_id | BIGINT UNSIGNED | → `model_runs` | Experimento origen | `1` |
| modelo | VARCHAR(60) | | Modelo que predijo | `random_forest` |
| afore_codigo | VARCHAR(40) | → `afores.codigo` | AFORE | `profuturo` |
| siefore_slug | VARCHAR(40) | → `siefores.slug` | SIEFORE | `sb 85-89` |
| plazo | VARCHAR(20) | | Plazo del grupo evaluado | `12_meses` |
| fecha_corte | DATE | | Corte desde el que se predice | `2025-12-01` |
| clase_predicha | VARCHAR(20) | | `inferior`, `intermedio` o `superior` | `superior` |
| prob_inferior | DOUBLE | | Probabilidad de la clase | `0.09` |
| prob_intermedio | DOUBLE | | Probabilidad de la clase | `0.21` |
| prob_superior | DOUBLE | | Probabilidad de la clase | `0.70` |

### Tabla `model_monitor`

Desempeño realizado del modelo en producción. Una fila por cohorte
madura `(run_id, modelo, fecha_corte)` — única por restricción, se
evalúa una sola vez (`INSERT IGNORE`). La clase real se calcula con la
misma regla de etiquetado que el entrenamiento y se compara contra
`predicciones` cuando los cortes futuros ya llegaron vía ingesta.
`f1_macro` es la métrica priorizada (peso igual por clase); `accuracy`
se conserva para interpretación.

| Columna | Tipo | Llave | Descripción | Ejemplo |
|---|---|---|---|---|
| id | BIGINT UNSIGNED | PK AUTO_INCREMENT | Consecutivo | 1 |
| ts | DATETIME | | Momento de la evaluación | `2026-12-03 23:38:23` |
| run_id | BIGINT UNSIGNED | → `model_runs` | Experimento origen | `7` |
| modelo | VARCHAR(60) | | Modelo evaluado | `random_forest` |
| fecha_corte | DATE | UNIQUE (con run_id, modelo) | Corte de emisión de la cohorte | `2025-10-01` |
| n | INT | | Predicciones evaluadas | `270` |
| aciertos | INT | | Clase predicha = clase real | `234` |
| accuracy | DOUBLE | | `aciertos / n` | `0.867` |
| f1_macro | DOUBLE | | F1 macro sobre las 3 clases | `0.864` |

### Tabla `data_quality`

Resultados de la validación de calidad que corre el pipeline al final de
cada ciclo de ingesta (la crea `fetch_data.py` con
`CREATE TABLE IF NOT EXISTS`, igual que las tablas del modelo). Un
renglón por check; `estado` es `ok`, `warn` o `fail` — solo se registra,
nunca bloquea la ingesta.

| Columna | Tipo | Llave | Descripción | Ejemplo |
|---|---|---|---|---|
| id | BIGINT UNSIGNED | PK AUTO_INCREMENT | Consecutivo | 1 |
| ts | DATETIME | | Momento del check | `2026-12-03 18:36:09` |
| check_nombre | VARCHAR(60) | | Tipo de validación: `nulos`, `completitud_grupo`, `cortes_serie`, `rango_valores`, `integridad`, `duplicados`, `frescura` | `cortes_serie` |
| alcance | VARCHAR(120) | | Tabla o grupo evaluado | `sb 95-99/12_meses` |
| estado | VARCHAR(10) | | `ok`, `warn` o `fail` | `warn` |
| detalle | VARCHAR(255) | | Descripción del hallazgo | `17/25 cortes` |
| n_afectados | INT | | Filas/grupos/cortes afectados | `8` |

Hallazgos esperados con los datos actuales: `sb 95-99` tiene 17/25
cortes (empezó a reportar en 2024-08 en la API) → `warn` en
`cortes_serie` y `completitud_grupo`; `frescura` marca `warn` por el
rezago propio de la publicación de la API.

- `comisiones.afore_codigo → afores.codigo` (N:1)
- `rendimientos.afore_codigo → afores.codigo` (N:1)
- `rendimientos.siefore_slug → siefores.slug` (N:1)
- `fetch_log` es independiente (auditoría).

Las relaciones son lógicas (sin `FOREIGN KEY` en el DDL): la integridad la
garantiza la ingesta, que siempre pobla primero los catálogos. Se evitó
declarar FKs para mantener los upserts simples — decisión de diseño del
prototipo.
