"""Vocabulario y reglas del negocio. Python puro: no conoce Django, HTTP ni la base de datos."""
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from enum import StrEnum


class Nivel(StrEnum):
    CRITICA = "CRITICAL"
    ALTA = "HIGH"
    MEDIA = "MEDIUM"
    BAJA = "LOW"
    SIN_EVALUAR = "UNASSESSED"

    @property
    def orden(self) -> int:
        return list(Nivel).index(self)

    @property
    def nombre(self) -> str:
        return ("Crítica", "Alta", "Media", "Baja", "Sin evaluar")[self.orden]


@dataclass(frozen=True, slots=True)
class Punto:
    latitud: float
    longitud: float


@dataclass(frozen=True, slots=True)
class Riesgos:
    """Hechos que declara quien pide ayuda. Los pesos viven en el motor de prioridad, no aquí."""

    agua_dentro: bool = False
    aguas_servidas: bool = False
    electrodependiente: bool = False
    movilidad_reducida: bool = False

    def __or__(self, otros: "Riesgos") -> "Riesgos":
        return Riesgos(*(getattr(self, c) or getattr(otros, c) for c in self.__slots__))


@dataclass(frozen=True, slots=True)
class SolicitudAPlanificar:
    """Lo que sale hacia el planificador: sin nombre, teléfono ni dirección."""

    id: str
    creada: datetime
    punto: Punto | None
    barrio: str
    riesgos: Riesgos = field(default_factory=Riesgos)


@dataclass(frozen=True, slots=True)
class Prioridad:
    nivel: Nivel
    razones: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class ParadaSugerida:
    solicitud_id: str
    sacos: int


@dataclass(frozen=True, slots=True)
class RutaSugerida:
    sector: str
    paradas: tuple[ParadaSugerida, ...]
    kilometros: float | None
    minutos: int | None
    trazado: tuple[Punto, ...] = ()

    @property
    def sacos(self) -> int:
        return sum(p.sacos for p in self.paradas)


@dataclass(frozen=True, slots=True)
class Plan:
    rutas: tuple[RutaSugerida, ...]
    prioridades: dict[str, Prioridad]
    sin_asignar: dict[str, str]
    motor: str


class ErrorDeNegocio(Exception):
    """Regla incumplida. El mensaje se muestra tal cual a la persona."""


class Conflicto(ErrorDeNegocio):
    """Lo pedido ya no corresponde al estado actual: reintentar no lo arregla."""


class PlanificadorNoDisponible(Exception):
    """El motor no respondió o respondió algo que no cumple el contrato."""


def validar_entrega(sacos: int | None, tiene_foto: bool, capacidad: int) -> None:
    if capacidad < 1:
        raise ErrorDeNegocio("Ya registraste toda la carga del vehículo. Revisa las paradas anteriores.")
    if sacos is None or not 1 <= sacos <= capacidad:
        raise ErrorDeNegocio(f"Indica cuántos sacos entregaste (entre 1 y {capacidad}).")
    if not tiene_foto:
        raise ErrorDeNegocio("Agrega una foto de la entrega.")


def validar_no_entrega(motivo: str) -> None:
    if not motivo.strip():
        raise ErrorDeNegocio("Elige el motivo por el que no se pudo entregar.")


def momento_creible(declarado: datetime | None, ahora: datetime, desde: datetime) -> datetime:
    """Hora de la entrega según el teléfono, que puede enviarla mucho después. Con el reloj malo, se usa la nuestra."""
    if declarado is None or not desde <= declarado <= ahora + timedelta(minutes=5):
        return ahora
    return min(declarado, ahora)


@dataclass(frozen=True, slots=True)
class SolicitudExterna:
    """Una solicitud leída de otro sistema, ya traducida a nuestro vocabulario."""

    id: str
    registrada: datetime  # la pone el otro sistema: es confiable
    creada: datetime  # la que declaró la persona, si es creíble
    direccion: str
    barrio: str
    nombre: str
    telefono: str
    punto: Punto | None
    riesgos: Riesgos


@dataclass(frozen=True, slots=True)
class Lectura:
    """Todo registro leído queda en una de las tres cuentas: nada se descarta en silencio."""

    solicitudes: list[SolicitudExterna]
    dudosas: int = 0  # no se pudieron entender
    otras: int = 0  # piden otra cosa


class FuenteNoDisponible(Exception):
    """El sistema externo no respondió, rechazó la credencial o cambió su formato. El mensaje no lleva datos."""
