import json
from datetime import timedelta
import re

import pytest
from django.conf import settings
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client
from django.urls import reverse
from django.utils import timezone

from banco.models import CuentaBancaria
from cobros.models import ConceptoCobro
from cuentas.qr import agrupar
from configuracion.models import AvanceAsistente, Negocio, parametro, vocabulario
from cortes import calendario
from cuentas import secretos, servicios
from cuentas.models import Dispositivo, Usuario
from nucleo import totp

from .conftest import CONTRASENA

CLABE_PRUEBA = "002010077777777771"


def paso_inicio(token, plantilla="escuela", archivo=None):
    datos = {"token": token, "nombre": "Mi negocio", "plantilla": plantilla, "zona_horaria": "America/Mexico_City"}
    if archivo is not None:
        datos["archivo"] = archivo
    return datos


def secreto_del_asistente():
    return secretos.leer_del_asistente(AvanceAsistente.objects.get().secreto_cifrado)


def terminar(c, usuario="jefa"):
    respuesta = c.post(reverse("asistente:usuario"), {"usuario": usuario, "nombre": "Jefa", "contrasena1": CONTRASENA, "contrasena2": CONTRASENA})
    assert respuesta.url == reverse("asistente:codigo")
    secreto = secreto_del_asistente()
    assert agrupar(secreto) in c.get(reverse("asistente:codigo")).content.decode()
    return c.post(reverse("asistente:codigo"), {"codigo": totp.codigo(secreto, totp.paso_actual())})


@pytest.mark.django_db
def test_asistente_completo_deja_instalacion_usable():
    c = Client()
    assert c.get(reverse("titulares:lista")).url == reverse("asistente:inicio")
    pagina = c.get(reverse("asistente:inicio")).content.decode()
    for campo in ("longitud_matricula", "sede", "ranuras", "instrucciones_pago"):
        assert f'name="{campo}"' not in pagina
    assert "Importar un archivo de plantilla" in pagina
    respuesta = c.post(reverse("asistente:inicio"), paso_inicio("token-equivocado"))
    assert respuesta.status_code == 200 and not Negocio.objects.exists()
    assert c.get(reverse("asistente:conceptos")).url == reverse("asistente:inicio")
    assert c.post(reverse("asistente:inicio"), paso_inicio(settings.TOKEN_ASISTENTE)).url == reverse("asistente:marca")
    negocio = Negocio.objects.get()
    assert (negocio.longitud_matricula, negocio.sede, negocio.ranuras) == (7, 0, 10)
    assert "Tu negocio, paso 2 de 12" in c.get(reverse("asistente:marca")).content.decode()
    assert c.post(reverse("asistente:marca"), {"omitir": "1"}).url == reverse("asistente:personalizar")
    assert "Usar tal cual" in c.get(reverse("asistente:personalizar")).content.decode()
    assert c.post(reverse("asistente:grupos"), {"por_grupo": "no"}).url == reverse("asistente:conceptos")
    colegiatura = ConceptoCobro.objects.get(tipo="recurrente")
    datos = {f"importe_{c_.pk}": "100" for c_ in ConceptoCobro.objects.all()}
    datos.update({f"importe_{colegiatura.pk}": "1500.50", f"dia_{colegiatura.pk}": 10, f"recargo_tipo_{colegiatura.pk}": "porcentaje", f"recargo_porcentaje_{colegiatura.pk}": "10", f"recargo_gracia_{colegiatura.pk}": 3})
    assert c.post(reverse("asistente:conceptos"), datos).url == reverse("asistente:credito")
    assert "Cómo cobras, paso 6 de 12" in c.get(reverse("asistente:credito")).content.decode()
    assert c.post(reverse("asistente:credito"), {"omitir": "1"}).url == reverse("asistente:pago")
    assert "Cómo cobras, paso 7 de 12" in c.get(reverse("asistente:pago")).content.decode()
    colegiatura.refresh_from_db()
    assert colegiatura.importe_centavos == 150050 and colegiatura.dia_vencimiento == 10 and colegiatura.regla_recargo.valor == 1000
    respuesta = c.post(reverse("asistente:pago"), {"clabe": "002 010 07777777777 1", "beneficiario": "Mi negocio SA", "medios": [], "referencia_en": "ambos", "contacto_dudas": "55 1234 5678"})
    assert respuesta.url == reverse("asistente:caja")
    pagina_caja = c.get(reverse("asistente:caja")).content.decode()
    assert "Cómo cobras, paso 8 de 12" in pagina_caja and 'name="corte_0" value="18:00"' in pagina_caja and 'name="corte_6"' in pagina_caja and 'name="corte_6" value=' not in pagina_caja
    caja = {f"corte_{dia}": "18:00" for dia in range(6)}
    caja.update({"corte_5": "14:00", "periodo_retiros": "semana", "tope_retiro_individual": "500", "tope_retiros_periodo": "2,000", "maximo_retiros_periodo": "5", "maximo_efectivo_caja": "0", "dias_retiro_sin_revisar": "3", "control_denominaciones": "on"})
    assert c.post(reverse("asistente:caja"), caja).url == reverse("asistente:reglas")
    assert c.post(reverse("asistente:reglas"), {"omitir": "1"}).url == reverse("asistente:cortes")
    assert calendario.actual() == {"0": "18:00", "1": "18:00", "2": "18:00", "3": "18:00", "4": "18:00", "5": "14:00"}
    assert (parametro("tope_retiro_individual"), parametro("tope_retiros_periodo"), parametro("maximo_retiros_periodo"), parametro("control_denominaciones"), parametro("periodo_retiros")) == (50000, 200000, 5, 1, "semana")
    assert "Seguridad y arranque, paso 10 de 12" in c.get(reverse("asistente:cortes")).content.decode()
    assert "Clave de recuperación" in c.get(reverse("asistente:cortes")).content.decode()
    assert c.post(reverse("asistente:cortes"), {"omitir": "1"}).url == reverse("asistente:usuario")
    cuenta = CuentaBancaria.objects.get()
    assert cuenta.principal and cuenta.clabe == CLABE_PRUEBA and cuenta.banco.clave == "002"
    assert terminar(c).url == reverse("primeros_pasos")
    negocio.refresh_from_db()
    assert negocio.configurado
    jefa = Usuario.objects.get(usuario="jefa")
    assert jefa.totp_confirmado and jefa.tiene_permiso("administrar_usuarios")
    assert Dispositivo.objects.get(estado=Dispositivo.APROBADO).aprobado_por == jefa
    assert vocabulario()["titular"] == "Alumno"
    assert "Faltan los datos de pago" not in c.get(reverse("inicio")).content.decode()
    assert c.get(reverse("asistente:inicio")).status_code == 404
    otro = Client()
    assert otro.get(reverse("entrar")).url == reverse("dispositivo_pendiente")


