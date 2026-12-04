import base64
import os
import stat
from datetime import timedelta
from io import StringIO
from pathlib import Path

import pytest
from django.conf import settings
from django.core.management import call_command
from django.core.management.base import CommandError

from emision import llave
from emision.models import Negocio

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def archivo_limpio():
    ruta = Path(settings.RUTA_LICENCIAS_EN_ALTA)
    ruta.unlink(missing_ok=True)
    yield ruta
    ruta.unlink(missing_ok=True)


def correr(*argumentos):
    salida = StringIO()
    call_command(*argumentos, stdout=salida)
    return salida.getvalue()


def alta(nombre):
    correr("negocio_nuevo", "--nombre", nombre)
    return Negocio.objects.get(nombre=nombre)


def test_last_id_registra_el_pago_del_ultimo_negocio_dado_de_alta():
    primero = alta("Primero")
    segundo = alta("Segundo")
    salida = correr("registrar_pago", "last_id", "--hasta", "2027-12-31")
    primero.refresh_from_db()
    segundo.refresh_from_db()
    assert "Segundo" in salida
    assert (
        segundo.pagado_hasta.isoformat() == "2027-12-31"
        and primero.pagado_hasta is None
    )


def test_last_id_saca_el_codigo_del_ultimo_negocio(archivo_limpio):
    alta("Primero")
    segundo = alta("Segundo")
    salida = correr("codigo_activacion", "last_id")
    assert (
        "Segundo" in salida
        and f"[ID: {segundo.pk},"
        in archivo_limpio.read_text(encoding="utf-8").splitlines()[1]
    )


def test_last_id_se_niega_si_el_ultimo_alta_tiene_mas_de_un_dia():
    negocio = alta("Viejo")
    Negocio.objects.filter(pk=negocio.pk).update(
        creado=negocio.creado - timedelta(days=1, minutes=1)
    )
    with pytest.raises(CommandError, match=str(negocio.pk)):
        correr("registrar_pago", "last_id", "--hasta", "2027-12-31")
    negocio.refresh_from_db()
    assert negocio.pagado_hasta is None


def test_last_id_sin_negocios():
    with pytest.raises(CommandError, match="no hay negocios"):
        correr("registrar_pago", "last_id", "--hasta", "2027-12-31")


def test_el_identificador_sigue_funcionando():
    negocio = alta("Por identificador")
    correr("registrar_pago", str(negocio.pk), "--hasta", "2027-06-30")
    negocio.refresh_from_db()
    assert negocio.pagado_hasta.isoformat() == "2027-06-30"


def test_archivo_de_control_un_renglon_por_negocio_con_su_ultimo_codigo(archivo_limpio):
    escuela = alta("Infinite College")
    gimnasio = alta("Gimnasio")
    publica = base64.b64encode(llave.publica()).decode("ascii")
    assert archivo_limpio.read_text(encoding="utf-8").splitlines() == [
        f"Infinite College: [ID: {escuela.pk}, llave_pública: {publica}, licencia: sin código]",
        f"Gimnasio: [ID: {gimnasio.pk}, llave_pública: {publica}, licencia: sin código]",
    ]
    primero = correr("codigo_activacion", str(escuela.pk)).split(": ")[1].split()[0]
    segundo = correr("codigo_activacion", str(escuela.pk)).split(": ")[1].split()[0]
    lineas = archivo_limpio.read_text(encoding="utf-8").splitlines()
    assert lineas == [
        f"Infinite College: [ID: {escuela.pk}, llave_pública: {publica}, licencia: {segundo}]",
        f"Gimnasio: [ID: {gimnasio.pk}, llave_pública: {publica}, licencia: sin código]",
    ]
    assert primero != segundo and len(segundo) == 23
    if os.name == "posix":
        assert stat.S_IMODE(archivo_limpio.stat().st_mode) == 0o600


def codigo_de(salida):
    return salida.split(": ")[1].split()[0]


def test_peek_muestra_todo_del_negocio_por_nombre():
    from emision.models import Instalacion

    escuela = alta("Infinite College")
    alta("Gimnasio")
    correr("registrar_pago", str(escuela.pk), "--hasta", "2027-12-31")
    codigo = codigo_de(correr("codigo_activacion", str(escuela.pk)))
    Instalacion.objects.create(
        negocio=escuela, huella="f" * 64, llave_publica="x", activada=True
    )
    salida = correr("peek", "infinite college").splitlines()
    publica = base64.b64encode(llave.publica()).decode("ascii")
    assert salida[:5] == [
        "Infinite College",
        f"ID: {escuela.pk}",
        f"llave_pública: {publica}",
        salida[3],
        "pago: pagado hasta 31/12/2027 | equipos 1 de 1 | computadoras hasta 3",
    ]
    assert salida[3].startswith(f"licencia: {codigo} (sin usar, vence el ")
    assert salida[5:] == [
        "Equipos:",
        f"Infinite College | {'f' * 64} | activada | en uso | renovó nunca",
    ]


