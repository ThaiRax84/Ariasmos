"""Fase 18b, vuelta 3: una transferencia, un solo registro (contrato, secciones 12, 12-bis, 12-ter y 12-quater, casos V1 a V20).

Cada prueba comprueba lo que importa: cuántos pagos vivos quedan y a quién, si el segundo (o tercer) movimiento
quedó ligado al grupo (`MISMO`, `mismo_que = raíz`) o por identificar sin pago, y el estado del comprobante.
`cep.consultar` siempre está sustituido; los temporizadores no corren.
"""
from collections import Counter
from datetime import timedelta

import pytest

from banco import conciliacion
from banco.models import MovimientoBancario, ReglaPagador
from cobros import libro

from .ayudas import (
    CLAVE, CUENTA_PAGADOR, IMPORTE, OTRA_CLAVE, abono, aplicar_a_mano, aplicar_en_cola, csv_uno, del_comprobante, detenido, familia, fijar,
    fijar_topes, hoy, importar_carpeta, importar_csv, importar_pdf, ligado, pagos, pdf_uno, recibir, spei,
)
from .ayudas import cliente, reverse

APLICADO = "aplicado"
POR_REVISAR = "por_revisar"
GRANDE = 10 ** 9


def colegiatura(titular):
    """El texto con el que llega por comprobante: matrícula dentro del concepto."""
    return {"concepto": f"COLEGIATURA {titular.matricula}"}


def otro_texto(titular):
    """El texto con el que la misma transferencia aparece en el CSV del banco: distinto, pero identifica al mismo alumno."""
    return "", f"pago de {titular.matricula} gracias"


def parecido(movimiento, raiz):
    """Regla B: por identificar sin pago, `parecido_a` = la raíz y el motivo de `texto_parecido` guardado en el movimiento."""
    raiz.refresh_from_db()
    return detenido(movimiento) and movimiento.parecido_a_id == raiz.pk and movimiento.motivo == conciliacion.texto_parecido(raiz)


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
        # 12-quater: la fila coincide por texto con el PDF (otro estado de cuenta), no con el comprobante; misma fecha, Ana y fila única.
        assert ligado(fila, raiz), "regla A.2 entre estados de cuenta: texto igual al del PDF del grupo, aunque el grupo ya esté confirmado"
    else:
        assert parecido(fila, raiz) and fila.sugerencia == ana.matricula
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
        assert ligado(fila, raiz), "regla A.2 entre estados de cuenta: misma fecha y mismo texto que el PDF raíz"
    else:
        assert parecido(fila, raiz) and fila.sugerencia == ana.matricula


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
    assert parecido(fila, propio), "regla B: el grupo del comprobante está por identificar con sugerencia de Ana"
    aplicar_a_mano(sup, fila, ana, es_otro_pago=True)  # quien concilia decide que la del CSV es la buena
    assert pagos() == Counter({"Ana": 1})

    conciliacion.liberar(propio.importacion, sup)
    assert pagos() == Counter({"Ana": 1}), "liberar aplicó otra vez la misma transferencia"
    assert parecido(propio, fila) and propio.sugerencia == ana.matricula
    c.refresh_from_db()
    assert c.estado == POR_REVISAR and c.motivo == conciliacion.texto_parecido(fila)


def test_v4_liberar_csv_retenido_cuyo_gemelo_comprobante_ya_se_aplico(escuela):
    ana, sup = escuela.ana, escuela.sup
    fijar_topes(100)
    carpeta = importar_carpeta(f"pago de {ana.matricula} gracias")
    retenido = carpeta.lista.get()
    assert retenido.retenido and retenido.sugerencia == ana.matricula and not pagos()
    fijar_topes(GRANDE)

    c = recibir(escuela, abono(**colegiatura(ana)))
    propio = del_comprobante()
    assert c.estado == POR_REVISAR and parecido(propio, retenido)
    aplicar_a_mano(sup, propio, ana, es_otro_pago=True)  # «si es otro pago, aplícala»: quien concilia decide
    c.refresh_from_db()
    assert c.estado == APLICADO and pagos() == Counter({"Ana": 1})

    conciliacion.liberar(carpeta, sup)
    assert pagos() == Counter({"Ana": 1}), "liberar aplicó el retenido aunque su gemelo del comprobante ya estaba aplicado"
    assert parecido(retenido, propio)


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
        # 12-bis: con fecha distinta y sin rastreo igual nunca se liga en silencio, aunque el texto sea igual: se detiene.
        assert pagos() == Counter({"Ana": 1}), f"D+{despues} dentro de la ventana de 3 días: se aplicó dos veces"
        assert parecido(fila, raiz) and fila.mismo_que_id is None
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


