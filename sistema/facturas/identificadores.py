import re
from datetime import date

TABLA_RFC = "0123456789ABCDEFGHIJKLMN&OPQRSTUVWXYZ Ñ"
TABLA_CURP = "0123456789ABCDEFGHIJKLMNÑOPQRSTUVWXYZ"
FORMA_RFC = re.compile(r"^[A-ZÑ&]{3,4}[0-9]{6}[A-Z0-9]{2}[0-9A]$")
FORMA_CURP = re.compile(r"^[A-Z][AEIOUX][A-Z]{2}[0-9]{6}[HMX][A-Z]{2}[B-DF-HJ-NP-TV-ZÑ]{3}[0-9A-Z][0-9]$")
ENTIDADES = frozenset(
    "AS BC BS CC CL CM CS CH DF DG GT GR HG JC MC MN MS NT NL OC PL QT QR SP SL SR TC TS TL VZ YN ZS NE".split()
)
RFC_GENERICOS = frozenset({"XAXX010101000", "XEXX010101000"})


def limpiar(texto):
    return "".join(str(texto or "").upper().split()).replace("-", "")


def digito_rfc(cuerpo):
    relleno = cuerpo.rjust(12)
    suma = sum(TABLA_RFC.index(letra) * (13 - lugar) for lugar, letra in enumerate(relleno))
    resto = suma % 11
    if resto == 0:
        return "0"
    return "A" if resto == 1 else str(11 - resto)


def digito_curp(cuerpo):
    suma = sum(TABLA_CURP.index(letra) * (18 - lugar) for lugar, letra in enumerate(cuerpo))
    return str((10 - suma % 10) % 10)


def _fecha_posible(seis):
    anio, mes, dia = int(seis[:2]), int(seis[2:4]), int(seis[4:])
    for siglo in (1900, 2000):
        try:
            date(siglo + anio, mes, dia)
            return True
        except ValueError:
            continue
    return False


def revisar_rfc(texto):
    rfc = limpiar(texto)
    if not FORMA_RFC.match(rfc):
        return {"valor": rfc, "forma": False, "tipo": "", "digito": False}
    tipo = "persona" if len(rfc) == 13 else "empresa"
    if not _fecha_posible(rfc[-9:-3]):
        return {"valor": rfc, "forma": False, "tipo": tipo, "digito": False}
    digito = rfc in RFC_GENERICOS or digito_rfc(rfc[:-1]) == rfc[-1]
    return {"valor": rfc, "forma": True, "tipo": tipo, "digito": digito}


def revisar_curp(texto):
    curp = limpiar(texto)
    forma = bool(FORMA_CURP.match(curp)) and curp[11:13] in ENTIDADES and _fecha_posible(curp[4:10])
    if not forma:
        return {"valor": curp, "forma": False, "digito": False}
    return {"valor": curp, "forma": True, "digito": digito_curp(curp[:-1]) == curp[-1]}
