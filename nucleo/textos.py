"""Normalización de lo que escriben las personas."""
import re
import unicodedata


def clave(texto: str) -> str:
    """Para comparar: sin tildes, mayúsculas, signos ni espacios de más."""
    sin_tildes = "".join(c for c in unicodedata.normalize("NFD", texto) if not unicodedata.combining(c))
    return re.sub(r"[^A-Z0-9]+", " ", sin_tildes.upper()).strip()


def telefono_chileno(texto: str) -> str | None:
    """«9 1234 5678» → «+56912345678». None si no son 9 dígitos válidos."""
    digitos = re.sub(r"[^0-9]", "", texto)
    digitos = digitos.removeprefix("56") if len(digitos) > 9 else digitos
    return f"+56{digitos}" if re.fullmatch(r"[2-9][0-9]{8}", digitos) else None
