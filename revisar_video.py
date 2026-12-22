"""Revisa un video completo con MesaVision y guarda una imagen de cada evento, para buscar errores.

Uso:
    python revisar_video.py --fuente videos/eldorado_60min.mp4 --mesas mesas_eldorado.json \
        --sin-demo --tamano-imagen 1280 --confianza 0.35 --salida pruebas/revision

Deja en la carpeta de salida:
    eventos.csv              todos los eventos con el segundo del video
    NNNNs_mesaM_EVENTO.jpg   el cuadro (ya dibujado) en el momento de cada cambio de estado
Los datos se guardan en la carpeta de salida, no en data/ (no mezcla el historial).
"""
import argparse
import csv
import os
import time

import cv2
import yaml

from mesavision.motor import Motor, leer_recorte


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", default="config.yaml")
    ap.add_argument("--fuente", required=True)
    ap.add_argument("--mesas", required=True)
    ap.add_argument("--salida", default="pruebas/revision")
    ap.add_argument("--recorte")
    ap.add_argument("--tamano-imagen", type=int)
    ap.add_argument("--confianza", type=float)
    ap.add_argument("--sin-demo", action="store_true")
    ap.add_argument("--cada", type=int, default=3, help="analizar 1 de cada N cuadros (3 = 10 por segundo)")
    ap.add_argument("--hasta", type=float, help="segundo del video donde parar")
    args = ap.parse_args()

    with open(args.config, encoding="utf-8") as f:
        cfg = yaml.safe_load(f)
    if args.tamano_imagen:
        cfg["modelos"]["tamano_imagen"] = args.tamano_imagen
    if args.confianza:
        cfg["modelos"]["confianza_personas"] = args.confianza
    os.makedirs(args.salida, exist_ok=True)
    cfg["salida"]["carpeta_datos"] = args.salida
    cfg["alertas"]["sonido"] = False
    cfg["alertas"]["telegram_token"] = ""

    motor = Motor(cfg, args.fuente, args.mesas, demo=not args.sin_demo, recorte=leer_recorte(args.recorte))
    motor.saltos = max(0, args.cada - 1)
    filas, inicio = [], time.time()
    guardar_original = motor.registro.guardar

    # Interceptar los eventos para guardar la imagen de cada uno
    ultimo_cuadro = {"img": None}

    def guardar(eventos):
        guardar_original(eventos)
        for e in eventos:
            filas.append({"segundo": round(motor.t, 1), "mesa": e["mesa"], "evento": e["evento"],
                          "detalle": e.get("detalle", ""), "valor_s": e.get("valor_s", "")})
            if e["evento"] in ("cambio_estado", "alerta") and ultimo_cuadro["img"] is not None:
                destino = e["detalle"].split("->")[-1]
                nombre = f"{int(motor.t):05d}s_mesa{e['mesa']}_{destino}.jpg"
                ultimo_cuadro["pendiente"] = ultimo_cuadro.get("pendiente", []) + [nombre]

    motor.registro.guardar = guardar
    n = 0
    while True:
        salida = motor.paso()
        if salida is None or (args.hasta and motor.t >= args.hasta):
            break
        ultimo_cuadro["img"] = salida
        for nombre in ultimo_cuadro.pop("pendiente", []):
            cv2.imwrite(os.path.join(args.salida, nombre), salida)
        n += 1
        if n % 600 == 0:
            print(f"  video {motor.t / 60:5.1f} min · {len(filas)} eventos · {time.time() - inicio:5.0f} s")
    motor.cerrar()

    with open(os.path.join(args.salida, "eventos.csv"), "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=["segundo", "mesa", "evento", "detalle", "valor_s"])
        w.writeheader()
        w.writerows(filas)
    cambios = [r for r in filas if r["evento"] == "cambio_estado"]
    print(f"Listo: {motor.t / 60:.1f} min de video, {len(cambios)} cambios de estado. Imágenes en {args.salida}")
    for estado in ("ESPERANDO", "ATENDIDA", "LLAMANDO", "SIN_ATENCION", "POR_LIMPIAR", "LIBRE"):
        print(f"  -> {estado}: {sum(r['detalle'].endswith(estado) for r in cambios)}")


if __name__ == "__main__":
    main()
