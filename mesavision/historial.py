"""Historial en SQLite: cada visita a una mesa y todos los eventos, para el panel web.

Tablas:
    visitas(id, mesa, nombre_mesa, inicio, fin, duracion_s, clientes, primera_atencion_s, llamados)
    eventos(id, fecha_hora, mesa, evento, detalle, valor_s)
"""
import sqlite3
import threading
from datetime import datetime, timedelta

ESQUEMA = """
CREATE TABLE IF NOT EXISTS visitas (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    mesa INTEGER NOT NULL,
    nombre_mesa TEXT,
    inicio TEXT NOT NULL,
    fin TEXT NOT NULL,
    duracion_s REAL NOT NULL,
    clientes INTEGER NOT NULL,
    primera_atencion_s REAL,
    llamados INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS eventos (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    fecha_hora TEXT NOT NULL,
    mesa INTEGER,
    evento TEXT NOT NULL,
    detalle TEXT,
    valor_s REAL
);
CREATE INDEX IF NOT EXISTS idx_visitas_fin ON visitas(fin);
"""


class Historial:
    def __init__(self, ruta: str, nombres: dict[int, str] | None = None):
        self.ruta = ruta
        self.nombres = nombres or {}
        self._lock = threading.Lock()
        # El motor escribe desde un hilo y el servidor web lee desde otro
        self._con = sqlite3.connect(ruta, check_same_thread=False)
        self._con.row_factory = sqlite3.Row
        self._con.executescript(ESQUEMA)

    def guardar(self, eventos: list[dict]):
        if not eventos:
            return
        ahora = datetime.now()
        with self._lock:
            for e in eventos:
                self._con.execute(
                    "INSERT INTO eventos (fecha_hora, mesa, evento, detalle, valor_s) VALUES (?,?,?,?,?)",
                    (ahora.isoformat(timespec="seconds"), e.get("mesa"), e["evento"], e.get("detalle"),
                     e.get("valor_s")))
                v = e.get("visita")
                if v:
                    inicio = ahora - timedelta(seconds=v["duracion_s"])
                    self._con.execute(
                        "INSERT INTO visitas (mesa, nombre_mesa, inicio, fin, duracion_s, clientes, "
                        "primera_atencion_s, llamados) VALUES (?,?,?,?,?,?,?,?)",
                        (e["mesa"], self.nombres.get(e["mesa"], f"Mesa {e['mesa']}"),
                         inicio.isoformat(timespec="seconds"), ahora.isoformat(timespec="seconds"),
                         v["duracion_s"], v["clientes"], v["primera_atencion_s"], v["llamados"]))
            self._con.commit()

    # ------------------------------------------------------------------ consultas para el panel
    def _filas(self, sql: str, args=()) -> list[dict]:
        with self._lock:
            return [dict(r) for r in self._con.execute(sql, args).fetchall()]

    def ultimas_visitas(self, limite: int = 50) -> list[dict]:
        return self._filas("SELECT * FROM visitas ORDER BY id DESC LIMIT ?", (limite,))

    def ultimos_eventos(self, limite: int = 30) -> list[dict]:
        return self._filas("SELECT * FROM eventos ORDER BY id DESC LIMIT ?", (limite,))

    def resumen(self, desde: str | None = None) -> dict:
        """Totales desde una fecha (por defecto, hoy)."""
        desde = desde or datetime.now().strftime("%Y-%m-%d")
        tot = self._filas(
            "SELECT COUNT(*) AS visitas, COALESCE(SUM(clientes),0) AS clientes, "
            "AVG(duracion_s) AS duracion_prom_s, AVG(primera_atencion_s) AS espera_prom_s, "
            "COALESCE(SUM(llamados),0) AS llamados FROM visitas WHERE fin >= ?", (desde,))[0]
        por_mesa = self._filas(
            "SELECT mesa, nombre_mesa, COUNT(*) AS visitas, COALESCE(SUM(clientes),0) AS clientes, "
            "AVG(duracion_s) AS duracion_prom_s FROM visitas WHERE fin >= ? "
            "GROUP BY mesa ORDER BY mesa", (desde,))
        por_hora = self._filas(
            "SELECT substr(fin, 12, 2) AS hora, COUNT(*) AS visitas, COALESCE(SUM(clientes),0) AS clientes "
            "FROM visitas WHERE fin >= ? GROUP BY hora ORDER BY hora", (desde,))
        return {"desde": desde, "totales": tot, "por_mesa": por_mesa, "por_hora": por_hora}

    def cerrar(self):
        with self._lock:
            self._con.close()
