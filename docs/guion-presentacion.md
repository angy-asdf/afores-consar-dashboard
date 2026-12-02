# Presentación

## 0. Preparación previa 
Terminal abierta en `afores-consar-dashboard/`, navegador a
mano, contenedores arriba (`docker compose up -d`), y **la tabla
`rendimientos` sin filas de `24_meses`** 

Si tiene datos borramos con los siguientes pasos

Ejecuta el cliente de MySQL dentro del contenedor
```bash
docker compose exec mysql mysql -u root -p
```

(contraseña: `MYSQL_ROOT_PASSWORD` de `.env`)

Verificar y borra datos del plazo=24_meses
```sql
USE afores;
SELECT * FROM rendimientos where plazo="24_meses" limit 5;
DELETE FROM rendimientos WHERE plazo='24_meses';
```

---

## 1. Arquitectura

Flujo completo: 
**API externa → contenedor de ingesta (Ubuntu) 
→ contenedor de almacenamiento (MySQL) 
→ contenedor de dashboard (Python + Dash) **

```bash
docker compose ps
```

## 2. Obtención de datos

### 2a. API

```
https://datosmexico.org
https://api.datosmexico.org/docs#/
https://api.datosmexico.org/api/v1/consar/afores
https://api.datosmexico.org/api/v1/consar/comisiones/serie?afore_codigo=profuturo&desde=2024-01&hasta=2024-06
https://api.datosmexico.org/api/v1/consar/rendimientos/snapshot?fecha=2019-12&plazo=12_meses
```

### 2b. Forzar un ciclo de ingesta

```bash
docker compose restart ingest
docker compose logs -f ingest
```

El contenedor Ubuntu pide el catálogo
de AFOREs, luego la serie completa de comisiones de cada una, 
y después un snapshot de rendimiento por SIEFORE por
mes y plazo. No duplica información. Cada 24 h y repite.

Ctrl+C para salir del log.

### 2c. Actualizar un plazo nuevo

1. En el dashboard → pestaña **Rendimientos por SIEFORE** → cualquier
   SIEFORE → plazo **24 meses** → las gráficas dicen "Sin datos".

2. Editar `compose.yaml` — en el servicio `ingest`:

   ```yaml
   RENDIMIENTOS_PLAZOS_SERIE: "12_meses,36_meses"
   # → "12_meses,24_meses,36_meses"
   ```

3. Aplicar y observar:

   ```bash
   docker compose up -d        # recrea 'ingest' con el nuevo env
   docker compose logs -f ingest
   ```

4. De vuelta al dashboard → mismo plazo **24 meses** → ahora aparecen el
   ranking y la evolución de ~25 puntos mensuales.

## 3. Almacenamiento

```bash
docker compose exec mysql mysql -u dash_user -p afores
```

(contraseña: la `MYSQL_PASSWORD` de `.env`)

```sql
SELECT COUNT(*) afores FROM afores;
SELECT COUNT(*) comisiones FROM comisiones;
SELECT plazo, COUNT(*) FROM rendimientos GROUP BY plazo;
SELECT * FROM comisiones ORDER BY fecha DESC LIMIT 3;
SELECT * FROM fetch_log ORDER BY id DESC LIMIT 3;
exit;
```

## 4. Visualización

Abrir `http://localhost:8051` y recorrer:

| Pestaña | Qué mostrar / decir |
|---|---|
| **Comisiones** | Quitar/poner AFOREs del multiselect; mover el slider de años. "Todas bajan de ~2% a 0.55%: es el tope regulatorio de CONSAR, no casualidad." |
| **Rendimientos por SIEFORE** | Cambiar la SIEFORE (ordenadas por generación) y el plazo (12/24/36 meses, 5 años). "El plazo es la ventana de cálculo del rendimiento anualizado; la evolución muestra ese mismo indicador mes a mes. Solo los plazos configurados tienen historia mensual." |
| **Resumen** | Alternar el selector **Prioridad**. "Con 'último rendimiento' gana quien cerró mejor; con 'promedio' gana quien fue más consistente — no siempre son la misma AFORE, y esa diferencia es el análisis." |

## 5. Preguntas probables y respuestas

- **¿Por qué los datos terminan en 2025?** "Es el fin de la cobertura que
  publica la API. El ingestor sondea desde el mes actual hacia atrás y se
  ancla al último dato publicado: si la API se actualiza, el siguiente
  ciclo lo toma solo."
- **¿Por qué MySQL?** "Motor relacional maduro; las series tienen llaves 
  claras, a pesar de tener series de tiempo se observó que los datos son mensuales por lo que tenemos tablas de pocos registros.."
- **¿Qué pasa si la API falla?** "Reintenta 3 veces por llamada, registra
  el error en `fetch_log`, continúa con lo demás y reintenta en el
  siguiente ciclo."

