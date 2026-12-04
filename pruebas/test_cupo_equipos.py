import base64
import json
import threading
from datetime import timedelta

import pytest
from django.conf import settings
from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import connection
from django.test import Client
from django.urls import reverse

from auditoria.models import Evento
from configuracion.models import Negocio
from cuentas import servicios as cuentas
from cuentas.models import Dispositivo
from licencias import servicios as licencias
from nucleo import licencia, totp

from .conftest import CONTRASENA, cliente, configurar, nuevo_usuario
from .test_asistente import paso_inicio, secreto_del_asistente
from .test_licencias import Central

DOS = "Tu licencia permite 2 computadoras y ya están todas en uso. Quita una en Equipos o pide que te amplíen la licencia."
UNA = "Tu licencia permite 1 computadora y ya está en uso. Quita una en Equipos o pide que te amplíen la licencia."


@pytest.fixture
def central(db, tmp_path, monkeypatch):
    return Central(tmp_path, monkeypatch)


def con_tope(central, modulos):
    carga = json.loads(base64.b64decode(central.licencia()["carga"]))
    carga["modulos"] = modulos
    licencias.instalar(licencia.firmar(carga, central.privada))


def aprobados(cantidad):
    for i in range(cantidad):
        Dispositivo.objects.create(hash_credencial=f"h{i}", codigo=f"A{i}", estado=Dispositivo.APROBADO)


def pendiente(codigo="NUEVO"):
    return Dispositivo.objects.create(hash_credencial="p" + codigo, codigo=codigo)


def test_el_tope_lleno_rechaza_con_el_mensaje_y_no_cambia_nada(central):
    con_tope(central, ["equipos:2"])
    aprobados(2)
    nuevo = pendiente()
    antes = Evento.objects.filter(accion="dispositivo_aprobado").count()
    with pytest.raises(cuentas.CupoDeEquipos) as error:
        cuentas.aprobar_dispositivo(nuevo, None, "Caja")
    assert str(error.value) == DOS
    nuevo.refresh_from_db()
    assert nuevo.estado == Dispositivo.PENDIENTE and nuevo.nombre == ""
    assert Evento.objects.filter(accion="dispositivo_aprobado").count() == antes


def test_con_un_solo_lugar_el_mensaje_va_en_singular(central):
    con_tope(central, ["equipos:1"])
    aprobados(1)
    with pytest.raises(cuentas.CupoDeEquipos) as error:
        cuentas.aprobar_dispositivo(pendiente(), None, "Caja")
    assert str(error.value) == UNA


def test_la_pantalla_muestra_el_mensaje_sin_error_y_revocar_libera_el_lugar(central):
    roles = configurar("escuela")
    jefa = nuevo_usuario("jefa", roles["Supervisión"])
    con_tope(central, ["equipos:2"])
    propio = cliente(jefa)
    nuevo = pendiente()
    ruta = reverse("dispositivo_aprobar", args=[nuevo.pk])
    assert propio.post(ruta, {"nombre": "Caja"}).status_code == 302
    nuevo.refresh_from_db()
    assert nuevo.estado == Dispositivo.APROBADO
    otro = pendiente("OTRO")
    respuesta = propio.post(reverse("dispositivo_aprobar", args=[otro.pk]), {"nombre": "Bodega"}, follow=True)
    assert respuesta.status_code == 200 and DOS in respuesta.content.decode()
    otro.refresh_from_db()
    assert otro.estado == Dispositivo.PENDIENTE
    assert "Computadoras: 2 de 2" in propio.get(reverse("dispositivos")).content.decode()
    cuentas.revocar_dispositivo(nuevo, jefa)
    propio.post(reverse("dispositivo_aprobar", args=[otro.pk]), {"nombre": "Bodega"})
    otro.refresh_from_db()
    assert otro.estado == Dispositivo.APROBADO


def test_pasado_del_tope_nadie_sale_pero_no_entra_otro(central):
    con_tope(central, ["equipos:2"])
    aprobados(3)
    assert cuentas.equipos_en_uso() == 3
    with pytest.raises(cuentas.CupoDeEquipos):
        cuentas.aprobar_dispositivo(pendiente(), None, "Caja")
    assert Dispositivo.objects.filter(estado=Dispositivo.APROBADO).count() == 3
    assert not Dispositivo.objects.filter(codigo="NUEVO", estado=Dispositivo.APROBADO).exists()


def test_licencia_vigente_sin_tope_no_limita(central):
    aprobados(5)
    con_tope(central, [])
    assert licencias.equipos_permitidos() is None
    cuentas.aprobar_dispositivo(pendiente("B"), None, "Dos")


def test_por_activar_solo_deja_entrar_la_primera(central):
    assert licencias.situacion().estado == "por_activar"
    cuentas.aprobar_dispositivo(pendiente("A"), None, "Uno")
    segunda = pendiente("B")
    with pytest.raises(cuentas.CupoDeEquipos) as error:
        cuentas.aprobar_dispositivo(segunda, None, "Dos")
    assert str(error.value) == "Activa tu licencia para conectar más computadoras."
    segunda.refresh_from_db()
    assert segunda.estado == Dispositivo.PENDIENTE


def test_seis_antes_de_activar_se_quedan_pero_no_entra_otra(central):
    aprobados(6)
    with pytest.raises(cuentas.CupoDeEquipos):
        cuentas.aprobar_dispositivo(pendiente(), None, "Caja")
    assert cuentas.equipos_en_uso() == 6


