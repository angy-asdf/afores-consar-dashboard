import json
import logging
import os
import time

import joblib
import mysql.connector
import numpy as np
import pandas as pd
from sklearn.ensemble import RandomForestClassifier
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import (accuracy_score, balanced_accuracy_score,
                             confusion_matrix, f1_score)
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import StandardScaler

PLAZOS = [p.strip() for p in os.environ.get(
    "MODEL_PLAZOS", "12_meses,24_meses,36_meses").split(",") if p.strip()]
HORIZONTE = int(os.environ.get("MODEL_HORIZONTE", "3"))
MIN_CORTES_FUTUROS = 2
FRACCION_TRAIN = float(os.environ.get("MODEL_FRACCION_TRAIN", "0.8"))
SEED = int(os.environ.get("MODEL_SEED", "42"))
ESPERA_MAX_S = int(os.environ.get("MODEL_ESPERA_MAX_S", "300"))
ARTIFACTS = os.environ.get("MODEL_ARTIFACTS", "/app/artifacts")

CLASES = ["inferior", "intermedio", "superior"]
GRUPO = ["siefore_slug", "plazo"]
SERIE = GRUPO + ["afore_codigo"]

logging.basicConfig(
    level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s"
)
log = logging.getLogger("model")


def conectar():
    conn = mysql.connector.connect(
        host=os.environ["DB_HOST"],
        port=int(os.environ.get("DB_PORT", "3306")),
        user=os.environ["DB_USER"],
        password=os.environ["DB_PASSWORD"],
        database=os.environ["DB_NAME"],
        connection_timeout=10,
    )
    conn.autocommit = True
    return conn


def esperar_datos(conn):
    """Espera a que el ingestor haya completado un ciclo (componente
    'calidad' en fetch_log) con datos en `rendimientos` (máx ESPERA_MAX_S)."""
    esperado = 0
    while esperado < ESPERA_MAX_S:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT COUNT(*) FROM fetch_log"
                " WHERE componente = 'calidad'"
            )
            ciclo_ok = cur.fetchone()[0] > 0
            cur.execute("SELECT COUNT(*) FROM rendimientos")
            n = cur.fetchone()[0]
        if ciclo_ok and n > 0:
            log.info("ciclo de ingesta completo (%d filas), iniciando", n)
            return
        time.sleep(10)
        esperado += 10
    raise RuntimeError("Timeout esperando ciclo de ingesta completo")


def crear_tablas(conn):
    ddl = [
        """CREATE TABLE IF NOT EXISTS model_runs (
            run_id BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
            ts DATETIME NOT NULL,
            horizonte_meses INT NOT NULL,
            plazos VARCHAR(80) NOT NULL,
            fecha_min DATE, fecha_max DATE, split_fecha DATE,
            n_train INT NOT NULL, n_test INT NOT NULL,
            features TEXT, seed INT
        )""",
        """CREATE TABLE IF NOT EXISTS model_eval (
            id BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
            run_id BIGINT UNSIGNED NOT NULL,
            modelo VARCHAR(60) NOT NULL,
            hiperparametros TEXT,
            accuracy DOUBLE, balanced_accuracy DOUBLE, f1_macro DOUBLE,
            f1_por_clase TEXT, matriz_confusion TEXT,
            n_train INT, n_test INT,
            artifact_path VARCHAR(255),
            INDEX idx_run (run_id)
        )""",
        """CREATE TABLE IF NOT EXISTS predicciones (
            id BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
            run_id BIGINT UNSIGNED NOT NULL,
            modelo VARCHAR(60) NOT NULL,
            afore_codigo VARCHAR(40) NOT NULL,
            siefore_slug VARCHAR(40) NOT NULL,
            plazo VARCHAR(20) NOT NULL,
            fecha_corte DATE NOT NULL,
            clase_predicha VARCHAR(20),
            prob_inferior DOUBLE, prob_intermedio DOUBLE,
            prob_superior DOUBLE,
            INDEX idx_run (run_id)
        )""",
        """CREATE TABLE IF NOT EXISTS model_monitor (
            id BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
            ts DATETIME NOT NULL,
            run_id BIGINT UNSIGNED NOT NULL,
            modelo VARCHAR(60) NOT NULL,
            fecha_corte DATE NOT NULL,
            n INT NOT NULL,
            aciertos INT NOT NULL,
            accuracy DOUBLE,
            f1_macro DOUBLE,
            UNIQUE KEY uq_mon (run_id, modelo, fecha_corte)
        )""",
    ]
    with conn.cursor() as cur:
        for stmt in ddl:
            cur.execute(stmt)
        try:
            cur.execute(
                "ALTER TABLE model_eval"
                " ADD COLUMN artifact_path VARCHAR(255)")
        except mysql.connector.Error:
            pass  # la columna ya existe (bases anteriores)
    conn.commit()


