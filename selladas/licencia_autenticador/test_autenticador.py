"""Ataques C5–C10 del contrato 21 (autenticador recordado en el equipo)."""
from datetime import timedelta

import pytest
from django.urls import reverse
from django.utils import timezone

from configuracion.models import parametro
from cuentas.models import Dispositivo, Usuario
from cuentas.servicios import hash_credencial
from pruebas.conftest import CONTRASENA, cliente, codigo_actual, equipo_aprobado, nuevo_usuario

from .ayudas import (
    CASILLA,
    COOKIE,
    OLVIDAR_MIOS,
    OLVIDAR_TODOS,
    casillas,
    codigo_incorrecto,
    entrar,
    entro_sin_codigo,
    envejecer_reingreso,
    equipo_recordado,
    filas_de_todas_las_tablas,
    otro_secreto,
    pidio_codigo,
    poner_dias,
    recordado_funciona,
    recordar_equipo,
    sesion_abierta,
    salir,
    sesiones_decodificadas,
    sha256,
)

NUEVA = "Otra-contrasena-de-prueba-2027"


@pytest.fixture
def gente(roles):
    return {
        "ana": nuevo_usuario("ana", roles["Operación"], con_totp=True),
        "beto": nuevo_usuario("beto", roles["Operación"], con_totp=True),
        "carlos": nuevo_usuario("carlos", roles["Operación"], con_totp=False),
        "jefa": nuevo_usuario("jefa", roles["Dirección"], con_totp=True),
    }


def en_equipo(credencial=None):
    return cliente(credencial=credencial or equipo_aprobado())


def dispositivo_de(credencial):
    return Dispositivo.objects.get(hash_credencial=hash_credencial(credencial))


def sin_cookie(respuesta):
    return COOKIE not in respuesta.cookies or not respuesta.cookies[COOKIE].value


# ---------------------------------------------------------------- C5


@pytest.mark.django_db
def test_c5_cookie_ajena_alterada_vacia_o_vencida_y_contrasena_mala_no_saltan_el_codigo(gente):
    ana, beto = gente["ana"], gente["beto"]
    poner_dias(30)
    credencial = equipo_aprobado()
    c = en_equipo(credencial)
    valor, _ = recordar_equipo(c, ana)
    recordado_funciona(c, ana)

    casos = {}
    casos["otro usuario en el mismo equipo"] = (c, beto)
    otro = en_equipo()
    otro.cookies[COOKIE] = valor
    casos["otro equipo aprobado"] = (otro, ana)
    alterada = en_equipo(credencial)
    alterada.cookies[COOKIE] = valor[:-1] + ("A" if valor[-1] != "A" else "B")
    casos["cookie alterada"] = (alterada, ana)
    huella = en_equipo(credencial)
    huella.cookies[COOKIE] = equipo_recordado().objects.get().huella
    casos["la huella de la base como cookie"] = (huella, ana)
    vacia = en_equipo(credencial)
    vacia.cookies[COOKIE] = ""
    casos["cookie vacía"] = (vacia, ana)
    fallos = [caso for caso, (cli, persona) in casos.items() if not pidio_codigo(entrar(cli, persona), cli)]
    assert not fallos, f"Saltaron el código: {fallos}"

    equipo_recordado().objects.update(vence=timezone.now() - timedelta(minutes=1))
    vencida = en_equipo(credencial)
    vencida.cookies[COOKIE] = valor
    assert pidio_codigo(entrar(vencida, ana), vencida), "Una cookie vencida saltó el código"

    # Con contraseña incorrecta una cookie válida no sirve de nada.
    equipo_recordado().objects.update(vence=timezone.now() + timedelta(days=30))
    recordado_funciona(c, ana)
    respuesta = entrar(c, ana, contrasena="Contrasena-equivocada-1")
    assert not sesion_abierta(c) and not (respuesta.status_code == 302 and respuesta.url == reverse("entrar_codigo"))
    assert "pendiente_codigo" not in c.session
    assert Usuario.objects.get(pk=ana.pk).intentos_fallidos == 1


# ---------------------------------------------------------------- C6


def _cambiar_contrasena(ana, credencial, jefa):
    c = cliente(ana, credencial=credencial)
    respuesta = c.post(reverse("contrasena"), {"actual": CONTRASENA, "contrasena1": NUEVA, "contrasena2": NUEVA})
    assert respuesta.status_code == 302
    return NUEVA


def _editar(jefa, ana, **campos):
    datos = {"nombre": ana.nombre, "rol": ana.rol_id, "activo": "on", **campos}
    datos = {k: v for k, v in datos.items() if v is not None}
    respuesta = cliente(jefa).post(reverse("usuario_editar", args=[ana.pk]), datos)
    assert respuesta.status_code == 302 and respuesta.url == reverse("usuarios"), respuesta.status_code


