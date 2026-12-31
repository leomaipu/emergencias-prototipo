import io
from datetime import timedelta

import pytest
from django.contrib.auth.models import Group, User
from django.core.cache import cache
from django.core.files.uploadedfile import SimpleUploadedFile
from django.utils import timezone
from PIL import Image

from nucleo.dominio import Nivel, ParadaSugerida, Plan, PlanificadorNoDisponible, Prioridad, RutaSugerida
from operacion import servicios
from operacion.models import Solicitud, Vehiculo


class PlanificadorFalso:
    """Una ruta con todo, en el orden recibido. `falla` simula el motor caído."""

    falla = False

    km = 4.2

    def planificar(self, solicitudes, origen, vehiculos, capacidad):
        if self.falla:
            raise PlanificadorNoDisponible("caído")
        return Plan(
            rutas=(RutaSugerida("Centro", tuple(ParadaSugerida(s.id, 20) for s in solicitudes), self.km, 19,
                                (origen,)),),
            prioridades={s.id: Prioridad(Nivel.CRITICA if s.riesgos.agua_dentro else Nivel.BAJA, ("Razón",))
                         for s in solicitudes},
            sin_asignar={}, motor="FALSO")


@pytest.fixture(autouse=True)
def aislado(settings, tmp_path, monkeypatch):
    settings.MEDIA_ROOT = tmp_path
    settings.PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]  # solo pruebas: rápidas
    settings.STORAGES = settings.STORAGES | {
        "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"}}
    cache.clear()
    falso = PlanificadorFalso()
    monkeypatch.setattr(servicios, "_planificador", lambda segundos: falso)
    return falso


def _cuenta(usuario, grupo):
    cuenta = User.objects.create_user(usuario, password="clave-de-prueba", first_name=usuario.title())
    cuenta.groups.add(Group.objects.get_or_create(name=grupo)[0])
    return cuenta


@pytest.fixture
def gestion(db):
    return _cuenta("ana", "gestion")


@pytest.fixture
def terreno(db):
    return _cuenta("javier", "terreno")


@pytest.fixture
def otro_terreno(db):
    return _cuenta("rosa", "terreno")


@pytest.fixture
def vehiculo(db):
    return Vehiculo.objects.get_or_create(nombre="Vehículo 1")[0]


@pytest.fixture
def solicitud(db):
    def crear(horas=2, **datos):
        base = {"nombre": "Persona de ejemplo", "telefono": "+56900000000", "direccion": "Calle Ejemplo 1",
                "barrio": "Maipú Centro", "latitud": -33.51, "longitud": -70.76}
        return Solicitud.objects.create(creada=timezone.now() - timedelta(hours=horas), **(base | datos))
    return crear


@pytest.fixture
def foto():
    def crear(formato="JPEG", tamano=(40, 30), exif=None):
        salida = io.BytesIO()
        Image.new("RGB", tamano, "navy").save(salida, formato, **({"exif": exif} if exif else {}))
        return SimpleUploadedFile("foto.jpg", salida.getvalue(), "image/jpeg")
    return crear


@pytest.fixture
def ruta_en_curso(gestion, terreno, solicitud, vehiculo):
    ids = [str(solicitud(direccion=f"Calle Ejemplo {n}").pk) for n in (1, 2)]
    [ruta], _ = servicios.proponer_rutas(ids, gestion)
    servicios.aprobar(ruta.pk, terreno, vehiculo, gestion)
    return servicios.iniciar(ruta.pk, terreno)