def test_solo_consulta_solo_deja_entrar_la_primera_y_el_comando_tambien(central):
    from datetime import timedelta

    con_tope(central, ["equipos:5"])
    central.ahora += timedelta(days=100)
    assert licencias.situacion().estado == "solo_consulta"
    cuentas.aprobar_dispositivo(pendiente("A"), None, "Uno")
    segunda = pendiente("ZZ8")
    with pytest.raises(CommandError, match="Tu licencia no está vigente. Reactívala para conectar más computadoras."):
        call_command("aprobar_dispositivo", "ZZ8")
    segunda.refresh_from_db()
    assert segunda.estado == Dispositivo.PENDIENTE and cuentas.equipos_en_uso() == 1


def test_reaprobar_una_ya_aprobada_nunca_se_rechaza(central):
    aprobados(2)
    ya = Dispositivo.objects.filter(estado=Dispositivo.APROBADO).first()
    cuentas.aprobar_dispositivo(ya, None, "Sin licencia")
    con_tope(central, ["equipos:1"])
    cuentas.aprobar_dispositivo(ya, None, "Con tope pasado")
    assert Dispositivo.objects.get(pk=ya.pk).nombre == "Con tope pasado"


def test_la_pantalla_equipos_explica_por_que_no_sin_licencia_vigente(central):
    roles = configurar("escuela")
    propio = cliente(nuevo_usuario("jefa", roles["Supervisión"]))
    assert "Activa tu licencia para conectar más computadoras." in propio.get(reverse("dispositivos")).content.decode()


def test_en_estado_libre_no_hay_tope(db, monkeypatch):
    monkeypatch.setattr(licencias, "_llaves", lambda: ())
    assert licencias.situacion().estado == "libre"
    assert licencias.equipos_permitidos() is None


def test_las_versiones_viejas_siguen_aceptando_la_licencia_con_tope(central):
    assert "equipos" not in licencia.CAMPOS["licencia"]
    con_tope(central, [licencia.modulo_de_equipos(3)])
    assert licencias.equipos_permitidos() == 3


def test_una_licencia_alterada_se_rechaza_y_el_tope_sigue(central):
    con_tope(central, ["equipos:2"])
    valida = central.licencia(emitida=central.ahora + timedelta(minutes=1))
    carga = json.loads(base64.b64decode(valida["carga"]))
    carga["modulos"] = ["equipos:99"]
    alterada = {"carga": base64.b64encode(licencia.serializar(carga)).decode(), "firma": valida["firma"]}
    with pytest.raises(licencia.LicenciaInvalida):
        licencias.instalar(alterada)
    assert licencias.equipos_permitidos() == 2


def test_el_comando_de_consola_respeta_el_tope(central):
    con_tope(central, ["equipos:1"])
    aprobados(1)
    nuevo = pendiente("ZZ9")
    with pytest.raises(CommandError, match="Tu licencia permite 1 computadora"):
        call_command("aprobar_dispositivo", "ZZ9")
    nuevo.refresh_from_db()
    assert nuevo.estado == Dispositivo.PENDIENTE


def test_la_pantalla_licencia_muestra_las_computadoras_solo_con_tope(central):
    roles = configurar("escuela")
    jefa = nuevo_usuario("dueña", roles["Dirección"])
    propio = cliente(jefa)
    assert "Computadoras permitidas" not in propio.get(reverse("licencias:estado")).content.decode()
    con_tope(central, ["equipos:4"])
    assert "Computadoras permitidas: 4" in propio.get(reverse("licencias:estado")).content.decode()


@pytest.mark.django_db(transaction=True)
def test_dos_aprobaciones_a_la_vez_dejan_pasar_una(central):
    con_tope(central, ["equipos:1"])
    candidatos = [pendiente("C1"), pendiente("C2")]
    resultados = []
    barrera = threading.Barrier(2)

    def aprobar(dispositivo):
        try:
            barrera.wait()
            cuentas.aprobar_dispositivo(Dispositivo.objects.get(pk=dispositivo.pk), None, "Caja")
            resultados.append("ok")
        except cuentas.CupoDeEquipos:
            resultados.append("cupo")
        except Exception as error:
            resultados.append(repr(error))
        finally:
            connection.close()

    hilos = [threading.Thread(target=aprobar, args=(d,)) for d in candidatos]
    for hilo in hilos:
        hilo.start()
    for hilo in hilos:
        hilo.join()
    assert sorted(resultados) == ["cupo", "ok"], resultados
    assert cuentas.equipos_en_uso() == 1


def _asistente_hasta_el_codigo(central, ya_aprobadas):
    con_tope(central, ["equipos:1"])
    aprobados(ya_aprobadas)
    c = Client()
    c.post(reverse("asistente:inicio"), paso_inicio(settings.TOKEN_ASISTENTE))
    c.post(reverse("asistente:usuario"), {"usuario": "jefa", "nombre": "Jefa", "contrasena1": CONTRASENA, "contrasena2": CONTRASENA})
    return c.post(reverse("asistente:codigo"), {"codigo": totp.codigo(secreto_del_asistente(), totp.paso_actual())}, follow=True)


def test_el_asistente_con_tope_uno_aprueba_la_primera(central):
    respuesta = _asistente_hasta_el_codigo(central, 0)
    assert "Instalación lista." in respuesta.content.decode()
    assert Dispositivo.objects.filter(estado=Dispositivo.APROBADO).count() == 1


def test_el_asistente_con_el_tope_lleno_avisa_y_no_termina(central):
    respuesta = _asistente_hasta_el_codigo(central, 1)
    assert respuesta.status_code == 200 and UNA in respuesta.content.decode()
    assert not Negocio.objects.get().configurado
    assert Dispositivo.objects.filter(estado=Dispositivo.APROBADO).count() == 1
