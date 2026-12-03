"""Fase 18b, vuelta 3: una transferencia, un solo registro (contrato, sección 12, casos V1 a V10).

Cada prueba comprueba lo que importa: cuántos pagos vivos quedan y a quién, si el segundo (o tercer) movimiento
quedó ligado al grupo (`MISMO`, `mismo_que = raíz`) o por identificar sin pago, y el estado del comprobante.
`cep.consultar` siempre está sustituido; los temporizadores no corren.
"""
from collections import Counter
from datetime import timedelta

import pytest

from banco import conciliacion
from banco.models import MovimientoBancario
from cobros import libro

from .ayudas import (
    CLAVE, IMPORTE, OTRA_CLAVE, abono, csv_uno, del_comprobante, detenido, familia, fijar, fijar_topes, hoy, importar_carpeta, importar_csv,
    importar_pdf, ligado, pagos, pdf_uno, recibir, spei,
)

APLICADO = "aplicado"
POR_REVISAR = "por_revisar"
GRANDE = 10 ** 9


def colegiatura(titular):
    """El texto con el que llega por comprobante: matrícula dentro del concepto."""
    return {"concepto": f"COLEGIATURA {titular.matricula}"}


def otro_texto(titular):
    """El texto con el que la misma transferencia aparece en el CSV del banco: distinto, pero identifica al mismo alumno."""
    return "", f"pago de {titular.matricula} gracias"


# ---------- V1. Comprobante → PDF → CSV: un solo pago ----------

@pytest.mark.parametrize("texto_csv", ["mismo", "distinto"])
def test_v1_comprobante_luego_pdf_luego_csv_un_solo_pago(escuela, texto_csv):
    ana = escuela.ana
    c = recibir(escuela, abono(referencia=ana.matricula, concepto="colegiatura"))
    assert c.estado == APLICADO and c.titular == ana
    raiz = del_comprobante()
    oficial = pdf_uno(escuela.sup, referencia=ana.matricula, concepto="colegiatura", rastreo=CLAVE)
    assert ligado(oficial, raiz), "el PDF con el mismo rastreo se liga al grupo del comprobante"
    assert pagos() == Counter({"Ana": 1})

    referencia, concepto = (ana.matricula, "colegiatura") if texto_csv == "mismo" else otro_texto(ana)
    fila = csv_uno(escuela.sup, referencia, concepto)
    assert pagos() == Counter({"Ana": 1}), f"la tercera vía aplicó otra vez: {fila.estado}"
    if texto_csv == "mismo":
        assert ligado(fila, raiz), "regla A: referencia y concepto iguales a los del grupo, aunque el grupo ya esté confirmado por el PDF"
    else:
        assert detenido(fila) and fila.parecido_a_id == raiz.pk and fila.sugerencia == ana.matricula
    c.refresh_from_db()
    assert c.estado == APLICADO and c.titular == ana


# ---------- V2. PDF → comprobante → CSV: un solo pago ----------

@pytest.mark.parametrize("texto_csv", ["mismo", "distinto"])
def test_v2_pdf_luego_comprobante_luego_csv_un_solo_pago(escuela, texto_csv):
    ana = escuela.ana
    raiz = pdf_uno(escuela.sup, referencia=ana.matricula, concepto="colegiatura", rastreo=CLAVE)
    assert raiz.estado == MovimientoBancario.APLICADO and pagos() == Counter({"Ana": 1})

    c = recibir(escuela, abono(**colegiatura(ana)))
    assert ligado(del_comprobante(), raiz), "regla A por rastreo: el comprobante se liga al PDF"
    assert c.estado == APLICADO and c.titular == ana and pagos() == Counter({"Ana": 1})

    referencia, concepto = (ana.matricula, "colegiatura") if texto_csv == "mismo" else otro_texto(ana)
    fila = csv_uno(escuela.sup, referencia, concepto)
    assert pagos() == Counter({"Ana": 1}), f"el CSV aplicó otra vez: {fila.estado}"
    if texto_csv == "mismo":
        assert ligado(fila, raiz)
    else:
        assert detenido(fila) and fila.parecido_a_id == raiz.pk and fila.sugerencia == ana.matricula


# ---------- V3. CSV → PDF → comprobante tardío (retenido) → liberar: un solo pago ----------

