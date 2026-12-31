"""Mapa propio en SVG: sin teselas, sin claves y sin avisar a terceros qué dirección se está mirando.

Las capas fijas (barrios y vías) se calculan una vez; encima van las solicitudes y las rutas.
"""
import json
import math
from functools import lru_cache
from pathlib import Path

from nucleo.textos import clave

ARCHIVO = Path(__file__).parent / "datos" / "mapa.json"
OESTE, ESTE, SUR, NORTE = -70.815, -70.712, -33.556, -33.462
ANCHO = 1000


def _mercator(latitud: float) -> float:
    return math.degrees(math.log(math.tan(math.pi / 4 + math.radians(latitud) / 2)))


_ESCALA = ANCHO / (ESTE - OESTE)
_TECHO = _mercator(NORTE)
ALTO = round((_TECHO - _mercator(SUR)) * _ESCALA)


def proyectar(latitud: float, longitud: float) -> tuple[float, float]:
    return round((longitud - OESTE) * _ESCALA, 1), round((_TECHO - _mercator(latitud)) * _ESCALA, 1)


def trazo(puntos, cerrar: bool = False) -> str:
    """Puntos (latitud, longitud) → atributo `d` de un path."""
    camino = "L".join(f"{x:g} {y:g}" for x, y in (proyectar(la, lo) for la, lo in puntos))
    return f"M{camino}{'Z' if cerrar else ''}" if camino else ""


@lru_cache(maxsize=1)
def _datos() -> dict:
    return json.loads(ARCHIVO.read_text())


@lru_cache(maxsize=1)
def capas() -> dict:
    datos = _datos()
    en_cuadro = [v for v in datos["vias"] if any(
        OESTE <= lo <= ESTE and SUR <= la <= NORTE for lo, la in v["linea"])]
    return {
        "barrios": "".join(trazo([(la, lo) for lo, la in a], True) for b in datos["barrios"] for a in b["anillos"]),
        "vias_mayores": "".join(trazo([(la, lo) for lo, la in v["linea"]]) for v in en_cuadro if v["clase"] == "mayor"),
        "vias_menores": "".join(trazo([(la, lo) for lo, la in v["linea"]]) for v in en_cuadro if v["clase"] == "menor"),
        "ancho": ANCHO, "alto": ALTO,
    }


def barrios() -> list[str]:
    return [b["nombre"] for b in _datos()["barrios"]]


@lru_cache(maxsize=1)
def _por_clave() -> dict[str, str]:
    return {clave(b): b for b in barrios()}


def nombre_de_barrio(texto: str) -> str:
    """El nombre nuestro de un barrio escrito de otra forma; si no lo conocemos, tal como vino."""
    return _por_clave().get(clave(texto), texto)


@lru_cache(maxsize=1)
def _limites() -> tuple[float, float, float, float]:
    puntos = [p for b in _datos()["barrios"] for a in b["anillos"] for p in a]
    longitudes, latitudes = zip(*puntos, strict=True)
    return min(latitudes) - 0.01, max(latitudes) + 0.01, min(longitudes) - 0.01, max(longitudes) + 0.01


def en_la_comuna(latitud: float, longitud: float) -> bool:
    sur, norte, oeste, este = _limites()
    return sur <= latitud <= norte and oeste <= longitud <= este


def centro_de(barrio: str) -> tuple[float, float] | None:
    """Centro del barrio (latitud, longitud): sirve mientras una persona no confirme la dirección exacta."""
    for b in _datos()["barrios"]:
        if b["nombre"] == barrio:
            anillo = max(b["anillos"], key=len)
            area = cx = cy = 0.0
            for (x1, y1), (x2, y2) in zip(anillo, anillo[1:] + anillo[:1], strict=True):
                cruz = x1 * y2 - x2 * y1
                area, cx, cy = area + cruz, cx + (x1 + x2) * cruz, cy + (y1 + y2) * cruz
            return (cy / (3 * area), cx / (3 * area)) if area else None
    return None


def encuadre(puntos) -> str:
    """viewBox que muestra los puntos con aire alrededor; sin puntos, toda la comuna urbana."""
    if not puntos:
        return f"0 0 {ANCHO} {ALTO}"
    xs, ys = zip(*(proyectar(la, lo) for la, lo in puntos), strict=True)
    lado = max(max(xs) - min(xs), max(ys) - min(ys), 160) * 1.3
    return f"{(min(xs) + max(xs) - lado) / 2:.0f} {(min(ys) + max(ys) - lado) / 2:.0f} {lado:.0f} {lado:.0f}"
