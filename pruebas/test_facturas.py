import pytest
from django.urls import reverse

from caja import servicios as caja
from caja.models import Caja
from cobros import libro
from cobros.models import Pago
from configuracion.models import Parametro
from cuentas.models import PermisoRol
from facturas import formularios, servicios
from facturas.models import DatoEscolar, PerfilFiscal, SolicitudFactura
from titulares.models import CampoContacto, Titular

from .conftest import cliente
from .libro_ayudas import preparar_conceptos, titular_activo

RFC = "EKU9003173C9"
CURP = "HEGG560427MVZRRL04"
FOLIO = "5f2a9c1e-0000-0000-0000-000000000000"
PROGRAMA = "https://programa.example/inicio"


@pytest.fixture
def escena(personas):
    preparar_conceptos()
    operador = personas["op"]
    titular = titular_activo(operador, personas["sup"], "Ana")
    turno = caja.abrir_turno(operador, Caja.objects.get_or_create(nombre="Caja 1")[0], 0)
    pago = libro.registrar_pago(titular, 123456, Pago.EFECTIVO, operador, turno=turno)
    nivel = servicios.niveles().get(nombre="Primaria")
    return personas, titular, pago.recibo, nivel


def datos_fiscales(nivel, **cambios):
    return {"rfc": RFC, "nombre": "<b>Laura Montiel</b>", "codigo_postal": "50000", "regimen": "605", "uso": "D10", "correo": "laura@example.mx", "curp": CURP, "nivel": nivel.pk, **cambios}


def facturada(recibo, nivel, personas):
    Parametro.objects.filter(clave="facturas_colegiaturas").update(valor="1")
    c = cliente(personas["op"])
    url = reverse("facturas:del_recibo", args=[recibo.pk])
    assert c.post(url, {"accion": "guardar_datos", **datos_fiscales(nivel)}).status_code == 302
    cliente(personas["dir"]).post(reverse("facturas:configurar"), {"facturas_programa": PROGRAMA, "facturas_colegiaturas": "on", f"rvoe_{nivel.pk}": "15ppr0000x"})
    assert c.post(url, {"accion": "marcar", "folio_fiscal": FOLIO}).status_code == 302
    return c, url


def test_recibo_guardar_datos_pedir_marcar_y_deshacer(escena):
    personas, titular, recibo, nivel = escena
    c, url = facturada(recibo, nivel, personas)
    solicitud = SolicitudFactura.objects.get()
    assert solicitud.estado == "facturada" and solicitud.folio_fiscal == FOLIO.upper() and solicitud.datos["rvoe"] == "15PPR0000X"
    PerfilFiscal.objects.update(rfc="XAXX010101000")
    solicitud.refresh_from_db()
    assert solicitud.datos["rfc"] == RFC
    assert c.post(url, {"accion": "pedir"}).status_code == 302 and SolicitudFactura.objects.count() == 1
    assert "&lt;b&gt;Laura Montiel&lt;/b&gt;" in c.get(url).content.decode()
    c.post(url, {"accion": "deshacer"})
    solicitud.refresh_from_db()
    assert solicitud.estado == "pendiente" and solicitud.folio_fiscal == "" and solicitud.datos == {}


def test_marcar_exige_folio_unico_datos_completos_y_recibo_vigente(escena):
    personas, titular, recibo, nivel = escena
    c, url = facturada(recibo, nivel, personas)
    otro = libro.registrar_pago(titular, 5000, Pago.EFECTIVO, personas["op"], turno=caja.turno_abierto(personas["op"])).recibo
    otra = reverse("facturas:del_recibo", args=[otro.pk])
    assert c.post(otra, {"accion": "pedir"}).status_code == 302
    for folio in ("", "no-es-un-folio", FOLIO):
        c.post(otra, {"accion": "marcar", "folio_fiscal": folio, "sin_datos_escolares": "si"})
        assert SolicitudFactura.objects.get(recibo=otro).estado == "pendiente"
    tercero = libro.registrar_pago(titular, 3000, Pago.EFECTIVO, personas["op"], turno=caja.turno_abierto(personas["op"])).recibo
    libro.revertir_pago(tercero.pago, "prueba", personas["op"], turno=caja.turno_abierto(personas["op"]))
    c.post(reverse("facturas:del_recibo", args=[tercero.pk]), {"accion": "marcar", "folio_fiscal": "6F2A9C1E-0000-0000-0000-000000000002"})
    assert not SolicitudFactura.objects.filter(recibo=tercero, estado="facturada").exists()
    c.post(otra, {"accion": "marcar", "folio_fiscal": "6F2A9C1E-0000-0000-0000-000000000001"})
    assert SolicitudFactura.objects.get(recibo=otro).estado == "facturada"
    c.post(reverse("facturas:del_recibo", args=[otro.pk]), {"accion": "marcar", "folio_fiscal": FOLIO})
    assert SolicitudFactura.objects.filter(folio_fiscal=FOLIO.upper()).count() == 1


