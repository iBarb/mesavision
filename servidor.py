"""MesaVision con panel web: video en vivo, tarjetas, plano de mesas e historial (SQLite).

Uso:
    python servidor.py                                         (webcam, según config.yaml)
    python servidor.py --fuente videos/cctv_restaurante.mp4 --mesas mesas_cctv.json
    python servidor.py --red        (para abrir el panel desde un celular en la misma red Wi-Fi)

Luego abre http://localhost:8000 en el navegador.
"""
import argparse
import socket
import threading
import time
from contextlib import asynccontextmanager
from pathlib import Path

import cv2
import uvicorn
import yaml
from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from pydantic import BaseModel

from mesavision.acceso import SoloVerDesdeFuera, es_publica
from mesavision.diferido import Grabador
from mesavision.motor import Motor, leer_recorte

CARPETA_WEB = Path(__file__).parent / "web"


class Compartido:
    """Lo que el hilo del detector deja listo para el servidor web."""

    def __init__(self):
        self.lock = threading.Lock()
        self.jpeg: bytes | None = None
        self.numero = 0            # cambia con cada cuadro nuevo
        self.estado: dict = {}
        self.terminado = False
        self.error: str | None = None
        # Reproducción
        self.pausado = False
        self.velocidad = 1.0
        self.reajustar = False     # archivo: reiniciar el ritmo después de un salto o cambio de velocidad
        # En vivo: ver en diferido lo que guardó el Grabador (el análisis del directo no se detiene)
        self.diferido = False
        self.pos_base = 0.0        # momento (time.time) que se mostraba al último cambio
        self.real_base = 0.0       # cuándo fue ese cambio

    def pos_diferido(self) -> float:
        if self.pausado:
            return self.pos_base
        return self.pos_base + (time.time() - self.real_base) * self.velocidad

    def mover_a(self, t: float):
        self.pos_base, self.real_base = t, time.time()


def bucle_detector(motor: Motor, comp: Compartido, calidad: int, parar: threading.Event,
                   grabador: Grabador | None = None):
    """Hilo que procesa el video. Con un archivo, va al ritmo real del video.
    En vivo nunca se pausa: si el usuario retrocede, se le muestra lo que guardó el grabador."""
    inicio_real, inicio_video = time.perf_counter(), None
    try:
        while not parar.is_set():
            if comp.pausado and motor.duracion is not None:
                time.sleep(0.05)
                inicio_video = None  # al reanudar, el ritmo empieza de nuevo
                continue
            with comp.lock:
                salida = motor.paso()
                estado = motor.estado()
                if comp.reajustar:
                    inicio_video, comp.reajustar = None, False
            if salida is None:
                break
            jpeg = publicar(comp, salida, estado, calidad)
            if grabador is not None and jpeg is not None:
                grabador.agregar(jpeg, estado)
            if not motor.es_camara:
                # Ir al ritmo del video (multiplicado por la velocidad elegida)
                if inicio_video is None or motor.t < inicio_video:  # inicio, salto o vuelta del bucle
                    inicio_real, inicio_video = time.perf_counter(), motor.t
                adelanto = (motor.t - inicio_video) / comp.velocidad - (time.perf_counter() - inicio_real)
                if adelanto > 0:
                    time.sleep(min(adelanto, 0.5))
    except Exception as e:  # se muestra en el panel en vez de morir en silencio
        comp.error = f"{type(e).__name__}: {e}"
        raise
    finally:
        comp.terminado = True


def publicar(comp: Compartido, salida, estado: dict, calidad: int) -> bytes | None:
    ok, buf = cv2.imencode(".jpg", salida, [cv2.IMWRITE_JPEG_QUALITY, calidad])
    jpeg = buf.tobytes() if ok else None
    with comp.lock:
        if jpeg is not None:
            comp.jpeg, comp.numero = jpeg, comp.numero + 1
        comp.estado = estado
    return jpeg


class Reproduccion(BaseModel):
    # "pausa", "reanudar", "ir_a" (valor = segundo desde el inicio), "saltar" (valor = ±segundos),
    # "en_vivo" (volver al directo), "velocidad"
    accion: str
    valor: float | None = None
    velocidad: float | None = None


class Ajustes(BaseModel):
    modo_demo: bool | None = None
    filtro_de_pie: bool | None = None
    de_pie_es_mozo: bool | None = None
    sonido: bool | None = None