def monitorear_predicciones(conn, df):
    """Evalua las predicciones ya maduras contra la clase real —
    la misma columna `clase` de construir_dataset, por lo que la
    comparacion usa exactamente la misma regla de etiquetado que el
    entrenamiento. Una fila por cohorte (run_id, modelo, fecha_corte)
    en model_monitor; INSERT IGNORE evita re-evaluar."""
    reales = df[["afore_codigo", "siefore_slug", "plazo", "fecha",
                 "clase"]].dropna(subset=["clase"]).copy()
    reales["fecha"] = reales.fecha.dt.date
    preds = pd.read_sql(
        "SELECT run_id, modelo, afore_codigo, siefore_slug, plazo,"
        " fecha_corte, clase_predicha FROM predicciones", conn)
    if preds.empty:
        return
    m = preds.merge(
        reales, left_on=["afore_codigo", "siefore_slug", "plazo",
                         "fecha_corte"],
        right_on=["afore_codigo", "siefore_slug", "plazo", "fecha"])
    if m.empty:
        log.info("monitoreo: sin predicciones maduras aun")
        return
    cur = conn.cursor()
    insertadas = 0
    for (run_id, modelo, corte), g in m.groupby(
            ["run_id", "modelo", "fecha_corte"]):
        real = g.clase.astype(str)
        cur.execute(
            "INSERT IGNORE INTO model_monitor (ts, run_id, modelo,"
            " fecha_corte, n, aciertos, accuracy, f1_macro)"
            " VALUES (NOW(), %s, %s, %s, %s, %s, %s, %s)",
            (int(run_id), modelo, corte, len(g),
             int((real == g.clase_predicha).sum()),
             float(accuracy_score(real, g.clase_predicha)),
             float(f1_score(real, g.clase_predicha, labels=CLASES,
                            average="macro", zero_division=0))),
        )
        insertadas += cur.rowcount
    conn.commit()
    log.info("monitoreo: %d cohortes evaluadas (maduras: %d)",
             insertadas,
             m.groupby(["run_id", "modelo", "fecha_corte"]).ngroups)


def cargar_datos(conn):
    rend = pd.read_sql(
        "SELECT afore_codigo, siefore_slug, plazo, fecha, rendimiento_pct"
        " FROM rendimientos",
        conn, parse_dates=["fecha"],
    )
    rend = rend[rend.plazo.isin(PLAZOS)]
    com = pd.read_sql(
        "SELECT afore_codigo, fecha, comision_pct FROM comisiones",
        conn, parse_dates=["fecha"],
    )
    return rend, com


def _mes_idx(fecha):
    return fecha.dt.year * 12 + fecha.dt.month