def test_v3_csv_luego_pdf_luego_comprobante_tardio_y_liberar_un_solo_pago(escuela):
    ana, sup = escuela.ana, escuela.sup
    raiz = csv_uno(sup, ana.matricula, "colegiatura")
    assert raiz.estado == MovimientoBancario.APLICADO and pagos() == Counter({"Ana": 1})
    oficial = pdf_uno(sup, referencia=ana.matricula, concepto="colegiatura", rastreo=CLAVE)
    assert ligado(oficial, raiz)

    c = recibir(escuela, abono(**colegiatura(ana)))
    propio = del_comprobante()
    assert pagos() == Counter({"Ana": 1})
    if propio.retenido:  # hoy cae en el periodo del PDF y se retiene; liberarlo no debe pagar otra vez
        conciliacion.liberar(propio.importacion, sup)
    assert pagos() == Counter({"Ana": 1}), f"comprobante tardío aplicado otra vez: {c.motivo!r}"
    assert ligado(propio, raiz), "regla A: el rastreo del comprobante es el de un miembro del grupo (el PDF)"
    c.refresh_from_db()
    assert c.estado == APLICADO and c.titular == ana


# ---------- V4. liberar un retenido cuyo gemelo ya se aplicó: no paga otra vez ----------

def test_v4_liberar_comprobante_retenido_cuyo_gemelo_del_csv_ya_se_aplico(escuela):
    ana, sup = escuela.ana, escuela.sup
    fijar_topes(100)  # el comprobante se retiene por el tope del día
    c = recibir(escuela, abono(**colegiatura(ana)))
    propio = del_comprobante()
    assert c.estado == POR_REVISAR and propio.retenido and not pagos()
    fijar_topes(GRANDE)

    fila = csv_uno(sup, *otro_texto(ana))
    assert detenido(fila) and fila.parecido_a_id == propio.pk, "regla B: el grupo del comprobante está por identificar con sugerencia de Ana"
    conciliacion.confirmar(fila, ana, sup)  # quien concilia decide que la del CSV es la buena
    assert pagos() == Counter({"Ana": 1})

    conciliacion.liberar(propio.importacion, sup)
    assert pagos() == Counter({"Ana": 1}), "liberar aplicó otra vez la misma transferencia"
    assert detenido(propio) and propio.parecido_a_id == fila.pk and propio.sugerencia == ana.matricula
    c.refresh_from_db()
    assert c.estado == POR_REVISAR


def test_v4_liberar_csv_retenido_cuyo_gemelo_comprobante_ya_se_aplico(escuela):
    ana, sup = escuela.ana, escuela.sup
    fijar_topes(100)
    carpeta = importar_carpeta(f"pago de {ana.matricula} gracias")
    retenido = carpeta.lista.get()
    assert retenido.retenido and retenido.sugerencia == ana.matricula and not pagos()
    fijar_topes(GRANDE)

    c = recibir(escuela, abono(**colegiatura(ana)))
    propio = del_comprobante()
    assert c.estado == POR_REVISAR and detenido(propio) and propio.parecido_a_id == retenido.pk
    conciliacion.confirmar(propio, ana, sup)  # «si es otro pago, aplícala»: quien concilia decide
    c.refresh_from_db()
    assert c.estado == APLICADO and pagos() == Counter({"Ana": 1})

    conciliacion.liberar(carpeta, sup)
    assert pagos() == Counter({"Ana": 1}), "liberar aplicó el retenido aunque su gemelo del comprobante ya estaba aplicado"
    assert detenido(retenido) and retenido.parecido_a_id == propio.pk


# ---------- V5. Fechas: comprobante D; estado de cuenta D+1, D+3 (se detiene) y D+4 (otra transferencia) ----------

def test_v5_ventana_de_fabrica_es_de_3_dias(escuela):
    from configuracion.models import parametro

    assert parametro("dias_tolerancia_transferencia") == 3


@pytest.mark.parametrize("texto_csv", ["mismo", "distinto"])
@pytest.mark.parametrize("despues", [1, 3, 4])
def test_v5_comprobante_d_y_estado_de_cuenta_dias_despues(escuela, despues, texto_csv):
    ana = escuela.ana
    dia = hoy() - timedelta(days=4)
    c = recibir(escuela, abono(referencia=ana.matricula, concepto="colegiatura", dia=dia), dia=dia)
    raiz = del_comprobante()
    assert c.estado == APLICADO and raiz.fecha == dia and pagos() == Counter({"Ana": 1})

    referencia, concepto = (ana.matricula, "colegiatura") if texto_csv == "mismo" else otro_texto(ana)
    fila = csv_uno(escuela.sup, referencia, concepto, dia=dia + timedelta(days=despues))
    if despues <= 3:
        assert pagos() == Counter({"Ana": 1}), f"D+{despues} dentro de la ventana de 3 días: se aplicó dos veces"
        if texto_csv == "mismo":
            assert ligado(fila, raiz)
        else:
            assert detenido(fila) and fila.parecido_a_id == raiz.pk
    else:
        fila.refresh_from_db()
        assert pagos() == Counter({"Ana": 2}) and fila.estado == MovimientoBancario.APLICADO and fila.parecido_a_id is None, "D+4 queda fuera de la ventana: es otra transferencia"