@pytest.mark.parametrize("ventana,dias,se_liga", [(3, 5, True), (0, 1, True), (3, 7, True), (3, 8, False)])
def test_v5_mismo_rastreo_liga_hasta_7_dias_sin_depender_de_la_ventana(escuela, ventana, dias, se_liga):
    """12-ter A.1: con la misma clave de rastreo se liga a 7 días o menos, sea cual sea la ventana; a 8 queda posible duplicado."""
    ana = escuela.ana
    fijar("dias_tolerancia_transferencia", ventana)
    dia = hoy() - timedelta(days=dias)
    recibir(escuela, abono(**colegiatura(ana), dia=dia), dia=dia)
    raiz = del_comprobante()
    oficial = pdf_uno(escuela.sup, concepto="texto del banco", rastreo=CLAVE)
    assert pagos() == Counter({"Ana": 1}), f"mismo rastreo a {dias} días se aplicó otra vez: {oficial.estado}"
    if se_liga:
        assert ligado(oficial, raiz)
    else:
        assert detenido(oficial) and oficial.posible_duplicado and oficial.parecido_a_id == raiz.pk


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
    assert parecido(propio, pendiente) and propio.sugerencia == ana.matricula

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
    assert c.estado == POR_REVISAR and parecido(propio, pendiente)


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
        assert parecido(fila, raiz_ana), "con dos grupos parecidos, `parecido_a` es la raíz más antigua"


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


def test_v9_ligar_a_mano_contra_una_raiz_con_el_pago_cancelado_se_permite(escuela):
    sup = escuela.sup
    c, raiz, fila = _parecido_al_comprobante(escuela)
    raiz.refresh_from_db()
    libro.revertir_pago(raiz.pago, "Se aplicó por error", sup)
    assert detenido(raiz) and not pagos()
    conciliacion.ligar_a_mano(fila, sup)
    assert ligado(fila, raiz), "la raíz con el pago cancelado queda por identificar: sigue viva y se puede ligar"
    assert not pagos()


def test_v9_ligar_a_mano_contra_un_grupo_ya_confirmado_por_pdf_se_permite(escuela):
    ana, sup = escuela.ana, escuela.sup
    c = recibir(escuela, abono(**colegiatura(ana)))
    raiz = del_comprobante()
    oficial = pdf_uno(sup, **colegiatura(ana), rastreo=CLAVE)
    assert ligado(oficial, raiz)
    fila = csv_uno(sup, *otro_texto(ana))
    assert parecido(fila, raiz) and pagos() == Counter({"Ana": 1})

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


# ---------- V11. La misma vía con huella distinta (otra importación): no hay segundo pago ----------