def construir_dataset(rend, com):
    """Features en el corte t + objetivo: tercil relativo del promedio de
    los HORIZONTE cortes siguientes dentro de cada (siefore, plazo, fecha).
    """
    df = rend.sort_values(SERIE + ["fecha"]).copy()
    df["_m"] = _mes_idx(df.fecha)

    g = df.groupby(SERIE, sort=False)
    # Lags consecutivos (si falta un mes intermedio, queda NaN)
    r_lag1 = g.rendimiento_pct.shift(1).where(g._m.diff(1) == 1)
    r_lag2 = g.rendimiento_pct.shift(2).where(g._m.diff(2) == 2)
    df["rend_t"] = df.rendimiento_pct
    df["rend_t1"] = r_lag1
    df["delta_1m"] = df.rend_t - r_lag1
    df["mm3"] = pd.concat(
        [df.rend_t, r_lag1, r_lag2], axis=1).mean(axis=1, skipna=False)
    df["sin_historia"] = df.mm3.isna().astype(float)

    # Futuro: promedio de los HORIZONTE cortes siguientes consecutivos
    fut = []
    for k in range(1, HORIZONTE + 1):
        f_k = g.rendimiento_pct.shift(-k).where(g._m.diff(-k) == -k)
        fut.append(f_k)
    fut = pd.concat(fut, axis=1)
    df["_y_cont"] = fut.mean(axis=1, skipna=True).where(
        fut.notna().sum(axis=1) >= MIN_CORTES_FUTUROS
    )

    # Posición actual y futura relativas dentro de (siefore, plazo, fecha)
    grp = df.groupby(GRUPO + ["fecha"])
    df["rel_actual"] = df.rend_t - grp.rendimiento_pct.transform("mean")
    df["rank_actual"] = grp.rendimiento_pct.rank(pct=True)
    df["_y_rank"] = grp._y_cont.rank(pct=True)
    df["clase"] = pd.cut(
        df._y_rank, bins=[0, 1 / 3, 2 / 3, 1.0], labels=CLASES
    )

    df = df.merge(com, on=["afore_codigo", "fecha"], how="left")
    return df.drop(columns=["_m"])


NUM_FEATS = ["rend_t", "rend_t1", "delta_1m", "mm3", "rel_actual",
             "rank_actual", "comision_pct", "sin_historia"]


def matriz_features(df, medianas=None):
    """Matriz de features. Con medianas=None (llamada de train) calcula
    la mediana de cada feature numerica (fit) y la devuelve; con medianas
    dadas solo las aplica (transform en test/prospecto) — la imputacion
    nunca usa datos fuera del conjunto de entrenamiento."""
    X = pd.get_dummies(df[NUM_FEATS + GRUPO], columns=GRUPO, dtype=float)
    if medianas is None:
        medianas = X[NUM_FEATS].median()
    X[NUM_FEATS] = X[NUM_FEATS].fillna(medianas)
    return X, medianas


def empaquetar(modelo, medianas, columnas, meta):
    """Artefacto self-contained: todo lo necesario para transformar una
    observacion cruda (salida de construir_dataset) y obtener la misma
    prediccion en cualquier consumidor — batch, API o scripts."""
    return {
        "modelo": modelo,
        "medianas": medianas,
        "columnas": list(columnas),
        "meta": meta,
    }


def predecir(bundle, df):
    """Unico camino de inferencia: features con las medianas del
    bundle, alinear columnas, predict + predict_proba."""
    X, _ = matriz_features(df, bundle["medianas"])
    X = X.reindex(columns=bundle["columnas"], fill_value=0)
    return bundle["modelo"].predict(X), bundle["modelo"].predict_proba(X)


def modelos():
    return {
        "logreg_multinomial": (
            Pipeline([
                ("scaler", StandardScaler()),
                ("clf", LogisticRegression(max_iter=5000,
                                           random_state=SEED)),
            ]),
            {"solver": "lbfgs", "max_iter": 5000, "C": 1.0},
        ),
        "random_forest": (
            RandomForestClassifier(
                n_estimators=300, max_depth=6, min_samples_leaf=5,
                class_weight="balanced_subsample", random_state=SEED,
                n_jobs=-1,
            ),
            {"n_estimators": 300, "max_depth": 6, "min_samples_leaf": 5,
             "class_weight": "balanced_subsample"},
        ),
    }


