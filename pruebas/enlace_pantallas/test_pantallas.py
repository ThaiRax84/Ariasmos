import re

import pytest
from django.conf import settings
from django.contrib.messages import get_messages
from django.contrib.staticfiles import finders
from django.test import Client
from django.urls import reverse

from configuracion.models import Negocio, parametro

from ..conftest import cliente, nuevo_usuario
from . import doble as modelo

CODIGO = "k7qm-3xpa-9trd"


@pytest.fixture
def direccion(roles):
    return nuevo_usuario("direccion_enlace", roles["Dirección"])


@pytest.fixture
def web(direccion):
    return cliente(direccion)


def pagina(respuesta):
    return respuesta.content.decode()


def test_inicio_apagado_ofrece_encender_con_nombre_del_equipo(web, doble):
    contenido = pagina(web.get(reverse("enlace:inicio")))
    assert "Compartir los datos con otras computadoras" in contenido
    assert 'maxlength="40"' in contenido and 'name="nombre"' in contenido


def test_inicio_apagado_sin_licencia_muestra_el_motivo(web, doble):
    doble.valor_resumen = modelo.Resumen(puede_encender=False, motivo="Motivo de prueba.")
    contenido = pagina(web.get(reverse("enlace:inicio")))
    assert "Motivo de prueba." in contenido and "Compartir los datos" not in contenido


def test_pantallas_piden_permiso(roles, doble):
    operador = cliente(nuevo_usuario("operador_enlace", roles["Operación"]))
    for ruta in (reverse("enlace:inicio"), reverse("enlace:baja", args=[modelo.OTRO])):
        assert operador.get(ruta).status_code == 403
    assert operador.post(reverse("enlace:encender"), {"nombre": "Caja"}).status_code == 403
    assert Client().get(reverse("enlace:inicio")).status_code == 302
    assert doble.llamadas == []


def test_encender_muestra_la_hoja_una_vez_y_sin_guardarla_en_cache(web, doble):
    respuesta = web.post(reverse("enlace:encender"), {"nombre": "Caja Windows"})
    contenido = pagina(respuesta)
    assert respuesta.status_code == 200 and respuesta["Cache-Control"] == "no-store"
    assert "ABCD-EFGH-JKMN-PQRS" in contenido and "11111111-2222-3333-4444-555555555555" in contenido and "17/12/2026" in contenido and "1-K3PX-9QAF" in contenido
    assert "Guárdala impresa fuera de la computadora." in contenido and "grifo-medallon.jpg" in contenido
    assert doble.llamadas == [("encender", "Caja Windows")]


@pytest.mark.parametrize("nombre", ["", "   ", "Caja <b>1</b>", "Caja/1", "x" * 41, "Caja\n1", "Caja 😀"])
def test_encender_rechaza_nombres_no_validos(web, doble, nombre):
    respuesta = web.post(reverse("enlace:encender"), {"nombre": nombre})
    assert respuesta.status_code == 200 and "error" in pagina(respuesta) and "ABCD-EFGH" not in pagina(respuesta)
    assert doble.llamadas == []


def test_encender_acepta_acentos_y_signos_validos(web, doble):
    web.post(reverse("enlace:encender"), {"nombre": " Caja Núñez-2.b_ "})
    assert doble.llamadas == [("encender", "Caja Núñez-2.b_")]


def test_encender_con_error_vuelve_al_inicio_con_el_mensaje(web, doble):
    doble.errores["encender"] = modelo.ErrorEnlace("Esta computadora ya comparte datos.")
    respuesta = web.post(reverse("enlace:encender"), {"nombre": "Caja"}, follow=True)
    assert "Esta computadora ya comparte datos." in pagina(respuesta)


def test_encender_pide_reingreso(direccion, doble):
    c = cliente(direccion, reingreso=False)
    assert c.post(reverse("enlace:encender"), {"nombre": "Caja"}).url == reverse("confirmar")
    assert doble.llamadas == []


