import ast
from datetime import UTC, datetime
from pathlib import Path

import httpx
import pytest

from adaptadores.planificador_http import PlanificadorHttp
from adaptadores.polilinea import decodificar
from nucleo.casos import Priorizar, ProponerRutas
from nucleo.dominio import (
    ErrorDeNegocio,
    Nivel,
    ParadaSugerida,
    Plan,
    PlanificadorNoDisponible,
    Punto,
    Riesgos,
    RutaSugerida,
    SolicitudAPlanificar,
    validar_entrega,
    validar_no_entrega,
)

ORIGEN = Punto(-33.5, -70.75)


def pedir(i, **k):
    return SolicitudAPlanificar(i, datetime(2026, 12, 30, tzinfo=UTC), Punto(-33.5, -70.7), "Centro", **k)


class Motor:
    def __init__(self, *rutas, sin_asignar=None):
        self.plan = Plan(tuple(RutaSugerida("x", tuple(ParadaSugerida(*p) for p in r), 1.0, 1) for r in rutas), {},
                         sin_asignar or {}, "x")

    def planificar(self, *_):
        return self.plan


@pytest.mark.parametrize("motor", [
    Motor([("a", 20)]),                                  # falta b
    Motor([("a", 20), ("b", 20), ("c", 20)]),            # sobra c
    Motor([("a", 20), ("b", 20)], [("a", 20)]),          # a repetida
    Motor([("a", 20), ("b", 20)], sin_asignar={"b": ""}),  # b en dos lados
    Motor([("a", 100), ("b", 60)]),                      # excede el camión
])
def test_rechaza_un_plan_incoherente(motor):
    with pytest.raises(PlanificadorNoDisponible):
        ProponerRutas(motor, ORIGEN, 150).ejecutar([pedir("a"), pedir("b")], 2)


def test_acepta_un_plan_coherente_y_exige_seleccion_y_vehiculos():
    caso = ProponerRutas(Motor([("a", 150)], sin_asignar={"b": "sin punto"}), ORIGEN, 150)
    assert caso.ejecutar([pedir("a"), pedir("b")], 1).rutas[0].sacos == 150
    with pytest.raises(ErrorDeNegocio):
        caso.ejecutar([], 1)
    with pytest.raises(ErrorDeNegocio):
        caso.ejecutar([pedir("a")], 0)


def test_sin_motor_la_bandeja_queda_sin_evaluar():
    class Caido:
        def planificar(self, *_):
            raise PlanificadorNoDisponible
    assert Priorizar(Caido(), ORIGEN, 150).ejecutar([pedir("a")])["a"].nivel is Nivel.SIN_EVALUAR


@pytest.mark.parametrize(("sacos", "foto"), [(None, True), (0, True), (151, True), (20, False)])
def test_entrega_invalida(sacos, foto):
    with pytest.raises(ErrorDeNegocio):
        validar_entrega(sacos, foto, 150)


def test_no_entrega_exige_motivo():
    with pytest.raises(ErrorDeNegocio):
        validar_no_entrega("  ")


def test_polilinea():
    assert decodificar("_p~iF~ps|U_ulLnnqC_mqNvxq`@") == (Punto(38.5, -120.2), Punto(40.7, -120.95),
                                                         Punto(43.252, -126.453))
    with pytest.raises(ValueError):
        decodificar("_p~iF~ps|")


RESPUESTA = {
    "engines": {"routing": {"strategy": "VROOM"}},
    "priorityEvaluations": [{"requestId": "a", "level": "CRITICAL", "reasons": ["Entró agua"]}],
    "routes": [{"sector": "Centro", "orderedRequestIds": ["a"], "distanceKm": 1.5, "estimatedMinutes": 8.6,
                "stops": [{"requestId": "a", "plannedQuantity": 20}],
                "geometry": {"points": "_p~iF~ps|U", "precision": 5}}],
    "unassignedRequests": [],
}


def adaptador(manejar):
    return PlanificadorHttp("http://motor/", 1, httpx.MockTransport(manejar))


def test_adaptador_traduce_y_no_envia_datos_de_contacto():
    enviados = []

    def manejar(peticion):
        enviados.append(peticion.content.decode())
        return httpx.Response(200, json=RESPUESTA)
    plan = adaptador(manejar).planificar([pedir("a", riesgos=Riesgos(agua_dentro=True))], ORIGEN, 1, 150)
    assert (plan.motor, plan.rutas[0].minutos, plan.prioridades["a"].nivel) == ("VROOM", 9, Nivel.CRITICA)
    assert '"hasIndoorFlooding":true' in enviados[0].replace(" ", "")
    assert not {"nombre", "telefono", "direccion", "contactName"} & set(enviados[0].split('"'))


@pytest.mark.parametrize("respuesta", [
    httpx.Response(503), httpx.Response(200, text="no es json"), httpx.Response(200, json={}),
    httpx.Response(200, json=RESPUESTA | {"priorityEvaluations": [{"requestId": "a", "level": "?", "reasons": []}]}),
])
def test_adaptador_convierte_toda_falla(respuesta):
    with pytest.raises(PlanificadorNoDisponible):
        adaptador(lambda _: respuesta).planificar([pedir("a")], ORIGEN, 1, 150)


def test_el_nucleo_no_depende_de_nadie():
    raiz = Path(__file__).parent.parent / "nucleo"
    permitidos = {"nucleo", "dataclasses", "datetime", "enum", "collections", "typing",
                  "itertools", "re", "unicodedata"}
    for archivo in raiz.glob("*.py"):
        for nodo in ast.walk(ast.parse(archivo.read_text())):
            modulos = [a.name for a in nodo.names] if isinstance(nodo, ast.Import) else \
                [nodo.module] if isinstance(nodo, ast.ImportFrom) else []
            assert {m.split(".")[0] for m in modulos} <= permitidos, archivo.name


def test_vehiculo_sin_carga_lo_explica():
    with pytest.raises(ErrorDeNegocio, match="toda la carga"):
        validar_entrega(1, True, 0)
