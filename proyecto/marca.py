from django.conf import settings


def marca(_peticion) -> dict:
    return {"municipio": settings.MUNICIPIO, "comuna": settings.COMUNA}
