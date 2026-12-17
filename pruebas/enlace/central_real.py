"""Central de verdad (la app de central/) con base temporal, servida con waitress. Imprime una línea JSON al estar lista."""
import base64
import json
import os
import sys
from datetime import timedelta

RAIZ = os.environ["ARIES_REPO"]
sys.path[:0] = [RAIZ, os.path.join(RAIZ, "central")]
os.environ["DJANGO_SETTINGS_MODULE"] = "pruebas.enlace.ajustes_central"

import django

django.setup()

import waitress
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, NoEncryption, PrivateFormat
from django.conf import settings
from django.core.management import call_command
from emision import llave, reloj
from emision import servicios as emision
from proyecto_central.wsgi import application

COMPUTADORAS = int(os.environ["COMPUTADORAS"])
CODIGOS = int(os.environ["CODIGOS"])
NOMBRE_NEGOCIO = "Negocio de prueba"


def preparar():
    with open(settings.RUTA_LLAVE_LICENCIAS, "wb") as archivo:
        archivo.write(Ed25519PrivateKey.generate().private_bytes(Encoding.PEM, PrivateFormat.PKCS8, NoEncryption()))
    call_command("migrate", verbosity=0)
    negocio = emision.crear_negocio(NOMBRE_NEGOCIO, instalaciones=CODIGOS, equipos=COMPUTADORAS)
    emision.registrar_pago(negocio, reloj.ahora().date() + timedelta(days=90))
    return {
        "negocio": str(negocio.pk),
        "nombre": NOMBRE_NEGOCIO,
        "llave_publica": base64.b64encode(llave.publica()).decode(),
        "codigos": [emision.crear_codigo(negocio) for _ in range(CODIGOS)],
    }


datos = preparar()
servidor = waitress.create_server(application, host="127.0.0.1", port=0, threads=32)
datos["puerto"] = servidor.effective_port
print(json.dumps(datos), flush=True)
servidor.run()
