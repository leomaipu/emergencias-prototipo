"""Valkey es un apoyo, no un requisito: si cae, se pierden topes y caché, pero los vecinos pueden seguir pidiendo."""
import logging
from functools import wraps

from django.core.cache.backends.redis import RedisCache
from redis.exceptions import RedisError

registro = logging.getLogger(__name__)


def _tolera(nombre: str, al_fallar):
    original = getattr(RedisCache, nombre)

    @wraps(original)
    def metodo(self, *args, **kwargs):
        try:
            return original(self, *args, **kwargs)
        except RedisError as error:
            registro.error("Valkey no responde (%s en %s)", type(error).__name__, nombre)
            return al_fallar(*args, **kwargs)
    return metodo


class CacheTolerante(RedisCache):
    get = _tolera("get", lambda clave, default=None, **_: default)
    set = _tolera("set", lambda *_, **__: None)
    add = _tolera("add", lambda *_, **__: False)
    incr = _tolera("incr", lambda *_, **__: 0)
