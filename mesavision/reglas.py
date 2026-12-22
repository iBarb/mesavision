"""Reglas que convierten las detecciones en señales por mesa:
clientes sentados, mano levantada, mozo presente y objetos sobre la mesa."""
import json

import cv2
import numpy as np

from .detector import (CADERA_DER, CADERA_IZQ, CODO_DER, CODO_IZQ, HOMBRO_DER, HOMBRO_IZQ,
                       MUNECA_DER, MUNECA_IZQ, NARIZ, OJO_DER, OJO_IZQ, OREJA_DER, OREJA_IZQ,
                       RODILLA_DER, RODILLA_IZQ, TOBILLO_DER, TOBILLO_IZQ, Detecciones, Persona)

CONF_PUNTO = 0.5
# Mano levantada (llamar al mozo)
CONF_BRAZO = 0.6             # seguridad mínima de la muñeca y el codo
ALTO_MINIMO_MANO = 60        # px: en personas más chicas los puntos no son confiables
SOBRE_CABEZA = 0.3           # la muñeca debe pasar la cabeza por esta fracción del ancho de hombros
CABEZA_ESTIMADA = 0.9        # sin cara visible: la coronilla está ~0.9 anchos de hombro sobre los hombros
# Proporciones respecto al largo del torso (hombros -> caderas) para decidir si alguien está de pie
MUSLO_DE_PIE = 0.6       # el muslo de alguien parado se ve casi vertical: largo parecido al torso
PIERNA_DE_PIE = 1.4      # cadera -> tobillo de alguien parado
ASPECTO_DE_PIE = 2.2     # sin piernas visibles: caja mucho más alta que ancha


def cargar_mesas(ruta: str, ancho: int, alto: int) -> list[dict]:
    """Lee mesas.json y escala los polígonos a la resolución actual del video."""
    with open(ruta, encoding="utf-8") as f:
        datos = json.load(f)
    w0, h0 = datos.get("resolucion", [ancho, alto])
    sx, sy = ancho / w0, alto / h0
    mesas = []
    for m in datos["mesas"]:
        pol = np.array([[x * sx, y * sy] for x, y in m["poligono"]], dtype=np.int32)
        mesas.append({"id": m["id"], "nombre": m.get("nombre", f"Mesa {m['id']}"), "poligono": pol})
    return mesas


def _dentro(poligono: np.ndarray, x: float, y: float) -> bool:
    return cv2.pointPolygonTest(poligono, (float(x), float(y)), False) >= 0


def mano_levantada(p: Persona) -> bool:
    """Brazo levantado para llamar al mozo (en la imagen, y menor = más arriba).

    Se exige un gesto claro para no confundirlo con tomar un trago, tocarse la cabeza o
    gesticular al hablar:
      1. el codo por encima del hombro (con la mano en la boca o en la mesa, el codo queda abajo);
      2. la muñeca claramente por encima de la cabeza (no solo a la altura de la cara).
    Si la persona está de espaldas y no se le ve la cara, la altura de la cabeza se estima
    con el ancho de los hombros.
    """
    c, k = p.puntos_conf, p.puntos
    if p.caja[3] - p.caja[1] < ALTO_MINIMO_MANO:
        return False
    if c[HOMBRO_IZQ] < CONF_PUNTO or c[HOMBRO_DER] < CONF_PUNTO:
        return False
    y_hombros = (k[HOMBRO_IZQ][1] + k[HOMBRO_DER][1]) / 2
    ancho = max(abs(k[HOMBRO_IZQ][0] - k[HOMBRO_DER][0]), (p.caja[2] - p.caja[0]) * 0.3, 8.0)
    cara = [k[i][1] for i in (NARIZ, OJO_IZQ, OJO_DER, OREJA_IZQ, OREJA_DER) if c[i] >= CONF_PUNTO]
    # Coronilla: medio ancho de hombros sobre el punto más alto de la cara, o estimada
    y_cabeza = (min(cara) - 0.5 * ancho) if cara else (y_hombros - CABEZA_ESTIMADA * ancho)
    for muneca, codo, hombro in ((MUNECA_IZQ, CODO_IZQ, HOMBRO_IZQ), (MUNECA_DER, CODO_DER, HOMBRO_DER)):
        if c[muneca] < CONF_BRAZO or c[codo] < CONF_BRAZO:
            continue
        codo_arriba = k[codo][1] < k[hombro][1]
        sobre_cabeza = k[muneca][1] < y_cabeza - SOBRE_CABEZA * ancho
        if codo_arriba and sobre_cabeza:
            return True
    return False


