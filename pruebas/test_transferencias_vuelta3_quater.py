import time
from collections import deque
from datetime import date

import pytest
from django.db import OperationalError, connection
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone

from auditoria.models import Evento
from banco import conciliacion, grupos
from banco.models import Importacion, MovimientoBancario, ReglaPagador
from cobros import libro
from cobros.models import Pago
from configuracion.models import Parametro
from transferencias import agenda, servicios

from .banco_ayudas import cuenta_principal
from .conftest import cliente
from titulares.models import Familia, Titular

from .libro_ayudas import titular_activo
from .test_transferencias import abono, datos, escuela  # noqa: F401
from .test_transferencias_vuelta3 import PAGADOR, comprobante, csv, de, fila, pagos, pdf, unico

IMPORTE = 100000


def vigentes(**filtro):
    return Pago.objects.filter(medio=Pago.BANCO, reversion__isnull=True, **filtro).count()


def aviso_a_mano(personas, movimiento, titular):
    libro.revertir_pago(movimiento.pago, "Error", personas["sup"])
    conciliacion.confirmar(movimiento, titular, personas["sup"])


def test_v16_el_comprobante_corregido_a_mano_y_la_fila_con_la_matricula_equivocada_dejan_un_solo_pago(escuela):
    personas, ana, *_ = escuela
    beto = titular_activo(personas["op"], personas["sup"], "Beto")
    c = comprobante(escuela, "MBAN0100261201301", de(beto))
    assert c.estado == "aplicado" and c.titular == beto
    aviso_a_mano(personas, c.movimiento, ana)
    c.movimiento.refresh_from_db()
    assert c.movimiento.pago.titular == ana and c.movimiento.sugerencia == beto.matricula
    fila_del_csv = unico(csv(personas["sup"], fila(c.movimiento.fecha, de(beto))))
    assert fila_del_csv.estado == MovimientoBancario.POR_IDENTIFICAR and fila_del_csv.parecido_a == c.movimiento and fila_del_csv.mismo_que_id is None
    assert vigentes() == 1 and vigentes(titular=beto) == 0


@pytest.mark.parametrize("comprobante_primero", [True, False])
def test_v17_dos_transferencias_iguales_de_una_familia_no_se_ligan_en_silencio_y_son_dos_pagos(escuela, comprobante_primero):
    personas, ana, *_ = escuela
    dia = timezone.localdate()
    if comprobante_primero:
        c = comprobante(escuela, "MBAN0100261201302", de(ana))
        archivo = unico(csv(personas["sup"], fila(dia, de(ana))))
        asi_queda, detenido = c.movimiento, archivo
        assert c.estado == "aplicado"
    else:
        archivo = unico(csv(personas["sup"], fila(dia, de(ana))))
        c = comprobante(escuela, "MBAN0100261201302", de(ana))
        asi_queda, detenido = archivo, c.movimiento
        assert c.estado == "por_revisar" and "Puede ser la misma transferencia" in c.motivo
    detenido.refresh_from_db()
    assert detenido.estado == MovimientoBancario.POR_IDENTIFICAR and detenido.parecido_a == asi_queda and vigentes() == 1
    assert not MovimientoBancario.objects.filter(estado=MovimientoBancario.MISMO).exists()
    conciliacion.confirmar(detenido, ana, personas["sup"], es_otro_pago=True)
    assert vigentes(titular=ana) == 2


def familias_y_pagadores(personas, cantidad):
    Parametro.objects.update_or_create(clave="aplicar_solo_por_pagador", defaults={"valor": "1"})
    cuentas = {}
    for numero in range(cantidad):
        titular = titular_activo(personas["op"], personas["sup"], f"Familiar{chr(65 + numero // 26)}{chr(65 + numero % 26)}", Familia.objects.create(nombre=f"Familia {numero}"))
        cuentas[titular] = f"0121800{numero:011d}"
        ReglaPagador.objects.create(cuenta_pagador=cuentas[titular], titular=titular, familia=titular.familia, confirmaciones=5)
    return cuentas


