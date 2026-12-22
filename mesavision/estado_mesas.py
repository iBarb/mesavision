"""Máquina de estados de cada mesa con temporizadores y filtro anti-parpadeo."""
from collections import Counter, deque
from dataclasses import dataclass, field

LIBRE = "LIBRE"
ESPERANDO = "ESPERANDO"
ATENDIDA = "ATENDIDA"
LLAMANDO = "LLAMANDO"
SIN_ATENCION = "SIN_ATENCION"
POR_LIMPIAR = "POR_LIMPIAR"

NOMBRES = {
    LIBRE: "Libre", ESPERANDO: "Esperando", ATENDIDA: "Atendida",
    LLAMANDO: "Llamando al mozo", SIN_ATENCION: "Sin atencion", POR_LIMPIAR: "Por limpiar",
}

# Colores en BGR (OpenCV)
VERDE, AMARILLO, NARANJA, ROJO = (80, 200, 60), (0, 215, 255), (0, 140, 255), (40, 40, 230)
AZUL, MORADO = (220, 140, 40), (200, 60, 160)


class ConteoEstable:
    """Cuántas personas hay en la mesa, sin saltos: el valor más repetido en la ventana reciente.

    El detector a veces pierde a alguien un cuadro o lo duplica; la moda de los últimos
    segundos da un número firme ("locked count").
    """

    def __init__(self, ventana_s: float = 2.0):
        self.ventana = ventana_s
        self._muestras: deque = deque()

    def actualizar(self, n: int, t: float) -> int:
        self._muestras.append((t, n))
        while self._muestras and t - self._muestras[0][0] > self.ventana:
            self._muestras.popleft()
        cuenta = Counter(v for _, v in self._muestras)
        mayor = max(cuenta.values())
        return max(v for v, c in cuenta.items() if c == mayor)  # en empate, el número mayor


def _cerca_de(caja, fijas, margen: float = 0.5) -> bool:
    """El centro de la caja cae dentro de alguna caja fija agrandada un 50% (el detector la mueve un poco)."""
    cx, cy = (caja[0] + caja[2]) / 2, (caja[1] + caja[3]) / 2
    for f in fijas:
        mx = max((f[2] - f[0]) * margen, 15)
        my = max((f[3] - f[1]) * margen, 15)
        if f[0] - mx <= cx <= f[2] + mx and f[1] - my <= cy <= f[3] + my:
            return True
    return False


class Filtro:
    """Una señal booleana solo cambia si se mantiene un tiempo (evita parpadeos del detector)."""

    def __init__(self, t_encender: float, t_apagar: float):
        self.t_on, self.t_off = t_encender, t_apagar
        self.valor = False
        self._desde = None

    def actualizar(self, crudo: bool, t: float) -> bool:
        if crudo == self.valor:
            self._desde = None
        else:
            if self._desde is None:
                self._desde = t
            if t - self._desde >= (self.t_on if crudo else self.t_off):
                self.valor, self._desde = crudo, None
        return self.valor


