"""Adaptador del optimizador Python existente (FastAPI + VROOM + OSRM), contrato 2.1.

Es el mismo servicio del sistema actual, sin cambios. Solo viajan identificadores, coordenadas, barrio y
hechos de riesgo: nunca nombre, teléfono ni dirección.
"""
from collections.abc import Sequence
from datetime import UTC

import httpx

from adaptadores.polilinea import decodificar
from nucleo.dominio import (
    Nivel,
    ParadaSugerida,
    Plan,
    PlanificadorNoDisponible,
    Prioridad,
    Punto,
    RutaSugerida,
    SolicitudAPlanificar,
)

RECURSO = "SAND_BAG"


def _solicitud(s: SolicitudAPlanificar) -> dict:
    r = s.riesgos
    hechos = {
        "flooding": {"hasIndoorFlooding": True} if r.agua_dentro else None,
        "contaminatedWater": True if r.aguas_servidas else None,
        "vulnerability": {"electrodependent": int(r.electrodependiente), "disability": int(r.movilidad_reducida)}
        if r.electrodependiente or r.movilidad_reducida else None,
    }
    hechos = {k: v for k, v in hechos.items() if v is not None}
    return {
        "requestId": s.id,
        "aidType": RECURSO,
        "requestedAt": s.creada.astimezone(UTC).isoformat(),
        "coordinates": {"latitude": s.punto.latitud, "longitude": s.punto.longitud} if s.punto else None,
        "sector": {"neighborhood": s.barrio or "Sin barrio", "zone": "Comuna"},
        "qualityFlags": [] if s.punto else ["MISSING_COORDINATES"],
        "sourceRequestTypes": [RECURSO],
        "requestedResources": None,
        "priorityFacts": hechos or None,
    }


def _ruta(datos: dict) -> RutaSugerida:
    sacos = {p["requestId"]: p["plannedQuantity"] for p in datos["stops"]}
    geometria = datos.get("geometry")
    return RutaSugerida(
        sector=datos["sector"] or "Varios sectores",
        paradas=tuple(ParadaSugerida(i, sacos[i]) for i in datos["orderedRequestIds"]),
        kilometros=datos["distanceKm"],
        minutos=round(datos["estimatedMinutes"]) if datos["estimatedMinutes"] is not None else None,
        trazado=decodificar(geometria["points"], geometria["precision"]) if geometria else (),
    )


class PlanificadorHttp:
    def __init__(self, url: str, segundos: float, transporte: httpx.BaseTransport | None = None):
        self._url = f"{url.rstrip('/')}/internal/v2/plans/preview"
        self._segundos = segundos
        self._transporte = transporte

    def planificar(
        self, solicitudes: Sequence[SolicitudAPlanificar], origen: Punto, vehiculos: int, capacidad: int
    ) -> Plan:
        cuerpo = {
            "contractVersion": "2.1",
            "requests": [_solicitud(s) for s in solicitudes],
            "context": {"pendingDemand": [], "criticalPoints": []},
            "constraints": {
                "origin": {"latitude": origen.latitud, "longitude": origen.longitud},
                "availableCrews": vehiculos,
                "availableResources": None,
                "maxStopsPerRoute": None,
                "maxRouteDurationMinutes": None,
                "vehicleCapacity": {RECURSO: capacidad},
            },
        }
        try:
            with httpx.Client(timeout=self._segundos, transport=self._transporte) as cliente:
                respuesta = cliente.post(self._url, json=cuerpo).raise_for_status().json()
            return Plan(
                rutas=tuple(_ruta(r) for r in respuesta["routes"]),
                prioridades={
                    e["requestId"]: Prioridad(Nivel(e["level"]), tuple(e["reasons"]))
                    for e in respuesta["priorityEvaluations"]
                },
                sin_asignar={u["requestId"]: u["message"] for u in respuesta["unassignedRequests"]},
                motor=respuesta["engines"]["routing"]["strategy"],
            )
        except (httpx.HTTPError, KeyError, TypeError, ValueError) as error:
            raise PlanificadorNoDisponible(type(error).__name__) from error
