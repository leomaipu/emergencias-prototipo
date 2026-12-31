import re
import threading
from pathlib import Path
from uuid import UUID

import pytest
from django.contrib.auth.models import User
from django.db import connection
from django.urls import reverse
from PIL import Image

from nucleo.dominio import ErrorDeNegocio
from operacion import mapa, servicios
from operacion.models import Evento, Parada, Ruta, Solicitud

HTMX = {"HTTP_HX_REQUEST": "true"}


def entrar(client, usuario):
    client.force_login(usuario)
    return client


# --- Vecinos

VALIDO = {"direccion": "Calle Ejemplo 123", "barrio": "Maipú Centro", "nombre": "Persona", "telefono": "9 1234 5678",
          "agua_dentro": "on"}


def test_pedir_guarda_con_ubicacion_aproximada(client, db):
    assert client.post(reverse("pedir"), VALIDO).status_code == 302
    s = Solicitud.objects.get()
    assert (s.telefono, s.agua_dentro, s.ubicacion_aproximada) == ("+56912345678", True, True)
    assert mapa.OESTE < s.longitud < mapa.ESTE and mapa.SUR < s.latitud < mapa.NORTE


@pytest.mark.parametrize("cambio", [{"direccion": "Sin numero"}, {"telefono": "123"}, {"telefono": "000000000"},
                                    {"telefono": "٩١٢٣٤٥٦٧٨"}, {"barrio": "Otro"},
                                    {"nombre": ""}])
def test_pedir_explica_el_error_en_el_campo(client, db, cambio):
    r = client.post(reverse("pedir"), VALIDO | cambio)
    campo = next(iter(cambio))
    assert r.status_code == 422 and f'id="error-{campo}"' in r.text and f'aria-describedby="error-{campo}"' in r.text
    assert not Solicitud.objects.exists()


def test_pedir_descarta_robots_y_limita_por_ip(client, db, settings):
    settings.OPERACION = settings.OPERACION | {"SOLICITUDES_POR_HORA": 5}
    client.post(reverse("pedir"), VALIDO | {"sitio": "http://spam"})
    assert not Solicitud.objects.exists()
    codigos = [client.post(reverse("pedir"), VALIDO).status_code for _ in range(6)]
    assert codigos == [302] * 5 + [429] and Solicitud.objects.count() == 5


def test_pedir_no_solicita_rut(client, db):
    assert 'name="rut"' not in client.get(reverse("pedir")).text.lower()


# --- Permisos

RUTAS_OFICINA = [("get", "bandeja", []), ("get", "rutas", []), ("post", "planificar", []), ("post", "aprobar", [1]),
                 ("post", "descartar", [1]), ("get", "ordenes", []), ("get", "orden", [1]),
                 ("post", "cambiar_cuadrilla", [1]), ("post", "cancelar", [1]), ("get", "solicitud", [UUID(int=1)]),
                 ("post", "decidir_repetida", [UUID(int=1)]), ("post", "importar", [])]
RUTAS_TERRENO = [("get", "mis_rutas", []), ("get", "terreno", [1]), ("post", "iniciar", [1]),
                 ("post", "registrar", [1])]


@pytest.mark.parametrize(("metodo", "nombre", "args"), RUTAS_OFICINA + RUTAS_TERRENO + [("get", "foto", [1])])
def test_sin_sesion_va_a_entrar(client, db, metodo, nombre, args):
    r = getattr(client, metodo)(reverse(nombre, args=args))
    assert r.status_code == 302 and r.url.startswith(reverse("entrar"))


@pytest.mark.parametrize(("metodo", "nombre", "args"), RUTAS_OFICINA)
def test_terreno_no_entra_a_la_oficina(client, terreno, metodo, nombre, args):
    assert getattr(entrar(client, terreno), metodo)(reverse(nombre, args=args)).status_code == 403


@pytest.mark.parametrize(("metodo", "nombre", "args"), RUTAS_TERRENO)
def test_oficina_no_registra_en_terreno(client, gestion, metodo, nombre, args):
    assert getattr(entrar(client, gestion), metodo)(reverse(nombre, args=args)).status_code == 403