def test_v18_treinta_familias_con_concepto_generico_cada_aviso_apunta_a_su_propio_grupo(escuela):
    personas, _, responder, _ = escuela
    cuentas = familias_y_pagadores(personas, 30)
    con_comprobante = list(cuentas)[:10]
    suyos = {}
    for numero, titular in enumerate(con_comprobante):
        responder(abono(clave=f"MBAN01002612013{numero:02d}", monto=IMPORTE, concepto="COLEGIATURA", cuenta=cuentas[titular]))
        c = servicios.registrar("recepcion", datos(clave=f"MBAN01002612013{numero:02d}", monto=IMPORTE), personas["op"])
        assert c.estado == "aplicado" and c.titular == titular
        suyos[titular.pk] = c.movimiento
    dia = c.movimiento.fecha
    archivo = csv(personas["sup"], *(fila(dia, "COLEGIATURA", importe=IMPORTE, cuenta_pagador=cuenta) for cuenta in cuentas.values()))
    por_cuenta = {m.cuenta_pagador: m for m in archivo.lista.select_related("pago__titular", "parecido_a")}
    detenidas = [m for m in por_cuenta.values() if m.estado == MovimientoBancario.POR_IDENTIFICAR]
    assert len(detenidas) == 10 and sum(m.estado == MovimientoBancario.APLICADO for m in por_cuenta.values()) == 20
    for titular, cuenta in cuentas.items():
        propio = por_cuenta[cuenta]
        if titular in con_comprobante:
            assert propio.parecido_a == suyos[titular.pk]
        else:
            assert propio.estado == MovimientoBancario.APLICADO and propio.pago.titular == titular and propio.parecido_a is None
    assert not MovimientoBancario.objects.filter(estado=MovimientoBancario.MISMO).exists() and vigentes() == 20 + 10
    for movimiento in detenidas:
        conciliacion.ligar_a_mano(movimiento, personas["sup"])
    assert vigentes() == 30


@pytest.mark.parametrize("con_rastreo", [True, False])
def test_v19_un_grupo_que_no_es_cobro_liga_por_rastreo_y_detiene_por_matricula(escuela, con_rastreo):
    personas, ana, *_ = escuela
    dia = timezone.localdate()
    raiz = unico(conciliacion.importar(
        cuenta_principal(), [fila(dia, de(ana), rastreo="MBAN0100261201303")], Importacion.ARCHIVO, "movs.csv", "0" * 64, personas["sup"], origen=Importacion.MANUAL, sin_aplicar=True,
    ))
    conciliacion.no_es_cobro(raiz, "No era un cobro", personas["sup"])
    siguiente = unico(pdf(personas["sup"], fila(dia, de(ana), rastreo="MBAN0100261201303" if con_rastreo else "")))
    assert vigentes() == 0
    if con_rastreo:
        assert siguiente.estado == MovimientoBancario.MISMO and siguiente.mismo_que == raiz
    else:
        assert siguiente.estado == MovimientoBancario.POR_IDENTIFICAR and siguiente.parecido_a == raiz


def test_v19_un_comprobante_con_la_clave_de_un_grupo_descartado_queda_por_revisar_con_su_motivo(escuela):
    personas, ana, *_ = escuela
    raiz = unico(csv(personas["sup"], fila(timezone.localdate(), "abono raro", rastreo="MBAN0100261201304")))
    conciliacion.no_es_cobro(raiz, "No era un cobro", personas["sup"])
    c = comprobante(escuela, "MBAN0100261201304", de(ana))
    assert c.estado == "por_revisar" and c.motivo == servicios.DESCARTADO and c.movimiento == raiz and vigentes() == 0


@pytest.mark.parametrize("primero", ["comprobante", "estado"])
def test_v20_un_alumno_que_cambia_de_familia_entre_una_via_y_la_otra_deja_un_solo_pago(escuela, primero):
    personas, ana, *_ = escuela
    anterior = Familia.objects.create(nombre="Anterior")
    nueva = Familia.objects.create(nombre="Nueva")
    hermano = titular_activo(personas["op"], personas["sup"], "Hermano", anterior)
    alumno = titular_activo(personas["op"], personas["sup"], "Alumno", anterior)
    dia = timezone.localdate()
    if primero == "comprobante":
        c = comprobante(escuela, "MBAN0100261201305", de(alumno))
        dia = c.movimiento.fecha
    else:
        unico(csv(personas["sup"], fila(dia, de(alumno))))
    Titular.objects.filter(pk=alumno.pk).update(familia=nueva)
    if primero == "comprobante":
        segundo = unico(csv(personas["sup"], fila(dia, de(alumno))))
        assert segundo.estado == MovimientoBancario.POR_IDENTIFICAR and segundo.parecido_a == c.movimiento
    else:
        c = comprobante(escuela, "MBAN0100261201305", de(alumno))
        assert c.estado == "por_revisar" and c.movimiento.parecido_a is not None
    assert vigentes() == 1 and vigentes(titular=hermano) == 0


