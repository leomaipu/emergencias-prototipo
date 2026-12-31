"""Lo que el núcleo necesita de afuera. Cada proveedor es un adaptador intercambiable."""
from collections.abc import Sequence
from typing import Protocol

from nucleo.dominio import Plan, Punto, SolicitudAPlanificar


class Planificador(Protocol):
    def planificar(
        self, solicitudes: Sequence[SolicitudAPlanificar], origen: Punto, vehiculos: int, capacidad: int
    ) -> Plan: ...
