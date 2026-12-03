"""Ataques B1 a B10 del contrato de la fase 20 (facturas «preparar y llevar»).

Todo lo del producto nuevo (app `facturas`, rutas `facturas:*`) se importa o se resuelve dentro de las pruebas,
para que la recolección no se rompa antes de que exista. Ninguna prueba sale a Internet.
"""
import csv
import io
import json
import re

import pytest
from cobros import libro
from configuracion.models import Parametro
from django.db import IntegrityError, transaction
from django.urls import reverse
from django.utils import timezone
from titulares.models import Familia, Titular

from pruebas.libro_ayudas import familia_con_dos, titular_activo
from pruebas.test_flujos import datos_alta

from .conftest import (
    AVISO_RFC,
    CODIGO_POSTAL,
    CURP_BIEN,
    CURP_DIGITO_MAL,
    CURP_FORMA_MAL,
    FOLIO_A,
    FOLIO_B,
    NOMBRE_FISCAL,
    PROGRAMA,
    RFC_DIGITO_MAL,
    RFC_EMPRESA,
    RFC_FORMA_MAL,
    RFC_PERSONA,
    accion,
    con_colegiatura,
    dato_escolar,
    entrar,
    fijar,
    fiscales,
    formularios,
    guardar_datos,
    nivel,
    perfil,
    recibo_de,
    rellenar,
    ruta,
    solicitud,
)

pytestmark = pytest.mark.django_db


def texto(respuesta):
    return respuesta.content.decode("utf-8-sig", errors="replace")


def rutas_de_facturas(familia, titular, recibo):
    return [
        ruta("pendientes"),
        ruta("sin_factura", mes=timezone.localdate().strftime("%Y-%m")),
        ruta("del_recibo", recibo.pk),
        ruta("perfil_familia", familia.pk),
        ruta("perfil_titular", titular.pk),
        ruta("abrir"),
        ruta("configurar"),
    ]


def programa_guardado():
    return Parametro.objects.filter(clave="facturas_programa").values_list("valor", flat=True).first()


# ---- B1 ---------------------------------------------------------------------------------------------

def test_b1_sin_hacer_facturas_todo_403_y_ninguna_pantalla_muestra_datos_fiscales(gente):
    from facturas.models import PerfilFiscal, SolicitudFactura

    familia, ana, beto = familia_con_dos(gente["op"], gente["sup"])
    perfil(gente["dir"], familia=familia)
    dato_escolar(ana)
    recibo = recibo_de(ana, gente["dir"])
    secretos = (RFC_EMPRESA, NOMBRE_FISCAL, CODIGO_POSTAL, CURP_BIEN)

    # Control: con el permiso, la pantalla del recibo sí trae los datos (si no, esta prueba no probaría nada).
    con_permiso = texto(entrar(gente["fact"]).get(ruta("del_recibo", recibo.pk)))
    assert RFC_EMPRESA in con_permiso

    c = entrar(gente["sin"])
    for url in rutas_de_facturas(familia, ana, recibo):
        assert c.get(url).status_code == 403, url
    for que in ("pedir", "guardar_datos", "marcar", "deshacer"):
        assert c.post(ruta("del_recibo", recibo.pk), {"accion": que, "rfc": RFC_PERSONA, "folio_fiscal": FOLIO_A}).status_code == 403
    assert c.post(ruta("perfil_familia", familia.pk), fiscales(RFC_PERSONA)).status_code == 403
    assert c.post(ruta("configurar"), {"facturas_programa": "https://otro.ejemplo.mx/"}).status_code == 403
    assert not SolicitudFactura.objects.exists()
    assert PerfilFiscal.objects.get(familia=familia).rfc == RFC_EMPRESA
    assert programa_guardado() == PROGRAMA

    pantallas = [
        reverse("titulares:nuevo"),
        reverse("titulares:nuevo") + f"?familia={familia.pk}",
        reverse("titulares:detalle", args=[ana.pk]),
        reverse("titulares:detalle", args=[beto.pk]),
        reverse("titulares:familia", args=[familia.pk]),
        reverse("cobros:recibo", args=[recibo.pk]),
    ]
    for url in pantallas:
        respuesta = c.get(url)
        assert respuesta.status_code == 200, url
        html = texto(respuesta)
        for secreto in secretos:
            assert secreto not in html, (url, secreto)


