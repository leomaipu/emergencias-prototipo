"""Configuración. Todo lo que cambia entre ambientes viene de variables de entorno."""
import os
from datetime import date
from pathlib import Path

from ingreso_directorio.django.ajustes import ajustes_desde_entorno, backends_de_autenticacion

from adaptadores.arcgis import Credencial, leer_capas

BASE_DIR = Path(__file__).resolve().parent.parent


def _si(nombre: str, defecto: str = "no") -> bool:
    return os.environ.get(nombre, defecto).lower() in ("1", "true", "si")


def _lista(nombre: str, defecto: str = "") -> list[str]:
    return [x.strip() for x in os.environ.get(nombre, defecto).split(",") if x.strip()]


DEBUG = _si("DJANGO_DEBUG")
SECRET_KEY = os.environ["DJANGO_SECRET_KEY"]  # sin valor por defecto: si falta, no arranca
ALLOWED_HOSTS = _lista("DJANGO_ALLOWED_HOSTS", "127.0.0.1,localhost")
CSRF_TRUSTED_ORIGINS = _lista("DJANGO_CSRF_TRUSTED_ORIGINS")
HTTPS = _si("DJANGO_HTTPS", "si")
PROXIES_DE_CONFIANZA = int(os.environ.get("PROXIES_DE_CONFIANZA", "0"))  # saltos propios en X-Forwarded-For

INSTALLED_APPS = [
    "django.contrib.admin", "django.contrib.auth", "django.contrib.contenttypes", "django.contrib.sessions",
    "django.contrib.messages", "django.contrib.staticfiles", "ingreso_directorio.django", "operacion",
]
MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
    "proyecto.seguridad.PoliticaDeContenido",
    "proyecto.seguridad.EntradaDesdeHtmx",
    "operacion.pwa.ErroresSinConexion",
]
ROOT_URLCONF = "proyecto.urls"
WSGI_APPLICATION = "proyecto.wsgi.application"
TEMPLATES = [{
    "BACKEND": "django.template.backends.django.DjangoTemplates",
    "APP_DIRS": True,
    "OPTIONS": {"context_processors": [
        "django.template.context_processors.request",
        "django.contrib.auth.context_processors.auth",
        "django.contrib.messages.context_processors.messages",
        "operacion.permisos.perfil",
        "proyecto.marca.marca",
    ]},
}]

DATABASES = {"default": {
    "ENGINE": "django.db.backends.postgresql",
    "HOST": os.environ.get("POSTGRES_HOST", "bd"),
    "PORT": os.environ.get("POSTGRES_PORT", "5432"),
    "NAME": os.environ.get("POSTGRES_DB", "emergencias"),
    "USER": os.environ.get("POSTGRES_USER", "emergencias"),
    "PASSWORD": os.environ["POSTGRES_PASSWORD"],
    "DISABLE_SERVER_SIDE_CURSORS": True,  # necesario con PgBouncer en modo transacción
}}
CACHES = {"default": {
    "BACKEND": "adaptadores.cache_tolerante.CacheTolerante",
    "LOCATION": os.environ.get("VALKEY_URL", "redis://valkey:6379/0"),
    "OPTIONS": {"socket_timeout": 1, "socket_connect_timeout": 1},
}, "directorio": {
    # Tope de intentos contra el Active Directory. Aquí no se tolera que Valkey falle: sin tope no se consulta al AD.
    "BACKEND": "django.core.cache.backends.redis.RedisCache",
    "LOCATION": os.environ.get("VALKEY_URL", "redis://valkey:6379/0"),
    "KEY_PREFIX": "directorio",
    "OPTIONS": {"socket_timeout": 1, "socket_connect_timeout": 1},
}}

# Ingreso con la cuenta de red. Apagado por defecto: solo entran las cuentas locales.
INGRESO_DIRECTORIO = ajustes_desde_entorno({"DIRECTORIO_CACHE": "directorio"} | dict(os.environ))
AUTHENTICATION_BACKENDS = backends_de_autenticacion(INGRESO_DIRECTORIO)
LOGGING = {
    "version": 1, "disable_existing_loggers": False,
    "handlers": {"consola": {"class": "logging.StreamHandler"}},
    "loggers": {"ingreso_directorio": {"handlers": ["consola"], "level": "INFO", "propagate": False}},
}

