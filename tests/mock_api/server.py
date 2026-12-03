"""API CONSAR simulada para el stack de prueba (docker-compose.test.yml).

Sirve los mismos 3 endpoints que consume fetch_data.py, con datos
sinteticos deterministas: 6 AFOREs x 2 SIEFOREs x una ventana de
VENTANA_MESES meses consecutivos terminando LAG_MESES atras del mes actual.
El ranking entre AFOREs es persistente por diseno (afore_1 > ... > afore_6)
para que el modelo obtenga accuracy alta y estable en las pruebas.
"""

import json
import os
from datetime import date
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

PORT = int(os.environ.get("MOCK_PORT", "8000"))
LAG_MESES = int(os.environ.get("MOCK_LAG_MESES", "4"))
VENTANA_MESES = int(os.environ.get("MOCK_VENTANA_MESES", "12"))

AFORES = [
    {
        "id": i + 1,
        "codigo": f"test_afore_{i + 1}",
        "nombre_corto": f"Test Afore {i + 1}",
        "tipo_pension": None,
        "activa": True,
    }
    for i in range(6)
]

SIEFORES = [
    ("sb 85-89", "SIEFORE Basica 85-89", "Generacional"),
    ("sb 80-84", "SIEFORE Basica 80-84", "Generacional"),
]
# Fuera de SIEFORES_OK: el ingestor la filtra en guardar_snapshot.
SIEF_EXTRA = ("sb pension", "SIEFORE Inicial de Pension", "No generacional")
PLAZOS = ["12_meses", "24_meses", "36_meses", "5_anios"]

_hoy = date.today().replace(day=1)
_hoy_idx = _hoy.year * 12 + (_hoy.month - 1)
_ultimo = _hoy_idx - LAG_MESES
MESES = list(range(_ultimo - VENTANA_MESES + 1, _ultimo + 1))


def _iso(m_idx):
    return f"{m_idx // 12}-{m_idx % 12 + 1:02d}-01"


def _rendimiento(a_i, s_i, p_i, m_idx):
    # Brecha de 1.5 entre AFOREs > ruido maximo (0.5) -> ranking estable.
    ruido = 0.25 * ((m_idx + 3 * a_i + s_i) % 5 - 2)
    return round(12.0 - 1.5 * a_i + 0.6 * s_i + 0.1 * p_i + ruido, 2)


class Handler(BaseHTTPRequestHandler):
    def _send(self, code, payload):
        body = json.dumps(payload).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _sin_datos(self):
        body = "sin datos para ese corte".encode()
        self.send_response(404)
        self.send_header("Content-Type", "text/plain; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        url = urlparse(self.path)
        q = parse_qs(url.query)

        if url.path == "/health":
            return self._send(200, {"ok": True})

        if url.path == "/api/v1/consar/afores":
            return self._send(200, {"afores": AFORES})

        if url.path == "/api/v1/consar/comisiones/serie":
            cod = q.get("afore_codigo", [""])[0]
            a_i = next(
                (a["id"] - 1 for a in AFORES if a["codigo"] == cod), None
            )
            if a_i is None:
                return self._send(
                    200, {"serie": [], "n_puntos": 0, "rango": None}
                )
            serie = [
                {"fecha": _iso(m), "comision_pct": round(0.50 + 0.06 * a_i, 2)}
                for m in MESES
            ]
            return self._send(
                200,
                {
                    "serie": serie,
                    "n_puntos": len(serie),
                    "rango": {
                        "desde": serie[0]["fecha"],
                        "hasta": serie[-1]["fecha"],
                    },
                },
            )

        if url.path == "/api/v1/consar/rendimientos/snapshot":
            try:
                y, mo = map(int, q["fecha"][0].split("-"))
                m_idx = y * 12 + (mo - 1)
                plazo = q["plazo"][0]
            except (KeyError, ValueError):
                return self._send(400, {"error": "parametros invalidos"})
            if m_idx not in MESES or plazo not in PLAZOS:
                return self._sin_datos()
            p_i = PLAZOS.index(plazo)
            filas = [
                {
                    "afore_codigo": a["codigo"],
                    "siefore_slug": s[0],
                    "siefore_nombre": s[1],
                    "siefore_categoria": s[2],
                    "rendimiento_pct": _rendimiento(
                        a["id"] - 1, s_i, p_i, m_idx
                    ),
                }
                for a in AFORES
                for s_i, s in enumerate(SIEFORES + [SIEF_EXTRA])
            ]
            return self._send(
                200, {"fecha": _iso(m_idx), "plazo": plazo, "filas": filas}
            )

        self._send(404, {"error": "no encontrado"})

    def log_message(self, *args):
        pass


if __name__ == "__main__":
    print(
        f"mock-api CONSAR en :{PORT} | ventana "
        f"{_iso(MESES[0])} a {_iso(MESES[-1])}"
    )
    ThreadingHTTPServer(("0.0.0.0", PORT), Handler).serve_forever()
