"""Aplicación instalable: manifiesto, página sin conexión y trabajador que guarda lo necesario para terreno."""
import json
from hashlib import sha256

from django.conf import settings
from django.contrib.auth.models import AnonymousUser
from django.http import HttpResponse, JsonResponse
from django.shortcuts import render
from django.templatetags.static import static
from django.urls import reverse
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET

# Cabecera con que el servidor autoriza guardar una página en el teléfono («si») o manda borrarla («no»).
SIN_CONEXION = "X-Sin-Conexion"

ARCHIVOS = ("estilo.css", "htmx.min.js", "avisos.js", "cola.js", "terreno.js", "logo-maipu.svg", "icono-192.png",
            "fuentes/rubik-latin-400-normal.woff2", "fuentes/rubik-latin-500-normal.woff2",
            "fuentes/rubik-latin-700-normal.woff2")


class ErroresSinConexion:
    """Un 403 o 404 nuestro manda borrar la copia del teléfono; el de un proxy ajeno, que no lleva la cabecera, no."""

    def __init__(self, siguiente):
        self._siguiente = siguiente

    def __call__(self, peticion):
        respuesta = self._siguiente(peticion)
        if respuesta.status_code in (403, 404):
            respuesta.setdefault(SIN_CONEXION, "no")
        return respuesta


@require_GET
@never_cache
def trabajador(peticion):
    archivos = [static(f"operacion/{a}") for a in ARCHIVOS] + [reverse("sin_conexion")]
    contexto = {"archivos": json.dumps(archivos), "horas": settings.OPERACION["HORAS_SIN_CONEXION"]}
    cuerpo = render(peticion, "operacion/sw.js", contexto).content
    version = sha256(cuerpo).hexdigest()[:12]
    return HttpResponse(cuerpo.replace(b"__VERSION__", version.encode()), content_type="text/javascript")


@require_GET
def manifiesto(_peticion):
    def icono(archivo, lado, uso):
        return {"src": static(f"operacion/{archivo}"), "sizes": f"{lado}x{lado}", "type": "image/png", "purpose": uso}
    return JsonResponse({
        "name": f"Emergencias {settings.COMUNA}", "short_name": "Emergencias", "lang": "es-CL", "id": "/",
        "start_url": "/", "scope": "/", "display": "standalone", "background_color": "#EEF1F6",
        "theme_color": "#10174A",
        "icons": [icono("icono-192.png", 192, "any"), icono("icono-512.png", 512, "any"),
                  icono("icono-512.png", 512, "maskable")],
    }, content_type="application/manifest+json")


@require_GET
def sin_conexion(peticion):
    # Queda guardada en el teléfono: no debe llevar nada de quien estaba conectado.
    anonimo = {"user": AnonymousUser(), "es_terreno": False, "es_gestion": False}
    return render(peticion, "operacion/sin_conexion.html", anonimo)
