"""Operaciones sobre rutas y solicitudes. Cada una es una transacción y deja un evento de auditoría."""
from collections.abc import Iterable
from datetime import datetime
from hashlib import sha256
from uuid import UUID

from django.conf import settings
from django.contrib.auth.models import User
from django.core.cache import cache
from django.db import connection, transaction
from django.db.models import Max, Sum
from django.utils import timezone

from adaptadores.planificador_http import PlanificadorHttp
from nucleo.casos import Priorizar, ProponerRutas
from nucleo.dominio import (
    Conflicto,
    ErrorDeNegocio,
    Nivel,
    Prioridad,
    Punto,
    momento_creible,
    validar_entrega,
    validar_no_entrega,
)
from operacion.fotos import limpiar_foto
from operacion.models import Evento, Parada, Ruta, Solicitud, Vehiculo
from operacion.permisos import TERRENO, tiene

YA_NO_LO_NECESITA = "Ya no lo necesita"
MOTIVOS = ("No había nadie", "Dirección incorrecta", "Calle sin acceso", YA_NO_LO_NECESITA)
VIGENCIA_PRIORIDAD = 60
CANDADO_FOLIO = 1418  # número cualquiera, solo debe ser siempre el mismo
VIGENCIA_SIN_MOTOR = 10  # evita que cada visita espere a un motor caído


def _planificador(segundos: float) -> PlanificadorHttp:
    return PlanificadorHttp(settings.OPERACION["PLANIFICADOR_URL"], segundos)


def _contexto(plazo: str) -> dict:
    return {"planificador": _planificador(settings.OPERACION[plazo]), "origen": Punto(*settings.OPERACION["ORIGEN"]),
            "capacidad": settings.OPERACION["CAPACIDAD_SACOS"]}


