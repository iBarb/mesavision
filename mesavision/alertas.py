"""Alertas: sonido en la laptop y, opcionalmente, mensaje por Telegram."""
import threading

import requests

try:
    import winsound
except ImportError:  # no es Windows
    winsound = None

MENSAJES = {
    "LLAMANDO": "✋ {mesa}: un cliente está llamando al mozo",
    "SIN_ATENCION": "⏰ {mesa}: lleva mucho tiempo sin atención",
    "POR_LIMPIAR": "🧽 {mesa}: necesita limpieza",
    "espera_larga": "🔴 {mesa}: los clientes llevan mucho tiempo esperando la primera atención",
}


class Alertas:
    def __init__(self, cfg: dict):
        self.sonido = cfg.get("sonido", True) and winsound is not None
        self.token = cfg.get("telegram_token") or ""
        self.chat = cfg.get("telegram_chat_id") or ""

    def procesar(self, eventos: list[dict], nombres: dict[int, str]):
        for e in eventos:
            clave = None
            if e["evento"] == "cambio_estado":
                clave = e["detalle"].split("->")[1]
            elif e["evento"] == "alerta":
                clave = e["detalle"]
            if clave in MENSAJES:
                texto = MENSAJES[clave].format(mesa=nombres.get(e["mesa"], f"Mesa {e['mesa']}"))
                threading.Thread(target=self._enviar, args=(texto, clave), daemon=True).start()

    def _enviar(self, texto: str, clave: str):
        if self.sonido:
            frecuencia = 1500 if clave == "LLAMANDO" else 900
            winsound.Beep(frecuencia, 250)
            winsound.Beep(frecuencia, 250)
        if self.token and self.chat:
            try:
                requests.post(f"https://api.telegram.org/bot{self.token}/sendMessage",
                              data={"chat_id": self.chat, "text": texto}, timeout=5)
            except requests.RequestException:
                pass
