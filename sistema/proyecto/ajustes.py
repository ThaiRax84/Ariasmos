import sys

from django.core.exceptions import ImproperlyConfigured

from . import fabrica, instancia
from .base import *
from .base import base_de_datos

_datos = instancia.leer()
FABRICA = fabrica.leer()

if _datos is None:
    if not {"inicializar", "restaurar", "ariasmos_version"} & set(sys.argv):
        raise ImproperlyConfigured(
            f"No existe {instancia.ruta_archivo()}. Ejecuta: python manage.py inicializar"
        )
    SECRET_KEY = "sin-instancia"
    CLAVE_MATRICULA = b""
    CLAVE_AUDITORIA = b""
    CLAVE_SECRETOS = b""
    CLAVE_RESPALDO = b""
    RUTA_INSTANCIA = ""
    HTTPS_ACTIVO = False
    CERTIFICADO_SERVIDOR = ""
    PUERTO_HTTPS = 443
    RUTA_ANCLA_AUDITORIA = ""
    RUTA_COMPROBANTES = ""
    RUTA_ACTUALIZACIONES = ""
    DATABASES = base_de_datos(":memory:")
    ALLOWED_HOSTS = []
    CENTRAL_URL = FABRICA.get("central", "")
else:
    SECRET_KEY = _datos["clave_django"]
    CLAVE_MATRICULA = bytes.fromhex(_datos["clave_matricula"])
    if "clave_auditoria" not in _datos and "inicializar" not in sys.argv:
        raise ImproperlyConfigured("Falta clave_auditoria en la instancia. Ejecuta: python manage.py inicializar")
    CLAVE_AUDITORIA = bytes.fromhex(_datos.get("clave_auditoria", ""))
    if "clave_secretos" not in _datos and "inicializar" not in sys.argv:
        raise ImproperlyConfigured("Faltan claves nuevas en la instancia. Ejecuta: python manage.py inicializar")
    CLAVE_SECRETOS = bytes.fromhex(_datos.get("clave_secretos", ""))
    CLAVE_RESPALDO = bytes.fromhex(_datos.get("clave_respaldo", ""))
    RUTA_INSTANCIA = str(instancia.carpeta())
    RUTA_ANCLA_AUDITORIA = str(instancia.carpeta() / instancia.ANCLA)
    RUTA_COMPROBANTES = str(instancia.carpeta() / instancia.COMPROBANTES)
    RUTA_ACTUALIZACIONES = str(instancia.carpeta() / instancia.ACTUALIZACIONES)
    DATABASES = base_de_datos(_datos["base_datos"])
    ALLOWED_HOSTS = list(_datos.get("hosts", []))
    CSRF_TRUSTED_ORIGINS = list(_datos.get("origenes_confiables", []))
    TOKEN_ASISTENTE_HASH = _datos.get("token_asistente_hash", "")
    PROXIES_CONFIABLES = list(_datos.get("proxies_confiables", ["127.0.0.1", "::1"]))
    HTTPS_ACTIVO = bool(_datos.get("https", True))
    CERTIFICADO_SERVIDOR = str(_datos.get("certificado_servidor", ""))
    PUERTO_HTTPS = int(_datos.get("puerto", 443))
    CENTRAL_URL = str(_datos.get("central", "")) or FABRICA.get("central", "")
    if _datos.get("https", True):
        from . import equipo as _equipo

        ALLOWED_HOSTS += [ip for ip in _equipo.direcciones_locales() if ip not in ALLOWED_HOSTS]
        SESSION_COOKIE_SECURE = True
        CSRF_COOKIE_SECURE = True
        COOKIE_DISPOSITIVO_SEGURA = True
        SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
        SECURE_HSTS_SECONDS = 60 * 60 * 24 * 365
        SECURE_HSTS_INCLUDE_SUBDOMAINS = True
        SECURE_SSL_REDIRECT = True
        SILENCED_SYSTEM_CHECKS = ["security.W021"]
    else:
        SESSION_COOKIE_SECURE = False
        CSRF_COOKIE_SECURE = False
        COOKIE_DISPOSITIVO_SEGURA = False