def test_v5_la_ventana_se_lee_del_parametro(escuela):
    """Con la ventana en 0, un día de diferencia ya es otra transferencia."""
    ana = escuela.ana
    fijar("dias_tolerancia_transferencia", 0)
    dia = hoy() - timedelta(days=1)
    recibir(escuela, abono(**colegiatura(ana), dia=dia), dia=dia)
    fila = csv_uno(escuela.sup, *otro_texto(ana), dia=hoy())
    fila.refresh_from_db()
    assert pagos() == Counter({"Ana": 2}) and fila.estado == MovimientoBancario.APLICADO
    from configuracion.models import parametro

    assert parametro("dias_tolerancia_transferencia") == 0


# ---------- V6. Pendiente sugerido o propuesto a un hermano y comprobante del otro: no se aplica solo ----------

def test_v6_pendiente_sugerido_a_un_hermano_y_comprobante_del_otro(escuela):
    ana, sup = escuela.ana, escuela.sup
    beto = escuela.alumno("Beto")
    familia(ana, beto)
    fijar_topes(100)
    carpeta = importar_carpeta(f"pago de {beto.matricula} gracias")
    pendiente = carpeta.lista.get()
    assert pendiente.retenido and pendiente.sugerencia == beto.matricula
    fijar_topes(GRANDE)

    c = recibir(escuela, abono(**colegiatura(ana)))
    propio = del_comprobante()
    assert not pagos(), f"comprobante del hermano aplicado solo: {c.estado}"
    assert c.estado == POR_REVISAR and c.motivo == conciliacion.texto_parecido(pendiente)
    assert detenido(propio) and propio.parecido_a_id == pendiente.pk and propio.sugerencia == ana.matricula

    conciliacion.liberar(carpeta, sup)  # al liberar, el guardián ve el comprobante pendiente de la hermana
    assert not pagos(), "al liberar quedaron pagos de la misma transferencia sin que nadie decidiera"
    assert detenido(pendiente)


def test_v6_pendiente_propuesto_a_un_hermano_y_comprobante_del_otro(escuela):
    ana, sup = escuela.ana, escuela.sup
    beto = escuela.alumno("Beto")
    familia(ana, beto)
    pendiente = csv_uno(sup, "", "transferencia recibida")
    assert detenido(pendiente) and not pendiente.sugerencia
    conciliacion.proponer(pendiente, beto, escuela.personas["op"])

    c = recibir(escuela, abono(**colegiatura(ana)))
    propio = del_comprobante()
    assert not pagos(), f"comprobante aplicado aunque el pendiente estaba propuesto al hermano: {c.estado}"
    assert c.estado == POR_REVISAR and detenido(propio) and propio.parecido_a_id == pendiente.pk


# ---------- V7. Dos alumnos de familias distintas, mismo importe y día: los dos se aplican ----------

@pytest.mark.parametrize("primero", ["comprobante", "csv"])
def test_v7_familias_distintas_mismo_importe_y_dia_se_aplican_los_dos(escuela, primero):
    ana, sup = escuela.ana, escuela.sup
    carla = escuela.alumno("Carla")
    familia(ana)
    familia(carla)

    def por_comprobante():
        return recibir(escuela, abono(**colegiatura(ana)))

    def por_csv():
        return csv_uno(sup, *otro_texto(carla))

    if primero == "comprobante":
        c, fila = por_comprobante(), por_csv()
    else:
        fila, c = por_csv(), por_comprobante()
    c.refresh_from_db()
    fila.refresh_from_db()
    assert pagos() == Counter({"Ana": 1, "Carla": 1})
    assert c.estado == APLICADO and c.titular == ana
    assert fila.estado == MovimientoBancario.APLICADO and fila.parecido_a_id is None and fila.mismo_que_id is None


# ---------- V8. Dos transferencias reales iguales, misma familia, rastreos distintos ----------

