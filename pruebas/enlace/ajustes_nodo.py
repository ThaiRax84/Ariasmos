import os

from proyecto.ajustes_pruebas import *
from proyecto.base import base_de_datos

_carpeta = os.environ["NODO_CARPETA"]
DATABASES = base_de_datos(os.path.join(_carpeta, "cobro.sqlite3"))
RUTA_ANCLA_AUDITORIA = os.path.join(_carpeta, "ancla.json")
RUTA_COMPROBANTES = os.path.join(_carpeta, "comprobantes")
RUTA_ACTUALIZACIONES = os.path.join(_carpeta, "actualizaciones")