def test_la_ruta_y_la_foto_de_otra_persona_no_existen(client, ruta_en_curso, terreno, otro_terreno, gestion, foto):
    parada = ruta_en_curso.paradas.first()
    entrar(client, otro_terreno)
    assert client.get(reverse("terreno", args=[ruta_en_curso.pk])).status_code == 404
    assert client.post(reverse("registrar", args=[parada.pk]), {"resultado": "entregada"}).status_code == 404
    servicios.registrar_parada(parada.pk, terreno, entregada=True, sacos=20, foto=foto())
    assert client.get(reverse("foto", args=[parada.pk])).status_code == 404
    for permitido in (terreno, gestion):
        assert entrar(client, permitido).get(reverse("foto", args=[parada.pk]))["Content-Type"] == "image/jpeg"


# --- Oficina

def test_bandeja_ordena_por_prioridad_y_filtra_con_htmx(client, gestion, solicitud):
    solicitud(horas=30, direccion="Vieja 1")
    solicitud(horas=1, direccion="Urgente 2", agua_dentro=True, barrio="Los Héroes")
    entrar(client, gestion)
    completa = client.get(reverse("bandeja")).text
    assert completa.index("Urgente 2") < completa.index("Vieja 1")
    parcial = client.get(reverse("bandeja"), {"barrio": "Los Héroes"}, **HTMX).text
    assert "<html" not in parcial and "Urgente 2" in parcial and "Vieja 1" not in parcial


def test_bandeja_funciona_con_el_motor_caido(client, gestion, solicitud, aislado):
    aislado.falla = True
    solicitud()
    r = entrar(client, gestion).get(reverse("bandeja"))
    assert r.status_code == 200 and "Sin evaluar" in r.text


def test_planificar_con_motor_caido_no_cambia_nada(client, gestion, solicitud, aislado):
    aislado.falla = True
    s = solicitud()
    r = entrar(client, gestion).post(reverse("planificar"), {"solicitud": [s.pk]}, follow=True)
    s.refresh_from_db()
    assert "no responde" in r.text and s.estado == "pendiente" and not Ruta.objects.exists()


@pytest.mark.parametrize("valor", ["no-es-uuid", "00000000-0000-4000-8000-000000000000"])
def test_planificar_rechaza_identificadores_ajenos(client, gestion, valor):
    r = entrar(client, gestion).post(reverse("planificar"), {"solicitud": [valor]}, follow=True)
    assert r.status_code == 200 and not Ruta.objects.exists()


def test_descartar_devuelve_a_la_bandeja(gestion, solicitud):
    s = solicitud()
    [ruta], _ = servicios.proponer_rutas([str(s.pk)], gestion)
    servicios.descartar(ruta.pk, gestion)
    s.refresh_from_db()
    assert s.estado == "pendiente" and Evento.objects.filter(accion="ruta_descartada").exists()


def test_aprobar_exige_persona_de_terreno(gestion, solicitud, vehiculo):
    [ruta], _ = servicios.proponer_rutas([str(solicitud().pk)], gestion)
    with pytest.raises(ErrorDeNegocio):
        servicios.aprobar(ruta.pk, gestion, vehiculo, gestion)


@pytest.mark.django_db(transaction=True)
def test_dos_personas_no_planifican_la_misma_solicitud(gestion, solicitud):
    ids, barrera, resultados = [str(solicitud().pk)], threading.Barrier(2), []

    class Lento:
        def planificar(self, *a):
            barrera.wait(5)
            return base.planificar(*a)
    base, original = servicios._planificador(1), servicios._planificador
    servicios._planificador = lambda segundos: Lento()

    def intentar():
        try:
            servicios.proponer_rutas(ids, gestion)
            resultados.append("ok")
        except ErrorDeNegocio:
            resultados.append("rechazada")
        finally:
            connection.close()
    hilos = [threading.Thread(target=intentar) for _ in range(2)]
    [h.start() for h in hilos]
    [h.join(15) for h in hilos]
    servicios._planificador = original
    assert sorted(resultados) == ["ok", "rechazada"] and Ruta.objects.count() == 1


