"""Detección con YOLOv8: personas con sus puntos del cuerpo (pose) y objetos sobre las mesas."""
from dataclasses import dataclass, field

import numpy as np
from ultralytics import YOLO

# Índices de los puntos del cuerpo (formato COCO de YOLOv8-pose)
NARIZ, HOMBRO_IZQ, HOMBRO_DER, MUNECA_IZQ, MUNECA_DER, CADERA_IZQ, CADERA_DER = 0, 5, 6, 9, 10, 11, 12
RODILLA_IZQ, RODILLA_DER, TOBILLO_IZQ, TOBILLO_DER = 13, 14, 15, 16
OJO_IZQ, OJO_DER, OREJA_IZQ, OREJA_DER, CODO_IZQ, CODO_DER = 1, 2, 3, 4, 7, 8


@dataclass
class Persona:
    caja: np.ndarray            # x1, y1, x2, y2
    confianza: float
    puntos: np.ndarray          # (17, 2) coordenadas x, y
    puntos_conf: np.ndarray     # (17,) confianza de cada punto
    mano_levantada: bool = False
    es_mozo: bool = False
    de_pie: bool = False
    mesa: int | None = None


@dataclass
class Objeto:
    caja: np.ndarray
    clase: str
    confianza: float
    mesa: int | None = None
    fijo: bool = False          # parte de la mesa (servilletero, cartel): no cuenta para limpiar


@dataclass
class Detecciones:
    personas: list[Persona] = field(default_factory=list)
    objetos: list[Objeto] = field(default_factory=list)


def _iou(a, b) -> float:
    x1, y1, x2, y2 = max(a[0], b[0]), max(a[1], b[1]), min(a[2], b[2]), min(a[3], b[3])
    inter = max(0.0, x2 - x1) * max(0.0, y2 - y1)
    union = (a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - inter
    return inter / union if union > 0 else 0.0


class Detector:
    def __init__(self, cfg: dict):
        m = cfg["modelos"]
        self.dispositivo = cfg.get("dispositivo", 0)
        self.imgsz = m.get("tamano_imagen", 640)
        self.conf_personas = m.get("confianza_personas", 0.45)
        self.conf_objetos = m.get("confianza_objetos", 0.3)
        self.modelo_pose = YOLO(m["pose"])
        self.modelo_det = YOLO(m["deteccion"])
        nombres = self.modelo_det.names
        buscadas = set(cfg["objetos_mesa"])
        self.clases_objetos = [i for i, n in nombres.items() if n in buscadas]
        self.nombres = nombres
        # Confirmar personas con el segundo modelo: el de pose a veces "ve" una persona en sillas vacías
        self.confirmar = m.get("confirmar_personas", True)
        self.clase_persona = next(i for i, n in nombres.items() if n == "person")
        self.conf_confirmar = m.get("confianza_confirmar", 0.15)
        self.conf_solo_deteccion = m.get("confianza_solo_deteccion", 0.5)

    def detectar(self, frame: np.ndarray) -> Detecciones:
        det = Detecciones()
        r = self.modelo_pose.predict(frame, conf=self.conf_personas, imgsz=self.imgsz,
                                     device=self.dispositivo, verbose=False)[0]
        if r.boxes is not None and len(r.boxes):
            cajas = r.boxes.xyxy.cpu().numpy()
            confs = r.boxes.conf.cpu().numpy()
            kxy = r.keypoints.xy.cpu().numpy()
            kconf = (r.keypoints.conf.cpu().numpy() if r.keypoints.conf is not None
                     else np.ones(kxy.shape[:2]))
            for c, cf, p, pc in zip(cajas, confs, kxy, kconf):
                det.personas.append(Persona(c, float(cf), p, pc))

        clases = self.clases_objetos + ([self.clase_persona] if self.confirmar else [])
        conf_min = min(self.conf_objetos, self.conf_confirmar) if self.confirmar else self.conf_objetos
        r = self.modelo_det.predict(frame, conf=conf_min, imgsz=self.imgsz,
                                    classes=clases, device=self.dispositivo, verbose=False)[0]
        personas_det = []
        if r.boxes is not None and len(r.boxes):
            for c, cf, k in zip(r.boxes.xyxy.cpu().numpy(), r.boxes.conf.cpu().numpy(),
                                r.boxes.cls.cpu().numpy().astype(int)):
                if k == self.clase_persona:
                    personas_det.append((c, float(cf)))
                elif cf >= self.conf_objetos:
                    det.objetos.append(Objeto(c, self.nombres[k], float(cf)))

        if self.confirmar:
            confirmadas, usadas = [], set()
            for p in det.personas:
                mejor = max(range(len(personas_det)), key=lambda i: _iou(p.caja, personas_det[i][0]), default=None)
                if mejor is not None and _iou(p.caja, personas_det[mejor][0]) >= 0.3:
                    confirmadas.append(p)
                    usadas.add(mejor)
            # Personas que solo vio el detector (lejos o a contraluz): sin puntos del cuerpo
            for i, (c, cf) in enumerate(personas_det):
                if i not in usadas and cf >= self.conf_solo_deteccion and \
                        all(_iou(c, p.caja) < 0.3 for p in confirmadas):
                    confirmadas.append(Persona(c, cf, np.zeros((17, 2)), np.zeros(17)))
            det.personas = confirmadas
        return det
