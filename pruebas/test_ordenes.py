import threading

import pytest
from django.db import connection
from django.urls import reverse

from nucleo.dominio import ErrorDeNegocio
from operacion import servicios
from operacion.models import Evento, Ruta, Vehiculo


@pytest.fixture
def orden(gestion, terreno, solicitud, vehiculo):
    [ruta], _ = servicios.proponer_rutas([str(solicitud(agua_dentro=True).pk)], gestion)
    return servicios.aprobar(ruta.pk, terreno, vehiculo, gestion)


def test_la_orden_congela_prioridad_y_se_puede_imprimir(client, gestion, orden):
    parada = orden.paradas.get()
    assert (orden.codigo, parada.nivel, parada.razones) == ("OS-0001", "CRITICAL", ["Razón"])
    client.force_login(gestion)
    pagina = client.get(reverse("orden", args=[orden.pk])).text
    for texto in ("OS-0001", "Vehículo 1", "Prioridad crítica", "Entró agua", "data-imprimir", "Orden aprobada"):
        assert texto in pagina
    assert "OS-0001" in client.get(reverse("ordenes")).text


def test_una_propuesta_no_es_una_orden(client, gestion, solicitud, vehiculo):
    [ruta], _ = servicios.proponer_rutas([str(solicitud().pk)], gestion)
    client.force_login(gestion)
    assert ruta.codigo.startswith("R-")
    assert client.get(reverse("orden", args=[ruta.pk])).status_code == 404
    assert "Todavía no hay órdenes" in client.get(reverse("ordenes")).text


def test_cancelar_conserva_la_orden_y_devuelve_las_solicitudes(client, gestion, terreno, orden, vehiculo):
    client.force_login(gestion)
    url = reverse("cancelar", args=[orden.pk])
    for vacio in ("  ", "\x00"):
        assert "Escribe por qué" in client.post(url, {"motivo": vacio}, follow=True).text
    assert "muy largo" in client.post(url, {"motivo": "x" * 201}, follow=True).text
    r = client.post(url, {"motivo": "Se averió el vehículo"}, follow=True)
    assert "volvieron a la bandeja" in r.text and "Se averió el vehículo" in r.text
    assert len(servicios.bandeja()) == 1
    assert "OS-0001" in client.get(reverse("ordenes")).text and "OS-0001" not in client.get(reverse("rutas")).text
    assert "no admite" in client.post(url, {"motivo": "otra vez"}, follow=True).text
    client.force_login(terreno)
    assert client.get(reverse("terreno", args=[orden.pk])).status_code == 404
    assert "OS-0001" not in client.get(reverse("mis_rutas")).text
    [nueva], _ = servicios.proponer_rutas([str(s.pk) for s in servicios.bandeja()], gestion)
    assert servicios.aprobar(nueva.pk, terreno, vehiculo, gestion).codigo == "OS-0002"


def test_no_se_cancela_ni_cambia_una_ruta_en_curso(ruta_en_curso, gestion, otro_terreno, vehiculo):
    with pytest.raises(ErrorDeNegocio):
        servicios.cancelar(ruta_en_curso.pk, "motivo", gestion)
    with pytest.raises(ErrorDeNegocio):
        servicios.cambiar_cuadrilla(ruta_en_curso.pk, otro_terreno, vehiculo, gestion)


def test_cambiar_cuadrilla_antes_de_salir(client, gestion, terreno, otro_terreno, orden, vehiculo):
    otro = Vehiculo.objects.create(nombre="Camión", patente="XXXX00")
    client.force_login(gestion)
    url, datos = reverse("cambiar_cuadrilla", args=[orden.pk]), {"responsable": otro_terreno.pk, "vehiculo": otro.pk}
    for _ in range(2):  # repetir el mismo cambio no deja otro movimiento
        assert "Camión (XXXX00)" in client.post(url, datos, follow=True).text
    assert Evento.objects.filter(accion="cuadrilla_cambiada").count() == 1
    assert "Elige el vehículo" in client.post(url, {"responsable": terreno.pk}, follow=True).text
    client.force_login(terreno)
    assert client.get(reverse("terreno", args=[orden.pk])).status_code == 404


def test_vehiculos_inactivos(gestion, terreno, solicitud, vehiculo):
    [ruta], _ = servicios.proponer_rutas([str(solicitud().pk)], gestion)
    Vehiculo.objects.update(activo=False)
    vehiculo.refresh_from_db()
    with pytest.raises(ErrorDeNegocio, match="no está disponible"):
        servicios.aprobar(ruta.pk, terreno, vehiculo, gestion)
    with pytest.raises(ErrorDeNegocio, match="No hay vehículos"):
        servicios.proponer_rutas([str(solicitud(direccion="Otra 3").pk)], gestion)


def test_ordenes_inexistentes(client, gestion):
    client.force_login(gestion)
    assert client.get(reverse("orden", args=[99])).status_code == 404
    assert client.post(reverse("cancelar", args=[99]), {"motivo": "x"}).status_code == 404


def test_vehiculos_no_se_borran(admin_client, vehiculo):
    assert admin_client.get(reverse("admin:operacion_vehiculo_changelist")).status_code == 200
    assert admin_client.get(reverse("admin:operacion_vehiculo_delete", args=[vehiculo.pk])).status_code == 403


@pytest.mark.django_db(transaction=True)
def test_dos_aprobaciones_a_la_vez_no_repiten_folio(gestion, terreno, solicitud, vehiculo):
    rutas = [servicios.proponer_rutas([str(solicitud(direccion=f"Calle {n}").pk)], gestion)[0][0] for n in range(4)]
    barrera, fallas = threading.Barrier(4), []

    def aprobar(ruta):
        try:
            barrera.wait(5)
            servicios.aprobar(ruta.pk, terreno, vehiculo, gestion)
        except Exception as error:  # el hilo no puede fallar en silencio
            fallas.append(error)
        finally:
            connection.close()
    hilos = [threading.Thread(target=aprobar, args=(r,)) for r in rutas]
    [h.start() for h in hilos]
    [h.join(10) for h in hilos]
    assert not fallas and sorted(Ruta.objects.values_list("folio", flat=True)) == [1, 2, 3, 4]


@pytest.mark.django_db(transaction=True)
def test_no_inicia_quien_dejo_de_ser_responsable(gestion, terreno, otro_terreno, orden, vehiculo, monkeypatch):
    """La oficina cambia la orden justo entre que se revisa a la persona y se bloquea la ruta."""
    original = servicios._bloquear

    def despues_del_cambio(*args):
        monkeypatch.setattr(servicios, "_bloquear", original)
        servicios.cambiar_cuadrilla(orden.pk, otro_terreno, vehiculo, gestion)
        return original(*args)
    monkeypatch.setattr(servicios, "_bloquear", despues_del_cambio)
    with pytest.raises(ErrorDeNegocio, match="otra persona"):
        servicios.iniciar(orden.pk, terreno)
    orden.refresh_from_db()
    assert orden.estado == "aprobada"
