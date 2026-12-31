from datetime import UTC, datetime, timedelta

import pytest
from django.db import IntegrityError, transaction
from django.urls import reverse

from nucleo.dominio import Conflicto, Riesgos
from nucleo.repetidas import Registro, buscar, cual_queda
from nucleo.textos import clave, telefono_chileno
from operacion import repetidas, servicios
from operacion.models import Evento, Solicitud

HOY = datetime(2026, 12, 30, tzinfo=UTC)


def reg(i, direccion="Calle Ejemplo 12", telefono="1", dias=0, pendiente=True, principal=None):
    return Registro(i, direccion, telefono, HOY - timedelta(days=dias), pendiente, principal)


# --- Regla

@pytest.mark.parametrize(("a", "b", "parecidas"), [
    (reg("a"), reg("b", "CALLE  EJEMPLO, 12"), True),
    (reg("a", "Peñalolén 5"), reg("b", "penalolen 5"), True),
    (reg("a"), reg("b", "Calle Ejemplo 120"), False),
    (reg("a"), reg("b", "Calle Ejemplo 12 depto 3"), False),
    (reg("a", "Calle Ejemplo"), reg("b", "Calle Ejemplo"), False),
    (reg("a", ""), reg("b", ""), False),
    (reg("a", "Av. 5 de Abril"), reg("b", "Av 5 de abril"), False),
    (reg("a", "Av. 5 de Abril 120"), reg("b", "Av 5 de abril 120"), True),
    (reg("a"), reg("b", dias=7), True),
    (reg("a"), reg("b", dias=8), False),
    (reg("a", pendiente=False), reg("b", pendiente=False), False),
    (reg("a"), reg("b", pendiente=False), True),
])
def test_cuando_se_parecen(a, b, parecidas):
    assert bool(buscar([a, b])) is parecidas


def test_el_telefono_solo_distingue_la_confianza():
    [igual] = buscar([reg("a"), reg("b")])
    [distinto] = buscar([reg("a"), reg("b", telefono="2")])
    [vacio] = buscar([reg("a", telefono=""), reg("b", telefono="")])
    assert igual.mismo_telefono and not distinto.mismo_telefono and not vacio.mismo_telefono


def test_descartadas_no_vuelven_y_las_unidas_cuentan_como_su_principal():
    assert buscar([reg("a"), reg("b")], [frozenset("ab")]) == []
    unida = reg("b", pendiente=False, principal="a")
    assert buscar([reg("a"), unida]) == []
    assert buscar([reg("a", dias=10, pendiente=False), reg("b", dias=5, pendiente=False, principal="a"),
                   reg("c")])[0].ids == frozenset("ac")


def test_queda_la_que_ya_salio_y_si_no_la_mas_antigua():
    assert cual_queda(reg("a", dias=3), reg("b", pendiente=False)).id == "b"
    assert cual_queda(reg("a"), reg("b", dias=1)).id == "b"


@pytest.mark.parametrize(("texto", "esperado"), [
    ("9 1234 5678", "+56912345678"), ("+56 9 1234 5678", "+56912345678"), ("123", None), ("", None)])
def test_telefono(texto, esperado):
    assert telefono_chileno(texto) == esperado


def test_clave():
    assert clave("  Avda. Ñuñoa  #12-B ") == "AVDA NUNOA 12 B"


# --- Decisiones

@pytest.fixture
def par(solicitud):
    return (solicitud(horas=5, agua_dentro=True),
            solicitud(horas=1, direccion="CALLE EJEMPLO 1", electrodependiente=True))


