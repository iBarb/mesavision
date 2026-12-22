"""Motor de MesaVision: lee la cámara o el video, detecta, actualiza las mesas y dibuja.

Lo usan main.py (ventana de OpenCV) y servidor.py (panel web).
"""
import os
import shutil
import subprocess
import time

import cv2

from .alertas import Alertas
from .detector import Detector
from .dibujo import dibujar
from .estado_mesas import LLAMANDO, POR_LIMPIAR, SIN_ATENCION, Mesa, tiempos_efectivos
from .eventos import Registro
from .historial import Historial
from .reglas import cargar_mesas, senales_por_mesa

ESTADOS_ALERTA = (LLAMANDO, SIN_ATENCION, POR_LIMPIAR)


def _enlace_youtube(url: str) -> str:
    """Convierte un enlace de YouTube (video o transmisión en vivo) en la dirección del video (720p)."""
    if not shutil.which("yt-dlp"):
        raise SystemExit("Para usar enlaces de YouTube instala yt-dlp:  pip install yt-dlp")
    r = subprocess.run(["yt-dlp", "--no-warnings", "-g", "-f", "232/best[height<=720]", url],
                       capture_output=True, text=True, timeout=60)
    if r.returncode != 0 or not r.stdout.strip():
        raise SystemExit(f"yt-dlp no pudo abrir {url}: {r.stderr.strip()[:300]}")
    return r.stdout.strip().splitlines()[0]


def abrir_fuente(fuente):
    """Abre la webcam (0, 1...), un archivo de video, una cámara IP (rtsp://, http://) o un enlace de YouTube.

    Devuelve (captura, en_vivo). En vivo = webcam o transmisión: el reloj es el tiempo real.
    """
    if isinstance(fuente, str) and fuente.isdigit():
        fuente = int(fuente)
    en_vivo = isinstance(fuente, int)
    if isinstance(fuente, str) and fuente.startswith(("rtsp://", "rtmp://", "http://", "https://")):
        en_vivo = True
        if "youtube.com" in fuente or "youtu.be" in fuente:
            print("Obteniendo la transmisión de YouTube con yt-dlp...")
            fuente = _enlace_youtube(fuente)
    cap = cv2.VideoCapture(fuente, cv2.CAP_DSHOW) if isinstance(fuente, int) else cv2.VideoCapture(fuente)
    if isinstance(fuente, int):
        cap.set(cv2.CAP_PROP_FRAME_WIDTH, 1280)
        cap.set(cv2.CAP_PROP_FRAME_HEIGHT, 720)
    if not cap.isOpened():
        raise SystemExit(f"No se pudo abrir la fuente de video: {fuente}")
    return cap, en_vivo


def leer_recorte(texto: str | None):
    """'x,y,ancho,alto' -> tupla de enteros (para quitar logos o la fecha de la cámara)."""
    if not texto:
        return None
    x, y, w, h = (int(v) for v in texto.split(","))
    return x, y, w, h


