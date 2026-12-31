"""Lee solicitudes desde capas de ArcGIS, siempre con credencial y pidiendo solo los campos necesarios.

Las direcciones de las capas y los nombres de sus campos son configuración (ARCGIS_FUENTES), nunca código: el
repositorio es público. La credencial viaja en el cuerpo de la petición, no en la URL, para que no quede en registros.
"""
import json
import math
import unicodedata
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

import httpx

from nucleo.dominio import FuenteNoDisponible, Lectura, Punto, Riesgos, SolicitudExterna
from nucleo.textos import clave, telefono_chileno

POR_PAGINA = 1000
PAGINAS = 50
LARGO_ID = 64
ATRASO_CREIBLE = timedelta(days=30)
OBLIGATORIOS = {"id", "creacion", "direccion", "requerimiento"}
RIESGOS = ("agua_dentro", "aguas_servidas", "electrodependiente", "movilidad_reducida")
OPCIONALES = {"fecha", "barrio", "nombre", "telefono", *RIESGOS}


@dataclass(frozen=True, slots=True)
class Credencial:
    """Un token vigente, o el identificador y secreto de una aplicación registrada en el portal."""

    token: str = ""
    cliente: str = ""
    secreto: str = ""
    portal: str = "https://www.arcgis.com"

    def __post_init__(self):
        if not self.portal.startswith("https://"):
            raise ValueError("ARCGIS_PORTAL debe usar https://")

    def __bool__(self) -> bool:
        return bool(self.token or (self.cliente and self.secreto))

    def __repr__(self) -> str:
        return "Credencial(…)"


@dataclass(frozen=True, slots=True)
class Capa:
    clave: str
    nombre: str
    url: str
    campos: dict[str, str]
    valor: str  # texto que identifica un pedido de sacos en el campo «requerimiento»
    orden: str = "OBJECTID"


def leer_capas(texto: str) -> tuple[Capa, ...]:
    """Valida ARCGIS_FUENTES al arrancar. Lanza ValueError con el problema."""
    capas = []
    for datos in json.loads(texto or "[]"):
        capa = Capa(**datos)
        if not capa.url.startswith("https://"):
            raise ValueError(f"ARCGIS_FUENTES: «{capa.clave}» debe usar https://")
        nombres = set(capa.campos)
        if faltan := OBLIGATORIOS - nombres:
            raise ValueError(f"ARCGIS_FUENTES: a «{capa.clave}» le faltan los campos {sorted(faltan)}")
        if sobran := nombres - OBLIGATORIOS - OPCIONALES:
            raise ValueError(f"ARCGIS_FUENTES: «{capa.clave}» tiene campos desconocidos {sorted(sobran)}")
        capas.append(capa)
    if len({c.clave for c in capas}) != len(capas):
        raise ValueError("ARCGIS_FUENTES: hay claves repetidas")
    return tuple(capas)


def _momento(valor) -> datetime | None:
    try:
        return datetime.fromtimestamp(valor / 1000, UTC)
    except (TypeError, ValueError, OverflowError, OSError):
        return None


def _texto(valor) -> str:
    """Sin espacios de más ni caracteres que la base no acepta (de control y sustitutos sueltos)."""
    if valor is None:
        return ""
    return " ".join("".join(" " if unicodedata.category(c) in ("Cc", "Cs") else c for c in str(valor)).split())


def _afirma(valor) -> bool:
    """Ante una respuesta desconocida se asume el riesgo: es peor pasar por alto a una persona electrodependiente."""
    palabras = clave(_texto(valor)).split()
    return bool(palabras) and palabras[0] not in {"NO", "N", "0", "FALSE", "NINGUNO", "NINGUNA", "NAN"}


def _punto(geometria) -> Punto | None:
    """Los formularios enviados sin ubicar traen (0, 0), «NaN» o nada."""
    try:
        latitud, longitud = float(geometria["y"]), float(geometria["x"])
    except (KeyError, TypeError, ValueError, OverflowError):
        return None
    if not (math.isfinite(latitud) and math.isfinite(longitud)) or (abs(latitud) < 0.001 and abs(longitud) < 0.001):
        return None
    return Punto(latitud, longitud)


