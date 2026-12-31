"""Trae las solicitudes de sacos desde sistemas externos. Repetirla no duplica nada."""
import logging
from collections import Counter
from datetime import datetime, time, timedelta

from django.conf import settings
from django.contrib.auth.models import User
from django.db import IntegrityError, transaction
from django.utils import timezone

from adaptadores.arcgis import FuenteArcGis
from nucleo.dominio import ErrorDeNegocio, FuenteNoDisponible, SolicitudExterna
from nucleo.puertos import Fuente
from operacion import mapa
from operacion.models import Evento, Importacion, Solicitud

registro = logging.getLogger(__name__)
ABANDONADA = timedelta(minutes=30)
ACTUALIZABLES = ("creada", "nombre", "telefono", "direccion", "barrio", "latitud", "longitud", "ubicacion_aproximada",
                 "agua_dentro", "aguas_servidas", "electrodependiente", "movilidad_reducida")


def configurada() -> bool:
    return bool(settings.ARCGIS["CAPAS"] and settings.ARCGIS["CREDENCIAL"] and settings.ARCGIS["DESDE"])


def _fuentes() -> list[Fuente]:
    return [FuenteArcGis(capa, settings.ARCGIS["CREDENCIAL"]) for capa in settings.ARCGIS["CAPAS"]]


def _empezar(actor: User | None) -> Importacion:
    Importacion.objects.filter(estado=Importacion.Estado.EN_CURSO, iniciada__lt=timezone.now() - ABANDONADA).update(
        estado=Importacion.Estado.FALLIDA, terminada=timezone.now())
    try:
        with transaction.atomic():
            return Importacion.objects.create(actor=actor)
    except IntegrityError:
        raise ErrorDeNegocio("Ya hay una importación en curso. Espera a que termine.") from None


def importar(actor: User | None = None) -> Importacion:
    """Una fuente que falla no detiene a las demás."""
    if not configurada():
        raise ErrorDeNegocio("Falta configurar las fuentes, su credencial o la fecha desde la que se importa.")
    importacion = _empezar(actor)
    fallas = len(fuentes := _fuentes())
    try:
        for fuente in fuentes:
            importacion.resultado.append({"fuente": fuente.nombre} | _importar_fuente(fuente))
        fallas = sum("falla" in r for r in importacion.resultado)
    finally:  # aunque algo inesperado la corte, no debe quedar «en curso» trabando a las siguientes
        importacion.estado = (Importacion.Estado.COMPLETA if not fallas else Importacion.Estado.FALLIDA
                              if fallas == len(fuentes) else Importacion.Estado.PARCIAL)
        importacion.terminada = timezone.now()
        importacion.save()
    return importacion


def _importar_fuente(fuente: Fuente) -> dict:
    try:
        lectura = fuente.leer()
        desde = timezone.make_aware(datetime.combine(settings.ARCGIS["DESDE"], time.min))
        recientes = [e for e in lectura.solicitudes if e.registrada >= desde]
        conteo = _guardar(fuente.clave, recientes)
    except FuenteNoDisponible as error:
        return {"falla": str(error)}
    except Exception as error:  # lo inesperado en una fuente no puede dejar sin leer a las demás
        registro.error("Falló la importación de «%s» (%s)", fuente.clave, type(error).__name__)  # sin datos de vecinos
        return {"falla": f"Error inesperado ({type(error).__name__}). No se guardó nada de esta fuente."}
    return {"nuevas": 0, "actualizadas": 0, "sin_cambios": 0} | conteo | {
        "anteriores": len(lectura.solicitudes) - len(recientes), "otras": lectura.otras, "dudosas": lectura.dudosas}


def _campos(externa: SolicitudExterna) -> dict:
    barrio = mapa.nombre_de_barrio(externa.barrio)[:80]
    punto, aproximada = externa.punto, False
    if punto is None or not mapa.en_la_comuna(punto.latitud, punto.longitud):
        punto, aproximada = mapa.centro_de(barrio), True
        latitud, longitud = punto or (None, None)
    else:
        latitud, longitud = punto.latitud, punto.longitud
    riesgos = externa.riesgos
    return {
        "creada": min(externa.creada, timezone.now()), "nombre": externa.nombre[:120], "telefono": externa.telefono,
        "direccion": externa.direccion[:200], "barrio": barrio, "latitud": latitud, "longitud": longitud,
        "ubicacion_aproximada": aproximada and latitud is not None,
        "agua_dentro": riesgos.agua_dentro, "aguas_servidas": riesgos.aguas_servidas,
        "electrodependiente": riesgos.electrodependiente, "movilidad_reducida": riesgos.movilidad_reducida,
    }


@transaction.atomic
def _guardar(clave: str, externas: list[SolicitudExterna]) -> Counter:
    conteo, nuevas = Counter(), []
    conocidas = {s.id_externo: s for s in Solicitud.objects.select_for_update().filter(
        fuente=clave, id_externo__in=[e.id for e in externas]).order_by("pk")}
    for externa in externas:
        campos = _campos(externa)
        actual = conocidas.get(externa.id)
        if actual is None:
            nuevas.append(Solicitud(fuente=clave, id_externo=externa.id, **campos))
            continue
        if externa.creada > timezone.now():  # reloj adelantado en el origen: no «actualizar» la hora en cada pasada
            campos["creada"] = actual.creada
        cambios = [c for c in ACTUALIZABLES if getattr(actual, c) != campos[c]]
        # Lo que ya está en una orden, atendido o decidido por una persona no se toca desde afuera.
        if not cambios or actual.estado != Solicitud.Estado.PENDIENTE:
            conteo["sin_cambios"] += 1
            continue
        for campo in cambios:
            setattr(actual, campo, campos[campo])
        actual.save(update_fields=cambios)
        Evento.objects.create(accion="solicitud_actualizada", solicitud=actual, detalle={"campos": cambios})
        conteo["actualizadas"] += 1
    Solicitud.objects.bulk_create(nuevas)
    conteo["nuevas"] = len(nuevas)
    return conteo
