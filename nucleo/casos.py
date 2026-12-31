"""Casos de uso de planificación."""
from collections.abc import Sequence
from dataclasses import replace

from nucleo.dominio import ErrorDeNegocio, Nivel, Plan, PlanificadorNoDisponible, Prioridad, Punto, SolicitudAPlanificar
from nucleo.puertos import Planificador

MAXIMO_POR_PLAN = 200


class ProponerRutas:
    def __init__(self, planificador: Planificador, origen: Punto, capacidad: int):
        self._planificador = planificador
        self._origen = origen
        self._capacidad = capacidad

    def ejecutar(self, solicitudes: Sequence[SolicitudAPlanificar], vehiculos: int) -> Plan:
        if not solicitudes:
            raise ErrorDeNegocio("Selecciona al menos una solicitud.")
        if len(solicitudes) > MAXIMO_POR_PLAN:
            raise ErrorDeNegocio(f"Elige como máximo {MAXIMO_POR_PLAN} solicitudes por vez.")
        if vehiculos < 1:
            raise ErrorDeNegocio("Debe haber al menos un vehículo disponible.")
        plan = self._planificador.planificar(solicitudes, self._origen, vehiculos, self._capacidad)
        self._exigir_plan_coherente(plan, {s.id for s in solicitudes})
        return plan

    def _exigir_plan_coherente(self, plan: Plan, pedidas: set[str]) -> None:
        """No se confía en el motor: cada solicitud aparece una sola vez y ninguna ruta excede el camión."""
        ruteadas = [p.solicitud_id for r in plan.rutas for p in r.paradas]
        todas = ruteadas + list(plan.sin_asignar)
        if len(todas) != len(set(todas)) or set(todas) != pedidas:
            raise PlanificadorNoDisponible("El motor devolvió solicitudes de más, de menos o repetidas.")
        if any(r.kilometros is None for r in plan.rutas):
            raise PlanificadorNoDisponible("El motor devolvió un orden sin calcular el recorrido por calles.")
        if any(r.sacos > self._capacidad for r in plan.rutas):
            raise PlanificadorNoDisponible("El motor devolvió una ruta que excede la capacidad del vehículo.")


class Priorizar:
    """Prioridad de las pendientes. Si el motor no responde, la bandeja sigue funcionando sin evaluar."""

    def __init__(self, planificador: Planificador, origen: Punto, capacidad: int):
        self._planificador = planificador
        self._origen = origen
        self._capacidad = capacidad

    def ejecutar(self, solicitudes: Sequence[SolicitudAPlanificar]) -> dict[str, Prioridad]:
        sin_evaluar = {s.id: Prioridad(Nivel.SIN_EVALUAR) for s in solicitudes}
        if not solicitudes:
            return {}
        # Sin punto, el motor evalúa la prioridad pero no calcula rutas: la bandeja no espera un cálculo que no usa.
        sin_punto = [replace(s, punto=None) for s in solicitudes]
        try:
            plan = self._planificador.planificar(sin_punto, self._origen, 1, self._capacidad)
        except PlanificadorNoDisponible:
            return sin_evaluar
        return sin_evaluar | {i: p for i, p in plan.prioridades.items() if i in sin_evaluar}
