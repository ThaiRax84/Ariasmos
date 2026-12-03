from importlib import import_module

import pytest
from django.apps import apps as aplicaciones
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from caja import servicios as caja
from caja.models import Caja
from cobros import libro
from cobros.models import Pago
from configuracion.models import Parametro
from cuentas.models import PermisoRol
from solicitudes.models import Solicitud
from facturas import formularios, servicios
from facturas.models import DatoEscolar, PerfilFiscal, SolicitudFactura
from titulares.models import CampoContacto, Familia, Titular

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


@pytest.mark.parametrize("direccion", ["http://programa.example/", "javascript:alert(1)", "file:///C:/", "https://usuario:clave@programa.example/", "https:///solo-ruta", "https://programa.example/a b", "https://programa.example:0/", "https://programa.example:65536/", "https://programa.example:99999/"])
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


def con_datos(c, recibo, nivel, **cambios):
    Parametro.objects.filter(clave="facturas_colegiaturas").update(valor="1")
    url = reverse("facturas:del_recibo", args=[recibo.pk])
    assert c.post(url, {"accion": "guardar_datos", **datos_fiscales(nivel, **cambios)}).status_code == 302
    return url


def pago_de(personas, titular, importe=5000, quien="op"):
    return libro.registrar_pago(titular, importe, Pago.EFECTIVO, personas[quien], turno=caja.turno_abierto(personas[quien])).recibo


def test_abrir_programa_depende_de_la_direccion_guardada(escena):
    personas, titular, recibo, nivel = escena
    url = con_datos(cliente(personas["op"]), recibo, nivel)
    sin = cliente(personas["op"]).get(url).content.decode()
    assert "Abrir programa de facturas" not in sin and "Todavía no está anotada" in sin
    assert "Anotar la dirección" in cliente(personas["dir"]).get(url).content.decode()
    Parametro.objects.update_or_create(clave="facturas_programa", defaults={"valor": PROGRAMA})
    con = cliente(personas["op"]).get(url).content.decode()
    assert "Abrir programa de facturas" in con and reverse("facturas:abrir") in con


def test_importes_ajenos_solo_con_el_acceso_que_pide_el_recibo(escena):
    personas, titular, recibo, nivel = escena
    url = con_datos(cliente(personas["op"]), recibo, nivel)
    ajeno = cliente(personas["op2"])
    assert ajeno.get(url).status_code == 403 and ajeno.post(url, {"accion": "pedir"}).status_code == 403
    caja.abrir_turno(personas["op2"], Caja.objects.get_or_create(nombre="Caja 2")[0], 0)
    propia = pago_de(personas, titular, 7700, "op2")
    assert ajeno.get(reverse("facturas:del_recibo", args=[propia.pk])).status_code == 200
    SolicitudFactura.objects.get_or_create(recibo=propia, defaults={"perfil": PerfilFiscal.objects.get(), "pedida_por": personas["op2"]})
    lista = ajeno.get(reverse("facturas:pendientes")).content.decode()
    assert str(propia) in lista and str(recibo) not in lista and "1,234.56" not in lista
    assert str(recibo) in cliente(personas["sup"]).get(reverse("facturas:pendientes")).content.decode()
    assert cliente(personas["sup"]).get(url).status_code == 200


def test_la_migracion_da_facturas_solo_a_quien_administra_la_configuracion(roles):
    PermisoRol.objects.filter(permiso__in=("hacer_facturas", "administrar_facturas")).delete()
    import_module("cuentas.migrations.0014_permisos_de_facturas").otorgar(aplicaciones, None)
    for permiso in ("hacer_facturas", "administrar_facturas"):
        con = set(PermisoRol.objects.filter(permiso=permiso).values_list("rol__nombre", flat=True))
        assert con == set(PermisoRol.objects.filter(permiso="administrar_configuracion").values_list("rol__nombre", flat=True))
    assert "Operación" not in con