def test_recorrido_completo_sin_javascript(client, ruta_en_curso, terreno, foto):
    entrar(client, terreno)
    primera, segunda = ruta_en_curso.paradas.all()
    r = client.post(reverse("registrar", args=[primera.pk]),
                    {"resultado": "entregada", "sacos": 18, "foto": foto()}, follow=True)
    assert "1 de 2 paradas listas" in r.text
    r = client.post(reverse("registrar", args=[segunda.pk]), {"resultado": "no_entregada", "motivo": "No había nadie"},
                    follow=True)
    assert "Ruta terminada" in r.text
    ruta_en_curso.refresh_from_db()
    assert ruta_en_curso.estado == "terminada"
    assert [p.solicitud.estado for p in ruta_en_curso.paradas.all()] == ["atendida", "pendiente"]


@pytest.mark.parametrize("datos", [{}, {"resultado": "entregada", "sacos": 20}, {"resultado": "no_entregada"},
                                   {"resultado": "no_entregada", "motivo": "inventado"}])
def test_registro_incompleto_no_guarda(client, ruta_en_curso, terreno, datos):
    parada = ruta_en_curso.paradas.first()
    r = entrar(client, terreno).post(reverse("registrar", args=[parada.pk]), datos)
    parada.refresh_from_db()
    assert r.status_code == 422 and 'role="alert"' in r.text and parada.resultado == Parada.Resultado.PENDIENTE


def test_no_se_registra_dos_veces(ruta_en_curso, terreno):
    parada = ruta_en_curso.paradas.first()
    servicios.registrar_parada(parada.pk, terreno, entregada=False, motivo="No había nadie")
    with pytest.raises(ErrorDeNegocio):
        servicios.registrar_parada(parada.pk, terreno, entregada=False, motivo="No había nadie")


def test_la_foto_pierde_sus_metadatos(ruta_en_curso, terreno, foto):
    exif = Image.Exif()
    exif[0x010F] = "marca-secreta"
    parada = ruta_en_curso.paradas.first()
    servicios.registrar_parada(parada.pk, terreno, entregada=True, sacos=20, foto=foto(exif=exif))
    parada.refresh_from_db()
    assert b"marca-secreta" not in parada.foto.read() and not Image.open(parada.foto).getexif()


@pytest.mark.parametrize("contenido", [b"<svg/>", b"GIF89a", b""])
def test_rechaza_archivos_que_no_son_foto(client, ruta_en_curso, terreno, contenido):
    from django.core.files.uploadedfile import SimpleUploadedFile
    r = entrar(client, terreno).post(
        reverse("registrar", args=[ruta_en_curso.paradas.first().pk]),
        {"resultado": "entregada", "sacos": 20, "foto": SimpleUploadedFile("f.jpg", contenido, "image/jpeg")})
    assert r.status_code == 422


# --- Seguridad e interfaz

def test_cabeceras(client, gestion):
    r = entrar(client, gestion).get(reverse("bandeja"))
    csp = r["Content-Security-Policy"]
    assert "default-src 'none'" in csp and "unsafe" not in csp and "http" not in csp
    assert r["X-Frame-Options"] == "DENY" and r["Cache-Control"] == "private, no-store"


def test_plantillas_sin_terceros_ni_codigo_en_linea():
    for archivo in (Path(mapa.__file__).parent / "templates").rglob("*.html"):
        texto = archivo.read_text()
        assert not re.search(r"https?://|\sstyle=|\son[a-z]+=|<script(?![^>]*src=)|\|safe", texto), archivo.name


def test_los_eventos_no_guardan_contacto(ruta_en_curso):
    texto = str(list(Evento.objects.values_list("detalle", flat=True)))
    assert "Persona" not in texto and "+569" not in texto


def test_usuario_sin_perfil(client, db):
    assert entrar(client, User.objects.create_user("x")).get("/").status_code == 403


# --- Flujo por HTTP, de la bandeja al terreno

