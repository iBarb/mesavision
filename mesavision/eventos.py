"""Guarda los eventos en CSV y publica el estado actual en un JSON que lee el panel web."""
import csv
import json
import os
from datetime import datetime

CAMPOS = ["fecha_hora", "t", "mesa", "evento", "detalle", "valor_s"]


class Registro:
    def __init__(self, carpeta: str):
        os.makedirs(carpeta, exist_ok=True)
        self.ruta_csv = os.path.join(carpeta, "eventos.csv")
        self.ruta_estado = os.path.join(carpeta, "estado.json")
        nuevo = not os.path.exists(self.ruta_csv)
        self._f = open(self.ruta_csv, "a", newline="", encoding="utf-8")
        self._w = csv.DictWriter(self._f, fieldnames=CAMPOS)
        if nuevo:
            self._w.writeheader()

    def guardar(self, eventos: list[dict]):
        for e in eventos:
            fila = {k: e.get(k, "") for k in CAMPOS}
            fila["fecha_hora"] = datetime.now().isoformat(timespec="seconds")
            fila["t"] = round(e["t"], 1)
            self._w.writerow(fila)
        if eventos:
            self._f.flush()

    def publicar_estado(self, mesas: list[dict], fps: float, demo: bool):
        datos = {"actualizado": datetime.now().isoformat(timespec="seconds"), "fps": round(fps, 1),
                 "modo_demo": demo, "mesas": mesas}
        tmp = self.ruta_estado + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(datos, f, ensure_ascii=False)
        try:
            os.replace(tmp, self.ruta_estado)
        except PermissionError:  # en Windows el panel puede tener el archivo abierto un instante
            pass

    def cerrar(self):
        self._f.close()
