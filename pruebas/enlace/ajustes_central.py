import os

from proyecto_central.ajustes_pruebas import *  # noqa: F403
from proyecto_central.base import base_de_datos

_carpeta = os.environ["CENTRAL_CARPETA"]
DATABASES = base_de_datos(os.path.join(_carpeta, "central.sqlite3"))
RUTA_LLAVE_LICENCIAS = os.path.join(_carpeta, "llave-licencias.pem")
RUTA_LICENCIAS_EN_ALTA = os.path.join(_carpeta, "Licencias_en_alta.txt")
ALLOWED_HOSTS = ["127.0.0.1"]
