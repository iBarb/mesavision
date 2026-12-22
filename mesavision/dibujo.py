"""Dibuja sobre el video: mesas coloreadas por estado, temporizadores, personas y barra superior.

Diseño compacto: las mesas libres solo llevan un contorno fino y su número; las ocupadas un
relleno suave y una etiqueta corta (número, estado, tiempo y clientes). Las etiquetas se
reacomodan para no taparse entre sí cuando las mesas están juntas o lejos de la cámara.
"""
import time

import cv2
import numpy as np

from .estado_mesas import LIBRE, LLAMANDO, NOMBRES, POR_LIMPIAR, SIN_ATENCION, Mesa

FUENTE = cv2.FONT_HERSHEY_SIMPLEX
ALTO_BARRA = 24


def _mmss(seg: float) -> str:
    seg = int(seg)
    return f"{seg // 60}:{seg % 60:02d}" if seg < 3600 else f"{seg // 3600}h{seg % 3600 // 60:02d}"


def _texto_claro(color) -> bool:
    b, g, r = color
    return 0.114 * b + 0.587 * g + 0.299 * r > 150  # fondo claro (amarillo/verde) -> texto negro


def _medir(texto, escala, grosor=1):
    (tw, th), base = cv2.getTextSize(texto, FUENTE, escala, grosor)
    pad = max(3, int(5 * escala / 0.5))
    return tw + 2 * pad, th + base + 2 * pad, pad, th


def _pastilla(img, texto, x, y, fondo, escala, grosor=1):
    """Etiqueta con fondo de color; (x, y) es la esquina superior izquierda."""
    w, h, pad, th = _medir(texto, escala, grosor)
    cv2.rectangle(img, (x, y), (x + w, y + h), fondo, -1, cv2.LINE_AA)
    color = (20, 20, 20) if _texto_claro(fondo) else (255, 255, 255)
    cv2.putText(img, texto, (x + pad, y + pad + th), FUENTE, escala, color, grosor, cv2.LINE_AA)
    return w, h


def _choca(r, ocupados) -> bool:
    x1, y1, x2, y2 = r
    return any(not (x2 <= a1 or x1 >= a2 or y2 <= b1 or y1 >= b2) for a1, b1, a2, b2 in ocupados)