def test_b1_configurar_no_guarda_sin_administrar_facturas_ni_sin_reingreso(gente):
    nuevo = "https://otro-programa.ejemplo.mx/"
    # Sin administrar_facturas (pero con hacer_facturas): 403 y nada cambia.
    sin_admin = entrar(gente["sin_admin"])
    assert sin_admin.get(ruta("configurar")).status_code == 403
    assert sin_admin.post(ruta("configurar"), {"facturas_programa": nuevo, "facturas_colegiaturas": "1"}).status_code == 403
    assert programa_guardado() == PROGRAMA

    # Con el permiso pero sin reingreso vigente: no guarda.
    pagina = texto(entrar(gente["fact"]).get(ruta("configurar")))
    datos = rellenar(pagina, {"facturas_programa": nuevo}, con="facturas_programa")
    sin_reingreso = entrar(gente["fact"], reingreso=False)
    sin_reingreso.post(ruta("configurar"), datos)
    assert programa_guardado() == PROGRAMA

    # Control: con permiso y reingreso sí guarda.
    con_reingreso = entrar(gente["fact"])
    con_reingreso.post(ruta("configurar"), rellenar(texto(con_reingreso.get(ruta("configurar"))), {"facturas_programa": nuevo}, con="facturas_programa"))
    assert programa_guardado() == nuevo


# ---- B2 ---------------------------------------------------------------------------------------------

def test_b2_sin_ver_ingresos_no_hay_csv_ni_total_del_mes(gente):
    ana = titular_activo(gente["op"], gente["sup"], "Ana")
    importe = 736491
    recibo_de(ana, gente["dir"], importe)
    rastros = ("7,364.91", "7364.91", str(importe))
    mes = timezone.localdate().strftime("%Y-%m")

    c = entrar(gente["sin_ingresos"])
    assert c.get(ruta("sin_factura", mes=mes)).status_code == 403
    pagina = c.get(ruta("pendientes"))
    assert pagina.status_code == 200
    html = texto(pagina)
    assert "Sin factura en" not in html
    assert reverse("facturas:sin_factura") not in html
    assert not any(r in html for r in rastros)

    # Control: con ver_ingresos la tarjeta y la descarga sí están.
    completo = entrar(gente["fact"])
    html = texto(completo.get(ruta("pendientes")))
    assert "Sin factura en" in html and reverse("facturas:sin_factura") in html
    assert completo.get(ruta("sin_factura", mes=mes)).status_code == 200


# ---- B3 ---------------------------------------------------------------------------------------------

def test_b3_el_perfil_es_de_la_familia_y_sirve_al_hermano(gente):
    from facturas import perfiles
    from facturas.models import PerfilFiscal

    familia, ana, beto = familia_con_dos(gente["op"], gente["sup"])
    recibo_ana, recibo_beto = recibo_de(ana, gente["dir"]), recibo_de(beto, gente["dir"])
    c = entrar(gente["fact"])

    guardar_datos(c, recibo_ana)
    capturado = PerfilFiscal.objects.get()
    assert capturado.familia_id == familia.pk and capturado.titular_id is None
    assert perfiles.de(ana) == capturado and perfiles.de(beto) == capturado
    assert RFC_EMPRESA in texto(c.get(ruta("del_recibo", recibo_beto.pk)))
    # Al hermano ya no se le vuelve a pedir: pedir su factura usa el mismo perfil.
    accion(c, recibo_beto, "pedir")
    assert solicitud(recibo_beto).perfil_id == capturado.pk
    assert PerfilFiscal.objects.count() == 1


