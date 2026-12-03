import time
from datetime import timedelta

import pytest
from django.utils import timezone

from banco import conciliacion, grupos
from banco.models import Banco, CuentaBancaria, Importacion, MovimientoBancario
from titulares.models import Familia

from .banco_ayudas import CLABE, cuenta_principal
from .libro_ayudas import titular_activo
from .test_transferencias import escuela  # noqa: F401
from .test_transferencias_vuelta3 import comprobante, csv, de, fila, pagos, pdf, unico

IMPORTE = 250000


def dos_cuentas():
    con_clabe = cuenta_principal()
    CuentaBancaria.objects.filter(pk=con_clabe.pk).update(principal=False)
    CuentaBancaria.objects.create(tipo=CuentaBancaria.OTRA, banco_nombre="Caja local", numero_cuenta="123456", beneficiario="Negocio de prueba", principal=True)
    return con_clabe


@pytest.mark.parametrize("via", ["pdf", "csv"])
def test_p1_con_dos_cuentas_el_comprobante_se_anota_en_la_de_la_clabe_y_el_estado_de_cuenta_lo_ve(escuela, via):
    personas, ana, *_ = escuela
    con_clabe = dos_cuentas()
    c = comprobante(escuela, "MBAN0100261201401", de(ana))
    assert c.estado == "aplicado" and c.movimiento.cuenta == con_clabe
    dia = c.movimiento.fecha
    if via == "pdf":
        siguiente = unico(pdf(personas["sup"], fila(dia, de(ana), rastreo="MBAN0100261201401")))
        assert siguiente.estado == MovimientoBancario.MISMO and siguiente.mismo_que == c.movimiento
    else:
        siguiente = unico(csv(personas["sup"], fila(dia, de(ana))))
        assert siguiente.estado == MovimientoBancario.POR_IDENTIFICAR and siguiente.parecido_a == c.movimiento
    assert pagos() == 1


def test_p1_sin_certeza_de_la_cuenta_el_comprobante_queda_por_revisar_sin_pago(escuela):
    personas, ana, *_ = escuela
    CuentaBancaria.objects.create(banco=Banco.objects.get(clave="014"), clabe=CLABE, beneficiario="Copia", contacto_dudas="5512345678")
    c = comprobante(escuela, "MBAN0100261201402", de(ana))
    assert c.estado == "por_revisar" and "a qué cuenta del negocio llegó" in c.motivo and c.motivo.endswith("Cobrar · Transferencias.")
    assert c.movimiento is None and pagos() == 0 and not MovimientoBancario.objects.exists()


def candidatos_con_escala(cuenta, ana, otros, total, dia):
    importacion = Importacion.objects.create(
        cuenta=cuenta, origen=Importacion.AVISO, nombre_archivo="avisos", sha256="0" * 64, adaptador=Importacion.ARCHIVO, periodo_inicio=dia, periodo_fin=dia,
    )
    manual = Importacion.objects.create(
        cuenta=cuenta, origen=Importacion.CARPETA, nombre_archivo="movs", sha256="1" * 64, adaptador=Importacion.ARCHIVO, periodo_inicio=dia, periodo_fin=dia,
    )

    def movimiento(numero, de_la_importacion, fecha, sugerencia):
        datos = {k: v for k, v in fila(fecha, f"COLEGIATURA {sugerencia}", rastreo=f"R{numero:08d}", cuenta_pagador=f"{numero:018d}").items() if k not in ("fecha", "huella")}
        return MovimientoBancario(
            cuenta=cuenta, importacion=de_la_importacion, fecha=fecha, huella=f"escala-{numero}", estado=MovimientoBancario.POR_IDENTIFICAR, sugerencia=sugerencia, **datos
        )

    avisos = [movimiento(n, importacion, dia, otros[n % len(otros)].matricula) for n in range(total)]
    suyos = [movimiento(total + k, manual, dia - timedelta(days=k + 1), ana.matricula) for k in range(3)]
    MovimientoBancario.objects.bulk_create(avisos + suyos)
    return importacion, manual


