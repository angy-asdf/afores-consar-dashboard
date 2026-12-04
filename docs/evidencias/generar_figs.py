"""Regenera las capturas PNG de docs/evidencias/.

Las imagenes son las mismas figuras que ve el usuario en el dashboard:
se invocan los callbacks de dash/app.py directamente (con los mismos
defaults del catalogo) y se exportan con fig.write_image (kaleido).

Corre DENTRO del contenedor dash (ahi estan app.py, plotly y las
credenciales de MySQL):

    docker compose run --rm -v ./docs:/docs dash bash -c \\
      "pip install -q 'kaleido>=1' \\
       && python -c 'import kaleido; kaleido.get_chrome_sync()' \\
       && python /docs/evidencias/generar_figs.py"

En Windows (Git Bash) anteponer MSYS_NO_PATHCONV=1 al comando.
"""
import os
import sys

sys.path.insert(0, "/app")  # app.py del servicio dash
import app

OUT = "/docs/evidencias"
os.makedirs(OUT, exist_ok=True)


def guardar(fig, nombre, w=1000, h=520):
    ruta = f"{OUT}/{nombre}"
    fig.write_image(ruta, width=w, height=h, scale=2)
    print("->", ruta)


def main():
    # defaults = lo que veria el usuario al abrir la app
    (_, _, _, _, _, sief, ymin, ymax, _, estado) = (
        app.actualizar_catalogos(0, None, None, None))
    (_, run, _, sief_m) = app.actualizar_modelo_catalogos(0, None, None)
    print("catalogos:", estado)
    print("run:", run, "| siefore modelo:", sief_m, "| siefore:", sief)

    # pestana Modelo
    met, conf, _, nota = app.actualizar_modelo(
        run, "random_forest", sief_m, 0)
    print("modelo:", nota)
    guardar(met, "dash-modelo-metricas.png")
    guardar(conf, "dash-modelo-confusion.png", w=760, h=560)

    # pestana Monitoreo (un facet por run -> alto dinamico)
    fig, filas_m, nota_m = app.actualizar_monitor(0)
    print("monitor:", nota_m)
    n_runs = max(1, len({f["run_id"] for f in filas_m}))
    guardar(fig, "dash-monitoreo-f1.png", h=max(420, 280 * n_runs))

    # contexto del dashboard (otras pestanas)
    guardar(app.grafica_comisiones(None, [ymin, ymax], 0),
            "dash-comisiones.png")
    rank, serie, _ = app.graficas_rendimientos(sief, "12_meses", None, 0)
    guardar(rank, "dash-rend-rank.png")
    guardar(serie, "dash-rend-serie.png")


if __name__ == "__main__":
    main()