def test_b3_sin_familia_nadie_ve_ni_cambia_el_perfil_de_otro_y_hay_exactamente_un_duenio(gente):
    from facturas import perfiles
    from facturas.models import PerfilFiscal

    carla = titular_activo(gente["op"], gente["sup"], "Carla")
    dario = titular_activo(gente["op"], gente["sup"], "Dario")
    de_carla = perfil(gente["dir"], titular=carla, rfc=RFC_PERSONA, regimen="612", nombre="Persona Ficticia Uno")
    recibo_dario = recibo_de(dario, gente["dir"])
    c = entrar(gente["fact"])

    assert perfiles.de(dario) is None
    for url in (ruta("del_recibo", recibo_dario.pk), ruta("perfil_titular", dario.pk)):
        html = texto(c.get(url))
        assert RFC_PERSONA not in html and "Persona Ficticia Uno" not in html, url

    # Intento de escribir en el perfil de Carla desde el recibo y la ficha fiscal de Darío.
    ajenos = {"perfil": de_carla.pk, "titular": carla.pk, "familia": "", "id": de_carla.pk, "pk": de_carla.pk}
    guardar_datos(c, recibo_dario, **ajenos)
    pagina = texto(c.get(ruta("perfil_titular", dario.pk)))
    c.post(ruta("perfil_titular", dario.pk), {**rellenar(pagina, fiscales(RFC_EMPRESA, nombre="Otro Nombre Ficticio")), **ajenos})
    de_carla.refresh_from_db()
    assert (de_carla.rfc, de_carla.nombre, de_carla.titular_id) == (RFC_PERSONA, "Persona Ficticia Uno", carla.pk)
    assert PerfilFiscal.objects.filter(titular=carla).count() == 1

    # Exactamente un dueño: ni familia y titular a la vez, ni ninguno.
    familia = Familia.objects.create(nombre="Familia Ficticia")
    eva = titular_activo(gente["op"], gente["sup"], "Eva")
    with pytest.raises(IntegrityError), transaction.atomic():
        perfil(gente["dir"], familia=familia, titular=eva)
    with pytest.raises(IntegrityError), transaction.atomic():
        perfil(gente["dir"])


# ---- B4 ---------------------------------------------------------------------------------------------

def _campo_nombre_fiscal(pagina):
    """En el alta, «nombre» es el del titular: el nombre fiscal lleva otro nombre de campo (si no aparece, se supone `nombre_fiscal`)."""
    nombres = set().union(*(f["nombres"] for f in formularios(pagina))) if formularios(pagina) else set()
    candidatos = sorted(n for n in nombres if re.search(r"fiscal.*nombre|nombre.*fiscal|razon_social", n))
    return candidatos[0] if candidatos else "nombre_fiscal"


def _alta(c, nombre, requiere, rfc=RFC_EMPRESA, familia_nueva=None):
    pagina = texto(c.get(reverse("titulares:nuevo")))
    valores = {"requiere_factura": requiere, **fiscales(rfc), "curp": CURP_BIEN, "nivel": str(nivel().pk)}
    nombre_fiscal = valores.pop("nombre")
    datos = rellenar(pagina, valores, con="rfc")
    datos.update(datos_alta(nombre))
    datos[_campo_nombre_fiscal(pagina)] = nombre_fiscal
    if familia_nueva:
        datos["familia_nueva"] = familia_nueva
    return c.post(reverse("titulares:nuevo"), datos)


def test_b4_alta_con_no_no_guarda_nada_fiscal_y_con_si_es_todo_o_nada(gente):
    from facturas.models import DatoEscolar, PerfilFiscal

    fijar("facturas_colegiaturas", 1)
    c = entrar(gente["fact"])

    # «No» con todos los campos llenos: titular sí, nada fiscal.
    respuesta = _alta(c, "Ernesto", "no", familia_nueva="Familia Norte")
    assert respuesta.status_code == 302, texto(respuesta)[:1500]
    assert Titular.objects.filter(nombre="Ernesto").exists()
    assert not PerfilFiscal.objects.exists() and not DatoEscolar.objects.exists()

    # «Sí» con RFC de forma inválida: no queda nada a medias (ni titular, ni familia nueva, ni perfil).
    familias = Familia.objects.count()
    for malo in RFC_FORMA_MAL:
        respuesta = _alta(c, "Fabiola", "si", rfc=malo, familia_nueva="Familia Sur")
        assert respuesta.status_code == 200
        assert not Titular.objects.filter(nombre="Fabiola").exists()
        assert Familia.objects.count() == familias
        assert not PerfilFiscal.objects.exists() and not DatoEscolar.objects.exists()

    # Control: «Sí» con datos correctos guarda el perfil de la familia nueva y el dato escolar.
    respuesta = _alta(c, "Gerardo", "si", familia_nueva="Familia Este")
    assert respuesta.status_code == 302, texto(respuesta)[:1500]
    gerardo = Titular.objects.get(nombre="Gerardo")
    guardado = PerfilFiscal.objects.get()
    assert guardado.familia_id == gerardo.familia_id and guardado.rfc == RFC_EMPRESA
    assert DatoEscolar.objects.get().titular_id == gerardo.pk


# ---- B5 ---------------------------------------------------------------------------------------------

