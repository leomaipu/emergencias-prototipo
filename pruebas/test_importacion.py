"""Datos y direcciones inventados: las pruebas nunca consultan una capa real."""
import json
from datetime import UTC, date, datetime, timedelta
from urllib.parse import parse_qs

import httpx
import pytest
from django.core.management import CommandError, call_command
from django.urls import reverse
from django.utils import timezone

from adaptadores import arcgis
from adaptadores.arcgis import Credencial, FuenteArcGis, leer_capas
from nucleo.dominio import ErrorDeNegocio, FuenteNoDisponible, Punto
from operacion import importacion, mapa, repetidas
from operacion.models import Evento, Importacion, Solicitud

CAMPOS = {"id": "guid", "creacion": "creado", "fecha": "cuando", "direccion": "calle", "barrio": "sector",
          "nombre": "quien", "telefono": "fono", "requerimiento": "tipo", "agua_dentro": "agua"}
DATOS = {"clave": "ejemplo", "nombre": "Formulario de ejemplo", "url": "https://ejemplo.invalid/0", "valor": "sacos",
         "campos": CAMPOS}
CAPA = leer_capas(json.dumps([DATOS]))[0]
AHORA = datetime(2026, 12, 30, 12, tzinfo=UTC)


def ms(momento):
    return int(momento.timestamp() * 1000)


def fila(i="1", x=-70.76, y=-33.51, **cambios):
    return {"attributes": {"guid": f"{{ID-{i}}}", "creado": ms(AHORA), "cuando": ms(AHORA), "calle": f"Calle {i}",
                           "sector": "MAIPU CENTRO", "quien": "Persona", "fono": "912345678", "tipo": "sacos,otro",
                           "agua": "Sí"} | cambios, "geometry": {"x": x, "y": y}}


class Servidor:
    def __init__(self, *paginas):
        self.paginas, self.pedidos = list(paginas), []

    def __call__(self, peticion):
        self.pedidos.append((peticion, {k: v[0] for k, v in parse_qs(peticion.content.decode()).items()}))
        pagina = self.paginas.pop(0)
        return pagina if isinstance(pagina, httpx.Response) else httpx.Response(200, json=pagina)


def fuente(servidor, credencial=None, capa=CAPA):
    return FuenteArcGis(capa, credencial or Credencial(token="secreto-t"), transporte=httpx.MockTransport(servidor))


# --- Lectura

def test_lee_paginas_y_no_pone_la_credencial_en_la_url():
    servidor = Servidor({"features": [fila("1")], "exceededTransferLimit": True}, {"features": [fila("2")]})
    lectura = fuente(servidor).leer()
    leidas, dudosas = lectura.solicitudes, lectura.dudosas
    assert [s.id for s in leidas] == ["id-1", "id-2"] and dudosas == 0
    assert leidas[0].telefono == "+56912345678" and leidas[0].riesgos.agua_dentro
    assert servidor.pedidos[1][1]["resultOffset"] == "1"
    for peticion, cuerpo in servidor.pedidos:
        assert "secreto-t" not in str(peticion.url) and cuerpo["token"] == "secreto-t"
        assert set(cuerpo["outFields"].split(",")) == set(CAMPOS.values())


def test_pide_un_token_con_la_aplicacion_registrada():
    servidor = Servidor({"access_token": "nuevo"}, {"features": []})
    fuente(servidor, Credencial(cliente="c", secreto="s", portal="https://portal.invalid/")).leer()
    assert str(servidor.pedidos[0][0].url) == "https://portal.invalid/sharing/rest/oauth2/token"
    assert servidor.pedidos[1][1]["token"] == "nuevo"
    with pytest.raises(FuenteNoDisponible):
        fuente(Servidor({}), Credencial(cliente="c", secreto="s")).leer()


def test_sin_credencial_no_consulta():
    servidor = Servidor()
    with pytest.raises(FuenteNoDisponible, match="credencial"):
        FuenteArcGis(CAPA, Credencial(), transporte=httpx.MockTransport(servidor)).leer()
    assert not servidor.pedidos and "secreto" not in repr(Credencial(token="secreto"))


@pytest.mark.parametrize("respuesta", [
    {"error": {"code": 498, "message": "detalle interno"}}, {"error": {"code": 400}}, {"error": "invalid_client"}, {},
    [], httpx.Response(500), httpx.Response(302, headers={"location": "https://otro.invalid"}),
    httpx.Response(200, text="<html>")])
def test_respuestas_malas_no_filtran_detalles(respuesta):
    with pytest.raises(FuenteNoDisponible) as error:
        fuente(Servidor(respuesta)).leer()
    assert "detalle" not in str(error.value) and "invalid" not in str(error.value).lower()


def test_una_capa_sin_fin_se_corta(monkeypatch):
    monkeypatch.setattr(arcgis, "PAGINAS", 2)
    pagina = {"features": [fila()], "exceededTransferLimit": True}
    with pytest.raises(FuenteNoDisponible, match="más registros"):
        fuente(Servidor(pagina, pagina)).leer()