@pytest.mark.parametrize("vias", ["csv_y_csv_con_descripcion", "carpeta_y_manual", "manual_y_carpeta"])
def test_v11_el_mismo_archivo_por_otra_importacion_no_paga_otra_vez(escuela, vias):
    ana, sup = escuela.ana, escuela.sup
    referencia, concepto = otro_texto(ana)
    if vias == "carpeta_y_manual":
        primero = importar_carpeta(concepto).lista.get()
    else:
        primero = csv_uno(sup, referencia, concepto)
    primero.refresh_from_db()
    assert primero.estado == MovimientoBancario.APLICADO and pagos() == Counter({"Ana": 1})

    if vias == "csv_y_csv_con_descripcion":
        segundo = csv_uno(sup, referencia, concepto, descripcion="ABONO SPEI RECIBIDO")
    elif vias == "carpeta_y_manual":
        segundo = csv_uno(sup, referencia, concepto)
    else:
        carpeta = importar_carpeta(concepto)
        segundo = carpeta.lista.get()
        if segundo.retenido:  # si además se retuvo, liberarlo tampoco paga
            conciliacion.liberar(carpeta, sup)
    assert segundo.huella != primero.huella
    assert pagos() == Counter({"Ana": 1}), f"la misma transferencia por la misma vía, en otra importación, se aplicó otra vez: {segundo.estado}"
    assert parecido(segundo, primero) and segundo.mismo_que_id is None


# ---------- V12. Raíz con el pago cancelado y luego el CSV de esa transferencia: no se aplica solo ----------

@pytest.mark.parametrize("texto_csv", ["mismo", "distinto"])
def test_v12_raiz_con_pago_cancelado_y_luego_el_csv(escuela, texto_csv):
    ana, sup = escuela.ana, escuela.sup
    c = recibir(escuela, abono(referencia=ana.matricula, concepto="colegiatura"))
    raiz = del_comprobante()
    assert c.estado == APLICADO
    libro.revertir_pago(raiz.pago, "Se aplicó por error", sup)
    raiz.refresh_from_db()
    assert raiz.estado == MovimientoBancario.POR_IDENTIFICAR and raiz.sugerencia == ana.matricula, "al cancelar, la raíz conserva la matrícula como sugerencia"

    referencia, concepto = (ana.matricula, "colegiatura") if texto_csv == "mismo" else otro_texto(ana)
    fila = csv_uno(sup, referencia, concepto)
    assert not pagos(), f"tras cancelar el pago, el CSV de la misma transferencia se aplicó solo: {fila.estado}"
    # 12-quater: por texto nunca se liga en silencio con un comprobante; la raíz cancelada conserva la sugerencia y detiene.
    assert parecido(fila, raiz) and fila.mismo_que_id is None


# ---------- V13. Misma cuenta del pagador, el CSV lo atribuiría a OTRA familia: no se aplica solo ----------

@pytest.mark.parametrize("como", ["por_matricula", "por_regla_de_pagador"])
def test_v13_misma_cuenta_del_pagador_y_otra_familia(escuela, como):
    ana, sup = escuela.ana, escuela.sup
    carla = escuela.alumno("Carla")
    familia(ana)
    familia(carla)
    c = recibir(escuela, abono(**colegiatura(ana)))
    raiz = del_comprobante()
    assert c.estado == APLICADO and raiz.cuenta_pagador == CUENTA_PAGADOR

    if como == "por_matricula":
        concepto = f"pago de {carla.matricula} gracias"
    else:
        # La cuenta del pagador quedó como confiable de la otra familia: el CSV sin matrícula se atribuiría solo a Carla.
        fijar("aplicar_solo_por_pagador", 1)
        ReglaPagador.objects.update_or_create(
            cuenta_pagador=CUENTA_PAGADOR, defaults={"titular": carla, "familia_id": carla.familia_id, "confirmaciones": 9, "activa": True, "ultima_vez": c.aviso_en},
        )
        concepto = "transferencia recibida"
    fila_datos = {"referencia": "", "concepto": concepto, "importe": IMPORTE, "cuenta_pagador": CUENTA_PAGADOR}
    decision, extra = conciliacion.destino({**fila_datos, "sentido": "abono", "clase": "archivo", "fecha": hoy().isoformat()}, raiz.cuenta)
    assert decision == "automatica" and extra.matricula == carla.matricula, "precondición: con certeza alta el CSV iría a la otra familia"

    fila = importar_carpeta(concepto, cuenta_pagador=CUENTA_PAGADOR).lista.get()
    assert pagos() == Counter({"Ana": 1}), f"la misma cuenta del pagador se aplicó sola a otra familia: {fila.estado}"
    assert parecido(fila, raiz)


