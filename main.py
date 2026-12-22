"""MesaVision - programa principal.

Uso:
    python main.py                                   (webcam, según config.yaml)
    python main.py --fuente videos/restaurante.mp4 --mesas mesas_video.json --sin-demo
    python main.py --grabar salida.mp4               (graba el resultado, útil para el paper)
    python servidor.py                               (lo mismo, con panel web en http://localhost:8000)

Teclas: q = salir, r = reiniciar mesas, f = pantalla completa
"""
import argparse

import cv2
import yaml

from mesavision.motor import Motor, leer_recorte


def main():
    ap = argparse.ArgumentParser(description="MesaVision: monitoreo de mesas de restaurante")
    ap.add_argument("--config", default="config.yaml")
    ap.add_argument("--fuente", help="0 para webcam, ruta a un video, rtsp://... o un enlace de YouTube")
    ap.add_argument("--mesas", help="archivo JSON con las mesas")
    ap.add_argument("--recorte", help="x,y,ancho,alto: usar solo esa parte de la imagen (quita logos o la fecha)")
    ap.add_argument("--tamano-imagen", type=int,
                    help="resolución del análisis (640 por defecto; 960 o 1280 si las personas se ven pequeñas)")
    ap.add_argument("--confianza", type=float, help="confianza mínima para detectar personas (0.45 por defecto)")
    ap.add_argument("--demo", dest="demo", action="store_true", default=None)
    ap.add_argument("--sin-demo", dest="demo", action="store_false")
    ap.add_argument("--grabar", help="guardar el video resultante en este archivo .mp4")
    ap.add_argument("--repetir", action="store_true", help="repetir el video al terminar")
    ap.add_argument("--sin-ventana", action="store_true", help="no mostrar ventana (pruebas)")
    args = ap.parse_args()

    with open(args.config, encoding="utf-8") as f:
        cfg = yaml.safe_load(f)
    fuente = args.fuente if args.fuente is not None else str(cfg["fuente"])
    if args.tamano_imagen:
        cfg["modelos"]["tamano_imagen"] = args.tamano_imagen
    if args.confianza:
        cfg["modelos"]["confianza_personas"] = args.confianza
    demo = cfg.get("modo_demo", True) if args.demo is None else args.demo
    motor = Motor(cfg, fuente, args.mesas or cfg["mesas"], demo, args.repetir, leer_recorte(args.recorte))

    escritor = None
    if args.grabar:
        escritor = cv2.VideoWriter(args.grabar, cv2.VideoWriter_fourcc(*"mp4v"),
                                   motor.fps_video if not motor.es_camara else 15, (motor.ancho, motor.alto))

    ventana = "MesaVision"
    if not args.sin_ventana:
        cv2.namedWindow(ventana, cv2.WINDOW_NORMAL)
    print("En marcha. Teclas: q salir | r reiniciar | f pantalla completa")

    while True:
        salida = motor.paso()
        if salida is None:
            break
        if escritor:
            escritor.write(salida)
        if not args.sin_ventana:
            cv2.imshow(ventana, salida)
            tecla = cv2.waitKey(1) & 0xFF
            if tecla == ord("q"):
                break
            if tecla == ord("r"):
                motor.reiniciar()
            if tecla == ord("f"):
                completa = cv2.getWindowProperty(ventana, cv2.WND_PROP_FULLSCREEN) == cv2.WINDOW_FULLSCREEN
                cv2.setWindowProperty(ventana, cv2.WND_PROP_FULLSCREEN,
                                      cv2.WINDOW_NORMAL if completa else cv2.WINDOW_FULLSCREEN)

    motor.cerrar()
    if escritor:
        escritor.release()
    cv2.destroyAllWindows()
    print(f"Listo. Eventos guardados en {motor.registro.ruta_csv} y {motor.historial.ruta}")


if __name__ == "__main__":
    main()