def test_inicio_encendido_muestra_huella_estado_y_equipos(web, doble):
    doble.valor_resumen = modelo.resumen_encendido()
    contenido = pagina(web.get(reverse("enlace:inicio")))
    assert "59-K3PX-9QAF" in contenido and "Al día" in contenido and "2 de 3" in contenido
    assert "Caja Windows" in contenido and "Caja Mac" in contenido and "BBBB-BBBB" in contenido
    assert reverse("enlace:baja", args=[modelo.OTRO]) in contenido and reverse("enlace:baja", args=[modelo.PROPIO]) not in contenido
    assert contenido.count("Esta</span>") == 1 and "Enlazar otra computadora" in contenido


@pytest.mark.parametrize(
    ("cambios", "texto"),
    [
        ({"conectado": False, "al_dia": False}, "Sin conexión"),
        ({"al_dia": False}, "Poniéndose al día"),
        ({"detenido": "divergencia", "detalle": "Algo no cuadra."}, "Dejó de compartir"),
    ],
)
def test_inicio_encendido_dice_el_estado(web, doble, cambios, texto):
    doble.valor_resumen = modelo.resumen_encendido(**cambios)
    contenido = pagina(web.get(reverse("enlace:inicio")))
    assert texto in contenido and ("Algo no cuadra." in contenido) == ("detalle" in cambios)


def test_inicio_encendido_sin_tope_no_muestra_el_conteo(web, doble):
    doble.valor_resumen = modelo.resumen_encendido(tope=None)
    assert " de " not in pagina(web.get(reverse("enlace:inicio"))).split("<h2>Computadoras")[1].split("</h2>")[0]


def test_codigo_se_muestra_con_su_vencimiento_y_pide_reingreso(direccion, doble):
    contenido = pagina(cliente(direccion).post(reverse("enlace:codigo")))
    assert "K7QM-3XPA-9TRD" in contenido and "Listo, ya lo tecleé" in contenido and "Vence a las" in contenido
    assert cliente(direccion, reingreso=False).post(reverse("enlace:codigo")).url == reverse("confirmar")
    assert doble.llamadas == [("nuevo_codigo",)]


def test_codigo_con_error_vuelve_al_inicio(web, doble):
    doble.errores["nuevo_codigo"] = modelo.ErrorEnlace("Ya están enlazadas todas las computadoras que permite la licencia.")
    assert "Ya están enlazadas todas" in pagina(web.post(reverse("enlace:codigo"), follow=True))


def test_aprobar_sin_codigo_en_pantalla_no_rompe(web, doble):
    doble.errores["aprobar"] = modelo.TodaviaNo("La otra computadora todavía no manda su solicitud.")
    respuesta = web.post(reverse("enlace:aprobar"), follow=True)
    assert respuesta.redirect_chain[-1][0] == reverse("enlace:inicio")


def test_aprobar_todavia_no_repite_el_codigo_con_el_mensaje(web, doble):
    web.post(reverse("enlace:codigo"))
    doble.errores["aprobar"] = modelo.TodaviaNo("La otra computadora todavía no manda su solicitud.")
    contenido = pagina(web.post(reverse("enlace:aprobar")))
    assert "La otra computadora todavía no manda su solicitud." in contenido and "K7QM-3XPA-9TRD" in contenido


def test_aprobar_con_exito_avisa_y_olvida_el_codigo(web, doble):
    web.post(reverse("enlace:codigo"))
    respuesta = web.post(reverse("enlace:aprobar"), follow=True)
    assert "Se enlazó «Caja Mac»." in pagina(respuesta) and respuesta.redirect_chain[-1][0] == reverse("enlace:inicio")
    assert "enlace_vista_codigo" not in web.session