class Motor:
    def __init__(self, cfg: dict, fuente, ruta_mesas: str, demo: bool, repetir: bool = False,
                 recorte: tuple | None = None):
        self.cfg = cfg
        self.demo = demo
        self.repetir = repetir
        self.recorte = recorte
        self.fuente = fuente
        self.cap, self.es_camara = abrir_fuente(fuente)
        ok, frame = self.cap.read()
        if not ok:
            raise SystemExit("La fuente de video no devolvió imágenes.")
        self._frame = self._recortar(frame)
        self.alto, self.ancho = self._frame.shape[:2]
        self.geo = cargar_mesas(ruta_mesas, self.ancho, self.alto)
        self.fps_video = self.cap.get(cv2.CAP_PROP_FPS) or 30
        cuadros = self.cap.get(cv2.CAP_PROP_FRAME_COUNT)
        # Duración (s) de un archivo de video; None en vivo (no se puede retroceder)
        self.duracion = (cuadros / self.fps_video) if (not self.es_camara and cuadros > 0) else None
        self.saltos = 0   # cuadros que se saltan entre análisis (para ver un video grabado más rápido)
        self.nombres = {g["id"]: g["nombre"] for g in self.geo}

        print("Cargando modelos YOLOv8...")
        self.detector = Detector(cfg)
        carpeta = cfg["salida"]["carpeta_datos"]
        self.registro = Registro(carpeta)
        self.historial = Historial(os.path.join(carpeta, "historial.db"), self.nombres)
        self.alertas = Alertas(cfg["alertas"])

        self.fps = 0.0
        self._t_fps = time.perf_counter()
        self._ultimo_estado = 0.0
        self.t = self.reloj()
        self.det = None
        self.mesas = self._crear_mesas(self.t)

    # ------------------------------------------------------------------
    def _recortar(self, frame):
        if self.recorte is None:
            return frame
        x, y, w, h = self.recorte
        return frame[y:y + h, x:x + w]

    def _reconectar(self, intentos: int = 5):
        """La transmisión en vivo se cortó: volver a abrirla (los enlaces de YouTube caducan)."""
        for i in range(intentos):
            print(f"Se cortó la transmisión, reconectando ({i + 1}/{intentos})...")
            self.cap.release()
            time.sleep(2 * (i + 1))
            try:
                self.cap, _ = abrir_fuente(self.fuente)
            except SystemExit:
                continue
            ok, frame = self.cap.read()
            if ok:
                return ok, frame
        return False, None

    def reloj(self) -> float:
        """Tiempo real con la cámara; tiempo del video si es un archivo."""
        return time.monotonic() if self.es_camara else self.cap.get(cv2.CAP_PROP_POS_MSEC) / 1000.0

    def _crear_mesas(self, t0: float) -> dict:
        tiempos = tiempos_efectivos(self.cfg, self.demo)
        return {g["id"]: Mesa(g["id"], g["nombre"], tiempos, desde=t0) for g in self.geo}

    def _cerrar_visitas(self):
        """Guarda en el historial las visitas que siguen abiertas antes de reiniciar las mesas."""
        eventos = []
        for m in self.mesas.values():
            eventos += m.cerrar_visita(self.t)
        if eventos:
            self.registro.guardar(eventos)
            self.historial.guardar(eventos)

    def reiniciar(self):
        self._cerrar_visitas()
        self.mesas = self._crear_mesas(self.reloj())

    def ir_a(self, segundo: float):
        """Salta a otro momento del video. Las mesas empiezan de cero desde ahí, porque el
        tiempo cambió de golpe; esas visitas a medias no se guardan en el historial."""
        if self.duracion is None:
            return
        segundo = min(max(0.0, segundo), max(0.0, self.duracion - 0.1))
        self.cap.set(cv2.CAP_PROP_POS_MSEC, segundo * 1000)
        self._frame = None
        self.t = segundo
        self.mesas = self._crear_mesas(segundo)

    def cambiar_demo(self, demo: bool):
        self.demo = demo
        self.reiniciar()

    # ------------------------------------------------------------------
    def paso(self):
        """Procesa un cuadro y devuelve la imagen dibujada, o None si el video terminó."""
        frame, self._frame = self._frame, None
        if frame is None:
            if self.saltos and not self.es_camara:
                for _ in range(self.saltos):
                    self.cap.grab()   # avanzar sin decodificar ni analizar
            ok, frame = self.cap.read()
            if not ok and self.es_camara and isinstance(self.fuente, str) and not self.fuente.isdigit():
                ok, frame = self._reconectar()
            if not ok:
                if self.repetir and not self.es_camara:
                    self._cerrar_visitas()
                    self.cap.set(cv2.CAP_PROP_POS_FRAMES, 0)
                    ok, frame = self.cap.read()
                    self.mesas = self._crear_mesas(0.0)
                if not ok:
                    return None
            frame = self._recortar(frame)
        self.t = t = self.reloj()

        det = self.det = self.detector.detectar(frame)
        ocupadas = {m.id for m in self.mesas.values() if m.estado not in ("LIBRE", "POR_LIMPIAR")}
        senales = senales_por_mesa(frame, det, self.geo, self.cfg, ocupadas)
        eventos = []
        for m in self.mesas.values():
            eventos += m.actualizar(senales[m.id], t)
        if eventos:
            self.registro.guardar(eventos)
            self.historial.guardar(eventos)
            self.alertas.procesar(eventos, self.nombres)

        ahora = time.perf_counter()
        self.fps = 0.9 * self.fps + 0.1 * (1.0 / max(ahora - self._t_fps, 1e-6))
        self._t_fps = ahora
        if ahora - self._ultimo_estado >= self.cfg["salida"]["escribir_estado_cada"]:
            self.registro.publicar_estado([m.resumen(t) for m in self.mesas.values()], self.fps, self.demo)
            self._ultimo_estado = ahora
        return dibujar(frame, self.geo, self.mesas, det, t, self.fps, self.demo)

    # ------------------------------------------------------------------
    def estado(self) -> dict:
        """Foto del salón para el panel web."""
        mesas = [m.resumen(self.t) for m in self.mesas.values()]
        ocupadas = [m for m in mesas if m["estado"] not in ("LIBRE", "POR_LIMPIAR")]
        esperando = [m["segundos_estado"] for m in mesas if m["estado"] == "ESPERANDO"]
        return {
            "fps": round(self.fps, 1),
            "modo_demo": self.demo,
            "fuente": "camara" if self.es_camara else "video",
            "mesas": mesas,
            "totales": {
                "mesas": len(mesas),
                "ocupadas": len(ocupadas),
                "libres": sum(m["estado"] == "LIBRE" for m in mesas),
                "por_limpiar": sum(m["estado"] == "POR_LIMPIAR" for m in mesas),
                "clientes": sum(m["clientes"] for m in mesas),
                "personas_detectadas": len(self.det.personas) if self.det else 0,
                "ocupacion_pct": round(100 * len(ocupadas) / len(mesas)) if mesas else 0,
                "espera_max_s": max(esperando) if esperando else None,
                "alertas": sum(m["estado"] in ESTADOS_ALERTA for m in mesas),
            },
        }

    def geometria(self) -> dict:
        return {"ancho": self.ancho, "alto": self.alto,
                "mesas": [{"id": g["id"], "nombre": g["nombre"], "poligono": g["poligono"].tolist()}
                          for g in self.geo]}

    def cerrar(self):
        self._cerrar_visitas()
        self.cap.release()
        self.registro.cerrar()
        self.historial.cerrar()