AUTH_PASSWORD_VALIDATORS = [
    {"NAME": f"django.contrib.auth.password_validation.{v}"}
    for v in ("UserAttributeSimilarityValidator", "MinimumLengthValidator", "CommonPasswordValidator")
]
LOGIN_URL = "entrar"
LOGIN_REDIRECT_URL = "inicio"
LOGOUT_REDIRECT_URL = "entrar"

LANGUAGE_CODE = "es-cl"
TIME_ZONE = "America/Santiago"
USE_TZ = True
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

STATIC_URL = "/static/"
STATIC_ROOT = BASE_DIR / "staticfiles"
MEDIA_ROOT = Path(os.environ.get("FOTOS_RUTA", BASE_DIR / "fotos"))  # privado: nunca se publica como URL
STORAGES = {
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage" if DEBUG
                    else "whitenoise.storage.CompressedManifestStaticFilesStorage"},
}

SESSION_COOKIE_SECURE = CSRF_COOKIE_SECURE = HTTPS
SESSION_COOKIE_AGE = 60 * 60 * 10
SECURE_SSL_REDIRECT = False  # HTTPS, redirección y HSTS los pone el proxy municipal (HAProxy)
SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https") if HTTPS else None
SECURE_REFERRER_POLICY = "same-origin"
X_FRAME_OPTIONS = "DENY"
FILE_UPLOAD_MAX_MEMORY_SIZE = DATA_UPLOAD_MAX_MEMORY_SIZE = 6 * 1024 * 1024

DATA_UPLOAD_MAX_NUMBER_FIELDS = 5000  # una casilla por solicitud pendiente

MUNICIPIO = os.environ.get("MUNICIPIO", "Municipalidad de Maipú")
COMUNA = os.environ.get("COMUNA", "Maipú")

# SOLICITUDES_POR_HORA es por IP, y los celulares de una compañía comparten IP: un tope bajo dejaría fuera a vecinos.
OPERACION = {
    "PLANIFICADOR_URL": os.environ.get("PLANIFICADOR_URL", "http://planificador:8000"),
    "PLANIFICADOR_SEGUNDOS": float(os.environ.get("PLANIFICADOR_SEGUNDOS", "20")),
    "PRIORIDAD_SEGUNDOS": float(os.environ.get("PRIORIDAD_SEGUNDOS", "3")),
    "CAPACIDAD_SACOS": int(os.environ.get("CAPACIDAD_SACOS", "150")),
    "ORIGEN_NOMBRE": os.environ.get("ORIGEN_NOMBRE", "Depósito municipal"),
    "ORIGEN": (float(os.environ.get("ORIGEN_LATITUD", "-33.5100")),
               float(os.environ.get("ORIGEN_LONGITUD", "-70.7600"))),
    "HORAS_SIN_CONEXION": int(os.environ.get("HORAS_SIN_CONEXION", "12")),  # vida de una ruta en el teléfono
    "SOLICITUDES_POR_HORA": int(os.environ.get("SOLICITUDES_POR_HORA", "30")),
}

# Fuentes externas. Ver .env.example: las direcciones de las capas nunca se escriben en este repositorio.
ARCGIS = {
    "CAPAS": leer_capas(os.environ.get("ARCGIS_FUENTES", "")),
    "CREDENCIAL": Credencial(
        token=os.environ.get("ARCGIS_TOKEN", ""), cliente=os.environ.get("ARCGIS_CLIENTE", ""),
        secreto=os.environ.get("ARCGIS_SECRETO", ""),
        portal=os.environ.get("ARCGIS_PORTAL") or "https://www.arcgis.com"),
    "DESDE": date.fromisoformat(os.environ["ARCGIS_DESDE"]) if os.environ.get("ARCGIS_DESDE") else None,
}
