"""Lo que el núcleo necesita de afuera. Cada proveedor es un adaptador intercambiable."""
from collections.abc import Sequence
from typing import Protocol

from nucleo.dominio import Plan, Punto, SolicitudAPlanificar, SolicitudExterna


class Planificador(Protocol):
    def planificar(
        self, solicitudes: Sequence[SolicitudAPlanificar], origen: Punto, vehiculos: int, capacidad: int
    ) -> Plan: ...


class Fuente(Protocol):
    clave: str
    nombre: str

    def leer(self) -> tuple[list[SolicitudExterna], int]:
        """Las solicitudes de sacos y cuántos registros no se pudieron entender."""
