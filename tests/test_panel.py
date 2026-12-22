"""Pruebas de lo que usa el panel web: filtro de pie/sentado, conteo estable, visitas e historial SQLite.

Uso: python -m tests.test_panel
"""
import os
import tempfile

import numpy as np

from mesavision.detector import Persona
from mesavision.estado_mesas import ConteoEstable, Mesa
from mesavision.historial import Historial
from mesavision.reglas import esta_de_pie

T = {"confirmar_llegada": 2, "confirmar_salida": 4, "mano_levantada": 1.0, "visita_mozo": 1.5,
     "mesa_limpia": 3, "espera_naranja": 15, "espera_rojo": 30, "sin_atencion": 40}


def persona(hombro_y, cadera_y, rodilla_y=None, tobillo_y=None, caja=(100, 50, 160, 300)):
    """Persona de prueba: solo importan las alturas (y) de hombros, caderas, rodillas y tobillos."""
    puntos = np.zeros((17, 2))
    conf = np.zeros(17)
    for i, y in ((5, hombro_y), (6, hombro_y), (11, cadera_y), (12, cadera_y),
                 (13, rodilla_y), (14, rodilla_y), (15, tobillo_y), (16, tobillo_y)):
        if y is not None:
            puntos[i] = (130, y)
            conf[i] = 0.9
    return Persona(np.array(caja, float), 0.9, puntos, conf)


def probar_de_pie():
    # De pie: el muslo (cadera -> rodilla) mide casi lo mismo que el torso
    assert esta_de_pie(persona(100, 200, rodilla_y=290, tobillo_y=380))
    # Sentado: el muslo casi horizontal se ve corto
    assert not esta_de_pie(persona(100, 200, rodilla_y=225))
    # Piernas tapadas por la mesa: decide la forma de la caja
    assert not esta_de_pie(persona(100, 200, caja=(100, 80, 200, 260)))    # ancha -> sentado
    assert esta_de_pie(persona(100, 200, caja=(100, 20, 160, 300)))        # muy alta -> de pie
    print("OK: filtro de pie / sentado")


def probar_conteo_estable():
    c = ConteoEstable(2.0)
    t, valor = 0.0, 0
    for n in [3, 3, 3, 2, 3, 3, 4, 3, 3, 3]:   # el detector pierde o duplica a alguien un cuadro
        valor = c.actualizar(n, t)
        t += 0.2
    assert valor == 3, valor
    print("OK: conteo estable de clientes")


def correr(m, t0, t1, clientes=0, mozo=False, dt=0.25):
    ev, t = [], t0
    while t <= t1:
        ev += m.actualizar({"clientes": clientes, "mano": False, "mozo": mozo, "objetos": 0}, t)
        t = round(t + dt, 2)
    return ev


def probar_visita_e_historial():
    m = Mesa(3, "Mesa 3", T)
    correr(m, 0, 4, clientes=2)
    correr(m, 4, 10, clientes=3)
    correr(m, 10, 12, clientes=3, mozo=True)
    ev = correr(m, 12, 20, clientes=0)
    visitas = [e for e in ev if e["evento"] == "visita"]
    assert len(visitas) == 1, ev
    v = visitas[0]["visita"]
    assert v["clientes"] == 3 and v["primera_atencion_s"] is not None and v["duracion_s"] > 10, v

    with tempfile.TemporaryDirectory() as carpeta:
        h = Historial(os.path.join(carpeta, "historial.db"), {3: "Mesa 3"})
        h.guardar(ev)
        r = h.resumen()
        assert r["totales"]["visitas"] == 1 and r["totales"]["clientes"] == 3, r
        assert h.ultimas_visitas()[0]["nombre_mesa"] == "Mesa 3"
        assert len(h.ultimos_eventos()) == len(ev)
        h.cerrar()
    print("OK: visita registrada en el historial SQLite")


