import logging
import os
import time
from datetime import date, datetime

import mysql.connector
import requests

API_BASE = os.environ.get("API_BASE", "https://api.datosmexico.org").rstrip("/")
REFRESH_HORAS = float(os.environ.get("REFRESH_HORAS", "24"))
MESES_ATRAS = int(os.environ.get("RENDIMIENTOS_MESES_ATRAS", "24"))
PLAZOS = ["12_meses", "24_meses", "36_meses", "5_anios"]
SIEFORES_OK = {
    "sb 1000", "sb 95-99", "sb 90-94", "sb 85-89", "sb 80-84",
    "sb 75-79", "sb 70-74", "sb 65-69", "sb 60-64",
}
PLAZOS_SERIE = {
    p.strip()
    for p in os.environ.get("RENDIMIENTOS_PLAZOS_SERIE", "36_meses").split(",")
    if p.strip()
}
PAUSA = 0.3
MAX_MESES_BUSQUEDA = 24

logging.basicConfig(
    level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s"
)
log = logging.getLogger("ingest")


def conectar():
    return mysql.connector.connect(
        host=os.environ["DB_HOST"],
        port=int(os.environ.get("DB_PORT", "3306")),
        user=os.environ["DB_USER"],
        password=os.environ["DB_PASSWORD"],
        database=os.environ["DB_NAME"],
        connection_timeout=10,
    )


def api_get(path, params=None):
    url = f"{API_BASE}{path}"
    ultimo = "sin respuesta"
    for intento in range(3):
        try:
            r = requests.get(url, params=params, timeout=30)
            if r.status_code == 200:
                return r.json()
            ultimo = f"HTTP {r.status_code}: {r.text[:200]}"
        except requests.RequestException as e:
            ultimo = str(e)
        time.sleep(2 * (intento + 1))
    raise RuntimeError(f"Fallo GET {path} params={params}: {ultimo}")


def snapshot(plazo, fecha):
    """Devuelve el JSON del snapshot o None si la fecha no tiene datos."""
    url = f"{API_BASE}/api/v1/consar/rendimientos/snapshot"
    ultimo = "sin respuesta"
    for intento in range(3):
        try:
            r = requests.get(
                url, params={"fecha": fecha, "plazo": plazo}, timeout=30
            )
        except requests.RequestException as e:
            ultimo = str(e)
            time.sleep(2 * (intento + 1))
            continue
        if r.status_code == 200:
            return r.json()
        ultimo = f"HTTP {r.status_code}: {r.text[:200]}"
        if "sin datos" in r.text:
            return None
        time.sleep(2 * (intento + 1))
    raise RuntimeError(f"Fallo snapshot plazo={plazo} fecha={fecha}: {ultimo}")