def test_aprobar_con_otro_error_vuelve_al_inicio_y_olvida_el_codigo(web, doble):
    web.post(reverse("enlace:codigo"))
    doble.errores["aprobar"] = modelo.ErrorEnlace("El código ya venció. Genera uno nuevo.")
    respuesta = web.post(reverse("enlace:aprobar"), follow=True)
    assert "El código ya venció." in pagina(respuesta) and "enlace_vista_codigo" not in web.session


def test_baja_confirma_con_el_nombre_y_solo_de_ajenas(web, doble):
    doble.valor_resumen = modelo.resumen_encendido()
    assert "Caja Mac" in pagina(web.get(reverse("enlace:baja", args=[modelo.OTRO])))
    assert web.get(reverse("enlace:baja", args=[modelo.PROPIO])).status_code == 404
    assert web.get(reverse("enlace:baja", args=["c" * 32])).status_code == 404
    assert web.get("/enlace/baja/xyz/").status_code == 404


def test_baja_ejecuta_y_avisa(web, doble):
    doble.valor_resumen = modelo.resumen_encendido()
    respuesta = web.post(reverse("enlace:baja", args=[modelo.OTRO]), follow=True)
    assert "Se dio de baja «Caja Mac»." in pagina(respuesta)
    assert doble.llamadas == [("dar_de_baja", modelo.OTRO)]


def test_baja_con_error_lo_dice_y_no_da_exito(web, doble):
    doble.valor_resumen = modelo.resumen_encendido()
    doble.errores["dar_de_baja"] = modelo.ErrorEnlace("Vuelve a intentarlo.")
    contenido = pagina(web.post(reverse("enlace:baja", args=[modelo.OTRO]), follow=True))
    assert "Vuelve a intentarlo." in contenido and "Se dio de baja" not in contenido


def test_baja_pide_reingreso(direccion, doble):
    doble.valor_resumen = modelo.resumen_encendido()
    c = cliente(direccion, reingreso=False)
    assert c.post(reverse("enlace:baja", args=[modelo.OTRO])).url == reverse("confirmar")
    assert doble.llamadas == []


def test_equipos_y_asistente_llevan_la_entrada(web, doble):
    assert reverse("enlace:inicio") in pagina(web.get(reverse("dispositivos")))
    Negocio.objects.all().update(configurado=False)
    nuevo = Client()
    contenido = pagina(nuevo.get(reverse("asistente:inicio")))
    assert reverse("enlace_unirse") in contenido and "Enlázala" in contenido


@pytest.fixture
def instalacion_nueva(db):
    Negocio.objects.all().delete()
    return Client()


def datos_union(**cambios):
    return {"token": settings.TOKEN_ASISTENTE, "codigo": CODIGO, "nombre": "Caja Mac", **cambios}


def test_unirse_no_existe_si_la_instalacion_ya_esta_configurada(roles):
    assert Client().get(reverse("enlace_unirse")).status_code == 404


def test_unirse_pide_el_token_y_lo_rechaza_si_es_falso(instalacion_nueva, doble):
    contenido = pagina(instalacion_nueva.get(reverse("enlace_unirse")))
    assert 'name="token"' in contenido and "Enlazar con el negocio" in contenido and "XXXX-XXXX-XXXX" in contenido
    respuesta = instalacion_nueva.post(reverse("enlace_unirse"), datos_union(token="falso"))
    assert "El token de instalación no es correcto." in pagina(respuesta) and doble.llamadas == []


def test_unirse_normaliza_el_codigo_y_pasa_a_esperar(instalacion_nueva, doble):
    respuesta = instalacion_nueva.post(reverse("enlace_unirse"), datos_union())
    assert respuesta.url == reverse("enlace_unirse")
    assert doble.llamadas == [("pedir_union", "K7QM3XPA9TRD", "Caja Mac")]
    contenido = pagina(instalacion_nueva.get(reverse("enlace_unirse")))
    assert "name=\"paso\" value=\"continuar\"" in contenido and 'name="token"' not in contenido and 'name="codigo"' not in contenido