def comparaciones_de_las_filas(monkeypatch, cuenta, ana, otros, total, filas):
    dia = timezone.localdate()
    candidatos_con_escala(cuenta, ana, otros, total, dia)
    llamadas = []
    real = grupos._se_parece
    monkeypatch.setattr(grupos, "_se_parece", lambda *args: llamadas.append(1) or real(*args))
    inicio = time.monotonic()
    candidatos = grupos.cargar(cuenta.pk, [fila(dia, f"COLEGIATURA {ana.matricula}") for _ in range(2)])
    for _ in range(filas):
        propio = conciliacion._provisional(cuenta, fila(dia, f"COLEGIATURA {ana.matricula}", cuenta_pagador="9" * 18))
        assert not conciliacion.puede_aplicarse_solo(propio, ana, candidatos)
    return time.monotonic() - inicio, len(llamadas)


def test_p2_cada_fila_mira_solo_los_grupos_que_le_importan(escuela, monkeypatch):
    personas, ana, *_ = escuela
    cuenta = cuenta_principal()
    otros = [titular_activo(personas["op"], personas["sup"], f"Otro{chr(65 + n)}") for n in range(20)]
    segundos, comparaciones = comparaciones_de_las_filas(monkeypatch, cuenta, ana, otros, 2000, 2000)
    assert comparaciones == 2000 * 3
    assert segundos < 10


def test_p2_las_comparaciones_por_fila_no_crecen_con_el_total_de_grupos(escuela, monkeypatch):
    personas, ana, *_ = escuela
    cuenta = cuenta_principal()
    otros = [titular_activo(personas["op"], personas["sup"], f"Otro{chr(65 + n)}") for n in range(20)]
    pocos = comparaciones_de_las_filas(monkeypatch, cuenta, ana, otros, 40, 50)[1]
    MovimientoBancario.objects.all()._raw_delete(MovimientoBancario.objects.db)
    Importacion.objects.all().delete()
    muchos = comparaciones_de_las_filas(monkeypatch, cuenta, ana, otros, 1000, 50)[1]
    assert pocos == muchos == 50 * 3


def test_p3_con_mas_de_32766_grupos_candidatos_cargar_no_falla(escuela):
    personas, ana, *_ = escuela
    cuenta = cuenta_principal()
    dia = timezone.localdate()
    candidatos_con_escala(cuenta, ana, [ana], 33000, dia)
    candidatos = grupos.cargar(cuenta.pk, [fila(dia, "otra cosa", importe=IMPORTE)])
    assert len(candidatos.de_las_claves("abono", IMPORTE, dia, grupos._claves_de_titular(ana))) == 33003


def test_p4_csv_diarios_y_el_hermano_en_otro_archivo_quedan_detenidos_y_se_aplican_con_es_otro_pago(escuela):
    personas, ana, *_ = escuela
    dia = timezone.localdate()
    primero = unico(csv(personas["sup"], fila(dia, de(ana))))
    siguiente = unico(csv(personas["sup"], fila(dia + timedelta(days=1), de(ana))))
    assert siguiente.estado == MovimientoBancario.POR_IDENTIFICAR and siguiente.parecido_a == primero and pagos() == 1
    familia = Familia.objects.create(nombre="Hermanos")
    lola = titular_activo(personas["op"], personas["sup"], "Lola", familia)
    mica = titular_activo(personas["op"], personas["sup"], "Mica", familia)
    del_hermano = unico(csv(personas["sup"], fila(dia + timedelta(days=60), de(lola))))
    del_otro = unico(csv(personas["sup"], fila(dia + timedelta(days=62), de(mica))))
    assert del_otro.estado == MovimientoBancario.POR_IDENTIFICAR and del_otro.parecido_a == del_hermano
    conciliacion.confirmar(siguiente, ana, personas["sup"], es_otro_pago=True)
    assert pagos() == 3