def test_flujo_de_oficina_a_terreno(client, gestion, terreno, solicitud, vehiculo):
    ids = [solicitud(direccion=f"Calle Ejemplo {n}").pk for n in (1, 2)]
    entrar(client, gestion)
    pagina = client.post(reverse("planificar"), {"solicitud": ids}, follow=True).text
    ruta = Ruta.objects.get()
    assert ruta.codigo in pagina and "Aprobar y crear orden" in pagina and "4,2" in pagina
    cuadrilla = {"responsable": terreno.pk, "vehiculo": vehiculo.pk}
    sin_persona = client.post(reverse("aprobar", args=[ruta.pk]), {}, follow=True)
    assert "Elige a la persona responsable" in sin_persona.text
    aprobada = client.post(reverse("aprobar", args=[ruta.pk]), cuadrilla, follow=True)
    assert "A cargo de" in aprobada.text and "OS-0001" in aprobada.text
    repetida = client.post(reverse("aprobar", args=[ruta.pk]), cuadrilla, follow=True)
    assert "no admite este cambio" in repetida.text
    entrar(client, terreno)
    assert ruta.sector in client.get("/", follow=True).text
    assert "Iniciar ruta" in client.get(reverse("terreno", args=[ruta.pk])).text
    assert "¿Cómo te fue?" in client.post(reverse("iniciar", args=[ruta.pk]), follow=True).text
    assert "no admite" in client.post(reverse("iniciar", args=[ruta.pk]), follow=True).text
    entrar(client, gestion)
    assert "no admite" in client.post(reverse("descartar", args=[ruta.pk]), follow=True).text


def test_descartar_por_http_y_rutas_inexistentes(client, gestion, solicitud):
    [ruta], _ = servicios.proponer_rutas([str(solicitud().pk)], gestion)
    entrar(client, gestion)
    assert "volvieron a la bandeja" in client.post(reverse("descartar", args=[ruta.pk]), follow=True).text
    assert client.post(reverse("descartar", args=[ruta.pk])).status_code == 404
    assert "Todavía no hay rutas" in client.get(reverse("rutas")).text


def test_no_se_borra_una_solicitud_con_historia(ruta_en_curso):
    from django.db.models import ProtectedError
    with pytest.raises(ProtectedError):
        ruta_en_curso.paradas.first().solicitud.delete()


@pytest.mark.parametrize(("limite", "valor"), [("MAXIMO_BYTES", 10), ("MAXIMO_PIXELES", 10)])
def test_foto_demasiado_grande(monkeypatch, foto, limite, valor):
    from operacion import fotos
    monkeypatch.setattr(fotos, limite, valor)
    with pytest.raises(ErrorDeNegocio):
        fotos.limpiar_foto(foto())


def test_datos_demo_no_pisa_datos(db, monkeypatch, capsys):
    from django.core.management import CommandError, call_command
    monkeypatch.delenv("DEMO_CLAVE", raising=False)
    with pytest.raises(CommandError):
        call_command("datos_demo")
    monkeypatch.setenv("DEMO_CLAVE", "x")
    call_command("datos_demo")
    call_command("datos_demo")
    assert Solicitud.objects.count() == 15 and "no se cambia nada" in capsys.readouterr().out


def test_salud_y_entrada(client, db):
    assert client.get(reverse("salud")).text == "ok"
    assert "no coinciden" in client.post(reverse("entrar"), {"username": "x", "password": "y"}).text
    assert client.get(reverse("pedido_recibido")).status_code == 200


# --- Topes

@pytest.mark.parametrize(("proxies", "cabecera", "esperada"), [
    (0, "9.9.9.9", "127.0.0.1"), (1, "1.1.1.1, 9.9.9.9", "9.9.9.9"), (1, "", "127.0.0.1"), (1, "basura", "127.0.0.1")])
def test_ip_solo_confia_en_los_proxies_propios(rf, settings, proxies, cabecera, esperada):
    from operacion.limites import ip_de
    settings.PROXIES_DE_CONFIANZA = proxies
    assert ip_de(rf.get("/", HTTP_X_FORWARDED_FOR=cabecera)) == esperada