def bandeja(barrio: str = "") -> list[Solicitud]:
    """Pendientes con su prioridad, de más a menos urgente y luego por antigüedad."""
    pendientes = list(Solicitud.objects.filter(estado=Solicitud.Estado.PENDIENTE).prefetch_related("repetidas"))
    a_evaluar = [s.a_planificar() for s in pendientes]
    huella = "prioridad:" + sha256(repr(a_evaluar).encode()).hexdigest()
    prioridades = cache.get(huella)
    if prioridades is None:
        prioridades = Priorizar(**_contexto("PRIORIDAD_SEGUNDOS")).ejecutar(a_evaluar)
        evaluadas = all(p.nivel != Nivel.SIN_EVALUAR for p in prioridades.values())
        cache.set(huella, prioridades, VIGENCIA_PRIORIDAD if evaluadas else VIGENCIA_SIN_MOTOR)
    for s in pendientes:
        s.prioridad = prioridades.get(str(s.id), Prioridad(Nivel.SIN_EVALUAR))
        s.horas = int((timezone.now() - s.creada).total_seconds() // 3600)
    pendientes.sort(key=lambda s: (s.prioridad.nivel.orden, s.creada))
    return [s for s in pendientes if not barrio or s.barrio == barrio]


def proponer_rutas(ids: Iterable[str], actor: User) -> tuple[list[Ruta], dict[str, str]]:
    """Calcula fuera de la transacción y, al guardar, exige que las solicitudes sigan pendientes."""
    ids = set(ids)
    solicitudes = list(
        Solicitud.objects.filter(pk__in=ids, estado=Solicitud.Estado.PENDIENTE).prefetch_related("repetidas"))
    if len(solicitudes) != len(ids):
        raise ErrorDeNegocio("Alguna solicitud ya cambió. Actualiza la bandeja y vuelve a elegir.")
    vehiculos = Vehiculo.objects.filter(activo=True).count()
    if not vehiculos:
        raise ErrorDeNegocio("No hay vehículos disponibles. Actívalos en la administración.")
    plan = ProponerRutas(**_contexto("PLANIFICADOR_SEGUNDOS")).ejecutar(
        [s.a_planificar() for s in solicitudes], vehiculos)
    with transaction.atomic():
        vigentes = {str(s.id): s for s in Solicitud.objects.select_for_update().filter(
            pk__in=ids, estado=Solicitud.Estado.PENDIENTE).order_by("pk")}  # mismo orden que al unir: sin interbloqueos
        if len(vigentes) != len(ids):
            raise ErrorDeNegocio("Otra persona planificó alguna de estas solicitudes. Actualiza la bandeja.")
        rutas = []
        for sugerida in plan.rutas:
            ruta = Ruta.objects.create(
                sector=sugerida.sector, kilometros=sugerida.kilometros, minutos=sugerida.minutos, motor=plan.motor,
                trazado=[[p.latitud, p.longitud] for p in sugerida.trazado])
            Parada.objects.bulk_create(
                _parada(ruta, vigentes[p.solicitud_id], n, p.sacos, plan.prioridades.get(p.solicitud_id))
                for n, p in enumerate(sugerida.paradas, 1))
            Solicitud.objects.filter(pk__in=[p.solicitud_id for p in sugerida.paradas]).update(
                estado=Solicitud.Estado.PLANIFICADA)
            Evento.objects.create(actor=actor, accion="ruta_sugerida", ruta=ruta,
                                  detalle={"paradas": len(sugerida.paradas), "motor": plan.motor})
            rutas.append(ruta)
    return rutas, plan.sin_asignar


def _parada(ruta: Ruta, solicitud: Solicitud, posicion: int, sacos: int, prioridad: Prioridad | None) -> Parada:
    """La prioridad queda congelada: la orden explica por qué se fue a esa casa, aunque después cambien los pesos."""
    prioridad = prioridad or Prioridad(Nivel.SIN_EVALUAR)
    return Parada(ruta=ruta, solicitud=solicitud, posicion=posicion, sacos_planificados=sacos,
                  nivel=prioridad.nivel.value, razones=list(prioridad.razones))


def _bloquear(ruta_id: int, *estados: str) -> Ruta:
    ruta = Ruta.objects.select_for_update().get(pk=ruta_id)
    _exigir_estado(ruta, *estados)
    return ruta


def _exigir_estado(ruta: Ruta, *estados: str) -> None:
    if ruta.estado not in estados:
        raise Conflicto(f"La ruta {ruta.codigo} está «{ruta.get_estado_display()}» y no admite este cambio.")


def _exigir_cuadrilla(responsable: User, vehiculo: Vehiculo) -> None:
    if not tiene(responsable, TERRENO):
        raise ErrorDeNegocio("La persona responsable debe ser del equipo de terreno.")
    if not vehiculo.activo:
        raise ErrorDeNegocio("Ese vehículo no está disponible.")


def _siguiente_folio() -> int:
    """Correlativo sin saltos ni repetidos: dos aprobaciones simultáneas esperan su turno."""
    with connection.cursor() as cursor:
        cursor.execute("SELECT pg_advisory_xact_lock(%s)", [CANDADO_FOLIO])
    return (Ruta.objects.aggregate(m=Max("folio"))["m"] or 0) + 1


@transaction.atomic
def aprobar(ruta_id: int, responsable: User, vehiculo: Vehiculo, actor: User) -> Ruta:
    """Convierte la propuesta en una orden de servicio con folio."""
    _exigir_cuadrilla(responsable, vehiculo)
    ruta = _bloquear(ruta_id, Ruta.Estado.SUGERIDA)
    ruta.estado, ruta.responsable, ruta.vehiculo = Ruta.Estado.APROBADA, responsable, vehiculo
    ruta.folio, ruta.aprobada = _siguiente_folio(), timezone.now()
    ruta.save(update_fields=["estado", "responsable", "vehiculo", "folio", "aprobada"])
    Evento.objects.create(actor=actor, accion="ruta_aprobada", ruta=ruta,
                          detalle={"responsable": responsable.pk, "vehiculo": vehiculo.pk})
    return ruta


@transaction.atomic
def cambiar_cuadrilla(ruta_id: int, responsable: User, vehiculo: Vehiculo, actor: User) -> Ruta:
    """Solo antes de salir: con la ruta en curso, sus entregas pueden estar guardadas en el teléfono del responsable."""
    _exigir_cuadrilla(responsable, vehiculo)
    ruta = _bloquear(ruta_id, Ruta.Estado.APROBADA)
    antes = {"responsable": ruta.responsable_id, "vehiculo": ruta.vehiculo_id}
    despues = {"responsable": responsable.pk, "vehiculo": vehiculo.pk}
    if antes != despues:
        ruta.responsable, ruta.vehiculo = responsable, vehiculo
        ruta.save(update_fields=["responsable", "vehiculo"])
        Evento.objects.create(actor=actor, accion="cuadrilla_cambiada", ruta=ruta,
                              detalle={"antes": antes, "despues": despues})
    return ruta


@transaction.atomic
def cancelar(ruta_id: int, motivo: str, actor: User) -> Ruta:
    """La orden queda en el historial con su folio y motivo; sus solicitudes vuelven a la bandeja."""
    motivo = " ".join(motivo.split())
    if not motivo:
        raise ErrorDeNegocio("Escribe por qué se cancela la orden.")
    ruta = _bloquear(ruta_id, Ruta.Estado.APROBADA)
    ruta.estado, ruta.motivo_cancelacion = Ruta.Estado.CANCELADA, motivo[:200]
    ruta.save(update_fields=["estado", "motivo_cancelacion"])
    Solicitud.objects.filter(paradas__ruta=ruta).update(estado=Solicitud.Estado.PENDIENTE)
    Evento.objects.create(actor=actor, accion="orden_cancelada", ruta=ruta)
    return ruta


@transaction.atomic
def descartar(ruta_id: int, actor: User) -> None:
    ruta = _bloquear(ruta_id, Ruta.Estado.SUGERIDA)
    Solicitud.objects.filter(paradas__ruta=ruta).update(estado=Solicitud.Estado.PENDIENTE)
    Evento.objects.create(actor=actor, accion="ruta_descartada", detalle={"ruta": ruta.codigo})
    ruta.delete()


def ruta_de(ruta_id: int, responsable: User) -> Ruta:
    """Ruta asignada a esta persona; para cualquier otra, no existe."""
    return Ruta.objects.exclude(estado__in=[Ruta.Estado.SUGERIDA, Ruta.Estado.CANCELADA]).get(
        pk=ruta_id, responsable=responsable)


@transaction.atomic
def iniciar(ruta_id: int, actor: User) -> Ruta:
    ruta_de(ruta_id, actor)
    ruta = _bloquear(ruta_id, Ruta.Estado.APROBADA)
    if ruta.responsable_id != actor.pk:  # la oficina la reasignó mientras tanto
        raise ErrorDeNegocio("La orden quedó a cargo de otra persona.")
    ruta.estado = Ruta.Estado.EN_CURSO
    ruta.save(update_fields=["estado"])
    Evento.objects.create(actor=actor, accion="ruta_iniciada", ruta=ruta)
    return ruta


@transaction.atomic
def registrar_parada(parada_id: int, actor: User, *, entregada: bool, sacos: int | None = None, foto=None,
                     motivo: str = "", envio: UUID | None = None, ocurrida: datetime | None = None) -> Ruta:
    """Guarda el resultado una sola vez. Repetir el mismo `envio` no cambia nada: el teléfono reintenta sin riesgo."""
    ruta = Ruta.objects.select_for_update().get(paradas=parada_id, responsable=actor)
    parada = ruta.paradas.get(pk=parada_id)
    if parada.resultado != Parada.Resultado.PENDIENTE:
        if envio and parada.envio == envio:
            return ruta
        raise Conflicto(f"La parada {parada.posicion} ya estaba guardada.")
    _exigir_estado(ruta, Ruta.Estado.EN_CURSO)
    if envio and Parada.objects.filter(envio=envio).exists():
        raise Conflicto("Este envío ya se usó en otra parada.")
    if entregada:
        entregados = ruta.paradas.aggregate(t=Sum("sacos_entregados"))["t"] or 0
        validar_entrega(sacos, foto is not None, settings.OPERACION["CAPACIDAD_SACOS"] - entregados)
        parada.resultado, parada.sacos_entregados = Parada.Resultado.ENTREGADA, sacos
        parada.foto = limpiar_foto(foto)
        nuevo_estado = Solicitud.Estado.ATENDIDA
    else:
        validar_no_entrega(motivo)
        if motivo not in MOTIVOS:
            raise ErrorDeNegocio("Elige un motivo de la lista.")
        parada.resultado, parada.motivo = Parada.Resultado.NO_ENTREGADA, motivo
        # Vuelve a la bandeja para que nadie quede sin respuesta, salvo que la persona ya no lo necesite.
        nuevo_estado = Solicitud.Estado.CERRADA if motivo == YA_NO_LO_NECESITA else Solicitud.Estado.PENDIENTE
    parada.registrada = timezone.now()
    parada.ocurrida = momento_creible(ocurrida, parada.registrada, ruta.creada)
    parada.envio = envio
    parada.save()
    Solicitud.objects.filter(pk=parada.solicitud_id).update(estado=nuevo_estado)
    Evento.objects.create(actor=actor, accion=f"parada_{parada.resultado}", ruta=ruta,
                          solicitud_id=parada.solicitud_id, detalle={"sacos": sacos if entregada else 0})
    if not ruta.paradas.filter(resultado=Parada.Resultado.PENDIENTE).exists():
        ruta.estado = Ruta.Estado.TERMINADA
        ruta.save(update_fields=["estado"])
        Evento.objects.create(actor=actor, accion="ruta_terminada", ruta=ruta)
    return ruta
