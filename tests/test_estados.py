"""Prueba de la máquina de estados simulando un ciclo completo de una mesa (sin cámara).

Uso: python -m tests.test_estados
"""
from mesavision.estado_mesas import (ATENDIDA, ESPERANDO, LIBRE, LLAMANDO, POR_LIMPIAR,
                                     SIN_ATENCION, Mesa, NARANJA, ROJO)

T = {"confirmar_llegada": 2, "confirmar_salida": 4, "mano_levantada": 1.0, "visita_mozo": 1.5,
     "mesa_limpia": 3, "espera_naranja": 15, "espera_rojo": 30, "sin_atencion": 40}


def senal(clientes=0, mano=False, mozo=False, objetos=0):
    return {"clientes": clientes, "mano": mano, "mozo": mozo, "objetos": objetos}


def correr(mesa, t0, t1, s, dt=0.25):
    eventos, t = [], t0
    while t <= t1:
        eventos += mesa.actualizar(s, t)
        t = round(t + dt, 2)
    return eventos


def main():
    m = Mesa(1, "Mesa 1", T)
    correr(m, 0, 1, senal())
    assert m.estado == LIBRE

    correr(m, 1, 4, senal(clientes=2))
    assert m.estado == ESPERANDO, m.estado
    correr(m, 4, 22, senal(clientes=2))
    assert m.color(22) == NARANJA
    ev = correr(m, 22, 40, senal(clientes=2))
    assert m.color(40) == ROJO and any(e["evento"] == "alerta" for e in ev)

    ev = correr(m, 40, 43, senal(clientes=2, mozo=True))
    assert m.estado == ATENDIDA
    assert any(e["detalle"] == "tiempo_primera_atencion" for e in ev)

    correr(m, 43, 50, senal(clientes=2))
    correr(m, 50, 52, senal(clientes=2, mano=True))
    assert m.estado == LLAMANDO
    ev = correr(m, 52, 55, senal(clientes=2, mozo=True))
    assert m.estado == ATENDIDA and any(e["detalle"] == "tiempo_respuesta_llamado" for e in ev)

    correr(m, 55, 100, senal(clientes=2))
    assert m.estado == SIN_ATENCION, m.estado
    correr(m, 100, 103, senal(clientes=2, mozo=True))
    assert m.estado == ATENDIDA

    ev = correr(m, 103, 110, senal(objetos=3))
    assert m.estado == POR_LIMPIAR and any(e["detalle"] == "tiempo_ocupacion" for e in ev)
    ev = correr(m, 110, 115, senal())
    assert m.estado == LIBRE and any(e["detalle"] == "tiempo_limpieza" for e in ev)

    # Un parpadeo corto del detector no debe cambiar el estado
    correr(m, 115, 115.5, senal(clientes=1))
    correr(m, 115.75, 118, senal())
    assert m.estado == LIBRE
    print("OK: ciclo completo LIBRE -> ESPERANDO -> ATENDIDA -> LLAMANDO -> SIN_ATENCION -> POR_LIMPIAR -> LIBRE")


if __name__ == "__main__":
    main()
