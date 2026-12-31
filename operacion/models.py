import uuid
from functools import reduce
from operator import or_

from django.conf import settings
from django.db import models
from django.db.models import Q

from nucleo.dominio import Nivel, Punto, Riesgos, SolicitudAPlanificar


class Solicitud(models.Model):
    class Estado(models.TextChoices):
        PENDIENTE = "pendiente", "Pendiente"
        PLANIFICADA = "planificada", "En una ruta"
        ATENDIDA = "atendida", "Atendida"
        CERRADA = "cerrada", "Cerrada sin entrega"
        DUPLICADA = "duplicada", "Unida a otra"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    creada = models.DateTimeField(db_index=True)
    estado = models.CharField(max_length=12, choices=Estado, default=Estado.PENDIENTE, db_index=True)
    nombre = models.CharField(max_length=120)
    telefono = models.CharField("teléfono", max_length=20)
    direccion = models.CharField("dirección", max_length=200)
    barrio = models.CharField(max_length=80)
    latitud = models.FloatField(null=True, blank=True)
    longitud = models.FloatField(null=True, blank=True)
    ubicacion_aproximada = models.BooleanField("ubicación aproximada", default=False)
    agua_dentro = models.BooleanField("entró agua a la vivienda", default=False)
    aguas_servidas = models.BooleanField("hay aguas servidas", default=False)
    electrodependiente = models.BooleanField("vive una persona electrodependiente", default=False)
    movilidad_reducida = models.BooleanField("vive una persona con movilidad reducida", default=False)

    principal = models.ForeignKey("self", null=True, blank=True, on_delete=models.PROTECT, related_name="repetidas",
                                  verbose_name="unida a")
    fuente = models.CharField(max_length=40, blank=True)  # vacío: la pidió el vecino aquí
    id_externo = models.CharField(max_length=64, blank=True)

    class Meta:
        ordering = ["creada"]
        verbose_name_plural = "solicitudes"
        constraints = [models.CheckConstraint(
            name="solicitud_duplicada_con_principal",
            condition=(Q(estado="duplicada", principal__isnull=False)
                       | (~Q(estado="duplicada") & Q(principal__isnull=True))),
        ), models.UniqueConstraint(
            name="solicitud_externa_unica", fields=["fuente", "id_externo"], condition=~Q(fuente=""),
        ), models.CheckConstraint(
            name="solicitud_punto_completo",
            condition=Q(latitud__isnull=True, longitud__isnull=True)
            | Q(latitud__isnull=False, longitud__isnull=False),
        )]

    def __str__(self) -> str:
        return f"{self.direccion} ({self.barrio})"

    @property
    def punto(self) -> Punto | None:
        return None if self.latitud is None else Punto(self.latitud, self.longitud)

    @property
    def riesgos_declarados(self) -> Riesgos:
        return Riesgos(self.agua_dentro, self.aguas_servidas, self.electrodependiente, self.movilidad_reducida)

    @property
    def riesgos(self) -> Riesgos:
        """Los propios más los de sus repetidas: al unirlas, nadie pierde urgencia."""
        return reduce(or_, (r.riesgos_declarados for r in self.repetidas.all()), self.riesgos_declarados)

    def a_planificar(self) -> SolicitudAPlanificar:
        return SolicitudAPlanificar(id=str(self.id), creada=self.creada, punto=self.punto, barrio=self.barrio,
                                    riesgos=self.riesgos)


class ParDistinto(models.Model):
    """Dos solicitudes parecidas que una persona revisó: son hogares distintos y no se vuelven a sugerir."""

    una = models.ForeignKey(Solicitud, on_delete=models.CASCADE, related_name="+")
    otra = models.ForeignKey(Solicitud, on_delete=models.CASCADE, related_name="+")

    class Meta:
        constraints = [models.UniqueConstraint(fields=["una", "otra"], name="par_distinto_unico"),
                       models.CheckConstraint(name="par_distinto_ordenado", condition=Q(una__lt=models.F("otra")))]


class Vehiculo(models.Model):
    nombre = models.CharField(max_length=40, unique=True)
    patente = models.CharField(max_length=10, blank=True)
    activo = models.BooleanField(default=True)

    class Meta:
        ordering = ["nombre"]
        verbose_name = "vehículo"

    def __str__(self) -> str:
        return f"{self.nombre} ({self.patente})" if self.patente else self.nombre


