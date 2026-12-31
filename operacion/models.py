import uuid

from django.conf import settings
from django.db import models
from django.db.models import Q

from nucleo.dominio import Punto, Riesgos, SolicitudAPlanificar


class Solicitud(models.Model):
    class Estado(models.TextChoices):
        PENDIENTE = "pendiente", "Pendiente"
        PLANIFICADA = "planificada", "En una ruta"
        ATENDIDA = "atendida", "Atendida"
        CERRADA = "cerrada", "Cerrada sin entrega"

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

    class Meta:
        ordering = ["creada"]
        verbose_name_plural = "solicitudes"
        constraints = [models.CheckConstraint(
            name="solicitud_punto_completo",
            condition=Q(latitud__isnull=True, longitud__isnull=True)
            | Q(latitud__isnull=False, longitud__isnull=False),
        )]

    def __str__(self) -> str:
        return f"{self.direccion} ({self.barrio})"

    @property
    def punto(self) -> Punto | None:
        return None if self.latitud is None else Punto(self.latitud, self.longitud)

    def a_planificar(self) -> SolicitudAPlanificar:
        return SolicitudAPlanificar(
            id=str(self.id), creada=self.creada, punto=self.punto, barrio=self.barrio,
            riesgos=Riesgos(self.agua_dentro, self.aguas_servidas, self.electrodependiente, self.movilidad_reducida),
        )


class Ruta(models.Model):
    class Estado(models.TextChoices):
        SUGERIDA = "sugerida", "Sugerida"
        APROBADA = "aprobada", "Lista para salir"
        EN_CURSO = "en_curso", "En terreno"
        TERMINADA = "terminada", "Terminada"

    estado = models.CharField(max_length=10, choices=Estado, default=Estado.SUGERIDA, db_index=True)
    sector = models.CharField(max_length=80)
    responsable = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT,
                                    related_name="rutas")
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
        )]

    def __str__(self) -> str:
        return self.codigo

    @property
    def codigo(self) -> str:
        return f"R-{self.pk:03d}"


class Parada(models.Model):
    class Resultado(models.TextChoices):
        PENDIENTE = "pendiente", "Pendiente"
        ENTREGADA = "entregada", "Entregada"
        NO_ENTREGADA = "no_entregada", "No entregada"

    ruta = models.ForeignKey(Ruta, on_delete=models.CASCADE, related_name="paradas")
    solicitud = models.ForeignKey(Solicitud, on_delete=models.PROTECT, related_name="paradas")
    posicion = models.PositiveSmallIntegerField()
    sacos_planificados = models.PositiveSmallIntegerField()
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
        ordering = ["-momento"]