def crear_app(motor: Motor, calidad: int, grabador: Grabador | None = None) -> FastAPI:
    comp = Compartido()
    parar = threading.Event()

    @asynccontextmanager
    async def vida(_app):
        hilo = threading.Thread(target=bucle_detector, args=(motor, comp, calidad, parar, grabador), daemon=True)
        hilo.start()
        yield
        parar.set()
        hilo.join(timeout=5)
        with comp.lock:
            motor.cerrar()
        if grabador:
            grabador.cerrar()

    def posicion_diferido() -> float | None:
        """Momento que se está mostrando en diferido; None si se está viendo en vivo."""
        if not (comp.diferido and grabador):
            return None
        rango = grabador.rango()
        pos = comp.pos_diferido()
        if rango is None or (not comp.pausado and pos >= rango[1]):   # reproduciendo, alcanzó el directo
            comp.diferido, comp.pausado = False, False
            return None
        pos = min(pos, rango[1])   # en pausa justo en el borde del directo
        if pos < rango[0]:                     # lo más viejo ya se borró
            comp.mover_a(rango[0])
            return rango[0]
        return pos

    app = FastAPI(title="MesaVision", lifespan=vida)

    @app.get("/")
    def inicio():
        return FileResponse(CARPETA_WEB / "index.html", headers={"Cache-Control": "no-cache"})

    @app.get("/video")
    def video():
        """Video procesado como MJPEG: el navegador lo muestra con una simple etiqueta <img>."""
        def cuadros():
            ultimo = -1
            while not parar.is_set():
                pos = posicion_diferido()
                if pos is not None:
                    guardado = grabador.cuadro(pos)
                    if guardado and guardado[0] != ultimo:
                        ultimo = guardado[0]
                        yield b"--cuadro\r\nContent-Type: image/jpeg\r\n\r\n" + guardado[1] + b"\r\n"
                    time.sleep(0.02)
                    continue
                with comp.lock:
                    jpeg, numero = comp.jpeg, comp.numero
                if jpeg is not None and numero != ultimo:
                    ultimo = numero
                    yield b"--cuadro\r\nContent-Type: image/jpeg\r\n\r\n" + jpeg + b"\r\n"
                elif comp.terminado:
                    break
                else:
                    time.sleep(0.01)
        return StreamingResponse(cuadros(), media_type="multipart/x-mixed-replace; boundary=cuadro")

    def info_reproduccion() -> dict:
        if motor.duracion is not None:
            return {"modo": "archivo", "controlable": True, "pausado": comp.pausado,
                    "posicion_s": round(motor.t, 1), "duracion_s": motor.duracion, "velocidad": comp.velocidad}
        rango = grabador.rango() if grabador else None
        if rango is None:
            return {"modo": "vivo", "controlable": False, "en_vivo": True}
        pos = posicion_diferido()
        guardado = rango[1] - rango[0]
        return {"modo": "vivo", "controlable": True, "en_vivo": pos is None,
                "pausado": comp.pausado and pos is not None,
                "posicion_s": round(guardado if pos is None else pos - rango[0], 1),
                "duracion_s": round(guardado, 1), "velocidad": comp.velocidad,
                "atras_s": 0 if pos is None else round(rango[1] - pos, 1)}

    def reproduccion_vivo(r: Reproduccion) -> dict:
        rango = grabador.rango() if grabador else None
        if rango is None:
            return info_reproduccion()
        actual = posicion_diferido()
        actual = rango[1] if actual is None else actual
        if r.velocidad:
            comp.mover_a(actual)
            comp.velocidad = min(max(r.velocidad, 0.25), 16.0)
        if r.accion == "en_vivo":
            comp.diferido, comp.pausado = False, False
        elif r.accion == "pausa":
            comp.diferido, comp.pausado = True, True
            comp.mover_a(actual)
        elif r.accion == "reanudar":
            comp.pausado = False
            comp.mover_a(actual)
        elif r.accion in ("ir_a", "saltar") and r.valor is not None:
            destino = rango[0] + r.valor if r.accion == "ir_a" else actual + r.valor
            if destino >= rango[1] - 0.5:
                comp.diferido, comp.pausado = False, False
            else:
                comp.diferido = True
                comp.mover_a(max(destino, rango[0]))
        return info_reproduccion()

    @app.get("/api/reproduccion")
    def ver_reproduccion():
        return info_reproduccion()

    @app.post("/api/reproduccion")
    def reproduccion(r: Reproduccion):
        """Pausar, reanudar, saltar o ir a un momento del video. En vivo usa lo que guardó el grabador."""
        if motor.duracion is None:
            if grabador is None:
                return JSONResponse({"error": "En vivo no se puede retroceder"}, status_code=400)
            return reproduccion_vivo(r)
        if r.velocidad:
            comp.velocidad = min(max(r.velocidad, 0.25), 16.0)
            with comp.lock:
                # Más rápido que 1x: analizar 1 de cada N cuadros (el detector no da para todos)
                motor.saltos = max(0, round(comp.velocidad) - 1)
                comp.reajustar = True
        if r.accion == "pausa":
            comp.pausado = True
        elif r.accion == "reanudar":
            comp.pausado = False
        elif r.accion in ("ir_a", "saltar") and r.valor is not None:
            with comp.lock:
                destino = r.valor if r.accion == "ir_a" else motor.t + r.valor
                motor.ir_a(destino)
                salida = motor.paso()          # mostrar enseguida el cuadro de destino
                estado = motor.estado()
                comp.reajustar = True
            if salida is not None:
                publicar(comp, salida, estado, calidad)
        return info_reproduccion()

    @app.get("/api/estado")
    def estado(peticion: Request):
        pos = posicion_diferido()
        guardado = grabador.cuadro(pos) if pos is not None else None
        if guardado:
            datos = dict(guardado[2])   # el salón tal como estaba en ese momento
        else:
            with comp.lock:
                datos = dict(comp.estado)
        datos["reproduccion"] = info_reproduccion()
        datos["terminado"] = comp.terminado
        datos["error"] = comp.error
        datos["solo_ver"] = es_publica(peticion.scope)   # la página oculta los controles
        return datos

    @app.get("/api/mesas")
    def mesas():
        return motor.geometria()

    @app.get("/api/historial")
    def historial(limite: int = 30):
        h = motor.historial
        return {"resumen": h.resumen(), "visitas": h.ultimas_visitas(limite),
                "eventos": h.ultimos_eventos(limite)}

    @app.get("/api/ajustes")
    def ver_ajustes():
        cfg = motor.cfg
        return {"modo_demo": motor.demo,
                "filtro_de_pie": cfg.get("personas", {}).get("filtro_de_pie", True),
                "de_pie_es_mozo": cfg["mozo"].get("de_pie_es_mozo", False),
                "sonido": motor.alertas.sonido}

    @app.post("/api/ajustes")
    def cambiar_ajustes(a: Ajustes):
        """Cambia los ajustes mientras corre (no modifica config.yaml)."""
        with comp.lock:
            if a.filtro_de_pie is not None:
                motor.cfg.setdefault("personas", {})["filtro_de_pie"] = a.filtro_de_pie
            if a.de_pie_es_mozo is not None:
                motor.cfg["mozo"]["de_pie_es_mozo"] = a.de_pie_es_mozo
            if a.sonido is not None:
                motor.alertas.sonido = a.sonido
            if a.modo_demo is not None and a.modo_demo != motor.demo:
                motor.cambiar_demo(a.modo_demo)
        return ver_ajustes()

    @app.post("/api/reiniciar")
    def reiniciar():
        with comp.lock:
            motor.reiniciar()
        return JSONResponse({"ok": True})

    return app