def test_tras_cambiar_de_familia_se_muestra_y_se_marca_con_el_perfil_vigente(escena):
    personas, titular, recibo, nivel = escena
    c = cliente(personas["op"])
    url = con_datos(c, recibo, nivel)
    familia = Familia.objects.create(nombre="Los Nuevos")
    PerfilFiscal.objects.create(familia=familia, rfc="XAXX010101000", nombre="Familia Nueva", codigo_postal="50000", regimen="601", uso="G03", actualizado_por=personas["op"])
    Titular.objects.filter(pk=titular.pk).update(familia=familia)
    pantalla = c.get(url).content.decode()
    assert "XAXX010101000" in pantalla and RFC not in pantalla and "Los Nuevos" in pantalla
    assert c.post(url, {"accion": "marcar", "folio_fiscal": FOLIO, "sin_datos_escolares": "si"}).status_code == 302
    solicitud = SolicitudFactura.objects.get()
    assert solicitud.perfil.familia_id == familia.pk and solicitud.datos["rfc"] == "XAXX010101000"


def test_entrar_a_una_familia_sin_perfil_ofrece_usar_los_datos_propios(escena):
    personas, titular, recibo, nivel = escena
    c = cliente(personas["op"])
    url = con_datos(c, recibo, nivel)
    familia = Familia.objects.create(nombre="Los Nuevos")
    Titular.objects.filter(pk=titular.pk).update(familia=familia)
    assert "Usar los datos que ya tenía" in c.get(url).content.decode() and not PerfilFiscal.objects.filter(familia=familia).exists()
    assert c.post(url, {"accion": "usar_propios"}).status_code == 302
    assert PerfilFiscal.objects.get(familia=familia).rfc == RFC and PerfilFiscal.objects.filter(titular=titular).exists()


def test_la_lista_de_pendientes_no_hace_consultas_por_fila(escena):
    personas, titular, recibo, nivel = escena
    c = cliente(personas["dir"])
    con_datos(cliente(personas["op"]), recibo, nivel)
    perfil = PerfilFiscal.objects.get()

    def consultas(n):
        for _ in range(n - SolicitudFactura.objects.count()):
            servicios.pedir(pago_de(personas, titular), perfil, personas["op"])
        with CaptureQueriesContext(connection) as capturadas:
            assert c.get(reverse("facturas:pendientes")).status_code == 200
        return len(capturadas)

    pocas = consultas(4)
    muchas = consultas(24)
    assert muchas - pocas <= 2


def test_un_marcar_que_falla_no_deja_solicitud(escena):
    personas, titular, recibo, nivel = escena
    c, url = facturada(recibo, nivel, personas)
    otro = pago_de(personas, titular)
    respuesta = c.post(reverse("facturas:del_recibo", args=[otro.pk]), {"accion": "marcar", "folio_fiscal": FOLIO, "sin_datos_escolares": "si"})
    assert respuesta.status_code == 200 and not SolicitudFactura.objects.filter(recibo=otro).exists()


def test_alta_pendiente_de_aprobacion_no_guarda_datos_fiscales(personas):
    nivel = servicios.niveles().get(nombre="Primaria")
    c = cliente(personas["op"])
    obligatorios = {campo.clave: "5512345678" if campo.tipo == "telefono" else "a@example.mx" for campo in CampoContacto.objects.filter(obligatorio=True)}
    datos = {"nombre": "Uno", "apellidos": "Prueba", "contacto_nombre": "Resp", "constancia_consentimiento": "on", **obligatorios, "requiere_factura": "si", "rfc": RFC, "nombre_fiscal": "Laura", "codigo_postal": "50000", "regimen": "605", "uso": "D10", "curp": CURP, "nivel": nivel.pk}
    respuesta = c.post(reverse("titulares:nuevo"), datos, follow=True)
    assert "Sus datos de factura se piden al cobrar, con el botón Factura." in respuesta.content.decode()
    assert Solicitud.objects.filter(estado=Solicitud.PENDIENTE).exists() and not PerfilFiscal.objects.exists() and not DatoEscolar.objects.exists()
    assert RFC not in str(list(Solicitud.objects.values_list("datos", flat=True)))


@pytest.mark.parametrize("medio", [Pago.SALDO_INICIAL, Pago.DEVOLUCION])
def test_no_se_factura_un_saldo_inicial_ni_una_devolucion(escena, medio):
    personas, titular, recibo, nivel = escena
    c = cliente(personas["op"])
    con_datos(c, recibo, nivel)
    recibo = libro.registrar_pago(titular, 5000, medio, personas["op"], serie="X").recibo
    url = reverse("facturas:del_recibo", args=[recibo.pk])
    for accion in ({"accion": "pedir"}, {"accion": "marcar", "folio_fiscal": FOLIO, "sin_datos_escolares": "si"}):
        c.post(url, accion)
    assert not SolicitudFactura.objects.filter(recibo=recibo).exists()
    assert "no se puede facturar" in c.get(url).content.decode()