def test_p4_el_mismo_archivo_otra_vez_con_otras_columnas_el_mismo_dia_sigue_deteniendose(escuela):
    personas, ana, *_ = escuela
    dia = timezone.localdate()
    primero = unico(csv(personas["sup"], fila(dia, de(ana))))
    repetido = unico(csv(personas["sup"], {**fila(dia, de(ana)), "descripcion": "otra descripcion"}))
    assert repetido.estado == MovimientoBancario.POR_IDENTIFICAR and repetido.parecido_a == primero and pagos() == 1


def test_p4_entre_pdf_y_csv_y_con_comprobante_sigue_valiendo_la_ventana(escuela):
    personas, ana, *_ = escuela
    dia = timezone.localdate()
    del_pdf = unico(pdf(personas["sup"], fila(dia, de(ana))))
    del_csv = unico(csv(personas["sup"], fila(dia + timedelta(days=1), de(ana))))
    assert del_csv.estado == MovimientoBancario.POR_IDENTIFICAR and del_csv.parecido_a == del_pdf
    c = comprobante(escuela, "MBAN0100261201403", de(ana), monto=IMPORTE + 5000)
    otro_csv = unico(csv(personas["sup"], fila(c.movimiento.fecha + timedelta(days=1), de(ana), importe=IMPORTE + 5000)))
    assert otro_csv.estado == MovimientoBancario.POR_IDENTIFICAR and otro_csv.parecido_a == c.movimiento


def test_p5_el_rastreo_del_comprobante_manda_aunque_la_fila_gemela_del_csv_coincida_por_texto(escuela):
    personas, ana, *_ = escuela
    c = comprobante(escuela, "MBAN0100261201404", de(ana))
    dia = c.movimiento.fecha
    gemela = unico(csv(personas["sup"], fila(dia, de(ana))))
    assert gemela.estado == MovimientoBancario.POR_IDENTIFICAR and gemela.parecido_a == c.movimiento
    del_pdf = unico(pdf(personas["sup"], fila(dia, de(ana), rastreo="MBAN0100261201404")))
    assert del_pdf.estado == MovimientoBancario.MISMO and del_pdf.mismo_que == c.movimiento and not del_pdf.posible_duplicado
    assert pagos() == 1


def reimportar(cuenta, tipo, *filas, usuario):
    if tipo == "pdf":
        return conciliacion.importar(cuenta, [{**f, "clase": "spei"} for f in filas], Importacion.ESTADO_PDF, "estado.pdf", "0" * 64, usuario, {"periodo_inicio": None, "periodo_fin": None})
    return conciliacion.importar(cuenta, list(filas), Importacion.ARCHIVO, "movs.csv", "0" * 64, usuario, origen=Importacion.MANUAL, retener_excedente=False)


def gemela(original, desactivar):
    if desactivar:
        CuentaBancaria.objects.filter(pk=original.pk).update(activa=False, principal=False)
    return CuentaBancaria.objects.create(
        banco=original.banco, clabe=original.clabe, beneficiario="Re-creada", contacto_dudas="5512345678", principal=desactivar, activa=True,
    )


@pytest.mark.parametrize("desactivar", [True, False])
@pytest.mark.parametrize("tipo", ["pdf", "csv"])
def test_s1_con_la_misma_clabe_en_otra_cuenta_el_estado_de_cuenta_ve_el_grupo_del_comprobante(escuela, tipo, desactivar):
    personas, ana, *_ = escuela
    c = comprobante(escuela, "MBAN0100261201405", de(ana))
    assert c.estado == "aplicado"
    nueva = gemela(c.movimiento.cuenta, desactivar)
    movimiento = unico(reimportar(nueva, tipo, fila(c.movimiento.fecha, de(ana), rastreo="MBAN0100261201405" if tipo == "pdf" else ""), usuario=personas["sup"]))
    assert movimiento.estado in (MovimientoBancario.MISMO, MovimientoBancario.POR_IDENTIFICAR) and pagos() == 1


