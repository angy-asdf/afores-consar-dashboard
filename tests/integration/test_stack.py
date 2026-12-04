"""Tests de integracion y smoke contra el stack afores-test
(docker-compose.test.yml con mock-api; la API real no se toca).

Requisito previo:
    docker compose -f docker-compose.test.yml -p afores-test up -d --build
    # esperar a que `model` termine (exit 0) y `dash` responda
"""

import json
import os
import subprocess

import mysql.connector
import pytest
import requests

DB = {
    "host": "127.0.0.1",
    "port": int(os.environ.get("TEST_DB_PORT", "13306")),
    "user": "dash_user",
    "password": os.environ.get("TEST_DB_PASSWORD", "test_dash_pw"),
    "database": "afores",
}
DASH_URL = os.environ.get("TEST_DASH_URL", "http://127.0.0.1:18051")
COMPOSE = [
    "docker", "compose", "-f", "docker-compose.test.yml",
    "-p", "afores-test",
]


@pytest.fixture(scope="module")
def db():
    conn = mysql.connector.connect(**DB, connection_timeout=10)
    yield conn
    conn.close()


def _query(db, sql):
    cur = db.cursor()
    cur.execute(sql)
    rows = cur.fetchall()
    cur.close()
    return rows


def _estados():
    out = subprocess.run(
        COMPOSE + ["ps", "-a", "--format", "json"],
        capture_output=True, text=True, check=True,
    ).stdout
    return {
        s["Service"]: s for s in map(json.loads, out.splitlines()) if s
    }


# ---------- smoke ----------

def test_mysql_acepta_conexiones():
    conn = mysql.connector.connect(**DB, connection_timeout=10)
    cur = conn.cursor()
    cur.execute("SELECT 1")
    assert cur.fetchone()[0] == 1
    conn.close()


def test_todos_los_contenedores_arrancan():
    estados = _estados()
    for svc in ("mysql", "mock-api", "ingest", "dash"):
        assert estados[svc]["State"] == "running", (
            f"{svc}: {estados[svc]}"
        )
    assert estados["model"]["State"] == "exited"


def test_model_completa_su_ejecucion_batch():
    code = subprocess.run(
        ["docker", "inspect", "afores-test-model-1",
         "--format", "{{.State.ExitCode}}"],
        capture_output=True, text=True, check=True,
    ).stdout.strip()
    assert code == "0"


def test_dashboard_responde():
    r = requests.get(DASH_URL, timeout=10)
    assert r.status_code == 200


# ---------- ingesta (via mock-api) ----------

def test_ingesta_pobla_catalogos_y_series(db):
    assert _query(db, "SELECT COUNT(*) FROM afores")[0][0] == 6
    assert _query(db, "SELECT COUNT(*) FROM siefores")[0][0] == 2
    assert _query(db, "SELECT COUNT(*) FROM comisiones")[0][0] > 0
    assert _query(db, "SELECT COUNT(*) FROM rendimientos")[0][0] > 0


def test_ingesta_filtra_siefores_no_validas(db):
    n = _query(
        db,
        "SELECT COUNT(*) FROM rendimientos"
        " WHERE siefore_slug = 'sb pension'",
    )[0][0]
    assert n == 0


def test_calidad_registro_checks_sin_fails(db):
    checks, fails = _query(
        db,
        "SELECT COUNT(*), SUM(estado='fail') FROM data_quality",
    )[0]
    assert checks > 0 and fails == 0
    log = _query(
        db,
        "SELECT filas FROM fetch_log WHERE componente='calidad'"
        " ORDER BY id DESC LIMIT 1",
    )
    assert log and log[0][0] == checks


# ---------- modelo ----------

def test_model_eval_metricas_sobre_baseline(db):
    rows = _query(
        db,
        "SELECT modelo, accuracy, artifact_path FROM model_eval"
        " WHERE run_id = (SELECT MAX(run_id) FROM model_runs)",
    )
    assert {r[0] for r in rows} == {
        "logreg_multinomial", "random_forest"
    }
    for _, acc, ruta in rows:
        assert acc > 0.5
        assert ruta and ruta.endswith(".joblib")


def test_predicciones_validas(db):
    rows = _query(
        db,
        "SELECT clase_predicha, prob_inferior, prob_intermedio,"
        " prob_superior FROM predicciones"
        " WHERE run_id = (SELECT MAX(run_id) FROM model_runs)",
    )
    assert len(rows) > 0
    for clase, pi, pm, ps in rows:
        assert clase in ("inferior", "intermedio", "superior")
        for p in (pi, pm, ps):
            assert 0.0 <= p <= 1.0
        assert abs(pi + pm + ps - 1.0) < 1e-3


def test_monitor_evalua_cohortes_maduras(db):
    """El monitoreo evalua las cohortes de predicciones cuya clase
    real ya es computable (misma regla de etiquetado)."""
    rows = _query(
        db,
        "SELECT n, aciertos, accuracy, f1_macro FROM model_monitor"
        " WHERE run_id = (SELECT MAX(run_id) FROM model_runs)",
    )
    assert len(rows) >= 2  # al menos una cohorte por modelo
    for n, aciertos, acc, f1 in rows:
        assert n > 0 and 0 <= aciertos <= n
        assert 0.0 <= acc <= 1.0 and 0.0 <= f1 <= 1.0


def test_artefactos_existen_en_volumen():
    out = subprocess.run(
        COMPOSE + [
            "run", "--rm", "--no-deps",
            "--entrypoint", "ls", "model", "/app/artifacts",
        ],
        capture_output=True, text=True, check=True,
    ).stdout
    assert "run_" in out and ".joblib" in out


def test_consumidor_reproduce_predicciones_batch():
    """Un consumidor que solo carga el .joblib debe reproducir las
    predicciones persistidas por el batch (mismo resultado, mismo
    camino)."""
    out = subprocess.run(
        COMPOSE + [
            "run", "--rm", "--no-deps",
            "-v", "./tests:/tests:ro",
            "--entrypoint", "python",
            "model", "/tests/integration/repro_check.py",
        ],
        capture_output=True, text=True,
    )
    assert out.returncode == 0, out.stdout + out.stderr
    assert "REPRODUCIBILIDAD OK" in out.stdout