def test_traduce_lo_que_escriben_las_personas():
    malas = [fila("5", creado=None), fila("6", guid=None), {"attributes": {"guid": "7"}}]
    filas = [fila("1", x=0, y=0), fila("2", x="NaN"), fila("3", cuando=ms(AHORA + timedelta(days=300)), agua=None),
             fila("4", tipo="poda"), fila("8", cuando=ms(AHORA - timedelta(days=2)), fono="123"), *malas]
    filas.append({**fila("9"), "geometry": None})
    lectura = fuente(Servidor({"features": filas})).leer()
    leidas, dudosas = lectura.solicitudes, lectura.dudosas
    assert lectura.otras == 1
    por_id = {s.id: s for s in leidas}
    assert set(por_id) == {"id-1", "id-2", "id-3", "id-8", "id-9"} and dudosas == 3
    assert por_id["id-1"].punto is por_id["id-2"].punto is por_id["id-9"].punto is None
    assert por_id["id-3"].creada == AHORA and not por_id["id-3"].riesgos.agua_dentro
    assert por_id["id-8"].creada == AHORA - timedelta(days=2) and por_id["id-8"].telefono == ""


@pytest.mark.parametrize("cambio", [{"url": "http://ejemplo.invalid"}, {"campos": {"id": "x"}},
                                    {"campos": CAMPOS | {"rut": "rut"}}])
def test_configuracion_invalida_no_arranca(cambio):
    with pytest.raises(ValueError, match="ARCGIS_FUENTES"):
        leer_capas(json.dumps([DATOS | cambio]))
    with pytest.raises(ValueError, match="repetidas"):
        leer_capas(json.dumps([DATOS, DATOS]))


# --- Importación

@pytest.fixture
def importa(db, settings, monkeypatch):
    settings.ARCGIS = {"CAPAS": (CAPA,), "CREDENCIAL": Credencial(token="t"), "DESDE": date(2026, 12, 1)}

    def con(*respuestas, actor=None):
        fuentes = [fuente(Servidor(r), capa=leer_capas(json.dumps([DATOS | {"clave": f"f{n}"}]))[0])
                   for n, r in enumerate(respuestas)]
        monkeypatch.setattr(importacion, "_fuentes", lambda: fuentes)
        return importacion.importar(actor)
    return con


def test_importar_dos_veces_no_duplica_y_actualiza_solo_pendientes(importa):
    primera = importa({"features": [fila("1"), fila("2"), fila("3", creado=ms(datetime(2026, 1, 1, tzinfo=UTC)))]})
    assert primera.estado == "completa"
    assert {k: primera.resultado[0][k] for k in ("nuevas", "anteriores", "dudosas")} == {
        "nuevas": 2, "anteriores": 1, "dudosas": 0}
    s = Solicitud.objects.get(id_externo="id-1")
    assert s.barrio == "Maipú Centro" and s.punto == Punto(-33.51, -70.76)
    Solicitud.objects.filter(id_externo="id-2").update(estado="cerrada")
    segunda = importa({"features": [fila("1", calle="Calle nueva 5"), fila("2", calle="Otra 9")]})
    assert (segunda.resultado[0]["actualizadas"], segunda.resultado[0]["sin_cambios"]) == (1, 1)
    assert Solicitud.objects.count() == 2 and Solicitud.objects.get(id_externo="id-2").direccion == "Calle 2"
    assert Evento.objects.get().detalle == {"campos": ["direccion"]}


def test_sin_punto_valido_usa_el_centro_del_barrio(importa):
    importa({"features": [fila("1", x=-60, y=-33), fila("2", x=0, y=0, sector="No existe")]})
    s1, s2 = (Solicitud.objects.get(id_externo=f"id-{n}") for n in (1, 2))
    assert s1.ubicacion_aproximada and s1.latitud == pytest.approx(mapa.centro_de("Maipú Centro")[0])
    assert s2.punto is None and not s2.ubicacion_aproximada


def test_una_fuente_caida_no_detiene_a_la_otra(importa):
    parcial = importa(httpx.Response(500), {"features": [fila()]})
    assert parcial.estado == "parcial" and "falla" in parcial.resultado[0] and Solicitud.objects.count() == 1
    assert importa(httpx.Response(500)).estado == "fallida"


def test_una_a_la_vez_y_se_recupera_de_un_corte(importa, monkeypatch):
    previa = Importacion.objects.create()
    with pytest.raises(ErrorDeNegocio, match="en curso"):
        importa({"features": []})
    Importacion.objects.filter(pk=previa.pk).update(iniciada=timezone.now() - timedelta(hours=1))
    assert importa({"features": []}).estado == "completa"
    monkeypatch.setattr(importacion, "_guardar", lambda *_: 1 / 0)
    fallida = importa({"features": [fila()]})
    assert fallida.estado == "fallida" and "ZeroDivisionError" in fallida.resultado[0]["falla"]