def _reiniciar_autenticador(ana, credencial, jefa):
    _editar(jefa, ana, reiniciar_totp="on")
    assert not Usuario.objects.get(pk=ana.pk).totp_confirmado
    otro_secreto(Usuario.objects.get(pk=ana.pk))  # vuelve a registrar su autenticador
    return CONTRASENA


def _desactivar(ana, credencial, jefa):
    _editar(jefa, ana, activo=None)
    assert not Usuario.objects.get(pk=ana.pk).activo
    Usuario.objects.filter(pk=ana.pk).update(activo=True)  # la vuelven a activar después
    return CONTRASENA


def _revocar(ana, credencial, jefa):
    respuesta = cliente(jefa).post(reverse("dispositivo_revocar", args=[dispositivo_de(credencial).pk]))
    assert respuesta.status_code == 302
    assert dispositivo_de(credencial).estado == Dispositivo.REVOCADO
    return CONTRASENA


def _olvidar_todos(ana, credencial, jefa):
    respuesta = cliente(jefa).post(reverse(OLVIDAR_TODOS))
    assert respuesta.status_code == 302
    return CONTRASENA


def _olvidar_mios(ana, credencial, jefa):
    respuesta = cliente(ana, credencial=credencial).post(reverse(OLVIDAR_MIOS))
    assert respuesta.status_code == 302
    return CONTRASENA


EVENTOS = {
    "cambiar contraseña": _cambiar_contrasena,
    "reiniciar autenticador": _reiniciar_autenticador,
    "desactivar usuario": _desactivar,
    "revocar dispositivo": _revocar,
    "olvidar todos los equipos": _olvidar_todos,
    "olvidar mis equipos": _olvidar_mios,
}


@pytest.mark.django_db
@pytest.mark.parametrize("evento", list(EVENTOS))
def test_c6_tras_el_evento_la_cookie_anterior_ya_no_salta_el_codigo(evento, gente):
    ana, beto, jefa = gente["ana"], gente["beto"], gente["jefa"]
    poner_dias(30)
    credencial, credencial_2 = equipo_aprobado(), equipo_aprobado()
    c, c2 = en_equipo(credencial), en_equipo(credencial_2)
    valor, _ = recordar_equipo(c, ana)
    recordado_funciona(c, ana)
    recordar_equipo(c2, ana, desfase=1)
    otra = en_equipo()
    recordar_equipo(otra, beto)

    contrasena = EVENTOS[evento](Usuario.objects.get(pk=ana.pk), credencial, jefa)

    Recordado = equipo_recordado()
    if evento == "revocar dispositivo":
        assert not Recordado.objects.filter(dispositivo=dispositivo_de(credencial)).exists()
        assert Recordado.objects.filter(usuario=ana, dispositivo=dispositivo_de(credencial_2)).exists(), "Revocar un equipo borró los recuerdos de otro"
        c.cookies[COOKIE] = valor
        assert not entro_sin_codigo(entrar(c, ana, contrasena), c)
        return
    assert not Recordado.objects.filter(usuario=ana).exists(), f"Tras «{evento}» quedan equipos recordados de la persona"
    if evento == "olvidar todos los equipos":
        assert not Recordado.objects.exists()
    elif evento == "olvidar mis equipos":
        assert Recordado.objects.filter(usuario=beto).exists(), "«Olvidar mis equipos» borró los de otra persona"
    c.cookies[COOKIE] = valor
    assert pidio_codigo(entrar(c, ana, contrasena), c), f"Tras «{evento}» la cookie anterior saltó el código"


# ---------------------------------------------------------------- C7


@pytest.mark.django_db
def test_c7_con_cero_no_hay_casilla_ni_recuerdo_y_los_existentes_no_valen(gente):
    ana, beto = gente["ana"], gente["beto"]
    poner_dias(30)
    previo = en_equipo()
    recordar_equipo(previo, beto)
    recordado_funciona(previo, beto)
    poner_dias(0)
    assert pidio_codigo(entrar(previo, beto), previo), "Con 0 días un recuerdo existente siguió valiendo"

    c = en_equipo()
    assert pidio_codigo(entrar(c, ana), c)
    assert casillas(c.get(reverse("entrar_codigo")).content.decode()) == [], "Con 0 días aparece la casilla"
    respuesta = c.post(reverse("entrar_codigo"), {"codigo": codigo_actual(ana), CASILLA: "on", "recordar_dias": "90"})
    assert sesion_abierta(c)
    assert not equipo_recordado().objects.filter(usuario=ana).exists() and sin_cookie(respuesta)


@pytest.mark.django_db
def test_c7_bajar_de_90_a_7_acorta_un_recuerdo_de_hace_10_dias(gente):
    ana = gente["ana"]
    poner_dias(90)
    c = en_equipo()
    recordar_equipo(c, ana)
    equipo_recordado().objects.update(creado=timezone.now() - timedelta(days=10))
    recordado_funciona(c, ana)  # con 90 días, 10 días después todavía vale
    poner_dias(7)
    assert pidio_codigo(entrar(c, ana), c), "Al bajar a 7 días un recuerdo de hace 10 días siguió valiendo"