def test_entrar_limita_por_cuenta_e_ip_sin_bloquear_a_otros(client, gestion, settings):
    settings.PROXIES_DE_CONFIANZA = 1

    def probar(clave, ip):
        return client.post(reverse("entrar"), {"username": "ana", "password": clave}, HTTP_X_FORWARDED_FOR=ip)
    assert [probar("mala", "1.1.1.1").status_code for _ in range(6)] == [200] * 5 + [429]
    assert probar("clave-de-prueba", "1.1.1.1").status_code == 429
    assert probar("clave-de-prueba", "2.2.2.2").status_code == 302


def test_admin_usa_la_misma_entrada_y_es_de_solo_lectura(client, admin_client, solicitud):
    assert reverse("entrar") in client.get("/admin/login/").url
    s = solicitud()
    ruta = reverse("admin:operacion_solicitud_change", args=[s.pk])
    assert admin_client.get(ruta).status_code == 200
    assert admin_client.post(ruta, {"estado": "atendida"}).status_code == 403
    assert admin_client.get(reverse("admin:operacion_solicitud_add")).status_code == 403


def test_priorizar_no_pide_rutas():
    from nucleo.casos import Priorizar
    from nucleo.dominio import Plan, Punto
    vistas = []

    class Espia:
        def planificar(self, solicitudes, *_):
            vistas.extend(solicitudes)
            return Plan((), {}, {}, "x")
    from datetime import UTC, datetime

    from nucleo.dominio import SolicitudAPlanificar
    Priorizar(Espia(), Punto(0, 0), 150).ejecutar([SolicitudAPlanificar("a", datetime.now(UTC), Punto(1, 1), "x")])
    assert vistas[0].punto is None


# --- Observaciones del árbitro

def test_un_orden_sin_recorrido_calculado_no_es_una_ruta(client, gestion, solicitud, aislado):
    aislado.km = None
    r = entrar(client, gestion).post(reverse("planificar"), {"solicitud": [solicitud().pk]}, follow=True)
    assert "no responde" in r.text and not Ruta.objects.exists()


@pytest.mark.parametrize("variante", ["ANA", "ana ", " ana", "ａna"])
def test_el_tope_no_se_elude_escribiendo_distinto_el_usuario(client, gestion, variante):
    for _ in range(5):
        client.post(reverse("entrar"), {"username": "ana", "password": "mala"})
    assert client.post(reverse("entrar"), {"username": variante, "password": "clave-de-prueba"}).status_code == 429


def test_ya_no_lo_necesita_cierra_la_solicitud(ruta_en_curso, terreno):
    parada = ruta_en_curso.paradas.first()
    servicios.registrar_parada(parada.pk, terreno, entregada=False, motivo="Ya no lo necesita")
    parada.solicitud.refresh_from_db()
    assert parada.solicitud.estado == "cerrada"


def test_no_se_entrega_mas_de_lo_que_carga_el_vehiculo(ruta_en_curso, terreno, foto):
    una, otra = ruta_en_curso.paradas.all()
    servicios.registrar_parada(una.pk, terreno, entregada=True, sacos=100, foto=foto())
    with pytest.raises(ErrorDeNegocio):
        servicios.registrar_parada(otra.pk, terreno, entregada=True, sacos=51, foto=foto())


def test_reintentar_una_parada_guardada_no_rellena_la_siguiente(client, ruta_en_curso, terreno, foto):
    entrar(client, terreno)
    url = reverse("registrar", args=[ruta_en_curso.paradas.first().pk])
    client.post(url, {"resultado": "entregada", "sacos": 7, "foto": foto()})
    r = client.post(url, {"resultado": "entregada", "sacos": 7, "foto": foto()}, follow=True)
    assert "La parada 1 ya estaba guardada" in r.text and 'value="7"' not in r.text and "checked" not in r.text


def test_sesion_vencida_en_htmx_lleva_a_entrar(client, db):
    r = client.get(reverse("bandeja"), **HTMX)
    assert r.status_code == 204 and r["HX-Redirect"] == reverse("entrar")


def test_volver_atras_entrega_la_pagina_completa(client, gestion):
    r = entrar(client, gestion).get(reverse("bandeja"), **HTMX, HTTP_HX_HISTORY_RESTORE_REQUEST="true")
    assert "<html" in r.text


