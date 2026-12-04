# Evidencias de las etapas de MLOps

Mapeo explícito de cada etapa del ciclo de vida de la solución a su
implementación y a la evidencia observable — en el repo (archivos de
esta carpeta) y en el sistema corriendo (tablas/pestañas).

## Mapeo etapa → implementación → evidencia

| Etapa MLOps | Implementación | Dónde se evidencia |
|---|---|---|
| Definición del problema | Tercil de rendimiento relativo a 3 meses por AFORE (SIEFORE+plazo) | [modelo-clasificacion.md §1-2](../modelo-clasificacion.md) |
| Obtención de datos | Servicio `ingest`: API CONSAR → MySQL, ciclo cada 24 h, idempotente | `ingest/fetch_data.py` · tabla `fetch_log` · [06-ingesta-calidad.txt](06-ingesta-calidad.txt) |
| Validación / calidad de datos | ~24 checks por ciclo (nulos, completitud, integridad, rangos, frescura, duplicados) | tabla `data_quality` · [06-ingesta-calidad.txt](06-ingesta-calidad.txt) |
| Feature engineering | Lags, momentum, media móvil, posición relativa, one-hot; imputación con medianas fit en train | `model/train.py` (`construir_dataset`, `matriz_features`) |
| Entrenamiento | Split temporal ~80/20; logreg multinomial vs. Random Forest, misma semilla | `model/train.py` · [02-model-run-log.txt](02-model-run-log.txt) |
| Evaluación | accuracy, balanced acc, F1 macro, F1 por clase, matriz de confusión | tabla `model_eval` · [03-model-runs-eval.txt](03-model-runs-eval.txt) · pestaña "Modelo" |
| Tracking / versionado | `model_runs` + bundles `.joblib` self-contained (estimador + medianas + columnas + meta) | tabla `model_runs` · volumen `model_artifacts` · [03-model-runs-eval.txt](03-model-runs-eval.txt) |
| Reproducibilidad | `tests/integration/repro_check.py`: consumidor externo reproduce el 100% de las predicciones del batch desde el `.joblib` | suite de integración · `tests/` |
| Despliegue | Inferencia batch → tabla `predicciones` → dashboard (la API publica mensual; latencia online no aporta) | `predicciones` · [05-predicciones-sample.txt](05-predicciones-sample.txt) · pestañas "Modelo"/"Monitoreo" |
| Monitoreo del modelo | `monitorear_predicciones()`: predicho vs. real por cohorte madura, misma regla de etiquetado; F1 macro priorizado | tabla `model_monitor` · [04-model-monitor.txt](04-model-monitor.txt) · pestaña "Monitoreo" |
| Mantenimiento | Re-entreno manual `docker compose run --rm model`; rollback por `artifact_path`; monitoreo acoplado a cada run | [modelo-clasificacion.md §6](../modelo-clasificacion.md) |
| CI / verificación continua | GitHub Actions: unit + integración (stack aislado con API mock) | `.github/workflows/ci.yml` · [07-pytest.txt](07-pytest.txt) |

## Evidencia del modelo desplegado (capturas en esta carpeta)

| Archivo | Qué muestra |
|---|---|
| [01-compose-ps.txt](01-compose-ps.txt) | Stack corriendo: `ingest`, `dash`, `mysql` (`model` es batch: corre con `docker compose run --rm model`) |
| [02-model-run-log.txt](02-model-run-log.txt) | Run completo: espera del ciclo de ingesta → dataset → split → métricas de ambos modelos → `run_id` guardado → `monitoreo: 2 cohortes evaluadas` |
| [03-model-runs-eval.txt](03-model-runs-eval.txt) | Historial de experimentos (`model_runs`) y métricas + `artifact_path` del último run (`model_eval`) — RF 0.808 / logreg 0.756 |
| [04-model-monitor.txt](04-model-monitor.txt) | **Desempeño realizado en producción**: cohortes evaluadas por distintos runs (run 7→10: misma métrica → reproducibilidad; F1 macro 0.864 RF vs 0.785 logreg) + cohortes pendientes de madurar |
| [05-predicciones-sample.txt](05-predicciones-sample.txt) | Pronóstico vigente: clase predicha + probabilidad por AFORE (corte 2025-12, SIEFORE 85-89, 12 meses) — el modelo ordena consistentemente a las administradoras |
| [06-ingesta-calidad.txt](06-ingesta-calidad.txt) | Bitácora del pipeline (`fetch_log`) y resumen de checks de calidad por tipo/estado (`data_quality`) |
| [07-pytest.txt](07-pytest.txt) | Tests unitarios: 13 passed (los 12 de integración corren en CI sobre el stack de prueba con API mock) |

### Screenshots por agregar

Para cerrar las evidencias visuales, capturar desde
`http://localhost:8051` y guardar aquí (PNG):

- [ ] `dash-modelo.png` — pestaña **"Modelo"**: barras de métricas +
      matriz de confusión + tabla de predicciones
- [ ] `dash-monitoreo.png` — pestaña **"Monitoreo"**: F1 macro por
      cohorte + tabla de evaluaciones + nota de pendientes
- [ ] `dash-resumen.png` — pestaña "Resumen" (contexto del dashboard)
- [ ] `ci-run.png` — workflow de GitHub Actions en verde
      (`github.com/angy-asdf/afores-consar-dashboard/actions`)

## Cómo se regenera cada evidencia

```bash
docker compose up -d                          # stack
docker compose run --rm model                 # run del modelo (02)
docker compose exec mysql mysql -u dash_user -p afores   # consultas (03-06)
python -m pytest tests/unit tests/integration # tests (07)
```