def comprobantes_y_archivo(personas, ana, dia, comprobantes, filas, monkeypatch):
    monkeypatch.setattr(connection, "queries_log", deque(maxlen=100000))
    cuenta = cuenta_principal()
    avisos = [fila(dia, f"COLEGIATURA {ana.matricula}" if i % 2 == 0 else "TRANSFERENCIA", importe=IMPORTE + 1000 * (i % 10), rastreo=f"MBAN{i:020d}") for i in range(comprobantes)]
    conciliacion.importar(cuenta, avisos, Importacion.ARCHIVO, "avisos.csv", "0" * 64, None, origen=Importacion.AVISO, sin_aplicar=True)
    del_archivo = [fila(dia, f"COLEGIATURA {ana.matricula}" if i % 20 == 0 else "COLEGIATURA", importe=IMPORTE + 1000 * (i % 10)) for i in range(filas)]
    with CaptureQueriesContext(connection) as consultas:
        inicio = time.monotonic()
        conciliacion.importar(cuenta, del_archivo, Importacion.ARCHIVO, "movs.csv", "1" * 64, personas["sup"], retener_excedente=False)
    return time.monotonic() - inicio, len(consultas)


def test_importar_dos_mil_filas_con_doscientos_comprobantes_del_mismo_dia_es_proporcional(escuela, monkeypatch):
    personas, ana, *_ = escuela
    segundos, consultas = comprobantes_y_archivo(personas, ana, date(2026, 8, 20), 200, 2000, monkeypatch)
    assert segundos < 40 and consultas < 2000 * 8
    assert vigentes() == 0


def test_las_consultas_de_importar_no_crecen_con_los_grupos_candidatos(escuela, monkeypatch):
    personas, ana, *_ = escuela
    pocos = comprobantes_y_archivo(personas, ana, date(2026, 8, 20), 20, 400, monkeypatch)[1]
    muchos = comprobantes_y_archivo(personas, ana, date(2026, 9, 20), 200, 400, monkeypatch)[1]
    assert abs(muchos - pocos) <= 10


@pytest.fixture
def falla_la_primera_vez(escuela, monkeypatch):
    personas, ana, responder, _ = escuela
    responder(abono(clave="MBAN0100261201306", concepto=de(ana), cuenta=PAGADOR))
    real = servicios._resolver
    estado = {"fallos": 1}

    def resolver(c):
        if estado["fallos"]:
            estado["fallos"] -= 1
            raise OperationalError("database is locked")
        return real(c)

    monkeypatch.setattr(servicios, "_resolver", resolver)
    return personas, ana, estado


def test_el_reintento_de_la_persona_tras_un_fallo_dice_cuando_es_el_siguiente_intento_y_no_ya_registrado(falla_la_primera_vez):
    personas, ana, _ = falla_la_primera_vez
    c = servicios.registrar("recepcion", datos(clave="MBAN0100261201306"), personas["op"])
    assert c.estado == "esperando" and c.intentos == 1 and "fallo" in c.motivo
    de_nuevo = servicios.registrar("recepcion", datos(clave="MBAN0100261201306"), personas["op"])
    assert de_nuevo.pk == c.pk and de_nuevo.estado == "esperando" and "Se volverá a comprobar" in de_nuevo.motivo
    assert servicios.Comprobante.objects.count() == 1 and vigentes() == 0
    agenda.vencidos(c.proxima_consulta)
    c.refresh_from_db()
    assert c.estado == "aplicado" and vigentes() == 1