@pytest.mark.parametrize("cambios", [{"codigo": "K7QM-3XPA"}, {"codigo": "K7QM-3XPA-9TR!"}, {"codigo": ""}, {"nombre": ""}, {"nombre": "<script>"}, {"nombre": "x" * 41}])
def test_unirse_rechaza_campos_no_validos(instalacion_nueva, doble, cambios):
    respuesta = instalacion_nueva.post(reverse("enlace_unirse"), datos_union(**cambios))
    assert respuesta.status_code == 200 and "error" in pagina(respuesta) and doble.llamadas == []


def test_unirse_error_del_servicio_se_ve_en_el_formulario(instalacion_nueva, doble):
    doble.errores["pedir_union"] = modelo.ErrorEnlace("Ese código no existe o ya venció.")
    respuesta = instalacion_nueva.post(reverse("enlace_unirse"), datos_union())
    assert "Ese código no existe o ya venció." in pagina(respuesta) and "enlace_vista_espera" not in instalacion_nueva.session


def test_unirse_frena_los_intentos_repetidos(instalacion_nueva, doble):
    doble.errores["pedir_union"] = modelo.ErrorEnlace("Ese código no existe o ya venció.")
    tope = parametro("intentos_por_equipo_cada_5_minutos")
    estados = [instalacion_nueva.post(reverse("enlace_unirse"), datos_union()).status_code for _ in range(tope + 1)]
    assert estados[0] == 200 and estados[-1] == 429 and len(doble.llamadas) == tope


def esperando(cliente_nuevo):
    cliente_nuevo.post(reverse("enlace_unirse"), datos_union())


def test_unirse_todavia_no_se_queda_esperando(instalacion_nueva, doble):
    esperando(instalacion_nueva)
    doble.errores["completar_union"] = modelo.TodaviaNo("Todavía no se aprueba en la otra computadora.")
    respuesta = instalacion_nueva.post(reverse("enlace_unirse"), {"paso": "continuar"})
    assert "Todavía no se aprueba en la otra computadora." in pagina(respuesta) and 'value="continuar"' in pagina(respuesta)


def test_unirse_con_exito_manda_a_entrar(instalacion_nueva, doble):
    esperando(instalacion_nueva)
    respuesta = instalacion_nueva.post(reverse("enlace_unirse"), {"paso": "continuar"})
    assert respuesta.url == reverse("entrar") and [str(m) for m in get_messages(respuesta.wsgi_request)] == ["Listo. Entra con tu usuario de siempre."]
    assert "enlace_vista_espera" not in instalacion_nueva.session


def test_unirse_con_otro_error_vuelve_a_pedir_los_datos(instalacion_nueva, doble):
    esperando(instalacion_nueva)
    doble.errores["completar_union"] = modelo.ErrorEnlace("El código no coincide. Genera uno nuevo y vuelve a teclearlo.")
    respuesta = instalacion_nueva.post(reverse("enlace_unirse"), {"paso": "continuar"}, follow=True)
    contenido = pagina(respuesta)
    assert "El código no coincide." in contenido and 'name="codigo"' in contenido


def test_unirse_permite_empezar_de_nuevo(instalacion_nueva, doble):
    esperando(instalacion_nueva)
    assert instalacion_nueva.post(reverse("enlace_unirse"), {"paso": "reiniciar"}).url == reverse("enlace_unirse")
    assert 'name="codigo"' in pagina(instalacion_nueva.get(reverse("enlace_unirse")))


def test_la_hoja_se_imprime_sola_con_su_logotipo():
    ruta = finders.find("enlace/enlace.css")
    estilos = open(ruta, encoding="utf-8").read()
    assert re.search(r"@media print\s*{.*?\.no-imprimir\s*{\s*display:\s*none", estilos, re.S)
    assert finders.find("marca/grifo-medallon.jpg")