class Ruta(models.Model):
    """Sugerida es una propuesta; desde que se aprueba es una orden de servicio, con folio, y ya no se borra."""

    class Estado(models.TextChoices):
        SUGERIDA = "sugerida", "Sugerida"
        APROBADA = "aprobada", "Lista para salir"
        EN_CURSO = "en_curso", "En terreno"
        TERMINADA = "terminada", "Terminada"
        CANCELADA = "cancelada", "Cancelada"

    CERRADAS = (Estado.TERMINADA, Estado.CANCELADA)

    estado = models.CharField(max_length=10, choices=Estado, default=Estado.SUGERIDA, db_index=True)
    sector = models.CharField(max_length=80)
    responsable = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT,
                                    related_name="rutas")
    folio = models.PositiveIntegerField(null=True, blank=True, unique=True, editable=False)
    vehiculo = models.ForeignKey(Vehiculo, null=True, blank=True, on_delete=models.PROTECT, verbose_name="vehículo")
    aprobada = models.DateTimeField(null=True, blank=True)
    motivo_cancelacion = models.CharField("motivo de la cancelación", max_length=200, blank=True)
    kilometros = models.FloatField(null=True)
    minutos = models.PositiveIntegerField(null=True)
    trazado = models.JSONField(default=list)
    motor = models.CharField(max_length=60)
    creada = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["id"]
        constraints = [models.CheckConstraint(
            name="ruta_activa_con_responsable",
            condition=Q(estado="sugerida") | Q(responsable__isnull=False),
        ), models.CheckConstraint(
            name="ruta_cancelada_con_motivo", condition=~Q(estado="cancelada") | ~Q(motivo_cancelacion=""),
        )]

    def __str__(self) -> str:
        return self.codigo

    @property
    def codigo(self) -> str:
        return f"OS-{self.folio:04d}" if self.folio else f"R-{self.pk:03d}"


class Parada(models.Model):
    class Resultado(models.TextChoices):
        PENDIENTE = "pendiente", "Pendiente"
        ENTREGADA = "entregada", "Entregada"
        NO_ENTREGADA = "no_entregada", "No entregada"

    ruta = models.ForeignKey(Ruta, on_delete=models.CASCADE, related_name="paradas")
    solicitud = models.ForeignKey(Solicitud, on_delete=models.PROTECT, related_name="paradas")
    posicion = models.PositiveSmallIntegerField()
    sacos_planificados = models.PositiveSmallIntegerField()
    nivel = models.CharField("prioridad al planificar", max_length=10, choices=[(n.value, n.nombre) for n in Nivel],
                             default=Nivel.SIN_EVALUAR.value)
    razones = models.JSONField(default=list)
    resultado = models.CharField(max_length=12, choices=Resultado, default=Resultado.PENDIENTE)
    sacos_entregados = models.PositiveSmallIntegerField(null=True, blank=True)
    motivo = models.CharField(max_length=60, blank=True)
    foto = models.ImageField(upload_to="entregas/%Y/%m/", blank=True)
    ocurrida = models.DateTimeField("hora en terreno", null=True, blank=True)
    registrada = models.DateTimeField("hora en que llegó", null=True, blank=True)
    envio = models.UUIDField(null=True, unique=True, editable=False)  # reconoce un reenvío del teléfono

    class Meta:
        ordering = ["posicion"]
        constraints = [
            models.UniqueConstraint(fields=["ruta", "posicion"], name="parada_posicion_unica"),
            models.UniqueConstraint(fields=["ruta", "solicitud"], name="parada_solicitud_unica"),
        ]


class Evento(models.Model):
    """Quién hizo qué y cuándo. Solo identificadores: sin datos de contacto."""

    momento = models.DateTimeField(auto_now_add=True)
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.PROTECT)
    accion = models.CharField("acción", max_length=40)
    ruta = models.ForeignKey(Ruta, null=True, on_delete=models.SET_NULL)
    solicitud = models.ForeignKey(Solicitud, null=True, on_delete=models.PROTECT)
    detalle = models.JSONField(default=dict)

    class Meta:
        ordering = ["-momento", "-pk"]

    TEXTOS = {
        "ruta_sugerida": "Ruta propuesta", "ruta_aprobada": "Orden aprobada", "ruta_descartada": "Propuesta descartada",
        "ruta_iniciada": "Salió a terreno", "ruta_terminada": "Orden terminada", "orden_cancelada": "Orden cancelada",
        "cuadrilla_cambiada": "Cambió el responsable o el vehículo", "parada_entregada": "Entrega registrada",
        "parada_no_entregada": "No se pudo entregar", "repetida_unida": "Unida a otra solicitud",
        "repetida_recibida": "Se le unió una repetida", "repetida_distinta": "Se confirmó que son distintas",
        "repetida_separada": "Se separó de la otra solicitud", "solicitud_actualizada": "Actualizada desde su origen",
    }

    @property
    def texto(self) -> str:
        return self.TEXTOS.get(self.accion, self.accion)


class Importacion(models.Model):
    class Estado(models.TextChoices):
        EN_CURSO = "en_curso", "En curso"
        COMPLETA = "completa", "Completa"
        PARCIAL = "parcial", "Parcial"
        FALLIDA = "fallida", "Falló"

    iniciada = models.DateTimeField(auto_now_add=True)
    terminada = models.DateTimeField(null=True)
    estado = models.CharField(max_length=10, choices=Estado, default=Estado.EN_CURSO)
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.PROTECT)
    resultado = models.JSONField(default=list)  # por fuente: solo conteos y motivo de la falla

    class Meta:
        ordering = ["-iniciada"]
        verbose_name_plural = "importaciones"
        constraints = [models.UniqueConstraint(name="una_importacion_a_la_vez", fields=["estado"],
                                               condition=Q(estado="en_curso"))]