def test_alta_con_no_sin_si_y_con_familia_que_ya_tiene_perfil(personas):
    nivel = servicios.niveles().get(nombre="Primaria")
    c = cliente(personas["dir"])
    obligatorios = {campo.clave: "5512345678" if campo.tipo == "telefono" else "a@example.mx" for campo in CampoContacto.objects.filter(obligatorio=True)}

    def alta(nombre, **extra):
        base = {"nombre": nombre, "apellidos": "Prueba", "contacto_nombre": "Resp", "constancia_consentimiento": "on", **obligatorios}
        return c.post(reverse("titulares:nuevo"), {**base, "nombre_fiscal": "Laura", "codigo_postal": "50000", "regimen": "605", "uso": "D10", "curp": CURP, "nivel": nivel.pk, "rfc": RFC, **extra})

    assert alta("Uno", requiere_factura="no").status_code == 302 and not PerfilFiscal.objects.exists() and not DatoEscolar.objects.exists()
    assert alta("Dos", requiere_factura="si", rfc="XXX").status_code == 200 and not Titular.objects.filter(nombre="Dos").exists()
    assert "Revisa el RFC" in alta("Dos", requiere_factura="si", rfc="EKU9003173C8").content.decode()
    assert alta("Tres", requiere_factura="si", familia_nueva="Familia Tres").status_code == 302
    perfil = PerfilFiscal.objects.get()
    assert perfil.familia.nombre == "Familia Tres" and DatoEscolar.objects.get().nivel == nivel
    assert alta("Cuatro", requiere_factura="si", familia=perfil.familia_id, rfc="").status_code == 302
    assert PerfilFiscal.objects.count() == 1 and Titular.objects.get(nombre="Cuatro").familia_id == perfil.familia_id


def test_sin_permiso_todo_es_403_y_no_hay_datos_fiscales_en_pantalla(escena):
    personas, titular, recibo, nivel = escena
    facturada(recibo, nivel, personas)
    PermisoRol.objects.filter(permiso__in=("hacer_facturas", "ver_ingresos")).filter(rol=personas["op"].rol).delete()
    personas["op"].olvidar_permisos()
    c = cliente(personas["op"])
    for nombre, args in (("pendientes", []), ("sin_factura", []), ("del_recibo", [recibo.pk]), ("perfil_titular", [titular.pk]), ("abrir", [])):
        assert c.get(reverse(f"facturas:{nombre}", args=args)).status_code == 403
    assert RFC not in c.get(reverse("cobros:recibo", args=[recibo.pk])).content.decode()
    pagina = cliente(personas["sup"]).get(reverse("facturas:pendientes")).content.decode()
    assert "Sin factura en" in pagina
    assert cliente(personas["sup"]).get(reverse("facturas:configurar")).status_code == 403


def test_lista_sin_factura_neutraliza_y_no_trae_datos_personales(escena):
    personas, titular, recibo, nivel = escena
    facturada(recibo, nivel, personas)
    c = cliente(personas["dir"])
    Parametro.objects.update_or_create(clave="serie_recibos_banco", defaults={"valor": "B"})
    libro.registrar_pago(titular, 7700, Pago.EFECTIVO, personas["op"], turno=caja.turno_abierto(personas["op"]))
    mes = recibo.pago.fecha.strftime("%Y-%m")
    respuesta = c.get(reverse("facturas:sin_factura") + f"?mes={mes}")
    cuerpo = respuesta.content.decode("utf-8-sig")
    assert respuesta.status_code == 200 and "77.00" in cuerpo and "1234.56" not in cuerpo
    assert RFC not in cuerpo and "Laura" not in cuerpo and "Ana" not in cuerpo
    assert c.get(reverse("facturas:sin_factura") + "?mes=2026-13").status_code == 400


@pytest.mark.parametrize("direccion", ["http://programa.example/", "javascript:alert(1)", "file:///C:/", "https://usuario:clave@programa.example/", "https:///solo-ruta", "https://programa.example/a b"])
def test_programa_de_facturas_solo_https_y_abrir_no_acepta_otro_destino(escena, direccion):
    personas, titular, recibo, nivel = escena
    c = cliente(personas["dir"])
    assert c.get(reverse("facturas:abrir")).status_code == 404
    c.post(reverse("facturas:configurar"), {"facturas_programa": direccion})
    assert c.get(reverse("facturas:abrir")).status_code == 404
    c.post(reverse("facturas:configurar"), {"facturas_programa": PROGRAMA})
    asignado = c.get(reverse("facturas:abrir") + "?siguiente=https://otro.example/")
    assert asignado.status_code == 302 and asignado["Location"] == PROGRAMA


def test_identificadores_dudosos_avisan_y_solo_guardan_si_se_revisaron():
    campos = {"rfc": " eku-9003173c8 ", "nombre": " Laura ", "codigo_postal": "50000", "regimen": "601", "uso": "G03", "correo": "", "revisado": False}
    limpios, errores = formularios.revisar(campos, False)
    assert errores == {"rfc": formularios.AVISO_RFC}
    limpios, errores = formularios.revisar({**campos, "revisado": True}, False)
    assert not errores and limpios["rfc"] == "EKU9003173C8" and limpios["nombre"] == "Laura"
    assert "uso" in formularios.revisar({**campos, "regimen": "616"}, False)[1]


def test_con_facturas_apagadas_las_rutas_dan_404_y_no_se_ve_nada(escena):
    personas, titular, recibo, nivel = escena
    Parametro.objects.update_or_create(clave="facturas_activas", defaults={"valor": "0"})
    c = cliente(personas["dir"])
    assert c.get(reverse("facturas:pendientes")).status_code == 404 and c.get(reverse("facturas:del_recibo", args=[recibo.pk])).status_code == 404
    assert "/facturas/" not in c.get(reverse("cobros:recibo", args=[recibo.pk])).content.decode()
    assert "¿Requiere factura?" not in c.get(reverse("titulares:nuevo")).content.decode()
    assert "Facturas" not in c.get(reverse("inicio")).content.decode()
