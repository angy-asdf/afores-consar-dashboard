# Diagrama de la arquitectura Docker Compose

Diagrama del stack completo, fiel a `compose.yaml` y los Dockerfiles.

## Comunicación y componentes

```mermaid
flowchart TB
    subgraph HOST["Host (tu máquina)"]
        browser["Navegador<br/>http://localhost:8051"]
        envfile[".env"]
    end

    api["api.datosmexico.org<br/>/api/v1/consar/...<br/>(afores, comisiones, rendimientos)"]

    subgraph NET["Red interna de Docker Compose"]
        mysql["mysql<br/>imagen: mysql:8.4<br/>puerto 3306 interno, no publicado<br/>healthcheck: SELECT 1 FROM afores (cada 5 s)"]
        ingest["ingest<br/>build ./ingest → afores-consar-ingest:local<br/>base ubuntu:24.04 + Python venv<br/>CMD: python fetch_data.py"]
        dash["dash<br/>build ./dash → afores-consar-dash:local<br/>base python:3.12-slim + gunicorn<br/>EXPOSE 8050"]
        init[("./mysql/01-init.sql <br/>esquema solo en el primer arranque")]
        vol[("volumen mysql_data<br/>→ /var/lib/mysql")]
    end

    browser -->|"HTTP 127.0.0.1:8051 → 8050"| dash
    ingest -->|"HTTPS"| api
    ingest -->|"mysql:3306 <br/>(afores, siefores, comisiones,<br/>rendimientos, fetch_log)"| mysql
    dash -->|"mysql:3306 · SELECT<br/>(por callback y cada 60 s)"| mysql
    envfile -.->|"MYSQL_ROOT_PASSWORD y MYSQL_PASSWORD de .env"| mysql
    envfile -.-> ingest
    envfile -.->|"DASH_PORT:8051 de .env"| dash
    init --> mysql
    mysql --- vol
```

## Orden de arranque y ciclo de vida

```mermaid
flowchart LR
    A["docker compose up -d"] --> B["mysql arranca<br/>healthcheck hasta healthy<br/>(start_period 30 s, 30 reintentos)"]
    B -->|"depends_on:<br/>service_healthy"| C["ingest y dash arrancan"]
    C --> D["ingest: ciclo ~1 min<br/>catálogo AFOREs → comisiones → rendimientos (pobla SIEFOREs)<br/>duerme REFRESH_HORAS=24 h y repite"]
    C --> E["dash: gunicorn en 0.0.0.0:8050<br/>sirve el dashboard"]
```

Los tres servicios tienen `restart: unless-stopped`.

## Resumen por servicio

| Servicio | Imagen | Puerto | Variables de entorno | Volúmenes |
|---|---|---|---|---|
| `mysql` | `mysql:8.4` (Docker Hub) | 3306 solo interno | `MYSQL_DATABASE=afores`, `MYSQL_USER=dash_user`, `MYSQL_ROOT_PASSWORD` y `MYSQL_PASSWORD` (de `.env`) | `mysql_data` (datos) + `./mysql` ro (init) |
| `ingest` | `afores-consar-ingest:local` (build: `ubuntu:24.04` + python3 + venv) | ninguno | `DB_HOST=mysql`, `DB_PORT=3306`, `DB_NAME`, `DB_USER`, `DB_PASSWORD`; `API_BASE`; `REFRESH_HORAS=24`; `RENDIMIENTOS_MESES_ATRAS=24`; `RENDIMIENTOS_PLAZOS_SERIE` | — |
| `dash` | `afores-consar-dash:local` (build: `python:3.12-slim` + gunicorn) | `127.0.0.1:${DASH_PORT}:8050` (DASH_PORT=8051 en `.env`, 8050 por defecto) | `DB_HOST=mysql`, `DB_PORT=3306`, `DB_NAME`, `DB_USER`, `DB_PASSWORD` | — |

## Notas de diseño

- **Flujo de datos en un sentido**: `ingest` es el único que escribe en
  MySQL (upserts); `dash` solo lee. La API externa solo la consulta
  `ingest` — los otros contenedores no salen a Internet.
- **`mysql` no publica puerto al host**: solo es alcanzable por la red
  interna de Compose (para exponerlo a MySQL Workbench, ver el README).
- **Orden garantizado**: `depends_on: service_healthy` hace que `ingest`
  y `dash` no arranquen hasta que MySQL responda, evitando errores de
  conexión en el primer inicio.
- **Secretos**: las contraseñas viven solo en `.env` (excluido por
  `.dockerignore`); `compose.yaml` exige su definición con `${VAR:?...}`.
- **Persistencia**: `mysql_data` sobrevive a `down`/`up`; solo
  `down -v` lo borra.
