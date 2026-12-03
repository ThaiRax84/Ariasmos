from datetime import date, datetime, timedelta

import pytest

from muestras import INICIO, NEGOCIO, PADRE, Guion, html_descarga, pdf_cep, una_matricula, xml_cep
from nucleo import reparto
from transferencias import cep, comprobante, emparejar, seguridad as s

ZONA = cep.ZONA_BANXICO
AVISO = datetime(2026, 12, 1, 10, 20, tzinfo=ZONA)
CLAVE = "MBAN01002612010012345678"


def confirmado(**cambios):
    base = dict(
        clave_rastreo=CLAVE, monto=350000, abono=datetime(2026, 12, 1, 10, 15, 22, tzinfo=ZONA),
        beneficiario=cep.Cuenta(cuenta=NEGOCIO), ordenante=cep.Cuenta(cuenta=PADRE),
    )
    return cep.Resultado(cep.CONFIRMADO, **{**base, **cambios})


def contexto(**cambios):
    base = dict(cuentas_negocio=(NEGOCIO,), aviso_en=AVISO, ahora=AVISO, ya_registrada=lambda clave: False)
    return s.Contexto(**{**base, **cambios})


def test_normalizar_clave_y_previa():
    assert s.normalizar_clave(" mban 0100 2612 ") == "MBAN01002612"
    vistas = {"MBAN01002612010012345678"}
    assert s.antes_de_consultar("mban01002612010012345678", vistas.__contains__).accion == s.YA_REGISTRADO
    assert s.antes_de_consultar("OTRA", vistas.__contains__) is None
    assert s.antes_de_consultar("", vistas.__contains__) is None


def test_confirmado_se_aplica_con_el_monto_comprobado():
    paso = s.tras_consulta(confirmado(), contexto(monto_declarado=300000))
    assert (paso.accion, paso.monto) == (s.APLICAR, 350000)
    assert paso.notas == ("El comprobante decía $3,000.00; se comprobó $3,500.00 y se registra esa cantidad.",)


def test_clave_ya_registrada_tras_consultar_por_referencia():
    paso = s.tras_consulta(confirmado(clave_rastreo="mban01002612010012345678"), contexto(ya_registrada={CLAVE}.__contains__))
    assert paso.accion == s.YA_REGISTRADO and paso.para_familia.startswith("Ese pago ya se había registrado")


def test_solo_cuenta_del_negocio():
    paso = s.tras_consulta(confirmado(beneficiario=cep.Cuenta(cuenta="012180000000000000")), contexto())
    assert paso.accion == s.RECHAZAR


def test_abono_en_el_futuro_se_revisa():
    paso = s.tras_consulta(confirmado(abono=AVISO + timedelta(hours=1)), contexto())
    assert paso.accion == s.POR_REVISAR


def test_pendiente_tres_consultas_a_tiempos_fijos_y_luego_recepcion():
    resultado = cep.Resultado(cep.PENDIENTE, estado_banxico="Liquidado")
    esperados = [(1, AVISO + timedelta(minutes=5)), (2, AVISO + timedelta(minutes=30)), (3, AVISO + timedelta(hours=2))]
    for hechas, (intento, cuando) in enumerate(esperados):
        paso = s.tras_consulta(resultado, contexto(nuevas_hechas=hechas, ahora=AVISO + timedelta(minutes=1) if hechas == 0 else esperados[hechas - 1][1]))
        assert (paso.accion, paso.intento, paso.cuando) == (s.REINTENTAR, intento, cuando)
        assert "todavía no se refleja" in paso.para_familia
    final = s.tras_consulta(resultado, contexto(nuevas_hechas=3, ahora=esperados[-1][1]))
    assert final.accion == s.POR_REVISAR and final.cuando is None


def test_reintentos_vencidos_no_se_amontonan():
    assert s.proxima_consulta(AVISO, 0, AVISO + timedelta(minutes=40)) == (3, AVISO + timedelta(hours=2))
    assert s.proxima_consulta(AVISO, 0, AVISO + timedelta(hours=3)) is None
    plan = (timedelta(minutes=1),)
    assert s.proxima_consulta(AVISO, 0, AVISO, plan) == (1, AVISO + timedelta(minutes=1))
    assert s.proxima_consulta(AVISO, 1, AVISO, plan) is None