def _ubicar(w, h, pol, ancho_img, alto_img, ocupados, adentro=False):
    """Busca un lugar libre para la etiqueta: arriba del contorno, adentro, abajo; si no, la desplaza.

    Con `adentro` (mesas libres) prueba primero la esquina superior izquierda dentro del contorno.
    """
    xs, ys = pol[:, 0], pol[:, 1]
    cx = int((xs.min() + xs.max()) / 2)
    x_centro = min(max(cx - w // 2, 2), ancho_img - w - 2)
    candidatos = [(x_centro, int(ys.min()) - h - 2), (x_centro, int(ys.min()) + 2),
                  (x_centro, int(ys.max()) + 2), (x_centro, int(ys.max()) - h - 2)]
    if adentro:
        candidatos.insert(0, (int(xs.min()) + 4, int(ys.min()) + 4))
    for x, y in candidatos:
        x = min(max(x, 2), ancho_img - w - 2)
        y = min(max(y, ALTO_BARRA + 2), alto_img - h - 2)
        if not _choca((x, y, x + w, y + h), ocupados):
            return x, y
    x = x_centro
    # Todo ocupado: bajar de a poco desde arriba del contorno hasta encontrar hueco
    y = max(int(ys.min()) - h - 2, ALTO_BARRA + 2)
    while y < alto_img - h and _choca((x, y, x + w, y + h), ocupados):
        y += h // 2 + 1
    return x, min(y, alto_img - h - 2)


def dibujar(frame, mesas_geo: list[dict], mesas: dict[int, Mesa], det, t: float, fps: float, demo: bool):
    alto_img, ancho_img = frame.shape[:2]
    k = max(0.6, min(1.4, ancho_img / 1280))      # escala según la resolución
    parpadeo = int(time.time() * 3) % 2 == 0

    # Relleno suave solo en las mesas que no están libres
    capa = frame.copy()
    hay_relleno = False
    for g in mesas_geo:
        m = mesas[g["id"]]
        if m.estado == LIBRE:
            continue
        color = (255, 255, 255) if (m.estado == LLAMANDO and not parpadeo) else m.color(t)
        cv2.fillPoly(capa, [g["poligono"]], color, cv2.LINE_AA)
        hay_relleno = True
    if hay_relleno:
        frame = cv2.addWeighted(capa, 0.22, frame, 0.78, 0)

    # Personas y objetos (finos, debajo de las etiquetas)
    for p in det.personas:
        x1, y1, x2, y2 = p.caja.astype(int)
        if p.es_mozo:
            cv2.rectangle(frame, (x1, y1), (x2, y2), (0, 220, 255), 2, cv2.LINE_AA)
            _pastilla(frame, "MOZO", x1, max(y1 - int(16 * k), ALTO_BARRA), (0, 170, 220), 0.38 * k)
        elif p.de_pie:
            cv2.rectangle(frame, (x1, y1), (x2, y2), (210, 170, 120), 1, cv2.LINE_AA)
        else:
            cv2.rectangle(frame, (x1, y1), (x2, y2), (235, 235, 235), 1, cv2.LINE_AA)
            if p.mano_levantada:
                _pastilla(frame, "MANO", x1, max(y1 - int(16 * k), ALTO_BARRA), (40, 40, 230), 0.38 * k)
    for o in det.objetos:
        x1, y1, x2, y2 = o.caja.astype(int)
        color = (140, 140, 140) if o.fijo else (200, 60, 160)
        cv2.rectangle(frame, (x1, y1), (x2, y2), color, 1, cv2.LINE_AA)

    # Contornos de las mesas
    for g in mesas_geo:
        m = mesas[g["id"]]
        grosor = 1 if m.estado == LIBRE else 2
        cv2.polylines(frame, [g["poligono"]], True, m.color(t), max(1, int(grosor * k)), cv2.LINE_AA)

    # Etiquetas: primero las mesas con algo que decir (ocupadas, alertas), luego las libres
    ocupados = [(0, 0, ancho_img, ALTO_BARRA)]
    orden = sorted(mesas_geo, key=lambda g: mesas[g["id"]].estado == LIBRE)
    for g in orden:
        m = mesas[g["id"]]
        color = m.color(t)
        numero = "".join(c for c in m.nombre if c.isdigit()) or m.nombre
        if m.estado == LIBRE:
            texto, escala = numero, 0.42 * k
        else:
            tiempo = t - m.llegada if m.llegada is not None else m.segundos_en_estado(t)
            texto = f"{numero} {NOMBRES[m.estado]} {_mmss(tiempo)}"
            if m.clientes:
                texto += f" | {m.clientes}p"
            if m.estado == POR_LIMPIAR and m.objetos:
                texto += f" | {m.objetos} obj"
            escala = 0.42 * k
        w, h, _, _ = _medir(texto, escala)
        x, y = _ubicar(w, h, g["poligono"], ancho_img, alto_img, ocupados, adentro=m.estado == LIBRE)
        fondo = (255, 255, 255) if (m.estado == LLAMANDO and not parpadeo) else color
        _pastilla(frame, texto, x, y, fondo, escala)
        ocupados.append((x - 2, y - 2, x + w + 2, y + h + 2))

    # Barra superior con el resumen
    alertas = sum(m.estado in (LLAMANDO, SIN_ATENCION, POR_LIMPIAR) for m in mesas.values())
    ocupadas = sum(m.estado not in (LIBRE, POR_LIMPIAR) for m in mesas.values())
    cv2.rectangle(frame, (0, 0), (ancho_img, ALTO_BARRA), (30, 30, 30), -1)
    resumen = f"MesaVision  |  Ocupadas {ocupadas}/{len(mesas)}  |  Alertas {alertas}  |  {fps:4.1f} FPS"
    if demo:
        resumen += "  |  MODO DEMO"
    cv2.putText(frame, resumen, (8, 17), FUENTE, 0.5, (255, 255, 255), 1, cv2.LINE_AA)
    return frame
