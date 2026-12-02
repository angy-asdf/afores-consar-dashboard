import logging
import os
from datetime import datetime

import mysql.connector
import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
from dash import Dash, Input, Output, State, dash_table, dcc, html

app = Dash(__name__)
server = app.server
app.title = "AFOREs · Comisiones y rendimientos CONSAR"

PLAZO_REND = "12_meses"

PLAZO_LABELS = {
    "12_meses": "12 meses",
    "24_meses": "24 meses",
    "36_meses": "36 meses",
    "5_anios": "5 años",
}

ORDEN_SIEFORES = [
    "sb 1000", "sb 95-99", "sb 90-94", "sb 85-89", "sb 80-84",
    "sb 75-79", "sb 70-74", "sb 65-69", "sb 60-64",
]
SIEFORE_LABELS = {
    "sb 1000": "SB Inicial (nacidos 2000+)",
    "sb 95-99": "SB 95-99 (nacidos 1995-99)",
    "sb 90-94": "SB 90-94 (nacidos 1990-94)",
    "sb 85-89": "SB 85-89 (nacidos 1985-89)",
    "sb 80-84": "SB 80-84 (nacidos 1980-84)",
    "sb 75-79": "SB 75-79 (nacidos 1975-79)",
    "sb 70-74": "SB 70-74 (nacidos 1970-74)",
    "sb 65-69": "SB 65-69 (nacidos 1965-69)",
    "sb 60-64": "SB 60-64 (nacidos 1960-64)",
}

FILTRO = {"display": "inline-block", "marginRight": "24px",
          "verticalAlign": "top", "minWidth": "260px"}

app.layout = html.Div([
    html.H1("AFOREs: comisiones y rendimientos"),
    html.P("Fuente: CONSAR vía api.datosmexico.org · MySQL + ingesta automática"),
    dcc.Tabs([
        dcc.Tab(label="Comisiones", children=[
            html.Div([
                html.Div([
                    html.Label("AFOREs a comparar"),
                    dcc.Dropdown(id="f-afores", multi=True),
                ], style={"flex": "1"}),
                html.Div([
                    html.Label("Periodo"),
                    dcc.RangeSlider(
                        id="f-anios", min=2008, max=2026, step=1,
                        value=[2008, 2026], marks={},
                        tooltip={"placement": "bottom"},
                    ),
                ], style={"flex": "1", "paddingTop": "8px"}),
            ], style={"display": "flex", "gap": "32px", "margin": "16px 0"}),
            dcc.Graph(id="grafica-comisiones"),
        ]),
        dcc.Tab(label="Rendimientos por SIEFORE", children=[
            html.Div([
                html.Div([
                    html.Label("SIEFORE"),
                    dcc.Dropdown(id="f-siefore", clearable=False),
                ], style={**FILTRO, "minWidth": "300px"}),
                html.Div([
                    html.Label("Plazo del rendimiento"),
                    dcc.Dropdown(
                        id="f-plazo", clearable=False, value=PLAZO_REND,
                        options=[
                            {"label": v, "value": k}
                            for k, v in PLAZO_LABELS.items()
                        ]),
                ], style={**FILTRO, "minWidth": "150px"}),
                html.Div([
                    html.Label("AFOREs en la serie histórica"),
                    dcc.Dropdown(id="f-afores-rend", multi=True),
                ], style={**FILTRO, "minWidth": "380px"}),
            ], style={"margin": "16px 0"}),
            html.P(id="rend-fecha"),
            dcc.Graph(id="grafica-rend-rank"),
            dcc.Graph(id="grafica-rend-serie"),
        ]),
        dcc.Tab(label="Resumen", children=[
            html.H3("Comisión por AFORE", style={"marginTop": "24px"}),
            html.P(id="res-com-nota"),
            dash_table.DataTable(
                id="tabla-comisiones",
                columns=[
                    {"name": "AFORE", "id": "afore"},
                    {"name": "Comisión promedio histórica (%)",
                     "id": "promedio"},
                    {"name": "Última comisión (%)", "id": "ultima"},
                ],
                data=[],
                style_table={"maxWidth": "720px"},
                style_header={"fontWeight": "bold",
                              "backgroundColor": "#f0f0f0"},
                style_cell={"textAlign": "left", "padding": "6px",
                            "fontFamily": "Arial, sans-serif"},
                style_data_conditional=[
                    {"if": {"row_index": "odd"},
                     "backgroundColor": "#fafafa"}
                ],
            ),
            html.Div([
                html.Label("Prioridad para elegir la mejor AFORE"),
                dcc.RadioItems(
                    id="f-prioridad",
                    options=[
                        {"label": "Último rendimiento neto",
                         "value": "ultimo"},
                        {"label": "Promedio de 25 cortes mensuales (%)",
                         "value": "promedio"},
                    ],
                    value="ultimo",
                    inline=True,
                    inputStyle={"marginRight": "6px",
                                "marginLeft": "16px"},
                ),
            ], style={"marginTop": "40px"}),
            html.H3("Mejor AFORE por SIEFORE (plazo 12 meses)"),
            html.P(id="res-sief-nota"),
            dash_table.DataTable(
                id="tabla-siefores",
                columns=[
                    {"name": "SIEFORE", "id": "siefore"},
                    {"name": "Mejor AFORE", "id": "afore"},
                    {"name": "Último rendimiento neto (%)", "id": "ultimo"},
                    {"name": "Promedio de 25 cortes mensuales (%)",
                     "id": "promedio"},
                ],
                data=[],
                style_table={"maxWidth": "840px"},
                style_header={"fontWeight": "bold",
                              "backgroundColor": "#f0f0f0"},
                style_cell={"textAlign": "left", "padding": "6px",
                            "fontFamily": "Arial, sans-serif"},
                style_data_conditional=[
                    {"if": {"row_index": "odd"},
                     "backgroundColor": "#fafafa"}
                ],
            ),
        ]),
    ]),
    html.P(id="estado"),
    dcc.Interval(id="reloj", interval=60_000, n_intervals=0),
], style={"maxWidth": "1100px", "margin": "40px auto", "padding": "20px",
          "fontFamily": "Arial, sans-serif"})


