"""Decisiones sobre solicitudes que parecen la misma. La regla de parecido vive en `nucleo.repetidas`."""
from collections import defaultdict
from dataclasses import dataclass
from uuid import UUID

from django.contrib.auth.models import User
from django.db import transaction
from django.db.models import Min

from nucleo.dominio import Conflicto
from nucleo.repetidas import VENTANA, Registro, buscar, cual_queda
from operacion.models import Evento, ParDistinto, Solicitud

Estado = Solicitud.Estado


@dataclass(frozen=True, slots=True)
class Sugerencia:
    otra: Solicitud
    queda: Solicitud
    mismo_telefono: bool


def _registro(s: Solicitud) -> Registro:
    return Registro(str(s.pk), s.direccion, s.telefono, s.creada, s.estado == Estado.PENDIENTE,
                    str(s.principal_id) if s.principal_id else None)


def sugeridas() -> dict[UUID, list[Sugerencia]]:
    """Por cada solicitud, las que parecen la misma. Se calcula al leer: no queda guardado."""
    desde = Solicitud.objects.filter(estado=Estado.PENDIENTE).aggregate(d=Min("creada"))["d"]
    if desde is None:
        return {}
    # Dos ventanas: una pendiente puede parecerse a una ya unida, y esta a su principal, que es anterior.
    recientes = Solicitud.objects.exclude(estado=Estado.CERRADA).filter(creada__gte=desde - 2 * VENTANA)
    todas = {str(s.pk): s for s in recientes}
    unidas_a = {s.principal_id for s in todas.values() if s.principal_id}
    todas |= {str(s.pk): s for s in Solicitud.objects.filter(pk__in=unidas_a).exclude(estado=Estado.CERRADA)}
    distintas = {frozenset(map(str, par)) for par in ParDistinto.objects.values_list("una_id", "otra_id")}
    resultado = defaultdict(list)
    for coincidencia in buscar(map(_registro, todas.values()), distintas):
        if not coincidencia.ids <= todas.keys():
            continue
        a, b = (todas[i] for i in coincidencia.ids)
        queda = todas[cual_queda(_registro(a), _registro(b)).id]
        resultado[a.pk].append(Sugerencia(b, queda, coincidencia.mismo_telefono))
        resultado[b.pk].append(Sugerencia(a, queda, coincidencia.mismo_telefono))
    return dict(resultado)


def _bloquear(*ids: UUID) -> dict[UUID, Solicitud]:
    """Siempre en el mismo orden, para que dos personas decidiendo a la vez no se traben."""
    filas = {s.pk: s for s in Solicitud.objects.select_for_update().filter(pk__in=ids).order_by("pk")}
    if len(filas) != len(ids):  # también si las dos son la misma
        raise Conflicto("Alguna solicitud ya no existe. Actualiza la página.")
    return filas


def _anotar(actor: User, accion: str, solicitud: UUID, otra: UUID) -> None:
    Evento.objects.create(actor=actor, accion=accion, solicitud_id=solicitud, detalle={"otra": str(otra)})


@transaction.atomic
def unir(repetida_id: UUID, principal_id: UUID, actor: User) -> None:
    """La repetida deja de planificarse; sus riesgos siguen contando en la principal."""
    filas = _bloquear(repetida_id, principal_id)
    repetida, principal = filas[repetida_id], filas[principal_id]
    if repetida.estado != Estado.PENDIENTE or principal.estado in (Estado.DUPLICADA, Estado.CERRADA):
        raise Conflicto("Alguna de las dos ya cambió. Actualiza la página y vuelve a revisar.")
    Solicitud.objects.filter(principal=repetida).update(principal=principal)
    repetida.estado, repetida.principal = Estado.DUPLICADA, principal
    repetida.save(update_fields=["estado", "principal"])
    _anotar(actor, "repetida_unida", repetida.pk, principal.pk)
    _anotar(actor, "repetida_recibida", principal.pk, repetida.pk)


@transaction.atomic
def marcar_distintas(una_id: UUID, otra_id: UUID, actor: User) -> None:
    filas = _bloquear(una_id, otra_id)
    una, otra = sorted(filas)
    _, nueva = ParDistinto.objects.get_or_create(una_id=una, otra_id=otra)
    if nueva:
        _anotar(actor, "repetida_distinta", una, otra)
        _anotar(actor, "repetida_distinta", otra, una)


@transaction.atomic
def separar(repetida_id: UUID, actor: User) -> None:
    repetida = _bloquear(repetida_id)[repetida_id]
    if repetida.estado != Estado.DUPLICADA:
        raise Conflicto("Esta solicitud ya no está unida a otra.")
    principal = repetida.principal_id
    repetida.estado, repetida.principal = Estado.PENDIENTE, None
    repetida.save(update_fields=["estado", "principal"])
    _anotar(actor, "repetida_separada", repetida.pk, principal)
    _anotar(actor, "repetida_separada", principal, repetida.pk)
