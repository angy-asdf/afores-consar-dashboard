# Diccionario de datos — base `afores`

Base de datos MySQL 8.4 alimentada por el contenedor `ingest` desde la API
pública `https://api.datosmexico.org` (fuente: CONSAR). Todos los datos
llegan por HTTP GET y se guardan con upserts idempotentes sobre llaves
naturales: re-correr la ingesta nunca duplica filas.

Versión CSV equivalente de este documento: [`diccionario/`](diccionario/)
(un archivo por tabla, con las descripciones en comentarios `#`).

Conteos actuales (oct-2026):

| Tabla | Filas | Rol |
|---|---|---|
| afores | 11 | Catálogo de administradoras |
| siefores | 9 | Catálogo de fondos generacionales |
| comisiones | 2 071 | Serie mensual de comisión por AFORE |
| rendimientos | 4 520 | Snapshots mensuales de rendimiento neto |
| fetch_log | ~10/ciclo | Bitácora del pipeline |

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

## Relaciones

- `comisiones.afore_codigo → afores.codigo` (N:1)
- `rendimientos.afore_codigo → afores.codigo` (N:1)
- `rendimientos.siefore_slug → siefores.slug` (N:1)
- `fetch_log` es independiente (auditoría).

Las relaciones son lógicas (sin `FOREIGN KEY` en el DDL): la integridad la
garantiza la ingesta, que siempre pobla primero los catálogos. Se evitó
declarar FKs para mantener los upserts simples — decisión de diseño del
prototipo.