def consultar_df(sql, params=None):
    conexion = mysql.connector.connect(
        host=os.environ["DB_HOST"],
        port=int(os.environ.get("DB_PORT", "3306")),
        user=os.environ["DB_USER"],
        password=os.environ["DB_PASSWORD"],
        database=os.environ["DB_NAME"],
        connection_timeout=5,
    )
    try:
        with conexion.cursor(dictionary=True) as cursor:
            cursor.execute(sql, params or ())
            return pd.DataFrame(cursor.fetchall())
    finally:
        conexion.close()


def figura_vacia(texto):
    fig = go.Figure()
    fig.add_annotation(text=texto, showarrow=False)
    fig.update_layout(template="plotly_white")
    return fig


def figura_error():
    return figura_vacia(
        "No se pudo consultar MySQL. Se reintentará automáticamente.")


@app.callback(
    Output("f-afores", "options"), Output("f-afores", "value"),
    Output("f-afores-rend", "options"), Output("f-afores-rend", "value"),
    Output("f-siefore", "options"), Output("f-siefore", "value"),
    Output("f-anios", "min"), Output("f-anios", "max"),
    Output("f-anios", "marks"),
    Output("estado", "children"),
    Input("reloj", "n_intervals"),
    State("f-afores", "value"), State("f-afores-rend", "value"),
    State("f-siefore", "value"),
)
def actualizar_catalogos(_, a_com, a_rend, sief):
    try:
        afores = consultar_df(
            "SELECT codigo, nombre_corto FROM afores"
            " WHERE activa = 1 ORDER BY id")
        siefores = consultar_df(
            "SELECT slug, nombre FROM siefores ORDER BY slug")
        rango = consultar_df(
            "SELECT MIN(YEAR(fecha)) mn, MAX(YEAR(fecha)) mx, COUNT(*) n"
            " FROM comisiones")
        rend = consultar_df(
            "SELECT COUNT(*) n, MAX(fecha) ult FROM rendimientos")
        ultimo = consultar_df(
            "SELECT ts FROM fetch_log ORDER BY id DESC LIMIT 1")
    except mysql.connector.Error:
        logging.exception("No se pudo consultar MySQL")
        return ([], a_com or [], [], a_rend or [], [], sief, 2008, 2030, {},
                "Conexión no disponible; revisa docker compose logs.")

    opts_a = [] if afores.empty else [
        {"label": r.nombre_corto, "value": r.codigo}
        for r in afores.itertuples()]
    if siefores.empty:
        opts_s = []
    else:
        orden = {slug: i for i, slug in enumerate(ORDEN_SIEFORES)}
        siefores = siefores.assign(
            _o=siefores.slug.map(lambda s: orden.get(s, len(orden)))
        ).sort_values("_o")
        opts_s = [{"label": SIEFORE_LABELS.get(r.slug, r.nombre),
                   "value": r.slug}
                  for r in siefores.itertuples()]
    codigos = set() if afores.empty else set(afores.codigo)
    slugs = set() if siefores.empty else set(siefores.slug)

    todos = [o["value"] for o in opts_a]
    val_com = todos if a_com is None else [c for c in a_com if c in codigos]
    val_rend = todos if a_rend is None else [c for c in a_rend if c in codigos]
    val_sief = sief if sief in slugs else (opts_s[0]["value"] if opts_s
                                         else None)

    if rango.empty or pd.isna(rango.mn.iloc[0]):
        mn, mx, n_com = 2008, 2026, 0
    else:
        mn, mx = int(rango.mn.iloc[0]), int(rango.mx.iloc[0])
        n_com = int(rango.n.iloc[0])
    marks = {y: str(y) for y in range(mn, mx + 1, 2)}

    n_rend = int(rend.n.iloc[0]) if not rend.empty else 0
    ult_rend = rend.ult.iloc[0] if not rend.empty else None
    ts = ultimo.ts.iloc[0] if not ultimo.empty else "pendiente"
    estado = (f"Última ingesta: {ts} · comisiones: {n_com} filas · "
              f"rendimientos: {n_rend} filas (hasta {ult_rend}) · "
              f"revisado {datetime.now():%H:%M:%S}")
    return (opts_a, val_com, opts_a, val_rend, opts_s, val_sief,
            mn, mx, marks, estado)


