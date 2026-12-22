"""Grabación en disco de los últimos minutos del directo, para poder retroceder en el panel web.

Guarda los cuadros ya procesados (JPEG, con las mesas dibujadas) en archivos de 1 minuto y,
junto a cada cuadro, el estado de las mesas en ese momento. Lo más viejo que el límite se borra.
"""
import shutil
import threading
import time
from bisect import bisect_right
from collections import deque
from pathlib import Path


class Grabador:
    def __init__(self, carpeta: str, minutos: float = 30, fps: float = 8, segmento_s: float = 60):
        self.carpeta = Path(carpeta)
        shutil.rmtree(self.carpeta, ignore_errors=True)   # lo de una ejecución anterior ya no sirve
        self.carpeta.mkdir(parents=True, exist_ok=True)
        self.max_s = minutos * 60
        self.intervalo = 1.0 / fps
        self.segmento_s = segmento_s
        self.lock = threading.Lock()
        self._tiempos: deque = deque()     # t de cada cuadro (para buscar rápido)
        self._datos: deque = deque()       # (segmento, offset, largo, estado)
        self._archivo = None
        self._seg_id = -1
        self._seg_inicio = 0.0
        self._ultimo = float("-inf")

    def _ruta(self, seg: int) -> Path:
        return self.carpeta / f"seg_{seg:06d}.bin"

    def agregar(self, jpeg: bytes, estado: dict, t: float | None = None):
        t = time.time() if t is None else t
        if t - self._ultimo < self.intervalo:
            return
        self._ultimo = t
        with self.lock:
            if self._archivo is None or t - self._seg_inicio >= self.segmento_s:
                if self._archivo:
                    self._archivo.close()
                self._seg_id += 1
                self._seg_inicio = t
                self._archivo = open(self._ruta(self._seg_id), "ab")
            offset = self._archivo.tell()
            self._archivo.write(jpeg)
            self._archivo.flush()
            self._tiempos.append(t)
            self._datos.append((self._seg_id, offset, len(jpeg), estado))
            # Borrar lo que quedó fuera de la ventana
            while self._tiempos and t - self._tiempos[0] > self.max_s:
                self._tiempos.popleft()
                seg_viejo = self._datos.popleft()[0]
                if not self._datos or self._datos[0][0] != seg_viejo:
                    self._ruta(seg_viejo).unlink(missing_ok=True)

    def rango(self) -> tuple[float, float] | None:
        with self.lock:
            return (self._tiempos[0], self._tiempos[-1]) if self._tiempos else None

    def cuadro(self, t: float):
        """Devuelve (número, jpeg, estado) del cuadro guardado más cercano antes de t."""
        with self.lock:
            if not self._tiempos:
                return None
            i = max(0, bisect_right(self._tiempos, t) - 1)
            seg, offset, largo, estado = self._datos[i]
            numero = (seg, offset)
        try:
            with open(self._ruta(seg), "rb") as f:
                f.seek(offset)
                return numero, f.read(largo), estado
        except FileNotFoundError:   # se borró justo ahora por antigüedad
            return None

    def cerrar(self):
        with self.lock:
            if self._archivo:
                self._archivo.close()
                self._archivo = None
        shutil.rmtree(self.carpeta, ignore_errors=True)