@pytest.mark.django_db
def test_pago_omitido_avisa_en_inicio():
    c = Client()
    c.post(reverse("asistente:inicio"), paso_inicio(settings.TOKEN_ASISTENTE, "generico"))
    assert c.get(reverse("asistente:pago")).status_code == 200
    assert terminar(c).url == reverse("primeros_pasos")
    assert not CuentaBancaria.objects.exists()
    assert "Faltan los datos de pago" in c.get(reverse("inicio")).content.decode()


@pytest.mark.django_db
def test_personalizar_vocabulario_y_conceptos():
    c = Client()
    c.post(reverse("asistente:inicio"), paso_inicio(settings.TOKEN_ASISTENTE, "generico"))
    quitar = ConceptoCobro.objects.get(nombre="Otro cargo")
    datos = {"titular": "Socio", "titulares": "Socios", "matricula": "Número de socio", "agrupacion": "Grupo", "agrupaciones": "Grupos", "familia": "Cuenta", "familias": "Cuentas", f"quitar_{quitar.pk}": "on", "nuevo_nombre": "Cuota anual", "nuevo_tipo": "recurrente", "nuevo_periodicidad": "anual", "nuevo_aplica_a": "todos", "nuevo_recargo": "on", "seguir": "continuar"}
    assert c.post(reverse("asistente:personalizar"), datos).url == reverse("asistente:grupos")
    assert vocabulario()["titular"] == "Socio"
    assert not ConceptoCobro.objects.filter(nombre="Otro cargo").exists()
    nuevo = ConceptoCobro.objects.get(nombre="Cuota anual")
    assert nuevo.periodicidad == "anual"
    c.post(reverse("asistente:grupos"), {"por_grupo": "no"})
    assert f'name="recargo_importe_{nuevo.pk}"' in c.get(reverse("asistente:conceptos")).content.decode()