@app.callback(
    Output("grafica-comisiones", "figure"),
    Input("f-afores", "value"), Input("f-anios", "value"),
    Input("reloj", "n_intervals"),
)
def grafica_comisiones(afores, anios, _):
    try:
        df = consultar_df(
            "SELECT c.afore_codigo, a.nombre_corto, c.fecha, c.comision_pct"
            " FROM comisiones c JOIN afores a ON a.codigo = c.afore_codigo")
    except mysql.connector.Error:
        logging.exception("No se pudo consultar MySQL")
        return figura_error()
    if df.empty:
        return figura_vacia(
            "Aún no hay datos: la ingesta puede tardar unos minutos.")
    df["fecha"] = pd.to_datetime(df["fecha"])
    if afores:
        df = df[df.afore_codigo.isin(afores)]
    if anios:
        df = df[(df.fecha.dt.year >= anios[0])
                & (df.fecha.dt.year <= anios[1])]
    if df.empty:
        return figura_vacia("Sin datos para la selección actual.")
    fig = px.line(
        df.sort_values("fecha"), x="fecha", y="comision_pct",
        color="nombre_corto",
        title="Comisión anual sobre saldo administrado")
    fig.update_layout(template="plotly_white", xaxis_title="Fecha",
                      yaxis_title="% anual", legend_title_text="AFORE")
    return fig


@app.callback(
    Output("grafica-rend-rank", "figure"),
    Output("grafica-rend-serie", "figure"),
    Output("rend-fecha", "children"),
    Input("f-siefore", "value"), Input("f-plazo", "value"),
    Input("f-afores-rend", "value"), Input("reloj", "n_intervals"),
)
def graficas_rendimientos(siefore, plazo, afores, _):
    if not siefore:
        vacia = figura_vacia("Selecciona una SIEFORE.")
        return vacia, vacia, ""
    plazo_label = PLAZO_LABELS.get(plazo, plazo)
    try:
        df = consultar_df(
            "SELECT r.afore_codigo, a.nombre_corto, r.fecha,"
            " r.rendimiento_pct"
            " FROM rendimientos r JOIN afores a ON a.codigo = r.afore_codigo"
            " WHERE r.siefore_slug = %s AND r.plazo = %s",
            (siefore, plazo))
    except mysql.connector.Error:
        logging.exception("No se pudo consultar MySQL")
        err = figura_error()
        return err, err, "Conexión no disponible."
    if df.empty:
        vacia = figura_vacia(
            "Sin datos para esta combinación de SIEFORE y plazo.")
        return vacia, vacia, ""
    df["fecha"] = pd.to_datetime(df["fecha"])

    ultima = df.fecha.max()
    rank = df[df.fecha == ultima].sort_values("rendimiento_pct")
    bar = px.bar(
        rank, x="rendimiento_pct", y="nombre_corto", orientation="h",
        text="rendimiento_pct",
        title=f"Ranking de AFOREs — rendimiento neto a {plazo_label}"
              f" ({ultima:%Y-%m})",
        labels={"rendimiento_pct": "% anualizado",
                "nombre_corto": "AFORE"})
    bar.update_traces(texttemplate="%{text:.2f}", textposition="outside")
    bar.update_layout(template="plotly_white",
                      yaxis={"categoryorder": "total ascending"})

    if df.fecha.nunique() < 2:
        serie = figura_vacia(
            "Solo existe la fecha más reciente para este plazo.")
    else:
        dff = df[df.afore_codigo.isin(afores)] if afores else df
        serie = px.line(
            dff.sort_values("fecha"), x="fecha", y="rendimiento_pct",
            color="nombre_corto",
            title=f"Evolución del rendimiento neto a {plazo_label}")
        serie.update_layout(template="plotly_white", xaxis_title="Fecha",
                            yaxis_title="% anualizado",
                            legend_title_text="AFORE")
    nota = (f"Datos a {ultima:%Y-%m} · {len(rank)} AFOREs · "
            f"mejor: {rank.iloc[-1].nombre_corto}"
            f" ({rank.iloc[-1].rendimiento_pct:.2f}%)")
    return bar, serie, nota


