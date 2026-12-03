"""Consumidor externo del artefacto: carga solo el .joblib del ultimo
run + datos de MySQL y verifica que reproduce las predicciones que el
batch persistio en `predicciones`.

Corre DENTRO del contenedor model:
    docker compose -f docker-compose.test.yml -p afores-test run --rm \
        --no-deps -v ./tests:/tests:ro --entrypoint python \
        model /tests/integration/repro_check.py
"""

import glob
import sys

import joblib

sys.path.insert(0, "/app")
import train as tr


def main():
    conn = tr.conectar()
    try:
        cur = conn.cursor()
        cur.execute("SELECT MAX(run_id) FROM model_runs")
        run_id = cur.fetchone()[0]

        rend, com = tr.cargar_datos(conn)
        df = tr.construir_dataset(rend, com)
        prospecto = df[df.clase.isna()].copy()
        prospecto = prospecto[
            prospecto.groupby(tr.SERIE).fecha.transform("max")
            == prospecto.fecha
        ]

        verificados = 0
        for ruta in sorted(
                glob.glob(f"/app/artifacts/run_{run_id}_*.joblib")):
            bundle = joblib.load(ruta)
            nombre = bundle["meta"]["modelo"]
            clases, probas = tr.predecir(bundle, prospecto)
            orden = list(bundle["modelo"].classes_)

            cur.execute(
                "SELECT afore_codigo, siefore_slug, plazo,"
                " clase_predicha, prob_inferior, prob_intermedio,"
                " prob_superior FROM predicciones"
                " WHERE run_id = %s AND modelo = %s",
                (run_id, nombre),
            )
            guardadas = {
                (a, s, p): (c, pi, pm, ps)
                for a, s, p, c, pi, pm, ps in cur.fetchall()
            }
            assert len(guardadas) == len(prospecto), (
                nombre, len(guardadas), len(prospecto))

            for i, r in enumerate(prospecto.itertuples()):
                c_db, pi, pm, ps = guardadas[
                    (r.afore_codigo, r.siefore_slug, r.plazo)]
                assert str(clases[i]) == c_db, (nombre, r.afore_codigo)
                for prob, esperado in (
                        (probas[i][orden.index("inferior")], pi),
                        (probas[i][orden.index("intermedio")], pm),
                        (probas[i][orden.index("superior")], ps)):
                    assert abs(prob - esperado) < 1e-9, (
                        nombre, r.afore_codigo, prob, esperado)
            verificados += 1
            print(f"{nombre}: {len(prospecto)} predicciones"
                  f" reproducidas OK")
        assert verificados == 2, verificados
    finally:
        conn.close()
    print("REPRODUCIBILIDAD OK: consumidor del artefacto == batch")


if __name__ == "__main__":
    main()
