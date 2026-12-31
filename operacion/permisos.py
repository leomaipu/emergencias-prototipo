"""Dos perfiles, por grupo de Django. Cuando se conecte ingreso-directorio, los grupos vendrán del AD."""
from functools import wraps

from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied

GESTION = "gestion"
TERRENO = "terreno"


def tiene(usuario, grupo: str) -> bool:
    return usuario.is_active and usuario.groups.filter(name=grupo).exists()


def exige(grupo: str):
    def decorador(vista):
        @login_required
        @wraps(vista)
        def envuelta(peticion, *args, **kwargs):
            if not tiene(peticion.user, grupo):
                raise PermissionDenied
            return vista(peticion, *args, **kwargs)
        return envuelta
    return decorador


def perfil(peticion) -> dict:
    usuario = getattr(peticion, "user", None)
    if usuario is None or not usuario.is_authenticated:
        return {}
    grupos = set(usuario.groups.values_list("name", flat=True))
    return {"es_gestion": GESTION in grupos, "es_terreno": TERRENO in grupos}