def restar_meses(fecha, n):
    m = fecha.year * 12 + (fecha.month - 1) - n
    return date(m // 12, m % 12 + 1, 1)


def registrar_log(cur, componente, detalle, filas):
    cur.execute(
        "INSERT INTO fetch_log (ts, componente, detalle, filas)"
        " VALUES (NOW(), %s, %s, %s)",
        (componente, detalle[:255], filas),
    )


def ingesta_afores(cur, conn):
    data = api_get("/api/v1/consar/afores")
    afores = data["afores"]
    for a in afores:
        cur.execute(
            "INSERT INTO afores (id, codigo, nombre_corto, tipo_pension, activa)"
            " VALUES (%s, %s, %s, %s, %s)"
            " ON DUPLICATE KEY UPDATE codigo=VALUES(codigo),"
            " nombre_corto=VALUES(nombre_corto),"
            " tipo_pension=VALUES(tipo_pension), activa=VALUES(activa)",
            (
                a["id"],
                a["codigo"],
                a["nombre_corto"],
                a.get("tipo_pension"),
                a.get("activa", True),
            ),
        )
    registrar_log(cur, "afores", "catalogo completo", len(afores))
    conn.commit()
    log.info("afores: %d registros", len(afores))
    return afores


def ingesta_comisiones(cur, conn, codigos):
    total = 0
    errores = 0
    for cod in codigos:
        try:
            data = api_get(
                "/api/v1/consar/comisiones/serie", {"afore_codigo": cod}
            )
            serie = data.get("serie") or []
            cur.executemany(
                "INSERT INTO comisiones (afore_codigo, fecha, comision_pct)"
                " VALUES (%s, %s, %s)"
                " ON DUPLICATE KEY UPDATE comision_pct=VALUES(comision_pct)",
                [(cod, p["fecha"], p["comision_pct"]) for p in serie],
            )
            total += len(serie)
            conn.commit()
            if serie:
                log.info(
                    "comisiones %-18s %4d puntos (%s a %s)",
                    cod, data["n_puntos"],
                    data["rango"]["desde"], data["rango"]["hasta"],
                )
            else:
                log.info("comisiones %-18s sin datos", cod)
        except Exception as e:
            errores += 1
            log.warning("comisiones %s: %s", cod, e)
        time.sleep(PAUSA)
    registrar_log(
        cur, "comisiones",
        f"serie por afore; errores={errores}", total,
    )
    conn.commit()
    return total


def guardar_snapshot(cur, data):
    fecha = data["fecha"]
    plazo = data["plazo"]
    filas = [f for f in data["filas"] if f["siefore_slug"] in SIEFORES_OK]
    for f in filas:
        cur.execute(
            "INSERT INTO siefores (slug, nombre, categoria)"
            " VALUES (%s, %s, %s)"
            " ON DUPLICATE KEY UPDATE nombre=VALUES(nombre),"
            " categoria=VALUES(categoria)",
            (f["siefore_slug"], f["siefore_nombre"], f["siefore_categoria"]),
        )
    cur.executemany(
        "INSERT INTO rendimientos"
        " (afore_codigo, siefore_slug, plazo, fecha, rendimiento_pct)"
        " VALUES (%s, %s, %s, %s, %s)"
        " ON DUPLICATE KEY UPDATE rendimiento_pct=VALUES(rendimiento_pct)",
        [
            (f["afore_codigo"], f["siefore_slug"], plazo, fecha,
             f["rendimiento_pct"])
            for f in filas
        ],
    )
    return len(filas)


def ultima_fecha_con_datos(plazo):
    hoy = date.today().replace(day=1)
    for i in range(MAX_MESES_BUSQUEDA + 1):
        f = restar_meses(hoy, i)
        data = snapshot(plazo, f.strftime("%Y-%m"))
        if data and data.get("filas"):
            return data
        time.sleep(PAUSA)
    return None


def ingesta_rendimientos(cur, conn):
    total = 0
    errores = 0
    for plazo in PLAZOS:
        try:
            data = ultima_fecha_con_datos(plazo)
            if not data:
                log.warning("rendimientos plazo=%s: sin datos", plazo)
                continue
            n = guardar_snapshot(cur, data)
            total += n
            conn.commit()
            log.info(
                "rendimientos plazo=%-9s fecha=%s filas=%d",
                plazo, data["fecha"], n,
            )
            if plazo in PLAZOS_SERIE:
                base = date.fromisoformat(data["fecha"])
                for i in range(1, MESES_ATRAS + 1):
                    f = restar_meses(base, i)
                    d = snapshot(plazo, f.strftime("%Y-%m"))
                    if d and d.get("filas"):
                        total += guardar_snapshot(cur, d)
                    time.sleep(PAUSA)
                conn.commit()
                log.info(
                    "rendimientos plazo=%s: historia %d meses",
                    plazo, MESES_ATRAS,
                )
        except Exception as e:
            errores += 1
            log.warning("rendimientos plazo=%s: %s", plazo, e)
        time.sleep(PAUSA)
    ph_s = ",".join(["%s"] * len(SIEFORES_OK))
    ph_p = ",".join(["%s"] * len(PLAZOS))
    cur.execute(
        f"DELETE FROM rendimientos WHERE plazo NOT IN ({ph_p})"
        f" OR siefore_slug NOT IN ({ph_s})",
        PLAZOS + list(SIEFORES_OK),
    )
    borradas = cur.rowcount
    cur.execute(
        f"DELETE FROM siefores WHERE slug NOT IN ({ph_s})",
        list(SIEFORES_OK),
    )
    borradas += cur.rowcount
    if borradas:
        log.info("limpieza siefores/plazos: %d filas eliminadas", borradas)
    registrar_log(
        cur, "rendimientos",
        f"snapshots; errores={errores}", total,
    )
    conn.commit()
    return total


def crear_tabla_calidad(cur):
    cur.execute(
        "CREATE TABLE IF NOT EXISTS data_quality ("
        " id BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY,"
        " ts DATETIME NOT NULL,"
        " check_nombre VARCHAR(60) NOT NULL,"
        " alcance VARCHAR(120),"
        " estado VARCHAR(10) NOT NULL,"
        " detalle VARCHAR(255),"
        " n_afectados INT NOT NULL DEFAULT 0)"
    )


def validar_calidad(cur, conn):
    """Corre checks de calidad sobre los datos ya ingeridos y registra
    cada resultado en `data_quality` (ok/warn/fail). Solo reporta:
    nunca interrumpe el pipeline."""
    crear_tabla_calidad(cur)
    stats = {"checks": 0, "warn": 0, "fail": 0}

    def check(nombre, alcance, estado, detalle, n):
        stats["checks"] += 1
        stats[estado] = stats.get(estado, 0) + 1
        cur.execute(
            "INSERT INTO data_quality (ts, check_nombre, alcance, estado,"
            " detalle, n_afectados) VALUES (NOW(), %s, %s, %s, %s, %s)",
            (nombre, alcance, estado, detalle[:255], n),
        )
        log_fn = log.warning if estado != "ok" else log.info
        log_fn("calidad %-17s %-4s %-28s %s", nombre, estado,
               alcance, detalle)

    # Nulos en columnas clave
    for tabla, col in (("rendimientos", "rendimiento_pct"),
                       ("comisiones", "comision_pct"),
                       ("afores", "codigo"), ("siefores", "slug")):
        cur.execute(f"SELECT COUNT(*) FROM {tabla} WHERE {col} IS NULL")
        n = cur.fetchone()[0]
        check("nulos", f"{tabla}.{col}", "fail" if n else "ok",
              f"{n} valores nulos", n)

    # Completitud: filas por (plazo, fecha) vs maximo observado del plazo
    cur.execute(
        "SELECT plazo, MAX(c) mx FROM ("
        " SELECT plazo, fecha, COUNT(*) c FROM rendimientos"
        " GROUP BY plazo, fecha) t GROUP BY plazo")
    maximos = dict(cur.fetchall())
    cur.execute(
        "SELECT plazo, fecha, COUNT(*) c FROM rendimientos"
        " GROUP BY plazo, fecha ORDER BY plazo, fecha")
    incompletos = {}
    for plazo, fecha, c in cur.fetchall():
        if c < maximos[plazo]:
            incompletos.setdefault(plazo, []).append(fecha.strftime("%Y-%m"))
    for plazo, mx in maximos.items():
        fechas = incompletos.get(plazo, [])
        if fechas:
            check("completitud_grupo", f"rendimientos/{plazo}", "warn",
                  f"{len(fechas)} cortes incompletos "
                  f"({fechas[0]}...{fechas[-1]})", len(fechas))
        else:
            check("completitud_grupo", f"rendimientos/{plazo}", "ok",
                  "todos los cortes completos", 0)

    # Cortes por serie (siefore, plazo) vs maximo del plazo
    cur.execute(
        "SELECT plazo, MAX(c) mx FROM ("
        " SELECT siefore_slug, plazo, COUNT(DISTINCT fecha) c"
        " FROM rendimientos GROUP BY siefore_slug, plazo) t"
        " GROUP BY plazo")
    max_serie = dict(cur.fetchall())
    cur.execute(
        "SELECT siefore_slug, plazo, COUNT(DISTINCT fecha) c"
        " FROM rendimientos GROUP BY siefore_slug, plazo")
    cortos = [(s, p, c) for s, p, c in cur.fetchall()
              if c < max_serie[p]]
    for sief, plazo, c in cortos:
        check("cortes_serie", f"{sief}/{plazo}", "warn",
              f"{c}/{max_serie[plazo]} cortes", max_serie[plazo] - c)
    if not cortos:
        check("cortes_serie", "rendimientos", "ok",
              "todas las series completas", 0)

    # Rangos validos y formato de fecha
    reglas = [
        ("comisiones", "comision_pct NOT BETWEEN 0 AND 10"),
        ("rendimientos", "rendimiento_pct NOT BETWEEN -100 AND 100"),
        ("comisiones", "DAY(fecha) <> 1"),
        ("rendimientos", "DAY(fecha) <> 1"),
    ]
    for tabla, cond in reglas:
        cur.execute(f"SELECT COUNT(*) FROM {tabla} WHERE {cond}")
        n = cur.fetchone()[0]
        check("rango_valores", f"{tabla}: {cond}", "fail" if n else "ok",
              f"{n} filas fuera de regla", n)

    # Integridad referencial logica
    refs = [
        ("rendimientos.afore_codigo",
         "rendimientos r LEFT JOIN afores a"
         " ON a.codigo = r.afore_codigo WHERE a.codigo IS NULL"),
        ("rendimientos.siefore_slug",
         "rendimientos r LEFT JOIN siefores s"
         " ON s.slug = r.siefore_slug WHERE s.slug IS NULL"),
        ("comisiones.afore_codigo",
         "comisiones c LEFT JOIN afores a"
         " ON a.codigo = c.afore_codigo WHERE a.codigo IS NULL"),
    ]
    for alcance, join in refs:
        cur.execute(f"SELECT COUNT(*) FROM {join}")
        n = cur.fetchone()[0]
        check("integridad", alcance, "fail" if n else "ok",
              f"{n} filas huerfanas", n)

    # Duplicados por llave natural
    naturales = [
        ("rendimientos", "afore_codigo, siefore_slug, plazo, fecha"),
        ("comisiones", "afore_codigo, fecha"),
        ("afores", "codigo"), ("siefores", "slug"),
    ]
    for tabla, cols in naturales:
        cur.execute(
            f"SELECT COUNT(*) - COUNT(DISTINCT {cols}) FROM {tabla}")
        n = cur.fetchone()[0]
        check("duplicados", tabla, "fail" if n else "ok",
              f"{n} duplicados", n)

    # Frescura: rezago del ultimo dato vs mes actual
    hoy = date.today()
    for tabla, col in (("rendimientos", "fecha"), ("comisiones", "fecha")):
        cur.execute(f"SELECT MAX({col}) FROM {tabla}")
        mx = cur.fetchone()[0]
        rezago = (hoy.year * 12 + hoy.month) - (mx.year * 12 + mx.month)
        check("frescura", tabla, "warn" if rezago > 2 else "ok",
              f"ultimo dato {mx:%Y-%m}, rezago {rezago} meses", rezago)

    registrar_log(
        cur, "calidad",
        f"checks={stats['checks']} warns={stats.get('warn', 0)}"
        f" fails={stats.get('fail', 0)}",
        stats["checks"],
    )
    conn.commit()
    log.info("validacion de calidad: %d checks, %d warns, %d fails",
             stats["checks"], stats.get("warn", 0),
             stats.get("fail", 0))


def ciclo():
    conn = conectar()
    try:
        cur = conn.cursor()
        try:
            ingesta_afores(cur, conn)
        except Exception as e:
            log.exception("Fallo ingesta de afores")
            registrar_log(cur, "afores", f"error: {e}", 0)
            conn.commit()
        cur.execute("SELECT codigo FROM afores ORDER BY id")
        codigos = [r[0] for r in cur.fetchall()]
        if codigos:
            try:
                ingesta_comisiones(cur, conn, codigos)
            except Exception as e:
                log.exception("Fallo ingesta de comisiones")
                registrar_log(cur, "comisiones", f"error: {e}", 0)
                conn.commit()
        try:
            ingesta_rendimientos(cur, conn)
        except Exception as e:
            log.exception("Fallo ingesta de rendimientos")
            registrar_log(cur, "rendimientos", f"error: {e}", 0)
            conn.commit()
        try:
            validar_calidad(cur, conn)
        except Exception as e:
            log.exception("Fallo validacion de calidad")
            registrar_log(cur, "calidad", f"error: {e}", 0)
            conn.commit()
    finally:
        conn.close()


def main():
    log.info("Ingestor CONSAR iniciado (API %s)", API_BASE)
    while True:
        inicio = datetime.now()
        try:
            ciclo()
            log.info("Ciclo de ingesta completo en %s", datetime.now() - inicio)
        except mysql.connector.Error:
            log.exception("No se pudo conectar a MySQL")
        except Exception:
            log.exception("Error en ciclo de ingesta")
        log.info("Siguiente ingesta en %.1f horas", REFRESH_HORAS)
        time.sleep(REFRESH_HORAS * 3600)


if __name__ == "__main__":
    main()