@dataclass
class Mesa:
    id: int
    nombre: str
    tiempos: dict
    estado: str = LIBRE
    desde: float = 0.0              # cuándo entró al estado actual
    llegada: float | None = None    # cuándo se sentaron los clientes
    ultima_visita: float | None = None
    clientes: int = 0               # conteo estable de clientes sentados
    de_pie: int = 0                 # personas de pie junto a la mesa en este cuadro
    objetos: int = 0
    # Datos de la visita en curso (se guardan en el historial cuando los clientes se van)
    visita_max_clientes: int = 0
    visita_primera_atencion: float | None = None
    visita_llamados: int = 0
    mano: bool = False
    mozo: bool = False
    alerta_roja_enviada: bool = False
    f_ocupada: Filtro = field(init=False)
    f_mano: Filtro = field(init=False)
    f_mozo: Filtro = field(init=False)
    f_objetos: Filtro = field(init=False)
    conteo: ConteoEstable = field(init=False)
    fijos: list = field(default_factory=list)   # cajas de los objetos que son parte de la mesa

    def __post_init__(self):
        t = self.tiempos
        self.f_ocupada = Filtro(t["confirmar_llegada"], t["confirmar_salida"])
        self.f_mano = Filtro(t["mano_levantada"], 0.5)
        self.f_mozo = Filtro(t["visita_mozo"], 1.0)
        self.f_objetos = Filtro(1.0, t["mesa_limpia"])
        self.conteo = ConteoEstable(t.get("ventana_conteo", 2.0))

    # ------------------------------------------------------------------
    def actualizar(self, senal: dict, t: float) -> list[dict]:
        """Recibe las señales del cuadro y devuelve los eventos ocurridos."""
        self.clientes = self.conteo.actualizar(senal["clientes"], t)
        self.de_pie = senal.get("de_pie", 0)
        self.objetos = self._contar_objetos(senal)
        # Se usa el conteo estable: una detección suelta (una silla vacía que el detector confunde
        # un cuadro de cada tres) ya no basta para ocupar la mesa ni para mantenerla ocupada.
        ocupada = self.f_ocupada.actualizar(self.clientes > 0, t)
        self.mano = self.f_mano.actualizar(senal["mano"], t)
        self.mozo = self.f_mozo.actualizar(senal["mozo"], t)
        hay_objetos = self.f_objetos.actualizar(self.objetos > 0, t)
        ev: list[dict] = []
        e = self.estado

        if e in (LIBRE, POR_LIMPIAR):
            if ocupada:
                if e == POR_LIMPIAR:
                    ev.append(self._metrica("tiempo_limpieza", t - self.desde, t))
                self.llegada, self.ultima_visita, self.alerta_roja_enviada = t, None, False
                self.visita_max_clientes = self.clientes
                self.visita_primera_atencion, self.visita_llamados = None, 0
                ev += self._cambiar(ESPERANDO, t)
            elif e == LIBRE and hay_objetos:
                ev += self._cambiar(POR_LIMPIAR, t)
            elif e == POR_LIMPIAR and not hay_objetos:
                ev.append(self._metrica("tiempo_limpieza", t - self.desde, t))
                ev += self._cambiar(LIBRE, t)
            return ev

        # La mesa tiene clientes: ESPERANDO, ATENDIDA, LLAMANDO o SIN_ATENCION
        if not ocupada:
            if self.llegada is not None:
                ev.append(self._metrica("tiempo_ocupacion", t - self.llegada, t))
                ev.append(self._visita(t))
            self.llegada = None
            return ev + self._cambiar(POR_LIMPIAR if hay_objetos else LIBRE, t)

        self.visita_max_clientes = max(self.visita_max_clientes, self.clientes)
        if self.mozo:
            if e == ESPERANDO:
                self.visita_primera_atencion = t - self.desde
                ev.append(self._metrica("tiempo_primera_atencion", t - self.desde, t))
            elif e == LLAMANDO:
                ev.append(self._metrica("tiempo_respuesta_llamado", t - self.desde, t))
            self.ultima_visita = t
            if e != ATENDIDA:
                ev += self._cambiar(ATENDIDA, t)
            return ev

        if self.mano and e != LLAMANDO:
            self.visita_llamados += 1
            return ev + self._cambiar(LLAMANDO, t)

        if e == ESPERANDO and not self.alerta_roja_enviada and t - self.desde >= self.tiempos["espera_rojo"]:
            self.alerta_roja_enviada = True
            ev.append({"t": t, "mesa": self.id, "evento": "alerta", "detalle": "espera_larga"})

        if e == ATENDIDA and self.ultima_visita is not None and \
                t - self.ultima_visita >= self.tiempos["sin_atencion"]:
            ev += self._cambiar(SIN_ATENCION, t)
        return ev

    # ------------------------------------------------------------------
    def _cambiar(self, nuevo: str, t: float) -> list[dict]:
        anterior, self.estado, dur = self.estado, nuevo, t - self.desde
        self.desde = t
        return [{"t": t, "mesa": self.id, "evento": "cambio_estado", "detalle": f"{anterior}->{nuevo}",
                 "valor_s": round(dur, 1)}]

    def _metrica(self, nombre: str, valor: float, t: float) -> dict:
        return {"t": t, "mesa": self.id, "evento": "metrica", "detalle": nombre, "valor_s": round(valor, 1)}

    def _contar_objetos(self, senal: dict) -> int:
        """Objetos que cuentan para limpiar: no se cuentan los que ya estaban en la mesa limpia.

        Mientras la mesa está LIBRE y no hay nadie junto a ella, todo lo que el detector ve
        (servilletero, cartel con el menú, salero) se aprende como parte de la mesa.
        Lo que quede después de una visita sí cuenta, porque entonces la mesa no está LIBRE.
        """
        objetos = senal.get("objetos_det")
        if objetos is None:  # señal sin detalle (pruebas): usar el número tal cual
            return senal["objetos"]
        aprender = self.estado == LIBRE and senal["clientes"] == 0 and senal.get("de_pie", 0) == 0
        cuenta = 0
        for o in objetos:
            if _cerca_de(o.caja, self.fijos):
                o.fijo = True
            elif aprender:
                self.fijos.append(o.caja.copy())
                o.fijo = True
            else:
                cuenta += 1
        return cuenta

    def cerrar_visita(self, t: float) -> list[dict]:
        """Cierra la visita en curso (al reiniciar las mesas o cuando el video vuelve a empezar)."""
        if self.llegada is None or t < self.llegada:
            return []
        ev = [self._visita(t)]
        self.llegada = None
        return ev

    def _visita(self, t: float) -> dict:
        """Resumen de la visita que termina: se guarda en el historial (SQLite)."""
        dur = t - self.llegada
        return {"t": t, "mesa": self.id, "evento": "visita",
                "detalle": f"{self.visita_max_clientes} clientes", "valor_s": round(dur, 1),
                "visita": {"duracion_s": round(dur, 1), "clientes": self.visita_max_clientes,
                           "primera_atencion_s": (round(self.visita_primera_atencion, 1)
                                                  if self.visita_primera_atencion is not None else None),
                           "llamados": self.visita_llamados}}

    def segundos_en_estado(self, t: float) -> float:
        return max(0.0, t - self.desde)

    def color(self, t: float) -> tuple:
        if self.estado == ESPERANDO:
            s = self.segundos_en_estado(t)
            if s >= self.tiempos["espera_rojo"]:
                return ROJO
            return NARANJA if s >= self.tiempos["espera_naranja"] else AMARILLO
        return {LIBRE: VERDE, ATENDIDA: AZUL, LLAMANDO: ROJO, SIN_ATENCION: NARANJA,
                POR_LIMPIAR: MORADO}[self.estado]

    def resumen(self, t: float) -> dict:
        b, g, r = self.color(t)
        return {
            "id": self.id, "nombre": self.nombre, "estado": self.estado,
            "estado_texto": NOMBRES[self.estado], "color": f"#{r:02x}{g:02x}{b:02x}",
            "segundos_estado": round(self.segundos_en_estado(t), 1),
            "segundos_desde_llegada": round(t - self.llegada, 1) if self.llegada is not None else None,
            "clientes": self.clientes, "de_pie": self.de_pie, "objetos": self.objetos,
            "objetos_fijos": len(self.fijos),
            "mano": self.mano, "mozo": self.mozo,
        }


def tiempos_efectivos(cfg: dict, demo: bool) -> dict:
    t = dict(cfg["tiempos"])
    if demo:
        t.update(cfg.get("tiempos_demo", {}))
    return t
