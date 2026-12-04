# Clasificación del rendimiento relativo futuro

Servicio `model` (Python 3.12 + scikit-learn). Corre una vez por
ejecución y guarda la evidencia de cada experimento en MySQL
(`model_runs`, `model_eval`, `predicciones`).

## 1. Variable objetivo

Para cada AFORE `i` dentro de su grupo `(siefore_slug, plazo, fecha t)`:

```
Y(i,t) = ( R(i,t+1) + R(i,t+2) + R(i,t+3) ) / 3
```

donde `R` es el `rendimiento_pct` (neto anualizado) de la API. El
objetivo no es predecir si el rendimiento será 8% o 9%, sino la
**posición relativa** de la AFORE frente a sus competidoras en la misma
SIEFORE y plazo:

| Clase | Criterio |
|---|---|
| `inferior` | `Y` en el tercil bajo del grupo en `t` |
| `intermedio` | `Y` en el tercil medio |
| `superior` | `Y` en el tercil alto |

El rank se calcula por percentil dentro de cada `(siefore, plazo,
fecha)`. Se requieren al menos 2 de los 3 cortes futuros consecutivos;
las últimas 3 fechas de cada serie no tienen objetivo y se usan como
**conjunto prospectivo** (predicción para los próximos 3 meses). El
prospecto cubre los últimos 3 cortes por serie — no solo el más
reciente — para que las cohortes anteriores maduren antes y alimenten
el monitoreo (§7).

## 2. Features (en el corte `t`)

| Feature | Definición |
|---|---|
| `rend_t` | Rendimiento del corte actual |
| `rend_t1` | Rendimiento del corte anterior (si es mes consecutivo) |
| `delta_1m` | `rend_t − rend_t1` (momentum) |
| `mm3` | Media de `rend_t`, `rend_t1`, `rend_t2` (tendencia propia) |
| `rel_actual` | `rend_t − media del grupo en t` (posición relativa actual) |
| `rank_actual` | Percentil de `rend_t` dentro del grupo en `t` |
| `comision_pct` | Comisión vigente de la AFORE en `t` |
| `sin_historia` | 1 si el corte es el primero de la serie o sigue a un mes faltante (lags ausentes) |
| `siefore_slug`, `plazo` | One-hot |

Los valores ausentes de features (`rend_t1`, `delta_1m`, `mm3` en el
primer corte de cada serie, `comision_pct` en cortes sin comisión
publicada) se imputan con la **mediana ajustada solo sobre el
conjunto de train** y aplicada a test/prospecto — sin fuga de
información del test. `sin_historia` marca explícitamente esas filas
en vez de disfrazar el faltante como un valor real.

Plazos con historia: `12_meses`, `24_meses`, `36_meses` (`MODEL_PLAZOS`).
`5_anios` se excluye (solo conserva el corte más reciente).

## 3. Evaluación

- **Split temporal sin shuffle**: ~80% de cortes para train, los últimos
  ~5 cortes para test (`MODEL_FRACCION_TRAIN`). Un split aleatorio
  inflaría las métricas por autocorrelación temporal.
- **Modelos comparados** (mismo split, misma semilla `MODEL_SEED`):
  1. `LogisticRegression` multinomial con `StandardScaler` — baseline lineal.
  2. `RandomForestClassifier` (`n_estimators=300`, `max_depth=6`,
     `min_samples_leaf=5`, `class_weight="balanced_subsample"`) —
     captura relaciones no lineales.
- **Métricas**: accuracy, balanced accuracy, F1 macro, F1 por clase y
  matriz de confusión. Referencia: el azar en terciles da ~33%.

## 4. Evidencia reproducible

Cada ejecución crea un `run_id` que liga todo el experimento:

- `model_runs`: timestamp, horizonte, plazos, rango de fechas, fecha de
  corte del split, tamaños train/test, lista de features, semilla.
- `model_eval`: por modelo — hiperparámetros (JSON), métricas, F1 por
  clase y matriz de confusión (JSON).
- `predicciones`: por modelo, AFORE y corte — clase predicha y
  probabilidades para los últimos 3 cortes por serie (pronóstico a 3
  meses desde cada `fecha_corte`).
- **Artefactos**: cada modelo se serializa con `joblib` en el volumen
  `model_artifacts` (`/app/artifacts/run_{run_id}_{modelo}.joblib`);
  `model_eval.artifact_path` liga cada métrica con su archivo — el
  "model store" del pipeline.
- **El artefacto es self-contained** (bundle): `{modelo, medianas,
  columnas, meta}` — el estimador entrenado, las medianas de imputación
  fit en train, el orden de columnas de features y la metadata del run.
  Cualquier consumidor (batch, API, script) que cargue el bundle y use
  `predecir()` obtiene la **misma predicción** para la misma
  observación; el batch consume su propio bundle al escribir
  `predicciones`. Artefactos de runs anteriores al bundle (estimador
  pelado) son formato legacy.

Re-ejecutar: `docker compose run --rm model` (cada corrida genera un
`run_id` nuevo, no sobreescribe).

Los resultados se visualizan en la pestaña **"Modelo"** del dashboard:
selector de experimento, comparación de métricas por modelo, matriz de
confusión del test y tabla de predicciones (últimos 3 cortes, con
probabilidades por clase; lee las tablas anteriores; no carga los
`.joblib`).

