# Diagrama de la base de datos `afores`

```mermaid
erDiagram
    afores ||--o{ comisiones : "afore_codigo"
    afores ||--o{ rendimientos : "afore_codigo"
    siefores ||--o{ rendimientos : "siefore_slug"
    model_runs ||--o{ model_eval : "run_id"
    model_runs ||--o{ predicciones : "run_id"
    model_runs ||--o{ model_monitor : "run_id"
    afores ||--o{ predicciones : "afore_codigo"
    siefores ||--o{ predicciones : "siefore_slug"

    afores {
        INT id PK
        VARCHAR codigo UK "unique"
        VARCHAR nombre_corto
        VARCHAR tipo_pension "privada|publica|bienestar"
        BOOLEAN activa
    }
    siefores {
        VARCHAR slug PK "sb 1000 ... sb 60-64"
        VARCHAR nombre
        VARCHAR categoria
    }
    comisiones {
        VARCHAR afore_codigo PK, FK
        DATE fecha PK "mensual, dia 1"
        DOUBLE comision_pct "porcentaje anual sobre saldo"
    }
    rendimientos {
        VARCHAR afore_codigo PK, FK
        VARCHAR siefore_slug PK, FK
        VARCHAR plazo PK "12, 24, 36 meses o 5 anios"
        DATE fecha PK "mensual, dia 1"
        DOUBLE rendimiento_pct "porcentaje anualizado neto"
    }
    fetch_log {
        BIGINT id PK "auto_increment"
        DATETIME ts
        VARCHAR componente "afores|comisiones|rendimientos|calidad"
        VARCHAR detalle
        INT filas
    }
    data_quality {
        BIGINT id PK "auto_increment"
        DATETIME ts
        VARCHAR check_nombre "nulos|completitud|cortes|rangos|integridad|duplicados|frescura"
        VARCHAR alcance "tabla o grupo"
        VARCHAR estado "ok|warn|fail"
        VARCHAR detalle
        INT n_afectados
    }
    model_runs {
        BIGINT run_id PK "auto_increment"
        DATETIME ts
        INT horizonte_meses "3"
        VARCHAR plazos
        DATE fecha_min
        DATE fecha_max
        DATE split_fecha "corte limite train/test"
        INT n_train
        INT n_test
        TEXT features "JSON"
        INT seed
    }
    model_eval {
        BIGINT id PK "auto_increment"
        BIGINT run_id FK
        VARCHAR modelo "logreg_multinomial|random_forest"
        TEXT hiperparametros "JSON"
        DOUBLE accuracy
        DOUBLE balanced_accuracy
        DOUBLE f1_macro
        TEXT f1_por_clase "JSON"
        TEXT matriz_confusion "JSON"
        INT n_train
        INT n_test
    }
    predicciones {
        BIGINT id PK "auto_increment"
        BIGINT run_id FK
        VARCHAR modelo
        VARCHAR afore_codigo FK
        VARCHAR siefore_slug FK
        VARCHAR plazo
        DATE fecha_corte
        VARCHAR clase_predicha "inferior|intermedio|superior"
        DOUBLE prob_inferior
        DOUBLE prob_intermedio
        DOUBLE prob_superior
    }
    model_monitor {
        BIGINT id PK "auto_increment"
        DATETIME ts
        BIGINT run_id FK
        VARCHAR modelo
        DATE fecha_corte "cohorte evaluada"
        INT n
        INT aciertos
        DOUBLE accuracy
        DOUBLE f1_macro
    }
```

## Lectura del diagrama

- **afores → comisiones** (1:N): cada AFORE tiene ~208 puntos mensuales de
  comisión (2008-03 → 2025-06).
- **afores → rendimientos** (1:N): cada AFORE tiene puntos por mes, por
  cada SIEFORE y plazo.
- **siefores → rendimientos** (1:N): cada SIEFORE acumula el rendimiento
  de todas las AFOREs por mes y plazo.
- **fetch_log**: tabla independiente de auditoría del pipeline; no tiene
  relaciones, solo registra cuándo y cuánto escribió cada componente.
- **data_quality**: tabla independiente de validación; un renglón por
  check de calidad al final de cada ciclo de ingesta
  (`ok`/`warn`/`fail`). La crea `fetch_data.py` con
  `CREATE TABLE IF NOT EXISTS`.
- **model_runs → model_eval / predicciones / model_monitor** (1:N):
  cada ejecución del servicio `model` genera un `run_id` que liga los
  resultados de ambos clasificadores, el pronóstico de los últimos 3
  cortes por serie y las evaluaciones realizadas de sus cohortes
  maduras. `predicciones` referencia también `afores` y `siefores`
  (relación lógica). `model_monitor` registra el desempeño realizado
  (predicho vs. real) con una fila por cohorte `(run_id, modelo,
  fecha_corte)`. Las 4 tablas las crea `model/train.py` con
  `CREATE TABLE IF NOT EXISTS` — no están en `01-init.sql`. Detalle en
  [modelo-clasificacion.md](modelo-clasificacion.md).

## Notas de diseño

- Las llaves primarias son **naturales y compuestas**: re-insertar el
  mismo dato solo actualiza el valor (`ON DUPLICATE KEY UPDATE`), por eso
  la ingesta diaria es idempotente.
- Las relaciones son lógicas: no hay `FOREIGN KEY` declaradas; la
  integridad la garantiza el orden de la ingesta (catálogos primero).
- Cardinalidad real: 11 afores · 9 siefores · ~208 meses de comisiones ·
  ~25 meses de historia por plazo de serie.

## Cómo visualizarlo / exportarlo

- Cntrl + Shift + V