@pytest.mark.django_db
def test_importar_plantilla_de_punta_a_punta():
    with open(settings.PLANTILLAS_NEGOCIO / "generico.json", encoding="utf-8") as archivo:
        datos = json.load(archivo)
    datos["nombre"] = "Gimnasio de ejemplo"
    datos["vocabulario"] = dict(datos["vocabulario"], titular="Miembro", titulares="Miembros")
    datos["conceptos"] = [{"nombre": "Membresía", "tipo": "recurrente", "periodicidad": "mensual", "aplica_a": "todos", "recargo": {"tipo": "porcentaje", "dias_gracia": 5, "se_repite": False}}]
    archivo = SimpleUploadedFile("mia.json", json.dumps(datos).encode("utf-8"), content_type="application/json")
    c = Client()
    respuesta = c.post(reverse("asistente:inicio"), paso_inicio(settings.TOKEN_ASISTENTE, "importar", archivo))
    assert respuesta.url == reverse("asistente:revisar")
    assert not ConceptoCobro.objects.filter(nombre="Membresía").exists()
    resumen = c.get(reverse("asistente:revisar")).content.decode()
    assert "Gimnasio de ejemplo" in resumen and "Quién hace cada cosa" in resumen
    assert c.post(reverse("asistente:revisar"), {}).url == reverse("asistente:marca")
    assert Negocio.objects.get().plantilla == "importada"
    assert vocabulario()["titular"] == "Miembro"
    membresia = ConceptoCobro.objects.get(nombre="Membresía")
    c.post(reverse("asistente:grupos"), {"por_grupo": "no"})
    pagina = c.get(reverse("asistente:conceptos")).content.decode()
    assert f'name="recargo_importe_{membresia.pk}"' in pagina
    assert terminar(c).url == reverse("primeros_pasos")
    assert Negocio.objects.get().configurado


@pytest.mark.django_db
def test_enter_en_cada_formulario_del_asistente_hace_la_accion_principal():
    c = Client()
    c.post(reverse("asistente:inicio"), paso_inicio(settings.TOKEN_ASISTENTE))
    colegiatura = ConceptoCobro.objects.get(tipo="recurrente")
    pago = {"clabe": "002 010 07777777777 1", "beneficiario": "Mi negocio SA", "medios": [], "referencia_en": "ambos", "contacto_dudas": "55 1234 5678"}
    caja = {f"corte_{dia}": "18:00" for dia in range(6)}
    caja.update({"periodo_retiros": "semana", "tope_retiro_individual": "500", "tope_retiros_periodo": "2,000", "maximo_retiros_periodo": "5", "maximo_efectivo_caja": "0", "dias_retiro_sin_revisar": "3", "control_denominaciones": "on"})
    avance = [("marca", {"omitir": "1"}), ("grupos", {"por_grupo": "no"}), ("conceptos", {f"importe_{c_.pk}": "100" for c_ in ConceptoCobro.objects.all()} | {f"dia_{colegiatura.pk}": 10}), ("credito", {"omitir": "1"}), ("pago", pago), ("caja", caja), ("reglas", {"omitir": "1"}), ("cortes", {"omitir": "1"})]
    for nombre, datos in avance:
        pagina = c.get(reverse(f"asistente:{nombre}")).content.decode()
        for formulario in re.findall(r"<form.*?</form>", pagina, re.S):
            primero = re.search(r"<button[^>]*type=\"submit\"[^>]*>", formulario)
            assert primero is None or 'name="' not in primero.group(0), nombre
        assert c.post(reverse(f"asistente:{nombre}"), datos).status_code == 302, nombre
    c.post(reverse("asistente:usuario"), {"usuario": "jefa", "nombre": "Jefa", "contrasena1": CONTRASENA, "contrasena2": CONTRASENA})
    pagina = c.get(reverse("asistente:codigo")).content.decode()
    assert re.search(r"<form.*?envio-por-omision.*?name=\"atras\"", pagina, re.S)


