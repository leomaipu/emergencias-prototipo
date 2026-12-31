"""Decodifica el formato «encoded polyline» (precisión 5) que entregan OSRM y VROOM."""
from nucleo.dominio import Punto


def decodificar(texto: str, precision: int = 5) -> tuple[Punto, ...]:
    factor, indice, valores, puntos = 10**precision, 0, [0, 0], []
    while indice < len(texto):
        for eje in (0, 1):
            acumulado = desplazamiento = 0
            while True:
                if indice >= len(texto):
                    raise ValueError("polilínea truncada")
                byte = ord(texto[indice]) - 63
                indice += 1
                acumulado |= (byte & 0x1F) << desplazamiento
                desplazamiento += 5
                if byte < 0x20:
                    break
            valores[eje] += ~(acumulado >> 1) if acumulado & 1 else acumulado >> 1
        puntos.append(Punto(valores[0] / factor, valores[1] / factor))
    return tuple(puntos)
