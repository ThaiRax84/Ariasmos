import json
from datetime import timedelta

import pytest
from django.conf import settings
from django.test import Client
from django.urls import reverse

from auditoria.models import Evento
from configuracion.models import AvanceAsistente
from licencias import servicios

from .conftest import cliente as cliente_web
from .conftest import configurar, nuevo_usuario
from .test_asistente import paso_inicio
from .test_licencias import central  # noqa: F401

CODIGO = "ABCDE-FGHJK-LMNPQ-RSTUV"
PASOS_BLOQUEADOS = ("asistente:marca", "asistente:personalizar", "asistente:grupos", "asistente:conceptos", "asistente:usuario", "asistente:codigo")


class Activador:
    def __init__(self, central, monkeypatch):
        self.central, self.recibidos, self.resultado = central, [], "activada"
        monkeypatch.setattr(servicios, "activar", self)

    def __call__(self, codigo):
        self.recibidos.append(codigo)
        if self.resultado == "activada":
            servicios.instalar(self.central.licencia())
        return self.resultado


@pytest.fixture
def activador(central, monkeypatch):
    return Activador(central, monkeypatch)


def ficha_y_codigo(codigo=CODIGO, token=None):
    return {"token": token or settings.TOKEN_ASISTENTE, "codigo": codigo}


def test_con_licencias_encendidas_nada_se_abre_hasta_activar_y_el_codigo_no_queda_en_ningun_lado(activador):
    c = Client()
    assert c.get(reverse("asistente:inicio")).url == reverse("asistente:licencia")
    for ruta in PASOS_BLOQUEADOS:
        assert c.get(reverse(ruta)).url == reverse("asistente:licencia")
        assert c.post(reverse(ruta), {"omitir": "1"}).url == reverse("asistente:licencia")
    assert c.post(reverse("asistente:inicio"), paso_inicio(settings.TOKEN_ASISTENTE)).url == reverse("asistente:licencia")
    assert "Para empezar" in c.get(reverse("asistente:licencia")).content.decode()
    mala = c.post(reverse("asistente:licencia"), ficha_y_codigo(token="equivocado"))
    assert mala.status_code == 200 and not activador.recibidos
    activador.resultado = "sin_conexion"
    pagina = c.post(reverse("asistente:licencia"), ficha_y_codigo()).content.decode()
    assert "No hay internet o no se pudo llegar al servidor de licencias" in pagina and CODIGO not in pagina
    activador.resultado = "activada"
    assert c.post(reverse("asistente:licencia"), {"codigo": CODIGO}).url == reverse("asistente:licencia")
    assert activador.recibidos == [CODIGO, CODIGO]
    assert "Licencia activada" in c.get(reverse("asistente:licencia")).content.decode()
    pagina_inicio = c.get(reverse("asistente:inicio")).content.decode()
    assert 'name="token"' not in pagina_inicio
    assert c.post(reverse("asistente:inicio"), {k: v for k, v in paso_inicio("") .items() if k != "token"}).url == reverse("asistente:marca")
    guardado = json.dumps([e.datos for e in Evento.objects.all()], default=str) + str(dict(c.session)) + str(AvanceAsistente.objects.values())
    assert CODIGO not in guardado


def test_con_licencias_apagadas_el_asistente_no_cambia(db):
    c = Client()
    assert c.get(reverse("asistente:licencia")).url == reverse("asistente:inicio")
    pagina = c.get(reverse("asistente:inicio")).content.decode()
    assert 'name="token"' in pagina and "Licencia" not in pagina
    assert c.post(reverse("asistente:inicio"), paso_inicio(settings.TOKEN_ASISTENTE)).url == reverse("asistente:marca")
    assert "Tu negocio, paso 2 de 2" in c.get(reverse("asistente:marca")).content.decode()


def test_pantalla_de_licencia_pide_permiso_y_reingreso_y_pasa_el_candado_en_solo_consulta(central, activador):
    roles = configurar("escuela")
    jefa, operadora = nuevo_usuario("jefa", roles["Dirección"]), nuevo_usuario("caja", roles["Operación"])
    assert Client().post(reverse("licencias:estado"), {"codigo": CODIGO}).status_code == 302
    assert cliente_web(operadora).post(reverse("licencias:estado"), {"codigo": CODIGO}).status_code == 403
    sin_reingreso = cliente_web(jefa, reingreso=False)
    assert sin_reingreso.get(reverse("licencias:estado")).status_code == 200
    assert reverse("confirmar") in sin_reingreso.post(reverse("licencias:estado"), {"codigo": CODIGO}).url
    assert not activador.recibidos
    web = cliente_web(jefa)
    assert web.post(reverse("licencias:estado"), {"codigo": CODIGO}).url == reverse("licencias:estado")
    assert activador.recibidos == [CODIGO]
    servicios.instalar(central.licencia(dias=1, gracia=0, emitida=central.ahora + timedelta(minutes=1)))
    central.ahora += timedelta(days=3)
    activador.resultado = "rechazada"
    assert web.post(reverse("licencias:estado"), {"codigo": CODIGO}).status_code == 200
    assert activador.recibidos == [CODIGO, CODIGO]
    assert web.post(reverse("usuario_nuevo"), {}).status_code == 403