@pytest.mark.parametrize("que", ["id", "llave", "licencia", "pago", "huella"])
def test_peek_un_solo_dato(que):
    escuela = alta("Infinite College")
    salida = correr("peek", "Infinite", que).strip()
    esperado = {
        "id": str(escuela.pk),
        "llave": base64.b64encode(llave.publica()).decode("ascii"),
        "licencia": "sin código",
        "pago": "sin pago registrado | equipos 0 de 1 | computadoras hasta 3",
        "huella": "Ningún equipo se ha activado todavía.",
    }[que]
    assert salida == esperado


def test_peek_con_nombre_ambiguo_o_inexistente():
    alta("Escuela Norte")
    alta("Escuela Sur")
    with pytest.raises(CommandError, match="Escuela Norte, Escuela Sur"):
        correr("peek", "escuela")
    with pytest.raises(CommandError, match="ningún negocio"):
        correr("peek", "Panadería")


def test_peek_por_identificador_y_codigo_usado():
    from emision import servicios
    from emision.models import CodigoActivacion

    escuela = alta("Infinite College")
    codigo = codigo_de(correr("codigo_activacion", "last_id"))
    CodigoActivacion.objects.filter(resumen=servicios.resumen_de(codigo)).update(
        usado=escuela.creado
    )
    assert correr("peek", str(escuela.pk), "licencia").startswith(
        f"{codigo} (usado el "
    )


def test_peek_saca_el_codigo_de_la_base_aunque_no_exista_el_archivo(archivo_limpio):
    escuela = alta("Infinite College")
    codigo = codigo_de(correr("codigo_activacion", "last_id"))
    archivo_limpio.unlink()
    assert correr("peek", "Infinite College", "licencia").startswith(
        f"{codigo} (sin usar, vence el "
    )
    assert not archivo_limpio.exists()
    from emision.models import CodigoActivacion

    assert (
        codigo.replace("-", "")
        not in CodigoActivacion.objects.get(negocio=escuela).cifrado
    )


def test_codigo_de_antes_del_cambio_dice_que_no_se_guardo_su_texto():
    from emision.models import CodigoActivacion

    escuela = alta("Infinite College")
    correr("codigo_activacion", "last_id")
    CodigoActivacion.objects.filter(negocio=escuela).update(
        cifrado="", usado=escuela.creado
    )
    salida = correr("peek", "Infinite College", "licencia")
    assert salida.startswith(
        "sacado antes del 03/12/2026; Central no guardó su texto (usado el "
    )


def test_peek_todos_con_cada_dato():
    from emision.models import Instalacion

    escuela = alta("Infinite College")
    gimnasio = alta("Gimnasio")
    Instalacion.objects.create(
        negocio=escuela, huella="e" * 64, llave_publica="x", activada=True
    )
    Instalacion.objects.create(
        negocio=gimnasio, huella="9" * 64, llave_publica="y", revocada=True
    )
    assert correr("peek", "todos", "huella").splitlines() == [
        f"Gimnasio | {'9' * 64} | sin activar | CANCELADA | renovó nunca",
        f"Infinite College | {'e' * 64} | activada | en uso | renovó nunca",
    ]
    assert correr("peek", "todos", "id").splitlines() == [
        f"Gimnasio: {gimnasio.pk}",
        f"Infinite College: {escuela.pk}",
    ]
    assert correr("peek", "todos", "pago").splitlines() == [
        "Gimnasio: sin pago registrado | equipos 0 de 1 | computadoras hasta 3",
        "Infinite College: sin pago registrado | equipos 1 de 1 | computadoras hasta 3",
    ]
    todo = correr("peek", "todos").splitlines()
    assert (
        todo[0] == "Gimnasio"
        and "" in todo
        and todo[todo.index("") + 1] == "Infinite College"
    )


def test_peek_todos_sin_negocios():
    assert correr("peek", "todos").strip() == "Todavía no hay negocios dados de alta."