def test_sin_valkey_los_vecinos_pueden_pedir(client, db, gestion, settings):
    settings.CACHES = {"default": settings.CACHES["default"] | {"LOCATION": "redis://127.0.0.1:1/0"}}
    assert client.post(reverse("pedir"), VALIDO).status_code == 302 and Solicitud.objects.count() == 1
    assert client.post(reverse("entrar"), {"username": "ana", "password": "clave-de-prueba"}).status_code == 302
    assert client.get(reverse("bandeja")).status_code == 200


def test_errores_en_espanol_y_con_marca(client, gestion, rf):
    from django.views.defaults import server_error
    assert "No encontramos" in client.get("/no-existe/").text
    assert "No tienes permiso" in entrar(client, gestion).get(reverse("mis_rutas")).text
    assert "El sistema falló" in server_error(rf.get("/")).content.decode()


def test_tope_de_solicitudes_por_plan(client, gestion, solicitud, monkeypatch):
    monkeypatch.setattr("nucleo.casos.MAXIMO_POR_PLAN", 1)
    ids = [solicitud().pk, solicitud(direccion="Otra 2").pk]
    assert "como máximo 1" in entrar(client, gestion).post(
        reverse("planificar"), {"solicitud": ids}, follow=True).text


def test_propone_solo_los_sacos_que_quedan(client, ruta_en_curso, terreno, foto):
    una = ruta_en_curso.paradas.first()
    servicios.registrar_parada(una.pk, terreno, entregada=True, sacos=140, foto=foto())
    assert 'value="10"' in entrar(client, terreno).get(reverse("terreno", args=[ruta_en_curso.pk])).text


# --- Sin señal: entregas que llegan desde el teléfono

ENVIO = "7c0f6a52-5a0e-4a35-9f0e-2f4d1b1f0c11"


def sincronizar(client, parada, **datos):
    return client.post(reverse("sincronizar", args=[parada.pk]),
                       {"resultado": "no_entregada", "motivo": "No había nadie", "envio": ENVIO} | datos)


def test_reenviar_la_misma_entrega_no_la_duplica(client, ruta_en_curso, terreno, foto):
    entrar(client, terreno)
    parada = ruta_en_curso.paradas.first()
    codigos = [sincronizar(client, parada, resultado="entregada", sacos=9, foto=foto()).status_code for _ in range(3)]
    assert codigos == [200] * 3
    assert Evento.objects.filter(accion="parada_entregada").count() == 1
    otro = sincronizar(client, parada, envio="11111111-1111-4111-8111-111111111111")
    assert otro.status_code == 409 and "ya estaba guardada" in otro.json()["mensaje"]


def test_reenviar_la_ultima_parada_de_una_ruta_terminada(client, ruta_en_curso, terreno):
    entrar(client, terreno)
    una, otra = ruta_en_curso.paradas.all()
    sincronizar(client, una)
    ultimo = {"envio": "22222222-2222-4222-8222-222222222222"}
    assert [sincronizar(client, otra, **ultimo).status_code for _ in range(2)] == [200, 200]
    ruta_en_curso.refresh_from_db()
    assert ruta_en_curso.estado == "terminada"


def test_sincronizar_dice_a_la_cola_que_hacer(client, ruta_en_curso, terreno, otro_terreno, gestion):
    parada = ruta_en_curso.paradas.first()
    assert sincronizar(client, parada).status_code == 401
    for ajeno in (otro_terreno, gestion):
        assert sincronizar(entrar(client, ajeno), parada).status_code == 404
    entrar(client, terreno)
    assert sincronizar(client, parada, motivo="").status_code == 422
    assert sincronizar(client, parada, envio="no-es-uuid").status_code == 422
    parada.refresh_from_db()
    assert parada.resultado == "pendiente"


def test_sincronizar_exige_csrf(ruta_en_curso, terreno):
    from django.test import Client
    estricto = Client(enforce_csrf_checks=True)
    assert sincronizar(entrar(estricto, terreno), ruta_en_curso.paradas.first()).status_code == 403