# ---------- V14. Aplicar a mano un movimiento con parecido ----------

def test_v14_aplicar_a_mano_con_parecido_pide_es_otro_pago(escuela):
    ana, sup = escuela.ana, escuela.sup
    c = recibir(escuela, abono(**colegiatura(ana)))
    raiz = del_comprobante()
    fila = csv_uno(sup, *otro_texto(ana))
    assert parecido(fila, raiz) and pagos() == Counter({"Ana": 1})

    aplicar_a_mano(sup, fila, ana)
    assert detenido(fila) and pagos() == Counter({"Ana": 1}), "sin «es otro pago» el servidor no aplica: regresa el aviso"
    aplicar_en_cola(sup, fila)
    assert detenido(fila) and pagos() == Counter({"Ana": 1}), "«aplicar los elegidos» de la cola tampoco aplica un movimiento con parecido"

    aplicar_a_mano(sup, fila, ana, es_otro_pago=True)
    fila.refresh_from_db()
    assert fila.estado == MovimientoBancario.APLICADO and pagos() == Counter({"Ana": 2}), "con «es otro pago» la persona decide y se aplica"


# ---------- V15. Segundo pago real de la misma familia dos días después ----------

@pytest.mark.parametrize("primero", ["comprobante", "csv"])
def test_v15_segundo_pago_real_dos_dias_despues_no_se_liga_en_silencio(escuela, primero):
    ana, sup = escuela.ana, escuela.sup
    dia = hoy() - timedelta(days=2)
    if primero == "comprobante":
        recibir(escuela, abono(referencia=ana.matricula, concepto="colegiatura", dia=dia), dia=dia)
        raiz = del_comprobante()
    else:
        raiz = csv_uno(sup, ana.matricula, "colegiatura", dia=dia)
    raiz.refresh_from_db()
    assert raiz.estado == MovimientoBancario.APLICADO and pagos() == Counter({"Ana": 1})

    fila = csv_uno(sup, ana.matricula, "colegiatura", dia=hoy())
    assert fila.mismo_que_id is None, "mismo texto con otra fecha y sin rastreo: nunca se liga en silencio"
    if primero == "comprobante":
        assert parecido(fila, raiz) and pagos() == Counter({"Ana": 1})
        aplicar_a_mano(sup, fila, ana, es_otro_pago=True)
    fila.refresh_from_db()
    assert fila.estado == MovimientoBancario.APLICADO and pagos() == Counter({"Ana": 2}), "el segundo pago real queda acreditado"
    if primero != "comprobante":
        assert fila.parecido_a_id is None, "dos filas de la misma vía con fechas distintas son transferencias distintas: se aplica sola, sin aviso"


# ---------- V16. Comprobante con la matrícula de otra familia, corregido a mano, y luego el CSV ----------

@pytest.mark.parametrize("como", ["se_aplico_al_otro", "quedo_por_revisar"])
def test_v16_comprobante_corregido_a_mano_y_csv_con_la_matricula_equivocada(escuela, como):
    ana, sup = escuela.ana, escuela.sup
    beto = escuela.alumno("Beto")
    familia(ana)
    familia(beto)
    if como == "quedo_por_revisar":  # la cuenta del pagador es confiable de Ana: la matrícula de Beto la contradice
        fijar("aplicar_solo_por_pagador", 1)
        from django.utils import timezone

        ReglaPagador.objects.create(cuenta_pagador=CUENTA_PAGADOR, titular=ana, familia_id=ana.familia_id, confirmaciones=9, ultima_vez=timezone.now())
    c = recibir(escuela, abono(referencia=beto.matricula, concepto="colegiatura"))
    raiz = del_comprobante()
    if raiz.estado == MovimientoBancario.APLICADO:
        assert como == "se_aplico_al_otro" and raiz.pago.titular == beto
        libro.revertir_pago(raiz.pago, "Era de Ana: escribió mal la matrícula", sup)
    assert detenido(raiz)
    aplicar_a_mano(sup, raiz, ana, es_otro_pago=True)  # la persona lo corrige a la familia correcta
    assert pagos() == Counter({"Ana": 1})

    fila = csv_uno(sup, beto.matricula, "colegiatura")
    assert pagos() == Counter({"Ana": 1}), f"la misma transferencia se aplicó sola a la otra familia: {fila.estado}"
    assert parecido(fila, raiz), "la matrícula de Beto en el texto del comprobante es una identidad del grupo"