def test_manage_cambia_cupo_nombre_contacto_y_plan_y_lo_anota():
    from emision.models import Bitacora

    escuela = alta("Infinite College")
    assert "equipos 0 de 3" in correr("manage", "Infinite College", "--cupo", "3")
    salida = correr(
        "manage",
        "infinite",
        "--nombre",
        "Infinite Kids College",
        "--contacto",
        "Dirección",
    )
    assert salida.count("Listo:") == 2
    assert "siguiente renovación" in correr(
        "manage", str(escuela.pk), "--plan", "completo"
    )
    escuela.refresh_from_db()
    assert (
        escuela.instalaciones_permitidas,
        escuela.nombre,
        escuela.contacto,
        escuela.plan,
    ) == (
        3,
        "Infinite Kids College",
        "Dirección",
        "completo",
    )
    assert (
        Bitacora.objects.filter(accion="negocio_editado", negocio=escuela).count() == 4
    )
    assert "Infinite Kids College: [ID:" in Path(
        settings.RUTA_LICENCIAS_EN_ALTA
    ).read_text(encoding="utf-8")


@pytest.mark.parametrize(
    ("campo", "valor", "mensaje"),
    [
        ("cupo", "0", "no puede quedar en 0"),
        ("cupo", "tres", "número entero"),
        ("nombre", "  ", "no puede quedar vacío"),
        ("nombre", "gimnasio", "otro negocio con ese nombre"),
        ("contacto", "x" * 201, "hasta 200"),
    ],
)
def test_manage_rechaza_sin_cambiar_nada(campo, valor, mensaje):
    escuela = alta("Infinite College")
    alta("Gimnasio")
    with pytest.raises(CommandError, match=mensaje):
        correr("manage", str(escuela.pk), f"--{campo}", valor)
    escuela.refresh_from_db()
    assert (escuela.instalaciones_permitidas, escuela.nombre, escuela.contacto) == (
        1,
        "Infinite College",
        "",
    )


def test_manage_con_varios_cambios_es_todo_o_nada():
    escuela = alta("Infinite College")
    with pytest.raises(CommandError, match="No se cambió nada"):
        correr("manage", "Infinite College", "--contacto", "Dirección", "--cupo", "0")
    escuela.refresh_from_db()
    assert escuela.contacto == "" and escuela.instalaciones_permitidas == 1


def test_manage_no_baja_el_cupo_por_debajo_de_los_equipos_en_uso():
    from emision.models import Instalacion

    escuela = alta("Infinite College")
    correr("manage", "Infinite College", "--cupo", "2")
    for huella in ("a", "b"):
        Instalacion.objects.create(
            negocio=escuela, huella=huella * 64, llave_publica="x", activada=True
        )
    with pytest.raises(CommandError, match="tiene 2 equipos en uso"):
        correr("manage", "Infinite College", "--cupo", "1")


def test_manage_sin_decir_que_cambiar():
    alta("Infinite College")
    with pytest.raises(CommandError, match="Di qué cambiar"):
        correr("manage", "Infinite College")


def test_negocio_nuevo_y_manage_con_equipos_y_peek_lo_muestra():
    from emision.models import Bitacora

    assert alta("Normal").equipos_permitidos == 3
    correr("negocio_nuevo", "--nombre", "Grande", "--equipos", "4")
    grande = Negocio.objects.get(nombre="Grande")
    assert grande.equipos_permitidos == 4
    assert "computadoras hasta 4" in correr("peek", "Grande", "pago")
    salida = correr("manage", "Normal", "--equipos", "2", "--contacto", "Ana")
    assert "Su programa recibe el cambio en su siguiente renovación." in salida
    assert Negocio.objects.get(nombre="Normal").equipos_permitidos == 2
    assert Bitacora.objects.filter(accion="negocio_editado", datos__campo="equipos").exists()


@pytest.mark.parametrize("valor", ["0", "5", "x"])
def test_manage_equipos_fuera_de_rango_no_cambia_nada(valor):
    negocio = alta("Normal")
    with pytest.raises(CommandError, match="van de 1 a 4"):
        correr("manage", "Normal", "--equipos", valor, "--contacto", "Ana")
    negocio.refresh_from_db()
    assert (negocio.equipos_permitidos, negocio.contacto) == (3, "")


@pytest.mark.parametrize("valor", ["0", "5"])
def test_negocio_nuevo_con_equipos_fuera_de_rango_no_da_de_alta(valor):
    with pytest.raises(CommandError, match="van de 1 a 4"):
        correr("negocio_nuevo", "--nombre", "Otro", "--equipos", valor)
    assert not Negocio.objects.exists()
