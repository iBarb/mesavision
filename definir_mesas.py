"""Herramienta para marcar las mesas con el mouse sobre una imagen de la cámara o del video.

Uso:
    python definir_mesas.py --fuente 0 --salida mesas_webcam.json
    python definir_mesas.py --fuente videos/restaurante.mp4 --salida mesas_video.json --segundo 5

Clic izquierdo: agregar un punto del contorno de la mesa (incluye las sillas)
n: cerrar la mesa actual y empezar la siguiente
z: borrar el último punto
c: tomar una nueva imagen de la cámara
s: guardar y salir         q: salir sin guardar
"""
import argparse
import json

import cv2
import numpy as np


def capturar(fuente, segundo):
    es_cam = fuente.isdigit()
    cap = cv2.VideoCapture(int(fuente), cv2.CAP_DSHOW) if es_cam else cv2.VideoCapture(fuente)
    if es_cam:
        cap.set(cv2.CAP_PROP_FRAME_WIDTH, 1280)
        cap.set(cv2.CAP_PROP_FRAME_HEIGHT, 720)
        for _ in range(10):  # la cámara necesita unos cuadros para ajustar la exposición
            cap.read()
    else:
        cap.set(cv2.CAP_PROP_POS_MSEC, segundo * 1000)
    ok, frame = cap.read()
    cap.release()
    if not ok:
        raise SystemExit(f"No se pudo leer una imagen de {fuente}")
    return frame


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--fuente", default="0")
    ap.add_argument("--salida", default="mesas_webcam.json")
    ap.add_argument("--segundo", type=float, default=1.0, help="segundo del video a usar")
    args = ap.parse_args()

    frame = capturar(args.fuente, args.segundo)
    mesas, actual = [], []

    def clic(evento, x, y, *_):
        if evento == cv2.EVENT_LBUTTONDOWN:
            actual.append([x, y])

    cv2.namedWindow("Definir mesas", cv2.WINDOW_NORMAL)
    cv2.setMouseCallback("Definir mesas", clic)
    while True:
        img = frame.copy()
        for i, pol in enumerate(mesas):
            p = np.array(pol, np.int32)
            cv2.polylines(img, [p], True, (80, 200, 60), 2)
            cv2.putText(img, f"Mesa {i + 1}", tuple(p[0]), cv2.FONT_HERSHEY_SIMPLEX, 0.8, (80, 200, 60), 2)
        for pt in actual:
            cv2.circle(img, tuple(pt), 4, (0, 215, 255), -1)
        if len(actual) > 1:
            cv2.polylines(img, [np.array(actual, np.int32)], False, (0, 215, 255), 2)
        cv2.putText(img, f"Mesa {len(mesas) + 1}: clic=punto n=siguiente z=deshacer c=recapturar s=guardar",
                    (10, 25), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (255, 255, 255), 2)
        cv2.imshow("Definir mesas", img)
        k = cv2.waitKey(30) & 0xFF
        if k == ord("z") and actual:
            actual.pop()
        elif k == ord("n") and len(actual) >= 3:
            mesas.append(actual.copy())
            actual.clear()
        elif k == ord("c") and args.fuente.isdigit():
            frame = capturar(args.fuente, 0)
        elif k == ord("s"):
            if len(actual) >= 3:
                mesas.append(actual.copy())
            h, w = frame.shape[:2]
            datos = {"resolucion": [w, h],
                     "mesas": [{"id": i + 1, "nombre": f"Mesa {i + 1}", "poligono": p}
                               for i, p in enumerate(mesas)]}
            with open(args.salida, "w", encoding="utf-8") as f:
                json.dump(datos, f, indent=2)
            cv2.imwrite(args.salida.replace(".json", ".jpg"), img)
            print(f"Guardadas {len(mesas)} mesas en {args.salida}")
            break
        elif k == ord("q"):
            break
    cv2.destroyAllWindows()


if __name__ == "__main__":
    main()
