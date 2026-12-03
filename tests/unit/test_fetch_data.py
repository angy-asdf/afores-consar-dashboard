"""Tests unitarios de ingest/fetch_data.py — sin DB ni red real."""

import sys
from datetime import date
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "ingest"))
import fetch_data as fd


class Resp:
    """Respuesta HTTP falsa para mockear requests.get."""

    def __init__(self, status, payload=None, text=""):
        self.status_code = status
        self._payload = payload
        self.text = text

    def json(self):
        return self._payload


def test_restar_meses_basico():
    assert fd.restar_meses(date(2025, 6, 1), 1) == date(2025, 5, 1)
    assert fd.restar_meses(date(2025, 6, 1), 6) == date(2024, 12, 1)


def test_restar_meses_cruce_de_anio():
    assert fd.restar_meses(date(2025, 1, 1), 1) == date(2024, 12, 1)
    assert fd.restar_meses(date(2025, 3, 1), 24) == date(2023, 3, 1)


def test_api_get_devuelve_json(monkeypatch):
    monkeypatch.setattr(
        fd.requests, "get", lambda *a, **k: Resp(200, {"afores": []})
    )
    assert fd.api_get("/api/v1/consar/afores") == {"afores": []}


def test_api_get_reintenta_y_lanza_error(monkeypatch):
    monkeypatch.setattr(fd.time, "sleep", lambda *_: None)
    llamadas = {"n": 0}

    def fake_get(*a, **k):
        llamadas["n"] += 1
        return Resp(500, text="boom")

    monkeypatch.setattr(fd.requests, "get", fake_get)
    with pytest.raises(RuntimeError):
        fd.api_get("/x")
    assert llamadas["n"] == 3


def test_snapshot_ok(monkeypatch):
    payload = {"fecha": "2025-06-01", "plazo": "12_meses", "filas": []}
    monkeypatch.setattr(
        fd.requests, "get", lambda *a, **k: Resp(200, payload)
    )
    assert fd.snapshot("12_meses", "2025-06") == payload


def test_snapshot_sin_datos_devuelve_none(monkeypatch):
    monkeypatch.setattr(
        fd.requests, "get",
        lambda *a, **k: Resp(404, text="sin datos para ese corte"),
    )
    assert fd.snapshot("12_meses", "2020-01") is None


class CursorFalso:
    """Captura los INSERTs sin tocar MySQL."""

    def __init__(self):
        self.siefores = []
        self.rendimientos = None

    def execute(self, sql, params=None):
        if sql.startswith("INSERT INTO siefores"):
            self.siefores.append(params)

    def executemany(self, sql, params):
        self.rendimientos = list(params)


def test_guardar_snapshot_filtra_siefores_no_validas():
    cur = CursorFalso()
    data = {
        "fecha": "2025-06-01",
        "plazo": "12_meses",
        "filas": [
            {
                "afore_codigo": "a1",
                "siefore_slug": "sb 85-89",
                "siefore_nombre": "SB 85-89",
                "siefore_categoria": "Generacional",
                "rendimiento_pct": 10.0,
            },
            {
                "afore_codigo": "a1",
                "siefore_slug": "sb pension",
                "siefore_nombre": "Pension",
                "siefore_categoria": "No generacional",
                "rendimiento_pct": 1.0,
            },
        ],
    }
    assert fd.guardar_snapshot(cur, data) == 1
    assert cur.siefores == [("sb 85-89", "SB 85-89", "Generacional")]
    assert cur.rendimientos == [
        ("a1", "sb 85-89", "12_meses", "2025-06-01", 10.0)
    ]