def test_unir_suma_los_riesgos_y_se_puede_deshacer(client, gestion, par):
    vieja, nueva = par
    client.force_login(gestion)
    assert client.get(reverse("bandeja")).text.count("Posible repetida") == 2
    ficha = client.get(reverse("solicitud", args=[nueva.pk]))
    assert "Mismo teléfono" in ficha.text and str(vieja.pk) in ficha.text
    r = client.post(reverse("decidir_repetida", args=[nueva.pk]), {"otra": vieja.pk, "decision": "unir"}, follow=True)
    assert "una sola entrega" in r.text and "Unidas a esta" in r.text
    assert [s.pk for s in servicios.bandeja()] == [vieja.pk]
    vieja.refresh_from_db()
    assert vieja.riesgos == Riesgos(agua_dentro=True, electrodependiente=True)
    assert vieja.riesgos_declarados == Riesgos(agua_dentro=True)
    assert "Separar y devolver" in client.get(reverse("solicitud", args=[nueva.pk])).text
    client.post(reverse("decidir_repetida", args=[vieja.pk]), {"otra": nueva.pk, "decision": "separar"})
    assert len(servicios.bandeja()) == 2
    assert set(Evento.objects.values_list("accion", flat=True)) == {
        "repetida_unida", "repetida_recibida", "repetida_separada"}


def test_distintas_no_se_vuelven_a_sugerir(client, gestion, par):
    client.force_login(gestion)
    datos = {"otra": par[1].pk, "decision": "distintas"}
    for _ in range(2):
        client.post(reverse("decidir_repetida", args=[par[0].pk]), datos)
    assert repetidas.sugeridas() == {} and Evento.objects.count() == 2


def test_unir_una_principal_arrastra_a_las_suyas(gestion, solicitud):
    a, b, c = (solicitud(horas=h) for h in (3, 2, 1))
    repetidas.unir(c.pk, b.pk, gestion)
    repetidas.unir(b.pk, a.pk, gestion)
    assert set(a.repetidas.all()) == {b, c}
    assert repetidas.sugeridas() == {}


def test_conflictos(gestion, par):
    a, b = par
    with pytest.raises(Conflicto):
        repetidas.unir(a.pk, a.pk, gestion)
    with pytest.raises(Conflicto):
        repetidas.separar(a.pk, gestion)
    repetidas.unir(b.pk, a.pk, gestion)
    with pytest.raises(Conflicto):
        repetidas.unir(b.pk, a.pk, gestion)
    with pytest.raises(Conflicto):
        repetidas.unir(a.pk, b.pk, gestion)


@pytest.mark.parametrize("datos", [{}, {"otra": "x", "decision": "unir"},
                                   {"otra": "00000000-0000-0000-0000-000000000001", "decision": "unir"},
                                   {"otra": "00000000-0000-0000-0000-000000000001", "decision": "otra"}])
def test_decision_invalida_no_cambia_nada(client, gestion, par, datos):
    client.force_login(gestion)
    assert client.post(reverse("decidir_repetida", args=[par[0].pk]), datos, follow=True).status_code == 200
    assert Solicitud.objects.filter(estado="pendiente").count() == 2 and not Evento.objects.exists()


def test_no_se_planifican_dos_veces_la_misma_casa(client, gestion, par, vehiculo):
    client.force_login(gestion)
    r = client.post(reverse("planificar"), {"solicitud": [s.pk for s in par]}, follow=True)
    assert "parecen la misma" in r.text and Solicitud.objects.filter(estado="pendiente").count() == 2


def test_la_repetida_de_una_ya_planificada_se_une_a_ella(gestion, terreno, solicitud, vehiculo):
    vieja = solicitud()
    servicios.proponer_rutas([str(vieja.pk)], gestion)
    nueva = solicitud(horas=0)
    [sugerencia] = repetidas.sugeridas()[nueva.pk]
    assert sugerencia.queda == vieja


def test_la_base_impide_unidas_sin_principal(par):
    with pytest.raises(IntegrityError), transaction.atomic():
        Solicitud.objects.filter(pk=par[0].pk).update(estado="duplicada")


def test_la_ficha_advierte_si_el_barrio_es_otro(client, gestion, solicitud):
    una, _ = solicitud(), solicitud(barrio="Los Héroes")
    client.force_login(gestion)
    assert "es otro barrio" in client.get(reverse("solicitud", args=[una.pk])).text
