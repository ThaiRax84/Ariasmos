from datetime import date

import pytest

from muestras import NEGOCIO, PADRE, pdf_de, una_clabe
from transferencias import cep, comprobante

HOY = date(2026, 12, 2)
MAT = "7654321"

BBVA = f"""BBVA
Transferencia exitosa
Importe transferido
$3,500.00
Fecha de operación
01/12/2026
Clave de rastreo
MBAN01002612010012345678
Referencia numérica
1234567
Concepto de pago
COLEGIATURA {MAT}
Banco destino
SANTANDER
Cuenta destino
•••• 5678
Comisión
$0.00"""

BANORTE = f"""Recibo de Operación
Traspaso a otros bancos (SPEI)
Fecha y hora de operación: 01-Dic-2026 10:15:22
Cuenta de cargo: ****4321
Banco receptor: SANTANDER
Cuenta CLABE destino: XXXXXXXXXXXXXX5678
Importe: 3,500.00 MXN
IVA: 0.00
Clave de rastreo: 8846APR1202612010012345
Referencia: 1234567
Concepto: Pago {MAT}
Banorte. Banco Mercantil del Norte, S.A."""

SANTANDER = f"""Santander
Comprobante de Operación
Transferencia SPEI
Fecha de consulta: 02/12/2026
Fecha de aplicación: 01/12/2026
Importe: $ 3,500.00
Banco beneficiario: BBVA MEXICO
Cuenta beneficiaria: 012180001234567890
Clave de rastreo: 2026120140014TRAN00012345
Motivo de pago: {MAT}"""

BANAMEX = f"""Citibanamex
Transferencia interbancaria
Fecha: 1 de diciembre de 2026
Monto: $3,500.00
Clave de rastreo: 0026120112345678901
Número de referencia: 1234567
Motivo de pago: {MAT} colegiatura
Banco destino: Santander
Cuenta destino: 014 180 65501234567 8"""

HSBC = f"""HSBC
Comprobante SPEI
Fecha de envío 2026-12-01
Cantidad MXN 3,500.00
Rastreo HSBC1234567890ABCDE
Referencia numérica 1234567
Descripción {MAT}
Banco receptor Santander
CLABE beneficiario ************5678"""

NU = f"""Nu México
Transferencia enviada
1 dic 2026, 10:15
$3,500.00
Clave de rastreo
NU39SPEI1234567890ABCD
Concepto
{MAT}
Para
Colegio Ejemplo
Banco
Santander
CLABE
**** 5678"""

MERCADO_PAGO = f"""Mercado Pago
Comprobante de transferencia
Enviaste $ 3,500
Miércoles, 1 de diciembre de 2026 a las 10:15 h
Clave de rastreo: MP2612011234567890
Concepto: {MAT}
Destino: Santander ****5678"""

SPIN = f"""Spin by OXXO
Transferencia SPEI exitosa
Monto: $3,500.00
Fecha: 01/12/26
Clave de rastreo: SPIN2612011234567890
Referencia: 1234567
Concepto: {MAT}
Banco destino: Santander"""

AZTECA = f"""Banco Azteca
Comprobante de transferencia
Fecha de operación: 01.12.2026
Importe: 3500.00
Clave de rastreo: AZTE1234567890123456
Concepto: {MAT} PAGO
Banco destino: SANTANDER"""

BANREGIO = f"""banregio
Transferencia SPEI
Fecha: Dic 01, 2026
Importe $3,500.00 M.N.
Cve. Rastreo: BRG2612011234567
Ref. numérica: 0012345
Concepto: COLEGIATURA {MAT}
Cuenta destino: 014180XXXXXXXX5678"""

CASOS = [
    (BBVA, "MBAN01002612010012345678", "40012", "1234567", f"COLEGIATURA {MAT}", "5678"),
    (BANORTE, "8846APR1202612010012345", "40072", "1234567", f"Pago {MAT}", "5678"),
    (SANTANDER, "2026120140014TRAN00012345", "40014", "", MAT, "012180001234567890"),
    (BANAMEX, "0026120112345678901", "40002", "1234567", f"{MAT} colegiatura", "014180655012345678"),
    (HSBC, "HSBC1234567890ABCDE", "40021", "1234567", MAT, "5678"),
    (NU, "NU39SPEI1234567890ABCD", "40638", "", MAT, "5678"),
    (MERCADO_PAGO, "MP2612011234567890", "90722", "", MAT, ""),
    (SPIN, "SPIN2612011234567890", "90728", "1234567", MAT, ""),
    (AZTECA, "AZTE1234567890123456", "40127", "", f"{MAT} PAGO", ""),
    (BANREGIO, "BRG2612011234567", "40058", "0012345", f"COLEGIATURA {MAT}", "014180"),
]