# ---------- V17. Dos transferencias reales iguales de la misma familia el mismo día ----------

@pytest.mark.parametrize("primero", ["csv_de_la_manana", "comprobante"])
def test_v17_dos_transferencias_iguales_de_la_misma_familia_el_mismo_dia(escuela, primero):
    ana, sup = escuela.ana, escuela.sup
    if primero == "csv_de_la_manana":
        raiz = csv_uno(sup, ana.matricula, "colegiatura")
        c = recibir(escuela, abono(referencia=ana.matricula, concepto="colegiatura"))
        nuevo = del_comprobante()
        assert c.estado == POR_REVISAR and c.motivo == conciliacion.texto_parecido(raiz)
    else:
        c = recibir(escuela, abono(referencia=ana.matricula, concepto="colegiatura"))
        raiz = del_comprobante()
        nuevo = csv_uno(sup, ana.matricula, "colegiatura")  # CSV parcial: solo trae la otra transferencia
    assert pagos() == Counter({"Ana": 1})
    assert nuevo.mismo_que_id is None, "por texto nunca se liga en silencio con un comprobante: se escondería un pago real"
    assert parecido(nuevo, raiz)

    aplicar_a_mano(sup, nuevo, ana, es_otro_pago=True)  # la persona sabe que son dos
    assert pagos() == Counter({"Ana": 2})
    c.refresh_from_db()
    assert c.estado == APLICADO and c.titular == ana


# ---------- V18. 30 familias, concepto genérico, 10 con comprobante, CSV con las 30 ----------

def rastreo_de(i):
    return f"MBAN0100261203{i:010d}"


def pagador_de(i):
    return f"0121800{i + 1:011d}"


def test_v18_treinta_familias_diez_con_comprobante(escuela):
    sup = escuela.sup
    alumnos = [escuela.ana] + [escuela.alumno(f"Familia{i:02d}") for i in range(1, 30)]
    for alumno in alumnos:
        familia(alumno)
    raices = {}
    for i in range(10):
        c = recibir(escuela, abono(clave=rastreo_de(i), referencia=alumnos[i].matricula, concepto="colegiatura", cuenta=pagador_de(i)), clave=rastreo_de(i))
        assert c.estado == APLICADO and c.titular == alumnos[i]
        raices[alumnos[i].matricula] = del_comprobante(rastreo_de(i))
    assert sum(pagos().values()) == 10

    archivo = importar_csv(sup, [(hoy(), a.matricula, "colegiatura", IMPORTE) for a in alumnos])
    filas = list(archivo.lista.all())
    aplicadas = [f for f in filas if f.estado == MovimientoBancario.APLICADO]
    detenidas = [f for f in filas if f.estado == MovimientoBancario.POR_IDENTIFICAR]
    assert len(aplicadas) == 20 and len(detenidas) == 10, f"{len(aplicadas)} aplicadas solas y {len(detenidas)} detenidas"
    assert {f.referencia for f in aplicadas} == {a.matricula for a in alumnos[10:]}
    for f in detenidas:
        assert f.pago_id is None and f.mismo_que_id is None
        assert f.parecido_a_id == raices[f.referencia].pk, "cada fila detenida apunta al grupo de SU familia"
    ajenos = [f.pk for f in filas if f.parecido_a_id and (f.referencia not in raices or f.parecido_a_id != raices[f.referencia].pk)]
    assert not ajenos, f"filas con aviso hacia un grupo de otra familia: {ajenos}"
    assert sum(pagos().values()) == 30 and set(pagos().values()) == {1}

    for f in detenidas:
        cliente(sup).post(reverse("conciliacion:mismo", args=[f.pk]))  # «Es el mismo movimiento»
        assert ligado(f, raices[f.referencia])
    assert sum(pagos().values()) == 30 and set(pagos().values()) == {1}, "tras resolver: 30 pagos, nunca 40"