def test_boton_solo_si_esta_configurado(client, gestion, importa, monkeypatch, settings):
    client.force_login(gestion)
    assert "Traer solicitudes nuevas" in client.get(reverse("bandeja")).text
    monkeypatch.setattr(importacion, "_fuentes", lambda: [
        fuente(Servidor({"features": [fila("1"), fila("2", creado=None)]})), fuente(Servidor(httpx.Response(500)))])
    texto = client.post(reverse("importar"), follow=True).text
    assert "Solicitudes nuevas: 1" in texto and "no se pudieron leer: 1" in texto and "no respondió" in texto
    settings.ARCGIS = settings.ARCGIS | {"DESDE": None}
    assert "Traer solicitudes nuevas" not in client.get(reverse("bandeja")).text
    assert "Falta configurar" in client.post(reverse("importar"), follow=True).text


def test_comando_programado(importa, monkeypatch, capsys):
    monkeypatch.setattr(importacion, "_fuentes", lambda: [fuente(Servidor({"features": [fila()]}))])
    call_command("importar_solicitudes")
    assert "nuevas: 1" in capsys.readouterr().out
    monkeypatch.setattr(importacion, "_fuentes", lambda: [fuente(Servidor(httpx.Response(500)))])
    with pytest.raises(CommandError, match="falló"):
        call_command("importar_solicitudes")
    Importacion.objects.create()
    with pytest.raises(CommandError, match="en curso"):
        call_command("importar_solicitudes")


def test_lo_importado_tambien_se_compara(importa):
    Solicitud.objects.create(creada=AHORA, direccion="CALLE 1", telefono="+56912345678")
    importa({"features": [fila("1")]})
    assert len(repetidas.sugeridas()) == 2


@pytest.mark.parametrize("malo", [{"calle": "Calle\x00 7"}, {"sector": "\x00"}, {"quien": "Ana \ud800"},
                                  {"guid": "x" * 65}])
def test_un_registro_corrupto_no_detiene_a_los_demas(importa, malo):
    cuerpo = json.dumps({"features": [fila("1"), fila("2", **malo), fila("3")]})
    hecha = importa(httpx.Response(200, text=cuerpo), {"features": [fila("4")]})
    assert hecha.estado == "completa" and {"id-1", "id-3", "id-4"} <= set(
        Solicitud.objects.values_list("id_externo", flat=True))
    assert Solicitud.objects.count() + hecha.resultado[0]["dudosas"] == 4


def test_una_fecha_mal_digitada_no_pierde_la_solicitud(importa):
    importa({"features": [fila("1", cuando=ms(AHORA - timedelta(days=365))), fila("2", cuando=0)]})
    assert [s.creada for s in Solicitud.objects.all()] == [AHORA, AHORA]


def test_el_requerimiento_tolera_mayusculas_y_lo_ajeno_se_informa(client, gestion, importa, monkeypatch):
    assert importa({"features": [fila("1", tipo=" SACOS ")]}).resultado[0]["nuevas"] == 1
    monkeypatch.setattr(importacion, "_fuentes", lambda: [
        fuente(Servidor({"features": [fila("2", tipo="poda"), fila("3", tipo=None)]}))])
    client.force_login(gestion)
    texto = client.post(reverse("importar"), follow=True).text
    assert "ningún registro pide sacos" in texto and "no se pudieron leer: 1" in texto


def test_si_nada_se_entiende_es_una_falla(importa):
    sin_campo = fila()
    del sin_campo["attributes"]["agua"]
    assert "cambió de formato" in importa({"features": [sin_campo]}).resultado[0]["falla"]


@pytest.mark.parametrize(("valor", "hay"), [("yes", True), ("Sí, un adulto mayor", True), (1, True), ("No", False),
                                            ("no aplica", False), (0, False), (None, False), ("", False)])
def test_un_riesgo_dudoso_se_asume(valor, hay):
    [s] = fuente(Servidor({"features": [fila(agua=valor)]})).leer().solicitudes
    assert s.riesgos.agua_dentro is hay


def test_reloj_adelantado_no_llena_el_historial(importa):
    futura = ms(timezone.now() + timedelta(days=2))
    for _ in range(2):
        hecha = importa({"features": [fila(creado=futura, cuando=None)]})
    assert hecha.resultado[0]["sin_cambios"] == 1 and not Evento.objects.exists()


def test_el_portal_tambien_exige_https():
    with pytest.raises(ValueError, match="https"):
        Credencial(cliente="c", secreto="s", portal="http://portal.invalid")


def test_valores_extremos_e_identificadores_repetidos_se_cuentan(importa):
    vacia = fila("2", creado=-62135596800000)  # la «fecha vacía» de algunos sistemas
    hecha = importa({"features": [fila("1"), vacia, fila("3", x=10**400), fila("1", calle="Otra 5")]})
    assert (hecha.resultado[0]["nuevas"], hecha.resultado[0]["dudosas"]) == (2, 2)


@pytest.mark.parametrize("filas", [[fila("1"), fila("2", creado=None)], [fila("1", tipo="poda")]])
def test_la_tarea_programada_avisa_si_hay_algo_por_revisar(importa, monkeypatch, filas):
    monkeypatch.setattr(importacion, "_fuentes", lambda: [fuente(Servidor({"features": filas}))])
    with pytest.raises(CommandError, match="por revisar"):
        call_command("importar_solicitudes")