def test_con_facturas_apagadas_no_se_carga_el_script_ni_nada_de_facturas(escena):
    personas, titular, recibo, nivel = escena
    c = cliente(personas["dir"])
    paginas = (reverse("titulares:nuevo"), reverse("cobros:recibo", args=[recibo.pk]), reverse("titulares:detalle", args=[titular.pk]))
    assert "js/facturas.js" in c.get(paginas[0]).content.decode()
    Parametro.objects.update_or_create(clave="facturas_activas", defaults={"valor": "0"})
    for pagina in paginas:
        cuerpo = c.get(pagina).content.decode()
        assert "facturas.js" not in cuerpo and "/facturas/" not in cuerpo and "Requiere factura" not in cuerpo


def _perfil_de(personas, titular, **cambios):
    return PerfilFiscal.objects.create(titular=titular, rfc=RFC, nombre="Propio", codigo_postal="50000", regimen="605", uso="D10", actualizado_por=personas["op"], **cambios)


def test_la_lista_muestra_el_perfil_vigente_tras_cambiar_de_familia(escena):
    personas, titular, recibo, nivel = escena
    con_datos(cliente(personas["op"]), recibo, nivel)
    servicios.pedir(recibo, PerfilFiscal.objects.get(), personas["op"])
    familia = Familia.objects.create(nombre="Los Nuevos")
    PerfilFiscal.objects.create(familia=familia, rfc="XAXX010101000", nombre="Razon Nueva", codigo_postal="50000", regimen="601", uso="G03", actualizado_por=personas["op"])
    Titular.objects.filter(pk=titular.pk).update(familia=familia)
    pantalla = cliente(personas["dir"]).get(reverse("facturas:pendientes")).content.decode()
    assert "Razon Nueva" in pantalla and "Los Nuevos" in pantalla and "Laura Montiel" not in pantalla


@pytest.mark.parametrize("colegiaturas", ["0", "1"])
def test_la_lista_con_titulares_distintos_no_suma_consultas_por_fila(escena, colegiaturas):
    personas, _, _, nivel = escena
    Parametro.objects.filter(clave="facturas_colegiaturas").update(valor=colegiaturas)
    c = cliente(personas["dir"])

    def consultas(n):
        while SolicitudFactura.objects.count() < n:
            otro = titular_activo(personas["op"], personas["sup"], f"Otro{SolicitudFactura.objects.count()}")
            if SolicitudFactura.objects.count() % 2:
                DatoEscolar.objects.create(titular=otro, curp=CURP, nivel=nivel)
            servicios.pedir(pago_de(personas, otro), _perfil_de(personas, otro), personas["op"])
        with CaptureQueriesContext(connection) as capturadas:
            assert c.get(reverse("facturas:pendientes")).status_code == 200
        return len(capturadas)

    pocas = consultas(4)
    muchas = consultas(24)
    assert muchas - pocas <= 3


def test_usar_propios_no_copia_nada_si_el_recibo_no_se_puede_facturar(escena):
    personas, titular, recibo, nivel = escena
    c = cliente(personas["op"])
    con_datos(c, recibo, nivel)
    familia = Familia.objects.create(nombre="Los Nuevos")
    Titular.objects.filter(pk=titular.pk).update(familia=familia)
    for medio in (Pago.SALDO_INICIAL, Pago.DEVOLUCION):
        otro = libro.registrar_pago(titular, 5000, medio, personas["op"], serie="X").recibo
        url = reverse("facturas:del_recibo", args=[otro.pk])
        assert "no se puede facturar" in c.post(url, {"accion": "usar_propios"}, follow=True).content.decode()
        assert not PerfilFiscal.objects.filter(familia=familia).exists() and not SolicitudFactura.objects.filter(recibo=otro).exists()
    cancelado = pago_de(personas, titular)
    libro.revertir_pago(cancelado.pago, "prueba", personas["op"], turno=caja.turno_abierto(personas["op"]))
    url = reverse("facturas:del_recibo", args=[cancelado.pk])
    assert "se canceló" in c.post(url, {"accion": "usar_propios"}, follow=True).content.decode()
    assert not PerfilFiscal.objects.filter(familia=familia).exists()