@pytest.mark.parametrize("texto, clave, emisor, referencia, concepto, cuenta", CASOS, ids=[c[2] for c in CASOS])
def test_comprobantes_de_cada_banco(texto, clave, emisor, referencia, concepto, cuenta):
    lectura = comprobante.leer(texto, hoy=HOY)
    assert lectura.legible and lectura.faltan == () and lectura.preguntas == ()
    assert lectura.clave_rastreo == clave
    assert lectura.fecha == date(2026, 12, 1)
    assert lectura.monto == 350000
    assert lectura.banco_emisor == emisor
    assert lectura.referencia == referencia
    assert lectura.concepto == concepto
    assert lectura.cuenta_destino == cuenta


def test_banco_destino_no_se_toma_como_emisor():
    lectura = comprobante.leer("Comprobante\nBanco destino: BBVA MEXICO\nClave de rastreo: ABC1234567890\nFecha: 01/12/2026\nMonto: $10.00", hoy=HOY)
    assert lectura.banco_emisor == "" and lectura.faltan == ("banco_emisor",)


def test_cuenta_origen_completa_da_el_banco():
    lectura = comprobante.leer(f"Cuenta de origen: {PADRE}\nClave de rastreo: ABC1234567890\nFecha: 01/12/2026\nMonto: $10.00", hoy=HOY)
    assert lectura.banco_emisor == "40012" and lectura.banco_emisor_por == "clabe"


def test_comision_e_iva_no_son_el_monto():
    lectura = comprobante.leer("BBVA\nComisión: $5.00\nIVA: $0.80\nTotal: $3,505.80\nImporte: $3,500.00", hoy=HOY)
    assert lectura.monto == 350000


def test_monto_suelto_solo_si_hay_uno():
    assert comprobante.leer("Enviaste $ 1,200.50 a Juan", hoy=HOY).monto == 120050
    assert comprobante.leer("Saldo $9,000.00\nEnviaste $100.00 y luego $200.00", hoy=HOY).monto is None


def test_fecha_de_consulta_no_gana():
    lectura = comprobante.leer("Fecha de impresión: 05/12/2026\nFecha de consulta: 04/12/2026\nRealizada el 30/11/2026", hoy=HOY)
    assert lectura.fecha == date(2026, 11, 30)


@pytest.mark.parametrize(
    "texto, esperada",
    [
        ("Fecha: 1 de diciembre del 2026", date(2026, 12, 1)), ("Fecha: 01/DIC/2026", date(2026, 12, 1)), ("Fecha: lunes, 30 de noviembre de 2026", date(2026, 11, 30)),
        ("Fecha: diciembre 1, 2026", date(2026, 12, 1)), ("Fecha: 2026/12/01", date(2026, 12, 1)), ("pagué el 28 nov", date(2026, 11, 28)),
        ("pagué el 30 de diciembre", date(2025, 12, 30)), ("pagué hoy", HOY), ("pagué ayer", date(2026, 12, 1)), ("Fecha: 31/02/2026", None),
    ],
)
def test_formatos_de_fecha(texto, esperada):
    assert comprobante.leer(texto, hoy=HOY).fecha == esperada


def test_referencia_larga_no_es_referencia_numerica():
    assert comprobante.leer("Referencia: 123456789012\nReferencia numérica: 765", hoy=HOY).referencia == "765"
    assert comprobante.leer("No. de referencia: 98765432101", hoy=HOY).referencia == ""


def test_texto_libre_de_la_familia():
    lectura = comprobante.leer("Ya pagué el 1 de diciembre $3,500 desde Nu, clave de rastreo NU39ABCD1234567890", hoy=HOY)
    assert (lectura.clave_rastreo, lectura.fecha, lectura.monto, lectura.banco_emisor) == ("NU39ABCD1234567890", date(2026, 12, 1), 350000, "40638")


def test_clave_sola_tecleada_por_recepcion():
    assert comprobante.leer("MBAN01002612010012345678", hoy=HOY).clave_rastreo == "MBAN01002612010012345678"
    assert comprobante.leer("7654321", hoy=HOY).clave_rastreo == ""


def test_faltantes_con_preguntas_sencillas():
    lectura = comprobante.leer("Clave de rastreo: MBAN01002612010012345678", hoy=HOY)
    assert lectura.faltan == ("fecha", "monto", "banco_emisor")
    assert lectura.preguntas == ("¿Qué día hiciste la transferencia?", "¿Cuánto transferiste?", "¿Desde qué banco o aplicación se envió el dinero?")
    assert not any("banxico" in p.lower() or "costo" in p.lower() for p in comprobante.PREGUNTAS.values())