def _y_promedio(p: Persona, indices) -> float | None:
    ys = [p.puntos[i][1] for i in indices if p.puntos_conf[i] >= CONF_PUNTO]
    return sum(ys) / len(ys) if ys else None


def esta_de_pie(p: Persona) -> bool:
    """Distingue de pie / sentado con los puntos del cuerpo (como el filtro del curso de CVZone).

    Sentado, el muslo queda casi horizontal y en la imagen se ve corto; de pie se ve largo,
    parecido al torso. Si las piernas están tapadas por la mesa se usa la forma de la caja.
    """
    hombros = _y_promedio(p, (HOMBRO_IZQ, HOMBRO_DER))
    caderas = _y_promedio(p, (CADERA_IZQ, CADERA_DER))
    if hombros is not None and caderas is not None and caderas - hombros > 5:
        torso = caderas - hombros
        rodillas = _y_promedio(p, (RODILLA_IZQ, RODILLA_DER))
        tobillos = _y_promedio(p, (TOBILLO_IZQ, TOBILLO_DER))
        if tobillos is not None and tobillos - caderas > PIERNA_DE_PIE * torso:
            return True
        if rodillas is not None:
            return rodillas - caderas > MUSLO_DE_PIE * torso
    x1, y1, x2, y2 = p.caja
    return (y2 - y1) / max(x2 - x1, 1.0) >= ASPECTO_DE_PIE


def es_mozo(frame: np.ndarray, p: Persona, cfg_mozo: dict) -> bool:
    """El mozo se reconoce por el color de su uniforme en la zona del torso."""
    h, w = frame.shape[:2]
    c, k = p.puntos_conf, p.puntos
    torso = [k[i] for i in (HOMBRO_IZQ, HOMBRO_DER, CADERA_IZQ, CADERA_DER) if c[i] >= CONF_PUNTO]
    if len(torso) >= 3:
        xs, ys = [t[0] for t in torso], [t[1] for t in torso]
        x1, x2, y1, y2 = min(xs), max(xs), min(ys), max(ys)
        if y2 - y1 < 10:  # caderas tapadas por la mesa: usar desde hombros hacia abajo
            y2 = y1 + (p.caja[3] - p.caja[1]) * 0.35
    else:
        bx1, by1, bx2, by2 = p.caja
        bw, bh = bx2 - bx1, by2 - by1
        x1, x2, y1, y2 = bx1 + bw * .25, bx2 - bw * .25, by1 + bh * .25, by1 + bh * .6
    x1, x2 = int(max(0, x1)), int(min(w, x2))
    y1, y2 = int(max(0, y1)), int(min(h, y2))
    if x2 - x1 < 5 or y2 - y1 < 5:
        return False
    hsv = cv2.cvtColor(frame[y1:y2, x1:x2], cv2.COLOR_BGR2HSV)
    mascara = cv2.inRange(hsv, np.array(cfg_mozo["hsv_min"]), np.array(cfg_mozo["hsv_max"]))
    return mascara.mean() / 255 >= cfg_mozo["proporcion_minima"]