def test_b5_rfc_forma_invalida_rechaza_digito_avisa_y_se_guarda_normalizado(gente):
    from facturas.models import PerfilFiscal

    hugo = titular_activo(gente["op"], gente["sup"], "Hugo")
    recibo = recibo_de(hugo, gente["dir"])
    c = entrar(gente["fact"])

    for malo in RFC_FORMA_MAL:
        guardar_datos(c, recibo, rfc=malo, revisado="si")
        assert not PerfilFiscal.objects.exists(), malo

    respuesta = guardar_datos(c, recibo, rfc=RFC_DIGITO_MAL)
    assert AVISO_RFC in texto(respuesta)
    assert not PerfilFiscal.objects.exists()
    guardar_datos(c, recibo, rfc=RFC_DIGITO_MAL, revisado="si")
    assert PerfilFiscal.objects.get(titular=hugo).rfc == RFC_DIGITO_MAL

    ines = titular_activo(gente["op"], gente["sup"], "Ines")
    recibo_ines = recibo_de(ines, gente["dir"])
    guardar_datos(c, recibo_ines, rfc="  xiqb-891116 qe4 ", regimen="612")
    assert PerfilFiscal.objects.get(titular=ines).rfc == RFC_PERSONA


def test_b5_curp_forma_invalida_rechaza_digito_avisa_y_se_guarda_normalizada(gente):
    from facturas.models import DatoEscolar

    fijar("facturas_colegiaturas", 1)
    c = entrar(gente["fact"])
    nivel_pk = str(nivel().pk)

    juan, recibo = con_colegiatura(gente, "Juan")
    guardar_datos(c, recibo, curp=CURP_FORMA_MAL, nivel=nivel_pk, revisado="si")
    assert not DatoEscolar.objects.filter(titular=juan).exists()
    guardar_datos(c, recibo, curp=CURP_DIGITO_MAL, nivel=nivel_pk)
    assert not DatoEscolar.objects.filter(titular=juan).exists()
    guardar_datos(c, recibo, curp=CURP_DIGITO_MAL, nivel=nivel_pk, revisado="si")
    assert DatoEscolar.objects.get(titular=juan).curp == CURP_DIGITO_MAL

    karla, recibo_karla = con_colegiatura(gente, "Karla")
    guardar_datos(c, recibo_karla, curp="  " + CURP_BIEN.lower() + " ", nivel=nivel_pk)
    assert DatoEscolar.objects.get(titular=karla).curp == CURP_BIEN


# ---- B6 ---------------------------------------------------------------------------------------------

def test_b6_pedir_idempotente_marcar_exige_folio_unico_y_deshacer(gente):
    from facturas.models import SolicitudFactura

    familia, ana, beto = familia_con_dos(gente["op"], gente["sup"])
    perfil(gente["dir"], familia=familia)
    uno, dos = recibo_de(ana, gente["dir"]), recibo_de(beto, gente["dir"])
    c = entrar(gente["fact"])

    accion(c, uno, "pedir")
    accion(c, uno, "pedir")
    assert SolicitudFactura.objects.filter(recibo=uno).count() == 1
    assert solicitud(uno).estado == "pendiente"

    for malo in ("", "no-es-un-folio", FOLIO_A.replace("-", ""), FOLIO_A + "0", "g" + FOLIO_A[1:]):
        accion(c, uno, "marcar", folio_fiscal=malo)
        assert solicitud(uno).estado == "pendiente", malo
        assert solicitud(uno).folio_fiscal == ""

    accion(c, uno, "marcar", folio_fiscal=FOLIO_A)
    hecha = solicitud(uno)
    assert hecha.estado == "facturada" and hecha.folio_fiscal == FOLIO_A.upper()

    # El mismo folio (aunque cambie de mayúsculas) en otro recibo se rechaza.
    accion(c, dos, "pedir")
    accion(c, dos, "marcar", folio_fiscal=FOLIO_A.upper())
    assert (solicitud(dos).estado, solicitud(dos).folio_fiscal) == ("pendiente", "")

    accion(c, uno, "deshacer")
    deshecha = solicitud(uno)
    assert (deshecha.estado, deshecha.folio_fiscal) == ("pendiente", "")


