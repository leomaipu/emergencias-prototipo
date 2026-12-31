"""Cabeceras de seguridad. La política no admite ningún origen externo ni código en línea."""

from django.conf import settings
from django.http import HttpResponse
from django.urls import reverse

POLITICA = "; ".join((
    "default-src 'none'", "script-src 'self'", "style-src 'self'", "img-src 'self'", "font-src 'self'",
    "connect-src 'self'", "manifest-src 'self'", "form-action 'self'", "base-uri 'none'", "frame-ancestors 'none'",
))


class PoliticaDeContenido:
    def __init__(self, siguiente):
        self._siguiente = siguiente

    def __call__(self, peticion):
        respuesta = self._siguiente(peticion)
        respuesta.setdefault("Content-Security-Policy", POLITICA)
        respuesta.setdefault("Permissions-Policy", "geolocation=(), microphone=(), camera=(self)")
        if hasattr(peticion, "user") and peticion.user.is_authenticated:
            respuesta.setdefault("Cache-Control", "private, no-store")
        return respuesta


class EntradaDesdeHtmx:
    """Si la sesión venció, HTMX debe cargar la página de entrada completa y no incrustarla en la actual."""

    def __init__(self, siguiente):
        self._siguiente = siguiente

    def __call__(self, peticion):
        respuesta = self._siguiente(peticion)
        entrada = reverse(settings.LOGIN_URL)
        if (peticion.headers.get("HX-Request") == "true" and respuesta.status_code == 302
                and respuesta.url.startswith(entrada)):
            return HttpResponse(status=204, headers={"HX-Redirect": entrada})
        return respuesta