def probar_objetos_fijos():
    from mesavision.detector import Objeto
    from mesavision.estado_mesas import LIBRE, POR_LIMPIAR

    def senal(clientes=0, objetos=()):
        return {"clientes": clientes, "mano": False, "mozo": False, "objetos": len(objetos),
                "objetos_det": [Objeto(np.array(c, float), "cup", 0.3) for c in objetos]}

    servilletero = (574, 485, 597, 520)
    plato = (620, 540, 680, 580)
    m = Mesa(5, "Mesa 5", T)
    t = 0.0
    # Mesa limpia: el detector ve el servilletero a ratos (como "cup") -> no debe pedir limpieza
    for i in range(80):
        m.actualizar(senal(objetos=[servilletero] if i % 4 == 0 else []), t)
        t += 0.25
    assert m.estado == LIBRE and len(m.fijos) == 1, (m.estado, m.fijos)
    # Llegan clientes, comen y se van dejando un plato -> sí debe pedir limpieza
    for _ in range(40):
        m.actualizar(senal(clientes=2, objetos=[servilletero, plato]), t)
        t += 0.25
    for _ in range(40):
        m.actualizar(senal(objetos=[servilletero, plato]), t)
        t += 0.25
    assert m.estado == POR_LIMPIAR and m.objetos == 1, (m.estado, m.objetos)
    # Retiran el plato (el servilletero queda) -> vuelve a LIBRE
    for _ in range(30):
        m.actualizar(senal(objetos=[servilletero]), t)
        t += 0.25
    assert m.estado == LIBRE, m.estado
    print("OK: el servilletero no pide limpieza; el plato que queda sí")


def probar_mozo_al_lado():
    from mesavision.detector import Detecciones
    from mesavision.reglas import senales_por_mesa

    mesa = {"id": 3, "nombre": "Mesa 3",
            "poligono": np.array([[885, 300], [1080, 300], [1080, 482], [885, 482]], np.int32)}
    cfg = {"mozo": {"hsv_min": [22, 90, 110], "hsv_max": [45, 255, 255], "proporcion_minima": 0.18,
                    "de_pie_es_mozo": True, "margen_mesa": 0.25},
           "personas": {"filtro_de_pie": True}}
    frame = np.zeros((720, 1280, 3), np.uint8)
    # Mesero de pie al costado izquierdo de la mesa (fuera del contorno), como en el video de CCTV
    mesero = persona(220, 330, rodilla_y=410, tobillo_y=475, caja=(760, 186, 880, 475))
    s = senales_por_mesa(frame, Detecciones(personas=[mesero]), [mesa], cfg, ocupadas={3})
    assert s[3]["mozo"] and mesero.es_mozo, s
    # La misma persona junto a una mesa sin clientes no es una visita
    s = senales_por_mesa(frame, Detecciones(personas=[mesero]), [mesa], cfg, ocupadas=set())
    assert not s[3]["mozo"], s
    print("OK: el mozo que atiende al costado de una mesa ocupada cuenta como visita")


def probar_mano_levantada():
    from mesavision.reglas import mano_levantada

    def sentado(muneca, codo, cara=True):
        """Persona sentada de 200 px de alto: hombros en y=150 (x 120 y 180), caderas en y=250.
        muneca y codo: (x, y) del brazo derecho. cara=False: de espaldas, sin nariz ni ojos."""
        puntos = np.zeros((17, 2))
        conf = np.zeros(17)
        valores = {5: (120, 150), 6: (180, 150), 11: (125, 250), 12: (175, 250), 8: codo, 10: muneca}
        if cara:
            valores.update({0: (150, 115), 1: (143, 108), 2: (157, 108)})
        for i, xy in valores.items():
            puntos[i], conf[i] = xy, 0.9
        return Persona(np.array((90, 50, 210, 250), float), 0.9, puntos, conf)

    # Brazo levantado de verdad: codo sobre el hombro y mano por encima de la cabeza
    assert mano_levantada(sentado(muneca=(200, 40), codo=(195, 100)))
    assert mano_levantada(sentado(muneca=(200, 40), codo=(195, 100), cara=False))
    # Tomar un trago: mano en la boca, codo abajo
    assert not mano_levantada(sentado(muneca=(155, 120), codo=(190, 185)))
    # Tocarse o rascarse la cabeza: mano a la altura de la cabeza, no por encima
    assert not mano_levantada(sentado(muneca=(160, 95), codo=(200, 130), cara=False))
    # Gesticular al hablar: mano un poco sobre el hombro, codo abajo
    assert not mano_levantada(sentado(muneca=(210, 135), codo=(200, 190)))
    print("OK: mano levantada sí; tomar un trago, tocarse la cabeza o gesticular no")


if __name__ == "__main__":
    probar_mano_levantada()
    probar_de_pie()
    probar_conteo_estable()
    probar_visita_e_historial()
    probar_objetos_fijos()
    probar_mozo_al_lado()