## 5. Resultado de referencia (run_id=1, dic-2026)

Dataset: 5 970 muestras · train 4 890 (≤2025-06) · test 1 080
(2025-07→2025-09 con objetivo) · baseline clase mayoritaria 0.40.

| Modelo | Accuracy | Balanced acc | F1 macro |
|---|---|---|---|
| logreg_multinomial | 0.758 | 0.746 | 0.751 |
| **random_forest** | **0.807** | **0.801** | **0.801** |

Interpretación: ambos superan con creces el azar (33%) y el baseline de
clase mayoritaria (40%). La posición relativa es persistente — una
AFORE en el tercil superior hoy tiende a seguir ahí — por eso
`rank_actual` y `rel_actual` dominan. Random Forest gana ~5 puntos al
capturar interacciones no lineales (p. ej. momentum × posición).

## 6. Despliegue, monitoreo y mantenimiento

El despliegue es **inferencia batch**: cada ejecución del servicio
`model` escribe el pronóstico en `predicciones` y el dashboard es la
interfaz de consulta (la API publica cortes mensuales; una latencia
online no aporta frente a ese ritmo).

El **monitoreo** compara lo predicho contra lo que realmente ocurrió:

- Al final de cada run (tras escribir `predicciones`),
  `monitorear_predicciones()` cruza las predicciones aún no evaluadas
  contra la columna `clase` del dataset — la **misma regla de
  etiquetado** del entrenamiento, por construcción (no se
  reimplementa).
- Una cohorte `(run_id, modelo, fecha_corte)` madura cuando sus cortes
  futuros ya llegaron vía ingesta (≥2 de 3, la misma regla); la más
  antigua del prospecto madura en el propio run y las demás en runs
  posteriores conforme la API publica cortes. Se evalúa una sola vez y
  queda registrada en **`model_monitor`** (n, aciertos, accuracy, **F1
  macro**).
- **F1 macro es la métrica priorizada**: peso igual por clase, así
  detecta si el modelo acierta una clase y falla las demás — lo que
  accuracy puede ocultar. Accuracy se conserva para interpretación.
- La pestaña **"Monitoreo"** del dashboard grafica el F1 macro por
  cohorte (referencia: azar ~0.33) y lista cada cohorte evaluada con
  n/aciertos/métricas, además del conteo de cohortes pendientes de
  madurar.
- Matiz honesto: las cohortes solapan con el corte de test, así que el
  primer par de evaluaciones mide desempeño en un rango cercano al
  evaluado en desarrollo — conforme lleguen cortes nuevos de la API el
  monitoreo medirá predicciones realmente fuera de muestra.

### Mantenimiento

El re-entrenamiento es **manual**, con un solo comando:

```bash
docker compose run --rm model
```

- **Cadencia sugerida**: cuando la API publique cortes nuevos
  (~mensual). Señal observable: `MAX(fecha)` de `rendimientos`
  avanzando, o el check `frescura` de `data_quality` volviendo a `ok`
  tras estar en `warn`. Re-entrenar sin datos nuevos solo regenera el
  mismo experimento con otro `run_id` — inofensivo pero sin valor.
- **Cada corrida es un experimento nuevo**: `run_id` autoincremental;
  nada se sobreescribe. En el mismo comando se corre el monitoreo —
  evalúa las cohortes que maduraron desde la corrida anterior — así
  mantenimiento y vigilancia ocurren juntos; el F1 macro realizado
  queda visible en la pestaña "Monitoreo".
- **Rollback**: los `.joblib` son self-contained — cargar el
  `artifact_path` de un run anterior con `predecir()` devuelve ese
  modelo tal cual quedó; las `predicciones` y métricas de todos los
  runs se conservan en la base.
- **Ciclo de vida de artefactos**: el volumen `model_artifacts` crece
  ~2 archivos por run. Borrar `.joblib` de runs obsoletos es seguro:
  con la misma semilla (`MODEL_SEED`) y los mismos datos el artefacto
  se regenera, y sus métricas permanecen en `model_eval`.
- **Diagnóstico de fallas**: `docker compose logs model`. Si falla con
  `Timeout esperando ciclo de ingesta`, revisar `docker compose logs
  ingest` y las últimas filas de `fetch_log` — `model` espera a que la
  ingesta complete su ciclo antes de entrenar. Un `model` fallido no
  interrumpe `ingest` ni `dash` (`restart: "no"`); basta corregir la
  causa y re-ejecutar el comando.

## 7. Notas

- `pension_bienestar` no aparece en `rendimientos` (la API no lo
  reporta): son 10 AFOREs × 9 SIEFOREs = 90 filas por corte.
- Los lags/futuros exigen meses consecutivos; cortes faltantes de la API
  reducen ligeramente el dataset sin sesgarlo.
- El dataset es chico (~22 cortes útiles por serie): las métricas tienen
  varianza; comparar contra baseline, no contra 100%.
- La calidad de los datos de entrada se valida automáticamente al final
  de cada ciclo de ingesta (checks registrados en la tabla
  `data_quality`): nulos, completitud, integridad, rangos y frescura.