# ---------------------------------------------------------------- C8


@pytest.mark.django_db
def test_c8_cookie_httponly_lax_y_en_la_base_solo_el_sha256(gente):
    ana = gente["ana"]
    poner_dias(30)
    c = en_equipo()
    valor, respuesta = recordar_equipo(c, ana, secure=True)
    galleta = respuesta.cookies[COOKIE]
    assert galleta["httponly"], "La cookie no es HttpOnly"
    assert str(galleta["samesite"]).lower() == "lax", galleta["samesite"]
    assert galleta["secure"], "En una petición segura la cookie no es Secure"
    assert galleta["path"] == "/"
    assert galleta["expires"] or galleta["max-age"], "La cookie no caduca"
    assert len(valor) >= 43, "El valor de la cookie no es de secrets.token_urlsafe(32)"
    recordado_funciona(c, ana)

    fila = equipo_recordado().objects.get()
    assert fila.huella == sha256(valor)
    tablas = filas_de_todas_las_tablas()
    dondes = [tabla for tabla, filas in tablas.items() if any(valor in f for f in filas)]
    assert not dondes, f"El valor de la cookie está guardado en: {dondes}"
    assert not any(valor in s for s in sesiones_decodificadas()), "El valor de la cookie está en la sesión"


# ---------------------------------------------------------------- C9


@pytest.mark.django_db
def test_c9_reingreso_y_freno_de_fallos_no_cambian_con_equipo_recordado(gente):
    jefa = gente["jefa"]
    poner_dias(30)
    c = en_equipo()
    recordar_equipo(c, jefa)
    assert entro_sin_codigo(entrar(c, jefa), c)
    envejecer_reingreso(c)
    destino = c.get(reverse("usuario_nuevo"))
    assert destino.status_code == 302 and destino.url.startswith(reverse("confirmar")), "La acción delicada no pidió reingreso"
    c.post(reverse("confirmar"), {"contrasena": "Contrasena-equivocada-1"})
    otra_vez = c.get(reverse("usuario_nuevo"))
    assert otra_vez.status_code == 302 and otra_vez.url.startswith(reverse("confirmar"))
    salir(c)

    # Los fallos de contraseña siguen frenando aunque el equipo esté recordado.
    ana = gente["ana"]
    c = en_equipo()
    recordar_equipo(c, ana)
    recordado_funciona(c, ana)
    for _ in range(parametro("intentos_antes_de_bloqueo")):
        entrar(c, ana, contrasena="Contrasena-equivocada-1")
        assert not sesion_abierta(c)
    assert Usuario.objects.get(pk=ana.pk).esta_bloqueado(), "Los fallos con equipo recordado no bloquearon la cuenta"
    respuesta = entrar(c, ana)
    assert not sesion_abierta(c) and not entro_sin_codigo(respuesta, c), "Con la cuenta bloqueada el equipo recordado dejó entrar"


# ---------------------------------------------------------------- C10


@pytest.mark.django_db
def test_c10_sin_autenticador_o_con_codigo_incorrecto_no_se_crea_recuerdo(gente):
    carlos = gente["carlos"]
    poner_dias(30)
    c = en_equipo()
    respuestas = [entrar(c, carlos, **{CASILLA: "on"})]
    respuestas.append(c.post(reverse("entrar_codigo"), {"codigo": "123456", CASILLA: "on"}))
    salir_y_otra = en_equipo()
    respuestas.append(entrar(salir_y_otra, carlos, **{CASILLA: "on"}))
    respuestas.append(salir_y_otra.post(reverse("entrar_codigo"), {"codigo": "123456", CASILLA: "on"}))
    assert not equipo_recordado().objects.exists()
    assert all(sin_cookie(r) for r in respuestas)

    # Con autenticador: marcar la casilla con un código incorrecto tampoco lo crea.
    ana = gente["ana"]
    poner_dias(30)
    c = en_equipo()
    assert pidio_codigo(entrar(c, ana), c)
    nombres = casillas(c.get(reverse("entrar_codigo")).content.decode())
    assert nombres, "entrar_codigo no muestra la casilla"
    respuesta = c.post(reverse("entrar_codigo"), {"codigo": codigo_incorrecto(ana), nombres[0]: "on"})
    assert not sesion_abierta(c)
    assert not equipo_recordado().objects.exists() and sin_cookie(respuesta)

    # Control: el mismo formulario con el código correcto sí lo crea.
    respuesta = c.post(reverse("entrar_codigo"), {"codigo": codigo_actual(ana), nombres[0]: "on"})
    assert sesion_abierta(c) and equipo_recordado().objects.filter(usuario=ana).count() == 1 and not sin_cookie(respuesta)
