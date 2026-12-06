"""Ataque 8 del contrato 1.0.2: desinstalar nunca borra datos por un Enter (lectura estática de `instalacion/ariasmos.iss`)."""
import re
from pathlib import Path

import pytest

ISS = Path(__file__).resolve().parents[2] / "instalacion" / "ariasmos.iss"
LLAMADA = re.compile(r"\b(SuppressibleMsgBox|MsgBox|TaskDialogMsgBox)\s*\(", re.I)


def _procedimiento():
    texto = ISS.read_text(encoding="utf-8-sig")
    inicio = re.search(r"procedure\s+CurUninstallStepChanged\s*\(", texto, re.I)
    assert inicio, "No está CurUninstallStepChanged"
    fin = re.search(r"^\s*(procedure|function)\s+\w+", texto[inicio.end():], re.I | re.M)
    return texto[inicio.start(): inicio.end() + (fin.start() if fin else len(texto))]


def _argumentos(texto, desde):
    """Argumentos de nivel superior de la llamada cuyo paréntesis abre en `desde` (respeta cadenas '…' de Pascal)."""
    nivel, actual, partes, i, en_cadena = 0, "", [], desde, False
    while i < len(texto):
        letra = texto[i]
        if en_cadena:
            actual += letra
            if letra == "'":
                en_cadena = False
        elif letra == "'":
            en_cadena = True
            actual += letra
        elif letra == "(":
            nivel += 1
            if nivel > 1:
                actual += letra
        elif letra == ")":
            nivel -= 1
            if nivel == 0:
                partes.append(actual.strip())
                return partes, i
            actual += letra
        elif letra == "," and nivel == 1:
            partes.append(actual.strip())
            actual = ""
        else:
            actual += letra
        i += 1
    raise AssertionError("Llamada sin cerrar")


def _preguntas(cuerpo):
    preguntas = []
    for encontrada in LLAMADA.finditer(cuerpo):
        argumentos, fin = _argumentos(cuerpo, encontrada.end() - 1)
        if "MB_YESNO" in " ".join(argumentos).upper():
            preguntas.append({"funcion": encontrada.group(1), "argumentos": argumentos, "inicio": encontrada.start(), "fin": fin})
    return preguntas


def _cadenas(argumento):
    return "".join(c.replace("''", "'") for c in re.findall(r"'((?:[^']|'')*)'", argumento))


def test_a8_no_queda_la_pregunta_vieja():
    assert "¿Borrar también los datos?" not in ISS.read_text(encoding="utf-8-sig")


def test_a8_primera_pregunta_conservar_sin_defbutton2():
    preguntas = _preguntas(_procedimiento())
    assert len(preguntas) >= 2, f"Se esperaban dos preguntas Sí/No al desinstalar; hay {len(preguntas)}"
    primera = preguntas[0]
    texto = _cadenas(primera["argumentos"][0])
    assert texto.startswith("¿Conservar tus datos?"), texto[:80]
    assert "Elige Sí para conservarlos (recomendado)." in texto
    assert "DEFBUTTON2" not in " ".join(primera["argumentos"][1:]).upper(), "La primera pregunta resalta el segundo botón"
    segunda = preguntas[1]
    texto2 = _cadenas(segunda["argumentos"][0])
    assert "Se van a borrar la base de datos, las claves y los registros de " in texto2
    assert "No se puede deshacer y sin un respaldo la información se pierde." in texto2
    assert "¿Borrar todo?" in texto2


def test_a8_borrar_solo_tras_la_segunda_pregunta_y_silencioso_conserva():
    cuerpo = _procedimiento()
    preguntas = _preguntas(cuerpo)
    assert len(preguntas) >= 2, f"Se esperaban dos preguntas Sí/No al desinstalar; hay {len(preguntas)}"
    primera, segunda = preguntas[0], preguntas[1]
    asignaciones = [m.start() for m in re.finditer(r"\bAccion\s*:=\s*'borrar'", cuerpo, re.I)]
    assert len(asignaciones) == 1, f"'borrar' se asigna {len(asignaciones)} veces"
    assert asignaciones[0] > segunda["inicio"], "'borrar' se asigna antes de la segunda pregunta"
    assert re.search(r"\bAccion\s*:=\s*'conservar'", cuerpo[: primera["inicio"]], re.I), "El valor de partida no es 'conservar'"
    # La asignación de 'borrar' depende de que la segunda pregunta conteste Sí.
    entre = cuerpo[segunda["fin"]: asignaciones[0]]
    assert re.search(r"=\s*IDYES", cuerpo[segunda["inicio"]: asignaciones[0]], re.I) and len(entre) < 200, "'borrar' no depende del Sí de la segunda pregunta"
    # Silencioso: SuppressibleMsgBox devuelve su último argumento. La primera debe dar Sí (conservar) o la segunda No.
    def omision(pregunta):
        if pregunta["funcion"].lower() != "suppressiblemsgbox":
            return None
        return pregunta["argumentos"][-1].strip().upper()

    primera_omision, segunda_omision = omision(primera), omision(segunda)
    if primera_omision is None or segunda_omision is None:
        assert re.search(r"UninstallSilent", cuerpo, re.I), "Con MsgBox sin respuesta silenciosa, falta revisar UninstallSilent"
    else:
        assert primera_omision == "IDYES" or segunda_omision == "IDNO", f"En silencioso se borraría: {primera_omision}, {segunda_omision}"
