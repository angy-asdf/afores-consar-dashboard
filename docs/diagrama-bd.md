# Diagrama de la base de datos `afores`

```mermaid
erDiagram
    afores ||--o{ comisiones : "afore_codigo"
    afores ||--o{ rendimientos : "afore_codigo"
    siefores ||--o{ rendimientos : "siefore_slug"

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
        VARCHAR componente "afores|comisiones|rendimientos"
        VARCHAR detalle
        INT filas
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