def test_s1_alta_y_edicion_rechazan_una_clabe_que_ya_tiene_otra_cuenta_activa_o_no(personas):
    from banco.formularios import FormularioCuenta
    from banco.servicios import ErrorCuenta, guardar_cuenta

    original = cuenta_principal()
    CuentaBancaria.objects.filter(pk=original.pk).update(activa=False, principal=False)
    datos = {"tipo": "clabe", "clabe": CLABE, "beneficiario": "Otra", "referencia_en": "ambos", "contacto_dudas": "5512345678", "activa": "on"}
    formulario = FormularioCuenta(datos)
    assert not formulario.is_valid() and "Reactívala en vez de crear otra." in formulario.errors["clabe"][0] and "Esa CLABE ya está en la cuenta «" in formulario.errors["clabe"][0]
    sana = FormularioCuenta({**datos, "clabe": "014180655501234568"}, cuenta=original)
    assert sana.is_valid()
    formulario.cleaned_data = {**datos, "referencia_en": "ambos"}
    with pytest.raises(ErrorCuenta, match="Reactívala"):
        guardar_cuenta(formulario, personas["dir"])


def test_s3_el_mismo_rastreo_en_otra_importacion_de_la_misma_via_queda_como_posible_duplicado(escuela):
    personas, ana, *_ = escuela
    dia = timezone.localdate()
    primero = unico(csv(personas["sup"], fila(dia, de(ana), rastreo="MBAN0100261201406")))
    segundo = unico(csv(personas["sup"], fila(dia, de(ana), rastreo="MBAN0100261201406")))
    assert segundo.estado == MovimientoBancario.POR_IDENTIFICAR and segundo.posible_duplicado and segundo.parecido_a == primero and pagos() == 1


@pytest.mark.parametrize("dias", [1, 2])
def test_s2_el_mismo_csv_con_fecha_valor_otro_dia_no_paga_dos_veces(escuela, dias):
    personas, ana, *_ = escuela
    dia = timezone.localdate()
    primero = unico(csv(personas["sup"], fila(dia, de(ana))))
    segundo = unico(csv(personas["sup"], fila(dia + timedelta(days=dias), de(ana))))
    assert segundo.estado == MovimientoBancario.POR_IDENTIFICAR and segundo.parecido_a == primero and pagos() == 1


def cuenta_otra(numero="998877", **extra):
    return CuentaBancaria.objects.create(tipo=CuentaBancaria.OTRA, banco_nombre="Caja local", numero_cuenta=numero, beneficiario="Otra", **extra)


@pytest.mark.parametrize("como_cambia", ["a_otra", "otra_clabe"])
def test_o1_si_la_cuenta_del_comprobante_cambia_y_otra_toma_la_clabe_el_pdf_y_el_csv_se_detienen(escuela, como_cambia):
    personas, ana, *_ = escuela
    c = comprobante(escuela, "MBAN0100261201407", de(ana))
    original = c.movimiento.cuenta
    clabe = original.clabe
    if como_cambia == "a_otra":
        CuentaBancaria.objects.filter(pk=original.pk).update(tipo=CuentaBancaria.OTRA, clabe="", banco=None, banco_nombre="Caja", numero_cuenta="4455", principal=False)
    else:
        CuentaBancaria.objects.filter(pk=original.pk).update(clabe="014180655501234576", principal=False)
    nueva = CuentaBancaria.objects.create(banco=Banco.objects.get(clave="014"), clabe=clabe, beneficiario="Nueva", contacto_dudas="5512345678", principal=True)
    del_pdf = unico(reimportar(nueva, "pdf", fila(c.movimiento.fecha, de(ana), rastreo="MBAN0100261201407"), usuario=personas["sup"]))
    assert del_pdf.estado == MovimientoBancario.POR_IDENTIFICAR and del_pdf.mismo_que_id is None and del_pdf.parecido_a == c.movimiento
    del_csv = unico(reimportar(nueva, "csv", fila(c.movimiento.fecha, de(ana)), usuario=personas["sup"]))
    assert del_csv.estado == MovimientoBancario.POR_IDENTIFICAR and del_csv.parecido_a == c.movimiento and pagos() == 1


