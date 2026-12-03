"""Tests unitarios de model/train.py — dataset y matriz de features."""

import sys
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "model"))
import train as tr


def _datos(meses=8, quitar_fecha=None):
    """Series sinteticas: 3 AFOREs x 2 SIEFOREs, ranking c > b > a."""
    fechas = pd.date_range("2025-01-01", periods=meses, freq="MS")
    filas = [
        {
            "afore_codigo": a,
            "siefore_slug": s,
            "plazo": "12_meses",
            "fecha": f,
            "rendimiento_pct": base + 0.1 * i,
        }
        for s in ("sb 85-89", "sb 80-84")
        for a, base in (("a", 10.0), ("b", 12.0), ("c", 14.0))
        for i, f in enumerate(fechas)
        if f != quitar_fecha or a != "a"
    ]
    pct = {"a": 0.6, "b": 0.7, "c": 0.8}
    com = pd.DataFrame(
        [
            {"afore_codigo": a, "fecha": f, "comision_pct": pct[a]}
            for a in ("a", "b", "c")
            for f in fechas
        ]
    )
    return tr.construir_dataset(pd.DataFrame(filas), com)


def test_terciles_reflejan_ranking_persistente():
    df = _datos()
    etiquetado = df.dropna(subset=["clase"])
    assert (etiquetado[etiquetado.afore_codigo == "a"].clase
            == "inferior").all()
    assert (etiquetado[etiquetado.afore_codigo == "b"].clase
            == "intermedio").all()
    assert (etiquetado[etiquetado.afore_codigo == "c"].clase
            == "superior").all()


def test_lag_solo_con_mes_consecutivo():
    df = _datos()
    a = df[(df.afore_codigo == "a") & (df.siefore_slug == "sb 85-89")
           ].sort_values("fecha")
    # Primer corte: sin historia
    assert pd.isna(a.rend_t1.iloc[0]) and a.sin_historia.iloc[0] == 1
    # Segundo corte: lag real = valor del primero (10.0)
    assert a.rend_t1.iloc[1] == 10.0


def test_lag_nan_cuando_falta_mes_intermedio():
    df = _datos(quitar_fecha=pd.Timestamp("2025-03-01"))
    a = df[(df.afore_codigo == "a") & (df.siefore_slug == "sb 85-89")
           ].sort_values("fecha")
    # En 2025-04 el mes previo (2025-03) no existe -> lag en NaN
    fila_abr = a[a.fecha == "2025-04-01"].iloc[0]
    assert pd.isna(fila_abr.rend_t1) and fila_abr.sin_historia == 1


def test_objetivo_requiere_dos_cortes_futuros():
    df = _datos(meses=8)
    a = df[(df.afore_codigo == "a") & (df.siefore_slug == "sb 85-89")
           ].sort_values("fecha")
    # Los ultimos 2 cortes no alcanzan 2 futuros -> sin clase
    assert a.clase.iloc[-2:].isna().all()
    # El resto si esta etiquetado
    assert a.clase.iloc[:-2].notna().all()


def test_matriz_features_fit_solo_en_train():
    df = _datos()
    etiquetado = df.dropna(subset=["clase"]).copy()
    fechas = sorted(etiquetado.fecha.unique())
    train = etiquetado[etiquetado.fecha <= fechas[3]]
    test = etiquetado[etiquetado.fecha > fechas[3]]

    X_tr, medianas = tr.matriz_features(train)
    X_te, _ = tr.matriz_features(test, medianas)

    # Sin NaN tras la imputacion y con las dummies del grupo
    assert X_tr.isna().sum().sum() == 0
    assert X_te.isna().sum().sum() == 0
    assert "sin_historia" in X_tr.columns
    assert any(c.startswith("siefore_slug_") for c in X_tr.columns)
    # La mediana devuelta es la del train sin rellenar (fit correcto)
    X_cruda = pd.get_dummies(train[tr.NUM_FEATS + tr.GRUPO],
                           columns=tr.GRUPO, dtype=float)
    pd.testing.assert_series_equal(medianas, X_cruda[tr.NUM_FEATS].median())


def test_bundle_reproduce_predicciones(tmp_path):
    """Roundtrip del artefacto: dump -> load -> predecir produce las
    mismas clases y probabilidades (contrato batch == consumidor)."""
    from sklearn.ensemble import RandomForestClassifier

    df = _datos()
    etiquetado = df.dropna(subset=["clase"]).copy()
    prospecto = df[df.clase.isna()].copy()
    fechas = sorted(etiquetado.fecha.unique())
    train = etiquetado[etiquetado.fecha <= fechas[3]]
    X_tr, medianas = tr.matriz_features(train)

    modelo = RandomForestClassifier(n_estimators=10, random_state=0)
    modelo.fit(X_tr, train.clase.astype(str))
    bundle = tr.empaquetar(
        modelo, medianas, X_tr.columns, {"modelo": "rf_test"})

    ruta = tmp_path / "bundle.joblib"
    joblib.dump(bundle, ruta)
    recargado = joblib.load(ruta)

    assert set(recargado) == {"modelo", "medianas", "columnas", "meta"}
    c1, p1 = tr.predecir(bundle, prospecto)
    c2, p2 = tr.predecir(recargado, prospecto)
    assert list(c1) == list(c2)
    np.testing.assert_allclose(p1, p2)
