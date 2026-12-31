"""Genera operacion/datos/mapa.json: barrios y vías principales simplificados para el mapa SVG propio.

Uso: python preparar_mapa.py barrios.geojson vias.geojson salida.json
Vías: © colaboradores de OpenStreetMap (ODbL). Barrios: cartografía de la Municipalidad de Maipú.
"""
import json
import math
import sys

TILDES = {"Maipu": "Maipú", "Satelite": "Satélite", "Heroes": "Héroes", "Pehuen": "Pehuén", "Errazuriz": "Errázuriz",
          "Alamos": "Álamos", "De": "de", "Del": "del"}


def nombre_legible(crudo):
    """«HOSPITAL-CAMPOS DE BATALLA» → «Hospital-Campos de Batalla». La capa original viene sin tildes."""
    return " ".join(TILDES.get(palabra, palabra) for palabra in crudo.strip().title().split())


def simplificar(puntos, tolerancia):
    """Douglas-Peucker iterativo."""
    if len(puntos) < 3:
        return puntos
    conservar = {0, len(puntos) - 1}
    pila = [(0, len(puntos) - 1)]
    while pila:
        a, b = pila.pop()
        (x1, y1), (x2, y2) = puntos[a], puntos[b]
        largo = math.hypot(x2 - x1, y2 - y1)
        peor, indice = 0.0, None
        for i in range(a + 1, b):
            x, y = puntos[i]
            d = (abs((x2 - x1) * (y1 - y) - (x1 - x) * (y2 - y1)) / largo
                 if largo else math.hypot(x - x1, y - y1))
            if d > peor:
                peor, indice = d, i
        if indice is not None and peor > tolerancia:
            conservar.add(indice)
            pila += [(a, indice), (indice, b)]
    return [puntos[i] for i in sorted(conservar)]


def limpiar(linea, tolerancia):
    return [[round(x, 5), round(y, 5)] for x, y in simplificar([tuple(p[:2]) for p in linea], tolerancia)]


def anillos(geometria):
    poligonos = [geometria["coordinates"]] if geometria["type"] == "Polygon" else geometria["coordinates"]
    return [limpiar(p[0], 0.00012) for p in poligonos]


def main(barrios, vias, salida):
    b = [{"nombre": nombre_legible(f["properties"]["BARRIO"]), "anillos": anillos(f["geometry"])}
         for f in json.load(open(barrios))["features"]]
    v = [{"clase": "mayor" if f["properties"]["highway"] in ("motorway", "trunk") else "menor",
          "linea": limpiar(f["geometry"]["coordinates"], 0.0001)}
         for f in json.load(open(vias))["features"]]
    with open(salida, "w") as archivo:
        json.dump({"barrios": sorted(b, key=lambda x: x["nombre"]), "vias": v}, archivo,
                  ensure_ascii=False, separators=(",", ":"))


if __name__ == "__main__":
    main(*sys.argv[1:])