def test_o1_una_cuenta_otra_con_el_numero_de_la_clabe_no_duplica_el_pago(escuela):
    personas, ana, *_ = escuela
    c = comprobante(escuela, "MBAN0100261201408", de(ana))
    otra = cuenta_otra(numero=c.movimiento.cuenta.clabe)
    ligado = unico(reimportar(otra, "csv", fila(c.movimiento.fecha, de(ana), rastreo="MBAN0100261201408"), usuario=personas["sup"]))
    assert ligado.estado == MovimientoBancario.POR_IDENTIFICAR and ligado.mismo_que_id is None and ligado.parecido_a == c.movimiento
    detenido = unico(reimportar(otra, "csv", fila(c.movimiento.fecha, f"pago de {ana.matricula} gracias"), usuario=personas["sup"]))
    assert detenido.estado == MovimientoBancario.POR_IDENTIFICAR and detenido.parecido_a == c.movimiento and pagos() == 1


def test_o1_el_texto_no_liga_en_silencio_entre_cuentas_sin_clabe_compartida(escuela):
    personas, ana, *_ = escuela
    dia = timezone.localdate()
    primero = unico(reimportar(cuenta_principal(), "pdf", fila(dia, de(ana)), usuario=personas["sup"]))
    segundo = unico(reimportar(cuenta_otra(), "csv", fila(dia, de(ana)), usuario=personas["sup"]))
    assert primero.estado == MovimientoBancario.APLICADO
    assert segundo.estado == MovimientoBancario.POR_IDENTIFICAR and segundo.mismo_que_id is None and segundo.parecido_a == primero and pagos() == 1
    conciliacion.ligar_a_mano(segundo, personas["sup"])
    segundo.refresh_from_db()
    assert segundo.estado == MovimientoBancario.MISMO and segundo.mismo_que == primero and pagos() == 1


def test_o1_dos_familias_distintas_en_dos_cuentas_el_mismo_dia_se_aplican_solas(escuela):
    personas, ana, *_ = escuela
    lola = titular_activo(personas["op"], personas["sup"], "Lola", Familia.objects.create(nombre="Otra familia"))
    dia = timezone.localdate()
    primero = unico(reimportar(cuenta_principal(), "csv", fila(dia, de(ana)), usuario=personas["sup"]))
    segundo = unico(reimportar(cuenta_otra(), "csv", fila(dia, de(lola)), usuario=personas["sup"]))
    assert primero.estado == segundo.estado == MovimientoBancario.APLICADO and pagos() == 2


@pytest.mark.parametrize("clave", ["1234567", "0001234567", "001-234-567"])
def test_o2_una_clave_parecida_en_otra_cuenta_no_liga_un_pago_real_de_otra_familia(escuela, clave):
    personas, ana, *_ = escuela
    beto = titular_activo(personas["op"], personas["sup"], "Beto", Familia.objects.create(nombre="Familia de Beto"))
    c = comprobante(escuela, "0001234567", de(ana))
    assert c.estado == "aplicado"
    otra = CuentaBancaria.objects.create(banco=Banco.objects.get(clave="014"), clabe="014180655501234576", beneficiario="Otra", contacto_dudas="5512345678")
    fila_de_beto = unico(reimportar(otra, "pdf", fila(c.movimiento.fecha, de(beto), rastreo=clave), usuario=personas["sup"]))
    assert fila_de_beto.estado == MovimientoBancario.POR_IDENTIFICAR and fila_de_beto.mismo_que_id is None and fila_de_beto.parecido_a == c.movimiento
    assert pagos() == 1
    conciliacion.confirmar(fila_de_beto, beto, personas["sup"], es_otro_pago=True)
    assert pagos() == 2


@pytest.mark.django_db
def test_un_archivo_sin_renglones_no_rompe_la_carga_de_candidatos():
    candidatos = grupos.cargar(1, [])
    assert candidatos.cuentas_propias == {1}
