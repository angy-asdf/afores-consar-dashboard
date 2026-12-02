# Indicador de Rendimiento Neto (IRN) vs. rendimientos netos anualizados

## 1. Indicador de Rendimiento Neto (IRN) de CONSAR

El **Indicador de Rendimiento Neto (IRN)** es un indicador publicado por la Comisión Nacional del Sistema de Ahorro para el Retiro (CONSAR) para comparar el desempeño de las SIEFORE considerando distintos horizontes de inversión y descontando las comisiones aplicables.

Su objetivo es reflejar la consistencia del desempeño de las SIEFORE a corto, mediano y largo plazo, dando mayor peso a los resultados de largo plazo.

Fuente oficial: [Indicador de Rendimiento Neto — CONSAR](https://www.gob.mx/consar/en/articulos/indicador-de-rendimiento-neto)

### 1.1. Los tres horizontes de medición

El IRN vigente combina tres horizontes de rendimiento, cada uno con una ponderación diferente:

| Horizonte | Periodo de medición | Ponderación |
|---|---|---:|
| Largo plazo | 10 años (120 meses) | 50% |
| Mediano plazo | 5 años (60 meses) | 30% |
| Corto plazo | 3 años (36 meses) | 20% |

La estructura general puede representarse de la siguiente manera:

\[
IRN = 0.50R_{10} + 0.30R_{5} + 0.20R_{3}
\]

---

## 2. Rendimientos netos anualizados obtenidos de la API de Datos México

En el proyecto se consultan los rendimientos mediante:

API: [Datos México — API del observatorio](https://api.datosmexico.org/docs#/consar/get_rendimiento_serie_api_v1_consar_rendimientos_serie_get)

Fuente: [Documentación de la API de Datos México — CONSAR](https://docs.datosmexico.org/reference/consar/).

Por ejemplo, para consultar diciembre de 2025 con un plazo de 12 meses:

`https://api.datosmexico.org/api/v1/consar/rendimientos/snapshot?fecha=2025-12&plazo=12_meses`

Los parámetros utilizados son:

- `fecha=2025-12`: selecciona el corte de diciembre de 2025.
- `plazo=12_meses`: selecciona el horizonte de 12 meses.

La documentación de Datos México describe este endpoint como un snapshot de rendimientos para un plazo y una fecha determinados. La unidad informada para esta serie es un porcentaje anualizado neto.

Se encontró que la Fuente de Datos México sería la opción correcta pues la [fuente oficial de la CONSAR](https://www.consar.gob.mx/gobmx/aplicativo/siset/Series.aspx?cd=248&cdAlt=False)  no es una API, sino que se pueden descargar en distintos formatos como el csv, pero al intentar exportar por clics generaba error:

`Server Error in '/gobmx/aplicativo/siset' Application`

### 2.1. ¿Qué significa un rendimiento a 12 meses?

El rendimiento a 12 meses corresponde al desempeño calculado para una ventana de ese plazo, según la definición de la serie de origen.

En esta API, los plazos de 12, 24 y 36 meses se describen como ventanas móviles (*rolling*). Por tanto, el corte de diciembre de 2025 identifica la fecha de referencia del dato; no significa que el indicador sea el IRN publicado en ese mes.

### 3. Conclusiones

¿Conviene cambiar de AFORE solo por comisión? Difícilmente: todas ≈0.55 %

¿Qué nos dice el promedio del indicador "rendimiento neto anualizado a 12 meses"? Lo usamos como medida de consistencia, el promedio del indicador anualizado mes a mes.

¿La ganadora es consistente o solo cerró bien? Alternar prioridad: si gana con ambos criterios, es robusta. 