def _distancia(poligono: np.ndarray, p: Persona) -> float:
    """Distancia (px) de la persona a la mesa: positiva si está dentro, negativa si está afuera."""
    x1, y1, x2, y2 = p.caja
    cx = (x1 + x2) / 2
    puntos = [(cx, y1 + (y2 - y1) * 0.6), (cx, y2), (x1, y1 + (y2 - y1) * 0.5), (x2, y1 + (y2 - y1) * 0.5)]
    return max(cv2.pointPolygonTest(poligono, (float(x), float(y)), True) for x, y in puntos)


def senales_por_mesa(frame, det: Detecciones, mesas: list[dict], cfg: dict,
                     ocupadas: set | None = None) -> dict:
    """Devuelve {id_mesa: {clientes, de_pie, mano, mozo, objetos}} para el cuadro actual.

    Con `personas.filtro_de_pie` activo, solo cuentan como clientes las personas sentadas:
    quien está de pie junto a la mesa (un mesero sin chaleco, alguien que pasa) no ocupa la mesa.
    `ocupadas` son las mesas que ya tienen clientes según la máquina de estados: sirve para
    reconocer al mozo aunque en ese cuadro tape a los clientes.
    """
    filtro_de_pie = cfg.get("personas", {}).get("filtro_de_pie", True)
    de_pie_es_mozo = cfg["mozo"].get("de_pie_es_mozo", False)
    senales = {m["id"]: {"clientes": 0, "de_pie": 0, "mano": False, "mozo": False, "objetos": 0,
                         "objetos_det": []}
               for m in mesas}

    for p in det.personas:
        x1, y1, x2, y2 = p.caja
        cx = (x1 + x2) / 2
        p.es_mozo = es_mozo(frame, p, cfg["mozo"])
        p.de_pie = esta_de_pie(p)
        p.mano_levantada = (not p.es_mozo) and not (filtro_de_pie and p.de_pie) and mano_levantada(p)
        # Puntos de prueba: el torso de alguien sentado; los pies solo si está parado junto a la mesa.
        # Con los pies, alguien sentado en una mesa del fondo "caía" en la mesa de adelante
        # (su silla toca el borde superior del polígono) y la marcaba ocupada sin nadie.
        puntos = [(cx, y1 + (y2 - y1) * 0.6)]
        if p.de_pie or p.es_mozo:
            puntos.append((cx, y2))
        for m in mesas:
            if any(_dentro(m["poligono"], x, y) for x, y in puntos):
                p.mesa = m["id"]
                s = senales[m["id"]]
                if p.es_mozo:
                    s["mozo"] = True
                elif filtro_de_pie and p.de_pie:
                    s["de_pie"] += 1
                else:
                    s["clientes"] += 1
                    s["mano"] = s["mano"] or p.mano_levantada
                break

    # Visita del mozo: alguien con uniforme, o de pie (meseros sin uniforme de color),
    # dentro o AL LADO de una mesa con clientes. Se asigna a la mesa ocupada más cercana.
    if ocupadas is None:
        ocupadas = {i for i, s in senales.items() if s["clientes"]}
    margen_rel = cfg["mozo"].get("margen_mesa", 0.25)
    for p in det.personas:
        if not (p.es_mozo or (de_pie_es_mozo and p.de_pie)):
            continue
        mejor = None
        for m in mesas:
            if m["id"] not in ocupadas:
                continue
            xs, ys = m["poligono"][:, 0], m["poligono"][:, 1]
            margen = margen_rel * max(xs.max() - xs.min(), ys.max() - ys.min())
            d = _distancia(m["poligono"], p)
            if d >= -margen and (mejor is None or d > mejor[0]):
                mejor = (d, m["id"])
        if mejor:
            senales[mejor[1]]["mozo"] = True
            p.es_mozo, p.mesa = True, mejor[1]

    for o in det.objetos:
        cx, cy = (o.caja[0] + o.caja[2]) / 2, (o.caja[1] + o.caja[3]) / 2
        for m in mesas:
            if _dentro(m["poligono"], cx, cy):
                o.mesa = m["id"]
                senales[m["id"]]["objetos"] += 1
                senales[m["id"]]["objetos_det"].append(o)
                break
    return senales