@app.callback(
    Output("tabla-comisiones", "data"), Output("res-com-nota", "children"),
    Output("tabla-siefores", "data"), Output("res-sief-nota", "children"),
    Input("f-prioridad", "value"),
    Input("reloj", "n_intervals"),
)
def tabla_resumen(prioridad, _):
    try:
        com = consultar_df(
            "SELECT a.nombre_corto, c.fecha, c.comision_pct"
            " FROM comisiones c JOIN afores a ON a.codigo = c.afore_codigo")
        rend = consultar_df(
            "SELECT r.siefore_slug, a.nombre_corto, r.fecha,"
            " r.rendimiento_pct"
            " FROM rendimientos r JOIN afores a ON a.codigo = r.afore_codigo"
            " WHERE r.plazo = %s", (PLAZO_REND,))
    except mysql.connector.Error:
        logging.exception("No se pudo consultar MySQL")
        err = "Conexión no disponible; revisa docker compose logs."
        return [], err, [], err

    filas_com = []
    nota_com = "Aún no hay datos de comisiones."
    if not com.empty:
        com["fecha"] = pd.to_datetime(com["fecha"])
        ultima_fecha = com.fecha.max()
        prom = com.groupby("nombre_corto")["comision_pct"].mean()
        idx = com.groupby("nombre_corto")["fecha"].idxmax()
        ult = com.loc[idx].set_index("nombre_corto")["comision_pct"]
        res = (pd.DataFrame({"promedio": prom, "ultima": ult})
               .sort_values("ultima"))
        filas_com = [
            {"afore": n, "promedio": f"{r.promedio:.4f}",
             "ultima": f"{r.ultima:.4f}"}
            for n, r in res.iterrows()
        ]
        nota_com = (f"Datos a {ultima_fecha:%Y-%m} · promedio sobre toda"
                    f" la serie · ordenado por menor comisión actual.")

    filas_s = []
    nota_s = "Aún no hay datos de rendimientos."
    if not rend.empty:
        rend["fecha"] = pd.to_datetime(rend["fecha"])
        ultima_fecha = rend.fecha.max()
        grupos = ["siefore_slug", "nombre_corto"]
        tabla = (rend.groupby(grupos)["rendimiento_pct"]
                 .mean().rename("promedio").reset_index())
        idx = rend.groupby(grupos)["fecha"].idxmax()
        ult = (rend.loc[idx, grupos + ["rendimiento_pct"]]
               .rename(columns={"rendimiento_pct": "ultimo"}))
        tabla = tabla.merge(ult, on=grupos)
        criterio = prioridad if prioridad in ("ultimo", "promedio") \
            else "ultimo"
        otro = "promedio" if criterio == "ultimo" else "ultimo"
        tabla = tabla.sort_values(["siefore_slug", criterio, otro],
                                  ascending=[True, False, False])
        ganadoras = tabla.groupby("siefore_slug", as_index=False).first()
        orden = {s: i for i, s in enumerate(ORDEN_SIEFORES)}
        ganadoras = ganadoras.sort_values(
            "siefore_slug",
            key=lambda c: c.map(lambda s: orden.get(s, len(orden))))
        filas_s = [
            {"siefore": SIEFORE_LABELS.get(r.siefore_slug, r.siefore_slug),
             "afore": r.nombre_corto,
             "ultimo": f"{r.ultimo:.2f}", "promedio": f"{r.promedio:.2f}"}
            for r in ganadoras.itertuples()
        ]
        desc = {"ultimo": "último rendimiento neto",
                "promedio": "promedio de últimos meses"}
        nota_s = (f"Datos a {ultima_fecha:%Y-%m} · ganadora por mayor"
                  f" {desc[criterio]} (desempate: mayor {desc[otro]}).")
    return filas_com, nota_com, filas_s, nota_s


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=8050, debug=False)
