"""Topes por ventana de tiempo, compartidos entre procesos en Valkey."""
from ipaddress import ip_address

from django.conf import settings
from django.core.cache import cache


def ip_de(peticion) -> str:
    """IP de quien llama. X-Forwarded-For solo vale lo que agregaron nuestros proxies: se cuenta desde la derecha."""
    saltos = settings.PROXIES_DE_CONFIANZA
    cadena = [x.strip() for x in peticion.META.get("HTTP_X_FORWARDED_FOR", "").split(",")]
    if saltos and len(cadena) >= saltos:
        try:
            return str(ip_address(cadena[-saltos]))
        except ValueError:
            pass
    return peticion.META["REMOTE_ADDR"]


def cuenta(clave: str) -> int:
    return cache.get(f"tope:{clave}", 0)


def suma(clave: str, segundos: int) -> int:
    cache.add(f"tope:{clave}", 0, segundos)
    try:
        return cache.incr(f"tope:{clave}")
    except ValueError:  # venció entre las dos llamadas
        cache.set(f"tope:{clave}", 1, segundos)
        return 1