def test_v8_dos_transferencias_de_la_misma_familia_con_rastreos_distintos(escuela):
    ana, sup = escuela.ana, escuela.sup
    beto = escuela.alumno("Beto")
    familia(ana, beto)
    c = recibir(escuela, abono(clave=CLAVE, **colegiatura(ana)))
    raiz_ana = del_comprobante()
    assert c.estado == APLICADO and c.titular == ana

    oficial = importar_pdf(sup, [
        spei(hoy().day, IMPORTE, concepto=f"COLEGIATURA {ana.matricula}", rastreo=CLAVE),
        spei(hoy().day, IMPORTE, referencia=beto.matricula, concepto="colegiatura", rastreo=OTRA_CLAVE),
    ])
    del_pdf = {m.rastreo: m for m in oficial.lista.all()}
    assert ligado(del_pdf[CLAVE], raiz_ana)
    raiz_beto = del_pdf[OTRA_CLAVE]
    raiz_beto.refresh_from_db()
    assert raiz_beto.estado == MovimientoBancario.APLICADO, "rastreo distinto: es otra transferencia y se aplica"
    assert pagos() == Counter({"Ana": 1, "Beto": 1})

    archivo = importar_csv(sup, [(hoy(), "", f"pago de {ana.matricula} gracias", IMPORTE), (hoy(), "", f"pago de {beto.matricula} gracias", IMPORTE)])
    assert pagos() == Counter({"Ana": 1, "Beto": 1}), "las filas del CSV sin rastreo aplicaron un pago nuevo"
    for fila in archivo.lista.all():
        assert detenido(fila), f"la fila del CSV sin rastreo debe quedar para revisar: {fila.estado}"
        assert fila.parecido_a_id in (raiz_ana.pk, raiz_beto.pk)


# ---------- V9. Ligar a mano ----------

def _parecido_al_comprobante(escuela):
    ana = escuela.ana
    c = recibir(escuela, abono(**colegiatura(ana)))
    raiz = del_comprobante()
    fila = csv_uno(escuela.sup, *otro_texto(ana))
    assert c.estado == APLICADO and detenido(fila) and fila.parecido_a_id == raiz.pk
    return c, raiz, fila


def test_v9_ligar_a_mano_contra_un_movimiento_no_es_cobro_se_rechaza(escuela):
    sup = escuela.sup
    c, raiz, fila = _parecido_al_comprobante(escuela)
    raiz.refresh_from_db()
    libro.revertir_pago(raiz.pago, "Se aplicó por error", sup)
    conciliacion.no_es_cobro(raiz, "Era otra cosa", sup)
    with pytest.raises(conciliacion.ErrorConciliacion):
        conciliacion.ligar_a_mano(fila, sup)
    assert detenido(fila) and fila.mismo_que_id is None, "un abono real quedó escondido como «mismo» de un movimiento descartado"
    assert not pagos()


def test_v9_ligar_a_mano_contra_un_grupo_ya_confirmado_por_pdf_se_permite(escuela):
    ana, sup = escuela.ana, escuela.sup
    c = recibir(escuela, abono(**colegiatura(ana)))
    raiz = del_comprobante()
    oficial = pdf_uno(sup, **colegiatura(ana), rastreo=CLAVE)
    assert ligado(oficial, raiz)
    fila = csv_uno(sup, *otro_texto(ana))
    assert detenido(fila) and fila.parecido_a_id == raiz.pk and pagos() == Counter({"Ana": 1})

    conciliacion.ligar_a_mano(fila, sup)
    assert ligado(fila, raiz), "el grupo confirmado por el PDF sigue vivo y no tiene la vía CSV: se liga"
    assert pagos() == Counter({"Ana": 1})
    c.refresh_from_db()
    assert c.estado == APLICADO and c.titular == ana


# ---------- V10. Mismo rastreo con otro importe: no se aplica ----------

def test_v10_pdf_con_el_rastreo_del_comprobante_y_otro_importe(escuela):
    ana = escuela.ana
    c = recibir(escuela, abono(**colegiatura(ana)))
    assert c.estado == APLICADO
    otro = pdf_uno(escuela.sup, referencia=ana.matricula, concepto="colegiatura", rastreo=CLAVE, importe=IMPORTE + 10000)
    assert pagos() == Counter({"Ana": 1}), f"mismo rastreo con otro importe se aplicó: {otro.estado}"
    assert detenido(otro) and otro.posible_duplicado


def test_v10_comprobante_con_el_rastreo_del_pdf_y_otro_importe(escuela):
    ana = escuela.ana
    raiz = pdf_uno(escuela.sup, referencia=ana.matricula, concepto="colegiatura", rastreo=CLAVE, importe=IMPORTE + 10000)
    assert raiz.estado == MovimientoBancario.APLICADO and pagos() == Counter({"Ana": 1})
    c = recibir(escuela, abono(**colegiatura(ana)))
    assert pagos() == Counter({"Ana": 1}), f"mismo rastreo con otro importe se aplicó: {c.estado}"
    assert c.estado == POR_REVISAR
    propio = del_comprobante()
    assert detenido(propio) and propio.posible_duplicado and propio.importe == IMPORTE