# ---------- V19. Raíz «no es cobro» y después el estado de cuenta o un comprobante ----------

def test_v19_no_es_cobro_y_luego_el_pdf_con_el_mismo_rastreo_se_liga_sin_pago(escuela):
    ana, sup = escuela.ana, escuela.sup
    recibir(escuela, abono(**colegiatura(ana)))
    raiz = del_comprobante()
    libro.revertir_pago(raiz.pago, "La devolvimos", sup)
    conciliacion.no_es_cobro(MovimientoBancario.objects.get(pk=raiz.pk), "Devuelta al papá", sup)
    oficial = pdf_uno(sup, concepto=f"SPEI {ana.matricula}", rastreo=CLAVE)
    assert ligado(oficial, raiz) and not pagos()


def test_v19_no_es_cobro_y_luego_el_csv_con_la_misma_matricula_se_detiene(escuela):
    ana, sup = escuela.ana, escuela.sup
    recibir(escuela, abono(**colegiatura(ana)))
    raiz = del_comprobante()
    libro.revertir_pago(raiz.pago, "La devolvimos", sup)
    conciliacion.no_es_cobro(MovimientoBancario.objects.get(pk=raiz.pk), "Devuelta al papá", sup)
    fila = csv_uno(sup, *otro_texto(ana))
    assert not pagos(), f"la transferencia «no es cobro» se aplicó sola por el CSV: {fila.estado}"
    assert parecido(fila, raiz)


def test_v19_no_es_cobro_y_luego_el_comprobante_con_esa_clave(escuela):
    ana, sup = escuela.ana, escuela.sup
    raiz = pdf_uno(sup, referencia=ana.matricula, concepto="colegiatura", rastreo=CLAVE)
    libro.revertir_pago(raiz.pago, "La devolvimos", sup)
    conciliacion.no_es_cobro(MovimientoBancario.objects.get(pk=raiz.pk), "Devuelta al papá", sup)
    c = recibir(escuela, abono(**colegiatura(ana)))
    assert not pagos()
    assert c.estado == POR_REVISAR and c.motivo == 'Ese movimiento se marcó como "no es cobro" en Conciliación.'


# ---------- V20. Un alumno que cambia de familia entre una vía y la otra ----------

@pytest.mark.parametrize("quien", ["el_del_pago", "el_del_texto"])
def test_v20_alumno_que_cambia_de_familia_entre_vias(escuela, quien):
    from titulares.models import Familia, Titular

    ana, sup = escuela.ana, escuela.sup
    beto = escuela.alumno("Beto")
    familia(ana, beto)
    c = recibir(escuela, abono(**colegiatura(ana)))
    raiz = del_comprobante()
    if quien == "el_del_pago":  # la persona lo aplicó al hermano y después el hermano cambia de familia
        libro.revertir_pago(raiz.pago, "Era para Beto", sup)
        aplicar_a_mano(sup, raiz, beto, es_otro_pago=True)
        Titular.objects.filter(pk=beto.pk).update(familia=Familia.objects.create(nombre="Familia ficticia nueva"))
        esperado = Counter({"Beto": 1})
    else:  # Ana cambia de familia después de pagar
        Titular.objects.filter(pk=ana.pk).update(familia=Familia.objects.create(nombre="Familia ficticia nueva"))
        esperado = Counter({"Ana": 1})
    assert pagos() == esperado
    fila = csv_uno(sup, *otro_texto(ana))
    assert pagos() == esperado, f"una transferencia, dos pagos: {pagos()}"
    assert parecido(fila, raiz)