def test_sin_clave_pero_con_referencia_no_pide_clave():
    lectura = comprobante.leer("BBVA\nReferencia numérica: 1234567\nFecha: 01/12/2026\nImporte: $3,500.00", hoy=HOY)
    assert lectura.faltan == ()


def test_completar_con_respuestas():
    lectura = comprobante.leer("Clave de rastreo: MBAN01002612010012345678", hoy=HOY)
    lista = comprobante.completar(lectura, {"fecha": "ayer", "monto": "3500", "banco_emisor": "bbva"}, hoy=HOY)
    assert (lista.fecha, lista.monto, lista.banco_emisor, lista.banco_emisor_por, lista.faltan) == (date(2026, 12, 1), 350000, "40012", "respuesta", ())
    assert comprobante.completar(lectura, {"banco_emisor": "mi banco"}).faltan == ("fecha", "monto", "banco_emisor")


def test_pdf_con_texto():
    lectura = comprobante.leer(pdf_de(BBVA.replace("••••", "****").splitlines()), hoy=HOY)
    assert lectura.legible and lectura.clave_rastreo == "MBAN01002612010012345678" and lectura.monto == 350000 and lectura.banco_emisor == "40012"


@pytest.mark.parametrize(
    "contenido, motivo",
    [
        (b"\x89PNG\r\n\x1a\n" + b"0" * 50, "imagen"), (b"\xff\xd8\xff\xe0" + b"0" * 50, "imagen"), (b"RIFF0000WEBPVP8 ", "imagen"),
        (b"\x00\x00\x00\x18ftypheic", "imagen"), (pdf_de([]), "pdf_sin_texto"), (b"%PDF-1.4 roto", "pdf_danado"), (b"\xff\xfe\x00basura", "formato"),
        (b"", "vacio"), (pdf_de(["Clave de rastreo: X1234567890"], clave="secreto"), "pdf_danado"),
    ],
)
def test_no_se_pudo_leer_pide_la_clave(contenido, motivo):
    lectura = comprobante.leer(contenido, hoy=HOY)
    assert not lectura.legible and lectura.motivo in (motivo, "pdf_sin_texto")
    assert lectura.faltan == comprobante.NECESARIOS and lectura.preguntas[0].startswith("¿Nos compartes la clave de rastreo?")


def test_preparar_consulta():
    otra = una_clabe("012", "18099999995678")
    lista = comprobante.preparar(comprobante.leer(BANORTE, hoy=HOY), [otra, NEGOCIO])
    assert lista.consulta == {
        "fecha": date(2026, 12, 1), "criterio": cep.RASTREO, "valor": "8846APR1202612010012345", "emisor": "40072",
        "receptor": "40012", "cuenta": otra, "monto_centavos": 350000,
    }
    elegida = comprobante.preparar(comprobante.leer(BANORTE.replace("5678", NEGOCIO[-5:-1]), hoy=HOY), [otra, NEGOCIO])
    assert elegida.consulta["cuenta"] == NEGOCIO and elegida.consulta["receptor"] == "40014"


def test_preparar_por_referencia_y_alertas():
    lectura = comprobante.leer("Spin by OXXO\nReferencia: 1234567\nFecha: 01/12/2026\nMonto: $3,500.00\nCuenta destino: ****0000", hoy=HOY)
    lista = comprobante.preparar(lectura, [NEGOCIO])
    assert lista.consulta["criterio"] == cep.REFERENCIA and lista.consulta["valor"] == "1234567"
    assert lista.alertas == ("cuenta_destino_distinta",)


def test_preparar_mismo_banco_por_marca_pregunta_el_banco():
    lectura = comprobante.leer("Santander\nClave de rastreo: ABC1234567890\nFecha: 01/12/2026\nMonto: $10.00", hoy=HOY)
    lista = comprobante.preparar(lectura, [NEGOCIO])
    assert lista.consulta is None and lista.faltan == ("banco_emisor",)
    etiquetado = comprobante.leer("Banco emisor: Santander\nClave de rastreo: ABC1234567890\nFecha: 01/12/2026\nMonto: $10.00", hoy=HOY)
    assert comprobante.preparar(etiquetado, [NEGOCIO]).alertas == ("mismo_banco",)


def test_preparar_sin_cuenta_del_negocio():
    lista = comprobante.preparar(comprobante.leer(BBVA, hoy=HOY), [])
    assert lista.consulta is None and lista.alertas == ("sin_cuenta_del_negocio",)
