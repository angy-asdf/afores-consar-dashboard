# Levantar el proyecto desde cero

Pasos para reproducir el prototipo en cualquier máquina con Docker.

## Prerrequisitos

- Docker Desktop instalado e **iniciado** (en Windows: modo de
  contenedores Linux). Verificar:

```bash
docker --version
docker compose version
```

- Conexión a Internet (descargar imágenes y consultar la API).

## 1. Ubicarse en el proyecto

Abrir una terminal en la carpeta `afores-consar-dashboard` (donde está
`compose.yaml`).

```powershell
# Windows PowerShell
Set-Location -Path "C:\Ruta\De\Tu\Carpeta"
```

## 2. Configurar el entorno

Copiar el archivo de variables:

```powershell
# Windows PowerShell
Copy-Item .env.example .env
```

```bash
# Git Bash / Linux / macOS
cp .env.example .env
```

Contenido: edita las claves con tus propios valores ANTES del primer
inicio (`.env.example` trae solo placeholders):

```
MYSQL_ROOT_PASSWORD=tu_clave_root
MYSQL_PASSWORD=tu_clave_dash
DASH_PORT=8051        # puerto del dashboard en el host
```

Si el puerto 8050/8051 está ocupado en tu máquina, define otro
`DASH_PORT` aquí.

## 3. Construir y arrancar

```bash
docker compose up -d --build
docker compose ps
```

La primera vez descarga `mysql:8.4`, `ubuntu:24.04` y `python:3.12-slim`
e instala dependencias por medio de los Dockerfiles: puede tardar varios minutos. `mysql` debe quedar
`(healthy)` antes de que arranquen los demás (Compose lo espera solo).

## 4. Ver la ingesta en vivo

```bash
docker compose logs -f ingest
```

Salida esperada (~1 min):

```
afores: 11 registros
comisiones profuturo      208 puntos (2008-03-01 a 2025-06-01)
... (una línea por AFORE)
rendimientos plazo=12_meses fecha=2025-12-01 filas=90
rendimientos plazo=12_meses: historia 24 meses
...
Ciclo de ingesta completo en 0:01:03
Siguiente ingesta en 24.0 horas
```

Ctrl+C sale del log sin detener los contenedores.

## 5. Verificar la base

```bash
docker compose exec mysql mysql -u dash_user -p afores
```

(contraseña = `MYSQL_PASSWORD` de `.env`). Dentro:

```sql
SELECT COUNT(*) FROM afores;        -- 11
SELECT COUNT(*) FROM siefores;      -- 9
SELECT COUNT(*) FROM comisiones;    -- ~2071
SELECT COUNT(*) FROM rendimientos;  -- ~4500
SELECT * FROM fetch_log ORDER BY id DESC LIMIT 3;
exit;
```

## 6. Abrir el dashboard

http://localhost:8051 (o el `DASH_PORT` configurado).

Tres pestañas: **Comisiones**, **Rendimientos por SIEFORE (12 meses)** y
**Resumen**.

## 7. Operación habitual

```bash
docker compose stop                  # pausar (conserva datos)
docker compose start                 # reanudar
docker compose down                  # bajar (conserva volumen de datos)
docker compose restart ingest        # forzar un ciclo de ingesta ahora
docker compose up -d --build dash    # reconstruir tras editar app.py
```

## 8. Reinicio total (base vacía)

```bash
docker compose down -v               # borra contenedores Y el volumen
docker compose up -d --build         # todo desde cero
```

OJO: `down -v` elimina la base de datos; la ingesta la reconstruye en
~1 minuto desde la API.

## Problemas frecuentes

| Síntoma | Solución |
|---|---|
| `port is already allocated` | Cambia `DASH_PORT` en `.env` y `docker compose up -d` |
| Dashboard sin datos | La primera ingesta tarda ~1 min; revisa `logs ingest` |
| MySQL no pasa healthy | `docker compose logs mysql`; en equipos lentos sube `retries` |
| Error de red al API | El ingestor reintenta 3× por llamada y registra el fallo en `fetch_log` |