def ip_local() -> str:
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("10.255.255.255", 1))  # no envía nada: solo elige la interfaz de red
            return s.getsockname()[0]
    except OSError:
        return "127.0.0.1"


def main():
    ap = argparse.ArgumentParser(description="MesaVision con panel web")
    ap.add_argument("--config", default="config.yaml")
    ap.add_argument("--fuente", help="0 para webcam, ruta a un video, rtsp://... o un enlace de YouTube")
    ap.add_argument("--mesas", help="archivo JSON con las mesas")
    ap.add_argument("--recorte", help="x,y,ancho,alto: usar solo esa parte de la imagen (quita logos o la fecha)")
    ap.add_argument("--tamano-imagen", type=int,
                    help="resolución del análisis (640 por defecto; 960 o 1280 si las personas se ven pequeñas)")
    ap.add_argument("--confianza", type=float, help="confianza mínima para detectar personas (0.45 por defecto)")
    ap.add_argument("--demo", dest="demo", action="store_true", default=None)
    ap.add_argument("--sin-demo", dest="demo", action="store_false")
    ap.add_argument("--una-vez", action="store_true", help="con un video: no repetirlo al terminar")
    ap.add_argument("--puerto", type=int)
    ap.add_argument("--red", action="store_true",
                    help="aceptar conexiones de otros equipos de la red (celular, tablet)")
    args = ap.parse_args()

    with open(args.config, encoding="utf-8") as f:
        cfg = yaml.safe_load(f)
    fuente = args.fuente if args.fuente is not None else str(cfg["fuente"])
    if args.tamano_imagen:
        cfg["modelos"]["tamano_imagen"] = args.tamano_imagen
    if args.confianza:
        cfg["modelos"]["confianza_personas"] = args.confianza
    demo = cfg.get("modo_demo", True) if args.demo is None else args.demo
    web = cfg.get("web", {})
    puerto = args.puerto or web.get("puerto", 8000)

    motor = Motor(cfg, fuente, args.mesas or cfg["mesas"], demo, repetir=not args.una_vez,
                  recorte=leer_recorte(args.recorte))
    grabador = None
    if motor.duracion is None and web.get("diferido_minutos", 30) > 0:
        # En vivo: guardar los últimos minutos para poder retroceder desde el panel
        grabador = Grabador(Path(cfg["salida"]["carpeta_datos"]) / "diferido",
                            minutos=web.get("diferido_minutos", 30), fps=web.get("diferido_fps", 8))
    app = SoloVerDesdeFuera(crear_app(motor, web.get("calidad_jpeg", 75), grabador))

    host = "0.0.0.0" if args.red else "127.0.0.1"
    print(f"\nPanel web: http://localhost:{puerto}")
    if args.red:
        print(f"Desde otro equipo de la red: http://{ip_local()}:{puerto}")
    print("Ctrl+C para detener.\n")
    uvicorn.run(app, host=host, port=puerto, log_level="warning")


if __name__ == "__main__":
    main()