@pytest.mark.parametrize(("minutos", "se_respeta"), [(-1, True), (60, False), (-60 * 24 * 30, False)])
def test_hora_en_terreno_solo_si_es_creible(client, ruta_en_curso, terreno, minutos, se_respeta):
    from datetime import timedelta

    from django.utils import timezone
    Ruta.objects.update(creada=timezone.now() - timedelta(hours=1))
    declarada = timezone.now() + timedelta(minutes=minutos)
    parada = ruta_en_curso.paradas.first()
    sincronizar(entrar(client, terreno), parada, ocurrida=declarada.isoformat())
    parada.refresh_from_db()
    assert (abs(parada.ocurrida - declarada).total_seconds() < 1) == se_respeta
    assert parada.ocurrida <= parada.registrada


# --- Aplicación instalable

def test_solo_la_ruta_en_curso_se_puede_guardar_en_el_telefono(client, ruta_en_curso, terreno, gestion):
    entrar(client, terreno)
    url = reverse("terreno", args=[ruta_en_curso.pk])
    assert client.get(url)["X-Sin-Conexion"] == client.get(reverse("mis_rutas"))["X-Sin-Conexion"] == "si"
    Ruta.objects.update(estado="terminada")
    assert client.get(url)["X-Sin-Conexion"] == "no"
    entrar(client, gestion)
    assert "X-Sin-Conexion" not in client.get(reverse("bandeja")) and "terreno.js" not in client.get("/rutas/").text


def test_trabajador_y_manifiesto(client, db):
    trabajador = client.get("/sw.js")
    assert trabajador["Content-Type"] == "text/javascript" and "no-cache" in trabajador["Cache-Control"]
    assert "__VERSION__" not in trabajador.text and "/sin-conexion/" in trabajador.text
    manifiesto = client.get("/manifest.webmanifest").json()
    assert manifiesto["display"] == "standalone" and {i["sizes"] for i in manifiesto["icons"]} == {"192x192", "512x512"}
    assert "No hay señal" in client.get("/sin-conexion/").text


def test_la_confirmacion_repite_el_envio(client, ruta_en_curso, terreno):
    r = sincronizar(entrar(client, terreno), ruta_en_curso.paradas.first(), usuario=terreno.pk).json()
    assert r == {"envio": ENVIO}


def test_entrega_de_otra_persona_espera_a_su_duena(client, ruta_en_curso, terreno, otro_terreno):
    parada = ruta_en_curso.paradas.first()
    assert sincronizar(entrar(client, otro_terreno), parada, usuario=terreno.pk).status_code == 401
    assert sincronizar(entrar(client, terreno), parada, usuario=terreno.pk).status_code == 200


def test_envio_repetido_en_otra_parada_es_conflicto(client, ruta_en_curso, terreno):
    entrar(client, terreno)
    una, otra = ruta_en_curso.paradas.all()
    assert [sincronizar(client, p).status_code for p in (una, otra)] == [200, 409]


@pytest.mark.parametrize("hora", ["ayer", "2026-99-99T10:00:00Z", "2026-12-30T10:00:00"])
def test_hora_ilegible_no_pierde_la_entrega(client, ruta_en_curso, terreno, hora):
    parada = ruta_en_curso.paradas.first()
    assert sincronizar(entrar(client, terreno), parada, ocurrida=hora).status_code == 200
    parada.refresh_from_db()
    assert parada.ocurrida == parada.registrada


def test_pagina_sin_conexion_no_guarda_a_quien_estaba_conectado(client, terreno):
    texto = entrar(client, terreno).get("/sin-conexion/").text
    assert "data-usuario" not in texto and "Salir</button>" not in texto and "terreno.js" not in texto


def test_una_ruta_ajena_o_inexistente_sale_del_telefono(client, ruta_en_curso, otro_terreno, gestion):
    url = reverse("terreno", args=[ruta_en_curso.pk])
    for ajeno, codigo in ((otro_terreno, 404), (gestion, 403)):
        r = entrar(client, ajeno).get(url)
        assert (r.status_code, r["X-Sin-Conexion"]) == (codigo, "no")
