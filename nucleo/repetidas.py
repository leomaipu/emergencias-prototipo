"""Solicitudes que parecen la misma. Solo sugiere: decide una persona de la oficina.

No se usa la cercanía: vecinos de un mismo sector o edificio piden el mismo día y son hogares distintos. Es preferible
una entrega de más a una familia sin sacos.
"""
import re
from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime, timedelta
from itertools import combinations

from nucleo.textos import clave

VENTANA = timedelta(days=7)
NUMERO = re.compile(r"[0-9](?![0-9A-Z]* DE )")  # el de «5 de Abril» es parte del nombre


@dataclass(frozen=True, slots=True)
class Registro:
    id: str
    direccion: str
    telefono: str
    creada: datetime
    pendiente: bool
    principal: str | None = None  # si ya se unió a otra


@dataclass(frozen=True, slots=True)
class Coincidencia:
    ids: frozenset[str]
    mismo_telefono: bool


def buscar(registros: Iterable[Registro], distintas: Iterable[frozenset[str]] = ()) -> list[Coincidencia]:
    """Pares con la misma dirección completa a 7 días o menos. Una ya unida cuenta como su principal."""
    registros = list(registros)
    pendientes = {r.id for r in registros if r.pendiente}
    distintas = set(distintas)
    por_direccion = defaultdict(list)
    for r in registros:
        direccion = clave(r.direccion)
        if NUMERO.search(direccion):  # sin número, dos casas de la misma calle parecerían una
            por_direccion[direccion].append(r)
    pares: dict[frozenset[str], bool] = {}
    for grupo in por_direccion.values():
        for a, b in combinations(grupo, 2):
            ids = frozenset((a.principal or a.id, b.principal or b.id))
            if len(ids) == 2 and abs(a.creada - b.creada) <= VENTANA and ids & pendientes and ids not in distintas:
                pares[ids] = pares.get(ids, False) or bool(a.telefono and a.telefono == b.telefono)
    return [Coincidencia(ids, telefono) for ids, telefono in pares.items()]


def cual_queda(a: Registro, b: Registro) -> Registro:
    """La que ya salió de la bandeja; si ambas esperan, la más antigua, para no perder su lugar."""
    return min(a, b, key=lambda r: (r.pendiente, r.creada, r.id))
