"""Acceso al panel web: desde el enlace público (Tailscale) solo se puede ver, no cambiar nada."""


def es_publica(scope) -> bool:
    """True si la petición llegó por el proxy de Tailscale, que siempre agrega X-Forwarded-For.
    Desde esta PC (localhost) o la red Wi-Fi (--red) se entra directo, sin esa cabecera."""
    return any(nombre == b"x-forwarded-for" for nombre, _ in scope["headers"])


class SoloVerDesdeFuera:
    """Middleware ASGI: por el enlace público solo pasan las lecturas (GET/HEAD); el resto responde 403."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http" and scope["method"] not in ("GET", "HEAD") and es_publica(scope):
            await send({"type": "http.response.start", "status": 403,
                        "headers": [(b"content-type", b"application/json")]})
            await send({"type": "http.response.body", "body": b'{"error": "Desde el enlace publico solo se puede ver"}'})
            return
        await self.app(scope, receive, send)
