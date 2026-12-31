"""Ingreso con la cuenta de red. Encendido se prueba contra un Active Directory de pruebas (ver README)."""
import pytest
from django.conf import settings
from django.contrib.auth.models import Group, User
from django.core.cache import caches
from django.test import Client
from django.urls import reverse

CLAVE = "Clave-Prueba-2026!"
con_directorio = pytest.mark.skipif(not settings.INGRESO_DIRECTORIO["HABILITADO"], reason="sin directorio de pruebas")


@pytest.fixture(autouse=True)
def tope_limpio():
    caches["directorio"].clear()


def ingresar(usuario, clave=CLAVE):
    cliente = Client()
    return cliente, cliente.post(reverse("entrar"), {"username": usuario, "password": clave}, follow=True)


@pytest.mark.skipif(settings.INGRESO_DIRECTORIO["HABILITADO"], reason="con directorio")
def test_apagado_solo_hay_cuentas_locales(client, db):
    assert settings.AUTHENTICATION_BACKENDS == ["django.contrib.auth.backends.ModelBackend"]
    assert "Cuenta de red" not in client.get(reverse("entrar")).text


def test_el_tope_del_directorio_no_tolera_fallas():
    assert settings.CACHES["directorio"]["BACKEND"] == "django.core.cache.backends.redis.RedisCache"
    assert settings.INGRESO_DIRECTORIO["CACHE"] == "directorio"


@con_directorio
def test_entra_sin_permisos_hasta_que_le_asignan_un_perfil(db):
    cliente, r = ingresar("MAIPU\\Fernanda.DelValle")
    persona = User.objects.get()
    assert r.wsgi_request.user == persona and not persona.is_staff and not persona.groups.exists()
    assert cliente.get(reverse("bandeja")).status_code == 403
    persona.groups.add(Group.objects.get_or_create(name="gestion")[0])
    assert cliente.get(reverse("bandeja")).status_code == 200


@con_directorio
@pytest.mark.parametrize(("usuario", "entra"), [("anidado", True), ("fuera", False), ("deshabilitado", False)])
def test_solo_el_grupo_autorizado(db, usuario, entra):
    _, r = ingresar(usuario)
    assert r.wsgi_request.user.is_authenticated is entra


@con_directorio
def test_las_cuentas_locales_siguen_entrando(gestion):
    _, r = ingresar("ana", "clave-de-prueba")
    assert r.wsgi_request.user == gestion


@con_directorio
def test_tras_un_fallo_no_se_insiste_ante_el_directorio(db):
    ingresar("bloqueable", "mala")
    _, r = ingresar("bloqueable")
    assert not r.wsgi_request.user.is_authenticated