def main():
    conn = conectar()
    try:
        esperar_datos(conn)
        crear_tablas(conn)
        rend, com = cargar_datos(conn)
        df = construir_dataset(rend, com)

        etiquetado = df.dropna(subset=["clase"]).copy()
        # Pronostico de los ultimos 3 cortes por serie: las cohortes
        # mas antiguas maduran antes y alimentan el monitoreo.
        prospecto = df[
            df.groupby(SERIE).fecha.rank(
                method="dense", ascending=False)
            <= 3
        ].copy()
        log.info(
            "dataset: %d muestras etiquetadas, %d prospecto (corte %s)",
            len(etiquetado), len(prospecto),
            prospecto.fecha.max().date() if len(prospecto) else "n/a",
        )

        fechas = np.sort(etiquetado.fecha.unique())
        corte = fechas[int(len(fechas) * FRACCION_TRAIN)]
        train = etiquetado[etiquetado.fecha <= corte]
        test = etiquetado[etiquetado.fecha > corte]
        X_tr, medianas = matriz_features(train)
        X_te, _ = matriz_features(test, medianas)
        X_te = X_te.reindex(columns=X_tr.columns, fill_value=0)
        y_tr = train.clase.astype(str)
        y_te = test.clase.astype(str)
        baseline = max(y_te.value_counts(normalize=True))
        log.info(
            "train=%d (hasta %s) test=%d (desde %s) baseline=%.3f",
            len(train), pd.Timestamp(corte).date(), len(test),
            pd.Timestamp(fechas[int(len(fechas) * FRACCION_TRAIN) + 1]).date(),
            baseline,
        )

        cur = conn.cursor()
        cur.execute(
            "INSERT INTO model_runs (ts, horizonte_meses, plazos,"
            " fecha_min, fecha_max, split_fecha, n_train, n_test,"
            " features, seed)"
            " VALUES (NOW(), %s, %s, %s, %s, %s, %s, %s, %s, %s)",
            (HORIZONTE, ",".join(PLAZOS), train.fecha.min(),
             test.fecha.max(), pd.Timestamp(corte).date(),
             len(train), len(test), json.dumps(list(X_tr.columns)), SEED),
        )
        run_id = cur.lastrowid
        conn.commit()

        os.makedirs(ARTIFACTS, exist_ok=True)
        for nombre, (modelo, hiper) in modelos().items():
            modelo.fit(X_tr, y_tr)
            ruta = f"{ARTIFACTS}/run_{run_id}_{nombre}.joblib"
            bundle = empaquetar(
                modelo, medianas, X_tr.columns,
                {"run_id": int(run_id), "modelo": nombre,
                 "plazos": PLAZOS, "horizonte": HORIZONTE,
                 "seed": SEED, "clases": CLASES})
            joblib.dump(bundle, ruta)
            pred = modelo.predict(X_te)
            f1_c = f1_score(y_te, pred, labels=CLASES,
                            average=None, zero_division=0)
            metricas = {
                "accuracy": accuracy_score(y_te, pred),
                "balanced": balanced_accuracy_score(y_te, pred),
                "f1_macro": f1_score(y_te, pred, average="macro"),
            }
            cur.execute(
                "INSERT INTO model_eval (run_id, modelo, hiperparametros,"
                " accuracy, balanced_accuracy, f1_macro, f1_por_clase,"
                " matriz_confusion, n_train, n_test, artifact_path)"
                " VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
                (run_id, nombre, json.dumps(hiper), metricas["accuracy"],
                 metricas["balanced"], metricas["f1_macro"],
                 json.dumps(dict(zip(CLASES, f1_c.tolist()))),
                 json.dumps(confusion_matrix(
                     y_te, pred, labels=CLASES).tolist()),
                 len(train), len(test), ruta),
            )
            log.info(
                "%-20s acc=%.3f bal_acc=%.3f f1_macro=%.3f",
                nombre, metricas["accuracy"], metricas["balanced"],
                metricas["f1_macro"],
            )

            if len(prospecto):
                clases_pro, probas = predecir(bundle, prospecto)
                orden = list(modelo.classes_)
                filas = [
                    (run_id, nombre, r.afore_codigo, r.siefore_slug,
                     r.plazo, r.fecha.date(),
                     str(clases_pro[i]),
                     float(probas[i][orden.index("inferior")]),
                     float(probas[i][orden.index("intermedio")]),
                     float(probas[i][orden.index("superior")]))
                    for i, r in enumerate(prospecto.itertuples())
                ]
                cur.executemany(
                    "INSERT INTO predicciones (run_id, modelo,"
                    " afore_codigo, siefore_slug, plazo, fecha_corte,"
                    " clase_predicha, prob_inferior, prob_intermedio,"
                    " prob_superior)"
                    " VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
                    filas,
                )
        conn.commit()
        log.info("run_id=%d guardado (model_runs/model_eval/predicciones)",
                 run_id)
        monitorear_predicciones(conn, df)
    finally:
        conn.close()


if __name__ == "__main__":
    main()