def test_el_reintento_de_la_persona_cuando_ya_se_agoto_el_plan_por_fallos_vuelve_a_comprobar(falla_la_primera_vez):
    personas, ana, estado = falla_la_primera_vez
    estado["fallos"] = len(servicios.plan()) + 1
    c = servicios.registrar("recepcion", datos(clave="MBAN0100261201306"), personas["op"])
    while c.estado == "esperando":
        agenda.vencidos(c.proxima_consulta)
        c.refresh_from_db()
    assert c.estado == "por_revisar" and "Ya se intentó" in c.motivo
    de_nuevo = servicios.registrar("recepcion", datos(clave="MBAN0100261201306"), personas["op"])
    assert de_nuevo.pk == c.pk and de_nuevo.estado == "aplicado" and servicios.Comprobante.objects.count() == 1 and vigentes() == 1


def test_una_clave_ya_comprobada_sigue_respondiendo_ya_registrado(escuela):
    personas, ana, *_ = escuela
    c = comprobante(escuela, "MBAN0100261201307", de(ana))
    repetido = servicios.registrar("recepcion", datos(clave="MBAN0100261201307"), personas["op"])
    assert c.estado == "aplicado" and repetido.estado == "ya_registrado" and vigentes() == 1


@pytest.mark.parametrize("otra, igual", [("MBAN0100261201308", True), ("000MBAN0100261201308", True), ("MBAN01002612013089999", False), ("261201308", False), ("MBAN0", False)])
def test_cierre_las_claves_casi_iguales_no_son_la_misma_ni_distintas(escuela, otra, igual):
    personas, ana, *_ = escuela
    c = comprobante(escuela, "MBAN0100261201308", de(ana))
    movimiento = unico(pdf(personas["sup"], fila(c.movimiento.fecha, de(ana), rastreo=otra)))
    if igual:
        assert movimiento.estado == MovimientoBancario.MISMO and movimiento.mismo_que == c.movimiento
    elif otra == "MBAN0":
        assert movimiento.estado == MovimientoBancario.APLICADO and vigentes() == 2
    else:
        assert movimiento.estado == MovimientoBancario.POR_IDENTIFICAR and movimiento.parecido_a == c.movimiento and vigentes() == 1
        assert movimiento.mismo_que_id is None and not movimiento.posible_duplicado


def test_cierre_los_ceros_a_la_izquierda_del_rastreo_no_cuentan_y_una_clave_corta_no_es_casi_igual():
    assert grupos._rastreo("00 12-34") == "1234" and grupos._rastreo("0000") == ""
    assert grupos._casi_igual("ABC123456", "ABC123") and grupos._casi_igual("XXABC123", "ABC123")
    assert not grupos._casi_igual("ABC12", "ABC123") and not grupos._casi_igual("ABC123", "ABC123") and not grupos._casi_igual("ABC123", "ZZZ999")


def test_la_cola_muestra_el_aviso_de_parecido_tambien_en_la_fila_sin_dueno(escuela):
    personas, *_ = escuela
    dia = timezone.localdate()
    raiz = unico(csv(personas["sup"], fila(dia, "abono sin nombre")))
    sin_dueno = unico(pdf(personas["sup"], fila(dia, "abono sin nombre")))
    assert sin_dueno.parecido_a == raiz
    pagina = cliente(personas["sup"]).get(reverse("conciliacion:cola")).content.decode()
    assert "No se supo de quién es" in pagina and "puede ser un pago ya registrado" in pagina


def test_ligar_a_mano_con_identidades_distintas_se_permite_lo_dice_y_queda_en_la_bitacora(escuela):
    personas, ana, *_ = escuela
    beto = titular_activo(personas["op"], personas["sup"], "Beto")
    c = comprobante(escuela, "MBAN0100261201309", de(beto))
    aviso_a_mano(personas, c.movimiento, ana)
    detenido = unico(csv(personas["sup"], fila(c.movimiento.fecha, de(beto))))
    sup = cliente(personas["sup"])
    pagina = sup.get(reverse("conciliacion:movimiento", args=[detenido.pk])).content.decode()
    assert f"Este movimiento señala a {beto.nombre_completo}; el otro está aplicado a {ana.nombre_completo}." in pagina
    assert sup.post(reverse("conciliacion:mismo", args=[detenido.pk])).status_code == 302
    detenido.refresh_from_db()
    assert detenido.estado == MovimientoBancario.MISMO and detenido.mismo_que == c.movimiento and vigentes() == 1
    evento = Evento.objects.filter(accion="movimiento_ligado_a_mano").get()
    assert evento.datos["senala_a"] == beto.matricula and evento.datos["otro_de"] == ana.matricula
