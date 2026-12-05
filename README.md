# afores-consar-dashboard

Prototipo de tres contenedores con datos reales de la CONSAR, obtenidos de la
API pública `https://api.datosmexico.org`. Requiere Docker Engine con
Compose v2 o Docker Desktop iniciado (en Windows, modo de contenedores Linux).

## Publicación

Artículo en Medium: [Implementación de un ciclo MLOps para la clasificación del rendimiento de las AFORE](https://medium.com/p/453fcf36555f)

## Arquitectura

```
┌──────────────────────┐      HTTPS      api.datosmexico.org
│ ingest (Ubuntu 24.04)│ ───────────────► /api/v1/consar/...
│  fetch_data.py       │                         │
└─────────┬────────────┘                         │
          │ mysql:3306 (upserts)                 │
          ▼                                      │
┌──────────────────────┐                         │
│ mysql (MySQL 8.4)    │   volumen mysql_data    │
│  base: afores        │                         │
└─────────▲────────────┘                         │
          │ mysql:3306 (SELECT)                  │
┌─────────┴────────────┐                         │
│ dash (Python 3.12)   │   http://localhost:8051 │
│  gunicorn + Dash     │                         │
└──────────────────────┘                         │
          ▲                                      │
          │ mysql:3306 (SELECT + INSERT)         │
┌─────────┴────────────┐                         │
│ model (Python 3.12)  │   corre una vez por     │
│  sklearn train.py    │   ejecución             │
└──────────────────────┘                         │
```

- **ingest**: Ubuntu 24.04 con Python en venv. Al arrancar descarga el catálogo
  de AFOREs, la serie histórica de comisiones de cada una y snapshots de
  rendimientos por SIEFORE (los 5 plazos en la fecha más reciente, más 24 meses
  de historia para `12_meses` y `36_meses`). Repite el ciclo cada
  `REFRESH_HORAS` (24 h).
- **mysql**: base `afores` con tablas `afores`, `siefores`, `comisiones`,
  `rendimientos` y `fetch_log`. Esquema en `mysql/01-init.sql`.
- **dash**: aplicación Dash servida por gunicorn en `127.0.0.1:8050`.
- **model**: Python 3.12 con scikit-learn. Clasifica el rendimiento
  relativo futuro de cada AFORE dentro de su SIEFORE+plazo (tercil del
  promedio de los siguientes 3 cortes): regresión logística multinomial
  vs. Random Forest sobre el mismo split temporal. Guarda la evidencia
  de cada experimento en `model_runs`, `model_eval` y `predicciones`,
  y monitorea el desempeño realizado de las predicciones ya maduras en
  `model_monitor`. Corre una vez y termina; se re-ejecuta con
  `docker compose run --rm model`.

## 1. Preparación

Abre una terminal en esta carpeta (donde está compose.yaml) y comprueba:

```bash
docker --version
docker compose version
```

Crea `.env` a partir de `.env.example` y asigna tus propias claves:

```bash
cp .env.example .env          # Windows PowerShell: Copy-Item .env.example .env
```

Edita `.env` y reemplaza los placeholders de `MYSQL_ROOT_PASSWORD` y
`MYSQL_PASSWORD` por tus valores ANTES del primer `docker compose up`:
MySQL solo los aplica en la primera inicialización del volumen (para
cambiarlos después haría falta `docker compose down -v`). `.env` está en
`.gitignore` y no se publica. La app usa `dash_user`, no root.

## 2. Arrancar

```bash
docker compose up -d --build
docker compose ps
docker compose logs -f ingest
```

La primera ejecución descarga imágenes e instala dependencias; puede tardar
unos minutos. La ingesta inicial hace ~45 llamadas a la API (~1-2 min).
El progreso se ve en `docker compose logs -f ingest`.

Abre http://localhost:8050 (o el puerto `DASH_PORT` definido en `.env`).

- **Pestaña Comisiones**: línea temporal de la comisión anual sobre saldo;
  multi-selección de AFOREs y filtro de periodo.
- **Pestaña Rendimientos por SIEFORE**: elige SIEFORE generacional
  (SB Inicial a SB 60-64) y plazo de rendimiento (12/24/36 meses o
  5 años; cada punto es el rendimiento neto anualizado de esa ventana a
  la fecha de corte). Muestra el ranking de AFOREs en la fecha más
  reciente y la evolución mensual del indicador. Solo los plazos listados
  en `RENDIMIENTOS_PLAZOS_SERIE` tienen historia mensual; los demás
  muestran el snapshot más reciente (o "sin datos" si nunca se
  consultaron).
- **Pestaña Resumen**: tabla de comisión promedio histórica y última por
  AFORE, y tabla de la mejor AFORE por cada SIEFORE a plazo 12 meses, con
  un selector para dar prioridad al último rendimiento neto o al promedio
  de los últimos meses.

## 3. Verificación rápida

```bash
docker compose exec mysql mysql -u dash_user -p afores \
  -e "SELECT COUNT(*) comisiones FROM comisiones;
      SELECT COUNT(*) rendimientos FROM rendimientos;
      SELECT * FROM fetch_log ORDER BY id DESC LIMIT 5;"
```

(Contraseña: la `MYSQL_PASSWORD` de `.env`.)

Resultados del modelo (después de que `model` terminó su ejecución): la
pestaña **"Modelo"** del dashboard muestra el selector de experimento,
comparación de métricas, matriz de confusión y predicciones de los
últimos 3 cortes; la pestaña **"Monitoreo"** muestra el desempeño
realizado (F1 macro y accuracy por cohorte madura: lo predicho vs. lo
que realmente pasó). Por SQL:

```bash
docker compose exec mysql mysql -u dash_user -p afores \
  -e "SELECT modelo, accuracy, balanced_accuracy, f1_macro
      FROM model_eval ORDER BY run_id DESC;
      SELECT modelo, clase_predicha, COUNT(*) FROM predicciones
      GROUP BY modelo, clase_predicha;"
```

## 4. Comandos útiles

```bash
docker compose logs -f dash
docker compose logs -f mysql
docker compose stop            # detiene conservando datos
docker compose start           # reanuda
docker compose down            # elimina contenedores/red, conserva el volumen
docker compose up -d --build ingest   # reconstruir solo la ingesta
docker compose run --rm model         # nuevo experimento de clasificación
docker compose logs model             # comparación de métricas
```

No uses `down -v` si quieres conservar la base: `-v` elimina el volumen.

## 5. Notas

- `mysql/01-init.sql` solo se ejecuta con el directorio de datos vacío
  (primer arranque). Los cambios posteriores al esquema se hacen con SQL.
- Cobertura real de la API: comisiones desde 2008-03; snapshots de
  rendimientos desde ~2019-12.
- Solo se ingieren las 9 SIEFOREs generacionales por año de nacimiento:
  SB Inicial (`sb 1000`, nacidos 2000+) y SB 95-99 a SB 60-64. Se excluyen
  SB 55-59, Pensiones y las subcuentas (SAC, SIAV, SPS). La ingesta borra
  automáticamente filas fuera de esa lista en cada ciclo.
- Pensión Bienestar no reporta comisión (régimen sin comisión sobre saldo).
- La ingesta es idempotente (upserts por llave natural); re-correrla no
  duplica filas.
- Al final de cada ciclo, la ingesta valida la **calidad de los datos**
  y guarda cada check en `data_quality` (`ok`/`warn`/`fail`): nulos,
  completitud por grupo, cortes por serie, rangos válidos, integridad
  referencial, duplicados y frescura. Hallazgos actuales esperados:
  `sb 95-99` con 17/25 cortes y rezago propio de la publicación de la
  API. Revisar con:

  ```bash
  docker compose exec mysql mysql -u dash_user -p afores \
    -e "SELECT * FROM data_quality WHERE estado<>'ok'
        ORDER BY id DESC;"
  ```
- MySQL no publica puerto al host. Para MySQL Workbench, agrega al servicio
  `mysql`: `ports: ["127.0.0.1:3307:3306"]` y conéctate a 127.0.0.1:3307.
- Variables del ingestor: `REFRESH_HORAS` (24), `RENDIMIENTOS_MESES_ATRAS`
  (24), `RENDIMIENTOS_PLAZOS_SERIE` (`12_meses,36_meses`, lista separada
  por comas). Agregar otro plazo (p. ej. `24_meses`) hace que el siguiente
  ciclo descargue también su historia mensual; además cada ciclo guarda el
  snapshot más reciente de los 4 plazos.

## 6. Pruebas y CI

Los tests usan **datos simulados**: la API de datosmexico.org solo se
ejerce en el E2E real manual (el stack normal de `compose.yaml`).

```bash
# Unitarias (sin Docker, funciones aisladas con HTTP mockeado)
pip install -r ingest/requirements.txt -r model/requirements.txt \
            -r tests/requirements-test.txt
pytest tests/unit -v

# Integracion + smoke: stack de prueba aislado (-p afores-test),
# con mock-api en lugar de la API real. No toca el entorno normal.
docker compose -f docker-compose.test.yml -p afores-test up -d --build
# esperar a que `model` termine (docker ps -a / logs) y luego:
pytest tests/integration -v
docker compose -f docker-compose.test.yml -p afores-test down -v
```

- `tests/mock_api/` — API CONSAR simulada (datos sinteticos
  deterministas con ranking persistente entre AFOREs).
- `tests/unit/` — funciones aisladas de `fetch_data.py` y `train.py`.
- `tests/integration/` — smoke (contenedores, MySQL, batch `model`,
  dashboard) y verificacion de ingesta, `data_quality`, `model_eval`,
  `predicciones` y artefactos `.joblib`.
- `.github/workflows/ci.yml` — corre ambos trabajos en push/PR a `main`.

## Problemas frecuentes

- Puerto 8050 ocupado: define `DASH_PORT=8051` en `.env` y abre
  localhost:8051 (`docker compose up -d` reaplica el mapeo).
- Dashboard vacío: la primera ingesta tarda 1-2 min; revisa
  `docker compose logs ingest`.
- Errores de la API: el ingestor reintenta 3 veces por llamada y registra el
  fallo en `fetch_log`; el siguiente ciclo (24 h) lo reintenta.
- MySQL unhealthy: `docker compose logs mysql`; en equipos lentos puede
  requerir más `retries` en el healthcheck.

## Documentación del proyecto

Material de apoyo en `docs/`:

- [evidencias/](docs/evidencias/) — mapeo explícito de cada etapa de
  MLOps a su implementación y evidencia (salidas capturadas del stack:
  runs, métricas, monitoreo, calidad, tests).
- [diccionario-datos.md](docs/diccionario-datos.md) — diccionario de
  datos en tablas Markdown; el mismo contenido en CSV está en
  [diccionario/](docs/diccionario/) (un archivo por tabla, descripciones
  en comentarios `#`).
- [diagrama-bd.md](docs/diagrama-bd.md) — diagrama ER (Mermaid) y cómo
  exportarlo a imagen.
- [diagrama-docker.md](docs/diagrama-docker.md) — diagrama de la
  arquitectura Compose: imágenes, puertos, variables, volúmenes,
  comunicación y orden de arranque.
- [levantar-desde-cero.md](docs/levantar-desde-cero.md) — runbook de
  arranque en cualquier máquina.
- [guion-presentacion.md](docs/guion-presentacion.md) — demo en vivo
  paso a paso con tiempos y respuestas a preguntas.
- [modelo-clasificacion.md](docs/modelo-clasificacion.md) — definición
  del objetivo, features, split temporal y comparación de modelos.

## Documentación externa

- https://api.datosmexico.org/docs (Swagger de la API)
- https://docs.docker.com/compose/how-tos/networking/
- https://hub.docker.com/_/mysql
- https://dash.plotly.com/