@pytest.mark.django_db
def test_otra_plantilla_en_inicio_se_aplica_y_la_misma_no_pisa_lo_personalizado():
    c = Client()
    c.post(reverse("asistente:inicio"), paso_inicio(settings.TOKEN_ASISTENTE, "generico"))
    c.post(reverse("asistente:personalizar"), {"titular": "Socio", "titulares": "Socios", "matricula": "Número de socio", "agrupacion": "Grupo", "agrupaciones": "Grupos", "familia": "Cuenta", "familias": "Cuentas"})
    c.post(reverse("asistente:grupos"), {"por_grupo": "no"})
    c.cookies.pop(settings.SESSION_COOKIE_NAME, None)
    assert c.get(reverse("asistente:conceptos")).status_code == 200
    c.cookies.clear()
    assert c.get(reverse("asistente:conceptos")).url == reverse("asistente:inicio")
    assert c.post(reverse("asistente:inicio"), paso_inicio(settings.TOKEN_ASISTENTE, "generico")).url == reverse("asistente:conceptos")
    assert vocabulario()["titular"] == "Socio"
    assert c.post(reverse("asistente:inicio"), paso_inicio(settings.TOKEN_ASISTENTE, "escuela")).url == reverse("asistente:marca")
    assert vocabulario()["titular"] == "Alumno" and AvanceAsistente.objects.get().paso == "marca"


@pytest.mark.django_db
def test_sin_sesion_el_secreto_sigue_igual_cifrado_y_al_terminar_no_queda_avance():
    c = Client()
    c.post(reverse("asistente:inicio"), paso_inicio(settings.TOKEN_ASISTENTE, "generico"))
    c.post(reverse("asistente:usuario"), {"usuario": "jefa", "nombre": "Jefa", "contrasena1": CONTRASENA, "contrasena2": CONTRASENA})
    secreto = secreto_del_asistente()
    assert secreto not in AvanceAsistente.objects.get().secreto_cifrado and secreto not in str(AvanceAsistente.objects.values())
    c.cookies.pop(settings.SESSION_COOKIE_NAME, None)
    assert agrupar(secreto) in c.get(reverse("asistente:codigo")).content.decode()
    assert c.post(reverse("asistente:codigo"), {"codigo": totp.codigo(secreto, totp.paso_actual())}).url == reverse("primeros_pasos")
    assert not AvanceAsistente.objects.exists() and c.get(reverse("asistente:inicio")).status_code == 404


@pytest.mark.django_db
def test_depurar_pendientes_conserva_el_equipo_que_instala():
    c = Client()
    c.post(reverse("asistente:inicio"), paso_inicio(settings.TOKEN_ASISTENTE, "generico"))
    otro = Dispositivo.objects.create(hash_credencial="x" * 64, codigo="ABC123")
    Dispositivo.objects.update(creado=timezone.now() - timedelta(days=3))
    assert servicios.depurar_pendientes() == 1
    assert not Dispositivo.objects.filter(pk=otro.pk).exists() and AvanceAsistente.objects.get().dispositivo_id is not None


def subir_importada(c, contenido):
    archivo = SimpleUploadedFile("mia.json", contenido, content_type="application/json")
    return c.post(reverse("asistente:inicio"), paso_inicio(settings.TOKEN_ASISTENTE, "importar", archivo))


@pytest.mark.django_db
def test_importada_se_reanuda_con_el_mismo_archivo_y_otra_plantilla_retira_al_usuario_sin_autenticador():
    with open(settings.PLANTILLAS_NEGOCIO / "generico.json", encoding="utf-8") as archivo:
        datos = json.load(archivo)
    contenido = json.dumps(dict(datos, nombre="Gimnasio")).encode("utf-8")
    c = Client()
    subir_importada(c, contenido)
    c.post(reverse("asistente:revisar"), {})
    c.post(reverse("asistente:usuario"), {"usuario": "jefa", "nombre": "Jefa", "contrasena1": CONTRASENA, "contrasena2": CONTRASENA})
    secreto = secreto_del_asistente()
    c.get(reverse("asistente:codigo"))
    c.cookies.pop(settings.SESSION_COOKIE_NAME, None)
    assert c.get(reverse("asistente:inicio")).url == reverse("asistente:codigo")
    assert subir_importada(c, contenido).url == reverse("asistente:codigo")
    assert secreto_del_asistente() == secreto
    assert c.post(reverse("asistente:inicio"), paso_inicio(settings.TOKEN_ASISTENTE, "escuela")).url == reverse("asistente:marca")
    assert not Usuario.objects.filter(usuario="jefa").exists() and AvanceAsistente.objects.get().secreto_cifrado == ""
    assert c.get(reverse("asistente:inicio")).url == reverse("asistente:marca")
