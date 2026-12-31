"""Foto de entrega: se decodifica y se vuelve a guardar, así se descartan archivos falsos y metadatos (GPS)."""
import io
import uuid
import warnings

from django.core.files.base import ContentFile
from PIL import Image, ImageOps

from nucleo.dominio import ErrorDeNegocio

MAXIMO_BYTES = 5 * 1024 * 1024
MAXIMO_PIXELES = 25_000_000
LADO_MAYOR = 1600


def limpiar_foto(archivo) -> ContentFile:
    if archivo.size > MAXIMO_BYTES:
        raise ErrorDeNegocio("La foto supera los 5 MB.")
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            imagen = Image.open(archivo, formats=("JPEG", "PNG", "WEBP"))
            if imagen.width * imagen.height > MAXIMO_PIXELES:
                raise ValueError("demasiados píxeles")
            imagen = ImageOps.exif_transpose(imagen).convert("RGB")
        imagen.thumbnail((LADO_MAYOR, LADO_MAYOR))
        salida = io.BytesIO()
        imagen.save(salida, "JPEG", quality=82)
    except (OSError, ValueError, SyntaxError, Image.DecompressionBombError, Image.DecompressionBombWarning) as error:
        raise ErrorDeNegocio("El archivo no es una foto válida (JPG, PNG o WebP).") from error
    return ContentFile(salida.getvalue(), name=f"{uuid.uuid4().hex}.jpg")