class FuenteArcGis:
    def __init__(self, capa: Capa, credencial: Credencial, segundos: float = 20,
                 transporte: httpx.BaseTransport | None = None):
        self._capa, self._credencial = capa, credencial
        self._opciones = {"timeout": segundos, "transport": transporte, "follow_redirects": False}

    @property
    def clave(self) -> str:
        return self._capa.clave

    @property
    def nombre(self) -> str:
        return self._capa.nombre

    def leer(self) -> Lectura:
        if not self._credencial:
            raise FuenteNoDisponible("Falta la credencial de ArcGIS.")
        solicitudes, dudosas, otras = {}, 0, 0
        with httpx.Client(**self._opciones) as cliente:
            for registro in self._registros(cliente, self._obtener_token(cliente)):
                try:
                    solicitud = self._traducir(registro)
                except (KeyError, TypeError, ValueError, OverflowError):
                    dudosas += 1
                    continue
                if solicitud is None:
                    otras += 1
                elif solicitud.id in solicitudes:  # el «id» configurado no es único
                    dudosas += 1
                else:
                    solicitudes[solicitud.id] = solicitud
        if dudosas and not solicitudes and not otras:
            raise FuenteNoDisponible("No se pudo leer ningún registro: la capa cambió de formato.")
        return Lectura(list(solicitudes.values()), dudosas, otras)

    def _pedir(self, cliente: httpx.Client, url: str, datos: dict) -> dict:
        try:
            respuesta = cliente.post(url, data=datos)
            respuesta.raise_for_status()
            cuerpo = respuesta.json()
        except (httpx.HTTPError, ValueError) as error:
            raise FuenteNoDisponible(f"ArcGIS no respondió como se esperaba ({type(error).__name__}).") from None
        if not isinstance(cuerpo, dict):
            raise FuenteNoDisponible("ArcGIS respondió con un formato desconocido.")
        if fallo := cuerpo.get("error"):  # ArcGIS informa sus errores con un 200
            codigo = fallo.get("code") if isinstance(fallo, dict) else fallo
            raise FuenteNoDisponible("ArcGIS rechazó la credencial." if codigo in (401, 403, 498, 499, "invalid_client")
                                     else "ArcGIS rechazó la consulta.")
        return cuerpo

    def _obtener_token(self, cliente: httpx.Client) -> str:
        if self._credencial.token:
            return self._credencial.token
        cuerpo = self._pedir(cliente, f"{self._credencial.portal.rstrip('/')}/sharing/rest/oauth2/token", {
            "client_id": self._credencial.cliente, "client_secret": self._credencial.secreto,
            "grant_type": "client_credentials", "f": "json"})
        if not cuerpo.get("access_token"):
            raise FuenteNoDisponible("ArcGIS no entregó un token.")
        return cuerpo["access_token"]

    def _registros(self, cliente: httpx.Client, token: str):
        leidos = 0
        for _ in range(PAGINAS):
            cuerpo = self._pedir(cliente, f"{self._capa.url.rstrip('/')}/query", {
                "f": "json", "where": "1=1", "outFields": ",".join(sorted(set(self._capa.campos.values()))),
                "orderByFields": f"{self._capa.orden} ASC", "returnGeometry": "true", "outSR": "4326",
                "resultOffset": leidos, "resultRecordCount": POR_PAGINA, "token": token})
            registros = cuerpo.get("features")
            if not isinstance(registros, list):
                raise FuenteNoDisponible("ArcGIS respondió con un formato desconocido.")
            yield from registros
            leidos += len(registros)  # el servidor puede entregar menos de lo pedido
            if not registros or not (cuerpo.get("exceededTransferLimit") or len(registros) == POR_PAGINA):
                return
        raise FuenteNoDisponible("La capa tiene más registros de los que se pueden leer.")

    def _traducir(self, registro: dict) -> SolicitudExterna | None:
        atributos = registro["attributes"]
        # Un campo que no viene es un cambio de formato: se cuenta como dudoso, no se adivina.
        valor = {nuestro: atributos[suyo] for nuestro, suyo in self._capa.campos.items()}
        pedidos = {clave(p) for p in _texto(valor["requerimiento"]).split(",")} - {""}
        if not pedidos:
            raise ValueError("registro que no dice qué pide")
        if clave(self._capa.valor) not in pedidos:
            return None
        identificador = _texto(valor["id"]).strip("{}").lower()
        creacion = _momento(valor["creacion"])
        if not identificador or len(identificador) > LARGO_ID or creacion is None:
            raise ValueError("registro sin identificador o fecha")
        fecha = _momento(valor.get("fecha"))
        # Muy anterior o posterior a su propio registro: error de digitación
        if fecha is None or not creacion - ATRASO_CREIBLE <= fecha <= creacion + timedelta(hours=1):
            fecha = creacion
        return SolicitudExterna(
            id=identificador, registrada=creacion, creada=fecha,
            direccion=_texto(valor["direccion"]), barrio=_texto(valor.get("barrio")),
            nombre=_texto(valor.get("nombre")), telefono=telefono_chileno(_texto(valor.get("telefono"))) or "",
            punto=_punto(registro.get("geometry")), riesgos=Riesgos(**{r: _afirma(valor.get(r)) for r in RIESGOS}))