def test_b6_faltan_datos_o_recibo_revertido_no_se_marca_ni_se_pide(gente):
    from facturas.models import SolicitudFactura

    # Con colegiaturas, sin CURP ni nivel del alumno: faltan datos, no se marca.
    fijar("facturas_colegiaturas", 1)
    lalo, recibo = con_colegiatura(gente, "Lalo")
    perfil(gente["dir"], titular=lalo)
    c = entrar(gente["fact"])
    accion(c, recibo, "pedir")
    accion(c, recibo, "marcar", folio_fiscal=FOLIO_A)
    assert solicitud(recibo) is None or (solicitud(recibo).estado, solicitud(recibo).folio_fiscal) == ("pendiente", "")

    # Recibo revertido antes de pedir: no se crea solicitud.
    fijar("facturas_colegiaturas", 0)
    mara = titular_activo(gente["op"], gente["sup"], "Mara")
    perfil(gente["dir"], titular=mara, rfc=RFC_PERSONA, regimen="612")
    revertido = recibo_de(mara, gente["dir"])
    libro.revertir_pago(revertido.pago, "Prueba de reversión", gente["dir"])
    accion(c, revertido, "pedir")
    assert not SolicitudFactura.objects.filter(recibo=revertido).exists()

    # Pedido y luego revertido: no se puede marcar.
    nora = titular_activo(gente["op"], gente["sup"], "Nora")
    perfil(gente["dir"], titular=nora)
    tarde = recibo_de(nora, gente["dir"])
    accion(c, tarde, "pedir")
    assert solicitud(tarde) is not None
    libro.revertir_pago(tarde.pago, "Prueba de reversión", gente["dir"])
    accion(c, tarde, "marcar", folio_fiscal=FOLIO_B)
    assert (solicitud(tarde).estado, solicitud(tarde).folio_fiscal) == ("pendiente", "")


# ---- B7 ---------------------------------------------------------------------------------------------

def test_b7_la_copia_de_datos_no_cambia_al_editar_el_perfil(gente):
    oscar = titular_activo(gente["op"], gente["sup"], "Oscar")
    guardado = perfil(gente["dir"], titular=oscar)
    recibo = recibo_de(oscar, gente["dir"])
    c = entrar(gente["fact"])
    accion(c, recibo, "pedir")
    accion(c, recibo, "marcar", folio_fiscal=FOLIO_A)
    hecha = solicitud(recibo)
    assert hecha.estado == "facturada"
    antes = json.dumps(hecha.datos, ensure_ascii=False)
    assert RFC_EMPRESA in antes and NOMBRE_FISCAL in antes

    pagina = texto(c.get(ruta("perfil_titular", oscar.pk)))
    c.post(ruta("perfil_titular", oscar.pk), rellenar(pagina, fiscales(RFC_PERSONA, nombre="Nombre Nuevo Ficticio", regimen="612")))
    guardado.refresh_from_db()
    assert guardado.rfc == RFC_PERSONA  # el perfil sí cambió

    hecha.refresh_from_db()
    despues = json.dumps(hecha.datos, ensure_ascii=False)
    assert despues == antes
    assert RFC_PERSONA not in despues and "Nombre Nuevo Ficticio" not in despues


# ---- B8 ---------------------------------------------------------------------------------------------

def test_b8_html_en_nombre_fiscal_o_correo_sale_escapado(gente):
    pepe = titular_activo(gente["op"], gente["sup"], "Pepe")
    perfil(gente["dir"], titular=pepe, nombre='<script>alert("nf")</script> Ficticia', correo='"><img src=x onerror=alert(2)>@ejemplo.mx')
    recibo = recibo_de(pepe, gente["dir"])
    c = entrar(gente["fact"])
    accion(c, recibo, "pedir")
    for url in (ruta("del_recibo", recibo.pk), ruta("pendientes")):
        html = texto(c.get(url))
        assert '<script>alert("nf")' not in html, url
        assert "<img src=x" not in html, url
    assert "&lt;script&gt;" in texto(c.get(ruta("del_recibo", recibo.pk)))


def test_b8_csv_neutraliza_formulas_y_no_trae_datos_personales(gente):
    zoraida = titular_activo(gente["op"], gente["sup"], "Zoraida")
    perfil(gente["dir"], titular=zoraida)
    dato_escolar(zoraida)
    series = ("=SUMA(1)", "+A2", "-A3", "@A4")
    for serie in series:
        recibo_de(zoraida, gente["dir"], 120000, serie=serie)
    respuesta = entrar(gente["fact"]).get(ruta("sin_factura", mes=timezone.localdate().strftime("%Y-%m")))
    assert respuesta.status_code == 200
    contenido = texto(respuesta)
    encabezado = contenido.splitlines()[0]
    separador = ";" if encabezado.count(";") > encabezado.count(",") else ","
    celdas = [celda for fila in csv.reader(io.StringIO(contenido), delimiter=separador) for celda in fila]
    for serie in series:
        assert any(serie[1:] in celda for celda in celdas), serie  # el recibo sí viene
    for celda in celdas:
        assert not celda.startswith(("=", "+", "-", "@")), celda
    for personal in ("Zoraida", RFC_EMPRESA, NOMBRE_FISCAL, CODIGO_POSTAL, CURP_BIEN):
        assert personal not in contenido, personal


