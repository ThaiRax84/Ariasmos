import random

import pytest

from facturas.identificadores import (TABLA_CURP, TABLA_RFC, digito_curp, digito_rfc, limpiar, revisar_curp, revisar_rfc)

RFC_PUBLICOS = [
    "EKU9003173C9", "IIA040805DZ4", "XOJI740919U48", "CACX7605101P8", "JES900109Q90", "URE180429TM6",
    "H&E951128469", "KIJ0906199R1", "WERX631016S30", "XIQB891116QE4", "MISC491214B86", "FUNK671228PH6",
    "IVD920810GU2", "SAT970701NN3", "XIA190128J61", "IXS7607092R5", "KAHO641101B39", "L&O950913MSA",
    "OÑO120726RX3", "ZUÑ920208KL4", "XAMA620210DQ5", "S&S051221SE2",
]
CURP_PUBLICAS = ["HEGG560427MVZRRL04"]


@pytest.mark.parametrize("rfc", RFC_PUBLICOS)
def test_rfc_publicos(rfc):
    r = revisar_rfc(rfc)
    assert r["forma"], rfc
    assert r["digito"], (rfc, digito_rfc(rfc[:-1]))


@pytest.mark.parametrize("curp", CURP_PUBLICAS)
def test_curp_publicas(curp):
    assert revisar_curp(curp) == {"valor": curp, "forma": True, "digito": True}


def test_genericos_y_limpieza():
    assert revisar_rfc(" xaxx-010101 000 ")["digito"]
    assert revisar_rfc("XEXX010101000")["digito"]
    assert limpiar(" abc-1 2\t") == "ABC12"
    assert revisar_rfc("")["forma"] is False and revisar_rfc(None)["forma"] is False
    assert revisar_curp("")["forma"] is False


def test_forma_invalida():
    for malo in ["EKU900317", "EKU90031733C9X", "EKU9013173C9", "1KU9003173C9", "EKU9003173C?", "<script>"]:
        assert revisar_rfc(malo)["forma"] is False, malo
    for malo in ["HEGG561327MVZRRL04", "HEGG560427ZVZRRL04", "HEGG560427MXXRRL04", "HEGG560427MVZARL04", "HEGG560427MVZRRL0"]:
        assert revisar_curp(malo)["forma"] is False, malo


def test_un_caracter_cambiado_se_escapa_solo_cuando_la_teoria_lo_dice():
    azar = random.Random(7)
    escapes = total = 0
    for rfc in RFC_PUBLICOS:
        relleno = rfc[:-1].rjust(12)
        for lugar, letra in enumerate(relleno):
            if letra == " ":
                continue
            otro = azar.choice([c for c in TABLA_RFC if c not in (letra, " ")])
            cambiado = (relleno[:lugar] + otro + relleno[lugar + 1:]).strip() + rfc[-1]
            diferencia = (TABLA_RFC.index(letra) - TABLA_RFC.index(otro)) * (13 - lugar)
            mismo_digito = digito_rfc(cambiado[:-1]) == rfc[-1]
            assert mismo_digito == (diferencia % 11 == 0), (rfc, cambiado)
            total += 1
            escapes += mismo_digito
    assert escapes / total < 0.2, (escapes, total)


def test_digito_siempre_en_el_alfabeto():
    azar = random.Random(11)
    for _ in range(5000):
        cuerpo = "".join(azar.choice(TABLA_RFC.replace(" ", "")) for _ in range(azar.choice([11, 12])))
        assert digito_rfc(cuerpo) in "0123456789A"
        cuerpo = "".join(azar.choice(TABLA_CURP) for _ in range(17))
        assert digito_curp(cuerpo) in "0123456789"
