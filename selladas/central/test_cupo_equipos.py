"""Ataque 9 del contrato 1.0.1: Central pone el tope de computadoras en la licencia."""
import io
from pathlib import Path

import pytest
from django.conf import settings
from django.core.management import call_command
from django.core.management.base import CommandError

from emision import ajustes, llave, servicios
from emision.models import Ajuste, Bitacora, Negocio
from nucleo.licencia import abrir
from selladas.central.test_central import activado, api, hora, negocio_pagado  # noqa: F401  fixtures de la primera tanda

AVISO_RENOVACION = "Su programa recibe el cambio en su siguiente renovación."


def equipos(negocio):
    return Negocio.objects.get(pk=negocio.pk).equipos_permitidos


def editados(negocio):
    return list(Bitacora.objects.filter(accion="negocio_editado", negocio=negocio).values_list("datos", flat=True))


def foto(negocio):
    fresco = Negocio.objects.get(pk=negocio.pk)
    return {
        "campos": {f.attname: getattr(fresco, f.attname) for f in Negocio._meta.concrete_fields},
        "bitacora": Bitacora.objects.count(),
        "alta": Path(settings.RUTA_LICENCIAS_EN_ALTA).read_bytes() if Path(settings.RUTA_LICENCIAS_EN_ALTA).exists() else b"",
    }


def manage(*argumentos, **opciones):
    salida = io.StringIO()
    call_command("manage", *argumentos, stdout=salida, stderr=io.StringIO(), **opciones)
    return salida.getvalue()


def test_9_ajustes_de_fabrica():
    assert ajustes.AJUSTES["equipos_base"][0] == 3
    assert ajustes.AJUSTES["equipos_maximo"][0] == 4


def test_9_negocio_nuevo_sin_decirlo_queda_con_la_base(db, hora):
    assert servicios.crear_negocio("Sin decir").equipos_permitidos == 3
    assert equipos(servicios.crear_negocio("Con cuatro", equipos=4)) == 4
    assert equipos(servicios.crear_negocio("Con uno", equipos=1)) == 1
    Ajuste.objects.create(clave="equipos_base", valor=2)
    assert equipos(servicios.crear_negocio("Base cambiada")) == 2


@pytest.mark.parametrize("valor", [0, -1, 5, 99])
def test_9_crear_negocio_fuera_de_rango(db, hora, valor):
    antes = Negocio.objects.count()
    with pytest.raises(ValueError):
        servicios.crear_negocio("Fuera de rango", equipos=valor)
    assert Negocio.objects.count() == antes


def test_9_comando_negocio_nuevo(db, hora):
    call_command("negocio_nuevo", "--nombre", "Por comando", stdout=io.StringIO())
    assert Negocio.objects.get(nombre="Por comando").equipos_permitidos == 3
    call_command("negocio_nuevo", "--nombre", "Por comando cuatro", "--equipos", "4", stdout=io.StringIO())
    assert Negocio.objects.get(nombre="Por comando cuatro").equipos_permitidos == 4
    with pytest.raises(CommandError):
        call_command("negocio_nuevo", "--nombre", "Por comando cinco", "--equipos", "5", stdout=io.StringIO())
    assert not Negocio.objects.filter(nombre="Por comando cinco").exists()


def modulos_emitidos(api, negocio, hora):
    from selladas.central.test_central import activar, Equipo

    equipo = Equipo()
    respuesta = activar(api, equipo, servicios.crear_codigo(negocio), hora.momento)
    assert respuesta.status_code == 200 and respuesta.json()["resultado"] == "activada"
    return abrir(respuesta.json()["documento"], [llave.publica()], "licencia")["modulos"]


def test_9_emitir_pone_exactamente_un_tope(api, hora, db):
    negocio = negocio_pagado(hora, "Con módulos raros", instalaciones=3)
    Negocio.objects.filter(pk=negocio.pk).update(modulos=["inventario", "equipos:99", "equipos:1", "EQUIPOS:7", "facturas"])
    assert modulos_emitidos(api, negocio, hora) == ["inventario", "EQUIPOS:7", "facturas", "equipos:3"]
    servicios.editar_negocio(negocio, "equipos", "2")
    modulos = modulos_emitidos(api, negocio, hora)
    assert [m for m in modulos if m.startswith("equipos:")] == ["equipos:2"] and modulos[-1] == "equipos:2"


def test_9_emitir_sin_modulos(api, hora, db):
    negocio = negocio_pagado(hora, "Sin módulos")
    assert modulos_emitidos(api, negocio, hora) == ["equipos:3"]


@pytest.mark.parametrize("valor", ["0", "5", "x", "-1", "", "2.5", " ", "4x"])
def test_9_editar_fuera_de_rango_no_cambia_nada(db, hora, valor):
    negocio = servicios.crear_negocio("Editable")
    antes = foto(negocio)
    with pytest.raises(ValueError) as error:
        servicios.editar_negocio(negocio, "equipos", valor)
    assert str(error.value) == "Las computadoras por negocio van de 1 a 4."
    assert foto(negocio) == antes


@pytest.mark.parametrize("valor", ["0", "5", "x"])
def test_9_manage_rechaza_sin_cambiar_nada(db, hora, valor):
    negocio = servicios.crear_negocio("Cliente manage", contacto="Ana")
    antes = foto(negocio)
    with pytest.raises(CommandError):
        manage("Cliente manage", equipos=valor)
    assert foto(negocio) == antes
    with pytest.raises(CommandError):
        manage("Cliente manage", equipos=valor, contacto="Otra persona", cupo="2")
    assert foto(negocio) == antes, "Una opción mala junto con otras buenas dejó cambios a medias"


@pytest.mark.parametrize("valor", [1, 2, 3, 4])
def test_9_manage_acepta_1_a_4_con_bitacora(db, hora, valor):
    negocio = servicios.crear_negocio("Cliente bueno")
    salida = manage("Cliente bueno", equipos=str(valor))
    assert equipos(negocio) == valor
    assert AVISO_RENOVACION in salida
    assert {"campo": "equipos", "antes": 3, "despues": valor} in editados(negocio)


def test_9_manage_equipos_combinable(db, hora):
    negocio = servicios.crear_negocio("Cliente combinado", contacto="Ana")
    salida = manage("Cliente combinado", equipos="4", contacto="Beto")
    fresco = Negocio.objects.get(pk=negocio.pk)
    assert fresco.equipos_permitidos == 4 and fresco.contacto == "Beto"
    assert AVISO_RENOVACION in salida
    assert {d["campo"] for d in editados(negocio)} == {"equipos", "contacto"}


def pago_de(texto):
    salida = io.StringIO()
    call_command("peek", texto, "pago", stdout=salida)
    return salida.getvalue().strip()


def test_9_peek_pago_muestra_el_tope(db, hora):
    negocio = servicios.crear_negocio("Cliente peek", equipos=2, instalaciones=1)
    linea = pago_de("Cliente peek")
    assert linea.endswith("equipos 0 de 1 | computadoras hasta 2"), linea
    servicios.revocar(negocio)
    linea = pago_de("Cliente peek")
    assert linea.endswith("equipos 0 de 1 | computadoras hasta 2 | NEGOCIO CANCELADO"), linea