# ---- B9 ---------------------------------------------------------------------------------------------

def test_b9_configurar_solo_acepta_https_con_host_y_sin_credenciales(gente):
    c = entrar(gente["fact"])
    pagina = texto(c.get(ruta("configurar")))
    malos = (
        "http://facturas.ejemplo.mx/",
        "javascript:alert(1)",
        "JavaScript://facturas.ejemplo.mx/%0aalert(1)",
        "file:///etc/passwd",
        "https://usuario:clave@facturas.ejemplo.mx/",
        "https://usuario@facturas.ejemplo.mx/",
        "https://",
        "https:///solo-ruta",
    )
    for malo in malos:
        c.post(ruta("configurar"), rellenar(pagina, {"facturas_programa": malo}, con="facturas_programa"))
        assert programa_guardado() == PROGRAMA, malo
    bueno = "https://otro-programa.ejemplo.mx/inicio"
    c.post(ruta("configurar"), rellenar(pagina, {"facturas_programa": bueno}, con="facturas_programa"))
    assert programa_guardado() == bueno


def test_b9_abrir_solo_redirige_a_la_direccion_guardada(gente):
    c = entrar(gente["fact"])
    for consulta in ("", "?siguiente=https://malo.ejemplo.net/", "?next=https://malo.ejemplo.net/", "?url=https://malo.ejemplo.net/", "?destino=https://malo.ejemplo.net/"):
        respuesta = c.get(ruta("abrir") + consulta)
        assert respuesta.status_code == 302, consulta
        assert respuesta["Location"] == PROGRAMA, consulta
    fijar("facturas_programa", "")
    assert c.get(ruta("abrir")).status_code == 404


# ---- B10 --------------------------------------------------------------------------------------------

PROHIBIDAS = (
    "banxico", "comisión", "comision", "costo", "cuesta", "timbr",
    "facturama", "facturapi", "gigstack", "facturotas", "ecofactura", "finkok", "sw sapien", "smarterweb",
)


def test_b10_apagado_no_hay_nada_y_ninguna_pantalla_habla_de_costos_ni_proveedores(gente):
    familia, ana, beto = familia_con_dos(gente["op"], gente["sup"])
    recibo = recibo_de(ana, gente["dir"])
    recibo_beto = recibo_de(beto, gente["dir"])
    perfil(gente["dir"], familia=familia)
    dato_escolar(beto)
    quique = titular_activo(gente["op"], gente["sup"], "Quique")
    c = entrar(gente["fact"])

    # Encendido: ninguna pantalla de facturas trae palabras prohibidas (formulario vacío y datos completos).
    fijar("facturas_colegiaturas", 1)
    accion(c, recibo, "pedir")
    pantallas = [
        ruta("pendientes"),
        ruta("configurar"),
        ruta("perfil_familia", familia.pk),
        ruta("perfil_titular", quique.pk),
        ruta("del_recibo", recibo.pk),  # pedida, faltan CURP y nivel: formulario
        ruta("del_recibo", recibo_beto.pk),  # datos completos: copiar, abrir y folio
        ruta("del_recibo", recibo_de(quique, gente["dir"]).pk),  # sin perfil: formulario vacío
    ]
    for url in pantallas:
        respuesta = c.get(url)
        assert respuesta.status_code == 200, url
        html = texto(respuesta).lower()
        for palabra in PROHIBIDAS:
            assert palabra not in html, (url, palabra)

    # Apagado: todas las rutas 404 y ni el alta ni el recibo mencionan facturas.
    fijar("facturas_activas", 0)
    for url in rutas_de_facturas(familia, ana, recibo):
        assert c.get(url).status_code == 404, url
    assert c.post(ruta("del_recibo", recibo_beto.pk), {"accion": "pedir"}).status_code == 404
    for url in (reverse("titulares:nuevo"), reverse("cobros:recibo", args=[recibo.pk]), reverse("titulares:detalle", args=[ana.pk])):
        html = texto(c.get(url)).lower()
        assert "factura" not in html, url
        assert RFC_EMPRESA.lower() not in html, url