@pytest.mark.parametrize(
    "resultado, accion",
    [
        (cep.Resultado(cep.NO_ENCONTRADO), s.REVISAR_DATOS), (cep.Resultado(cep.DEVUELTO), s.DESCARTAR), (cep.Resultado(cep.CANCELADO), s.DESCARTAR),
        (cep.Resultado(cep.NO_DISPONIBLE, motivo="datos_invalidos:monto"), s.REVISAR_DATOS), (cep.Resultado(cep.NO_DISPONIBLE, motivo="varios_pagos"), s.REVISAR_DATOS),
        (cep.Resultado(cep.NO_DISPONIBLE, motivo="datos_rechazados"), s.REVISAR_DATOS), (cep.Resultado(cep.NO_DISPONIBLE, motivo="mismo_banco"), s.POR_REVISAR),
        (cep.Resultado(cep.NO_DISPONIBLE, motivo="no_coincide"), s.POR_REVISAR), (cep.Resultado(cep.NO_DISPONIBLE, motivo="captcha"), s.REINTENTAR),
        (cep.Resultado(cep.NO_DISPONIBLE, motivo="limite_local"), s.REINTENTAR), (cep.Resultado(cep.NO_DISPONIBLE, motivo="red"), s.REINTENTAR),
        (confirmado(clave_rastreo=""), s.POR_REVISAR),
    ],
)
def test_cada_resultado_tiene_su_paso(resultado, accion):
    assert s.tras_consulta(resultado, contexto()).accion == accion


@pytest.mark.parametrize(
    "estado, accion",
    [(cep.DEVUELTO, s.REVERTIR), (cep.CANCELADO, s.POR_REVISAR), (cep.NO_ENCONTRADO, s.POR_REVISAR), (cep.CONFIRMADO, s.SIN_CAMBIO), (cep.PENDIENTE, s.SIN_CAMBIO), (cep.NO_DISPONIBLE, s.SIN_CAMBIO)],
)
def test_reverificacion_de_un_pago_ya_registrado(estado, accion):
    assert s.tras_reverificacion(cep.Resultado(estado)).accion == accion


def test_retenciones_con_los_codigos_del_programa():
    hoy = date(2026, 12, 1)
    assert s.retenciones(1000, True, 5000) == []
    assert s.retenciones(9000, False, 5000, abono=AVISO + timedelta(days=1), hoy=hoy, tope_pago=8000, tope_dia=8000, usado_hoy=0) == [
        "titular_inactivo", "tope_pago", "fecha_futura", "excede_adeudo", "tope_dia",
    ]
    assert s.retenciones(9000, True, 5000, retener_excedente=False) == []
    assert s.retenciones(1000, True, 5000, tope_dia=1500, usado_hoy=600) == ["tope_dia"]
    assert s.retenciones(1000, True, 5000, tope_dia=0) == ["tope_dia"]


def test_textos_para_familias_sin_banxico_ni_costos():
    textos = list(s.A_LA_FAMILIA.values()) + [s.REGISTRADO]
    for texto in textos:
        assert "banxico" not in texto.lower() and "costo" not in texto.lower() and "comisi" not in texto.lower()


def test_de_punta_a_punta_comprobante_consulta_seguridad_y_reparto():
    matricula = una_matricula("123456")
    texto = f"BBVA\nFecha de operación: 01/12/2026\nClave de rastreo: {CLAVE}\nConcepto: Colegiatura {matricula}\nImporte: $3,500.00\nBanco destino: Santander"
    lectura = comprobante.leer(texto, hoy=date(2026, 12, 1))
    preparacion = comprobante.preparar(lectura, [NEGOCIO])
    guion = Guion([INICIO, (200, html_descarga()), (200, xml_cep(concepto=f"Colegiatura {matricula}")), (200, pdf_cep(referencia="0"))])
    resultado = cep.consultar(**preparacion.consulta, transporte=guion, limitador=cep.Limitador(10, 1))
    paso = s.tras_consulta(resultado, contexto(monto_declarado=lectura.monto))
    assert paso.accion == s.APLICAR
    alumno = emparejar.Alumno(1, matricula, "Ana López")
    datos = emparejar.datos_en_memoria((alumno,), pendientes=(reparto.Pendiente(10, 1, 350000, date(2026, 12, 1)),))
    resultado_emparejar = emparejar.emparejar(paso.monto, resultado.referencia, resultado.concepto, resultado.ordenante.cuenta, datos)
    assert resultado_emparejar.aplicar and resultado_emparejar.alumno == alumno and resultado_emparejar.saldo_a_favor == 0
    assert s.retenciones(paso.monto, alumno.activo, 350000) == []
    regla = emparejar.aprender(None, resultado.ordenante.cuenta, alumno, resultado_emparejar, emparejar.AUTOMATICA)
    assert regla == emparejar.Regla(PADRE, 1, None, 1)
    assert s.REGISTRADO.format(monto=s.pesos(paso.monto)) == "Tu pago de $3,500.00 se registró. ¡Gracias!"
