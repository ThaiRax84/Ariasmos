import json
import re
import unicodedata
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

RUTA = Path(__file__).resolve().parent / "datos" / "instituciones.json"


class ErrorCatalogo(ValueError):
    pass


@dataclass(frozen=True)
class Institucion:
    clabe: str
    clave: str
    nombre: str
    tipo: str
    alias: tuple = ()
    ambiguos: tuple = ()
    derivada: bool = False


def normal(texto):
    texto = unicodedata.normalize("NFKD", str(texto or "")).encode("ascii", "ignore").decode("ascii").lower()
    return " ".join(re.sub(r"[^a-z0-9]+", " ", texto).split())


def _institucion(renglon):
    clabe, clave = renglon.get("clabe", ""), renglon.get("clave", "")
    if not re.fullmatch(r"\d{3}", clabe) or not re.fullmatch(r"\d{4,5}", clave) or not clave.endswith(clabe):
        raise ErrorCatalogo(f"clave invalida: {clabe!r} {clave!r}")
    return Institucion(
        clabe, clave, renglon["nombre"], renglon.get("tipo", ""),
        tuple(normal(a) for a in renglon.get("alias", ())), tuple(normal(a) for a in renglon.get("ambiguos", ())), bool(renglon.get("derivada")),
    )


class Catalogo:
    def __init__(self, instituciones):
        self.lista = tuple(instituciones)
        self._por_clabe = {i.clabe: i for i in self.lista}
        self._por_clave = {i.clave: i for i in self.lista}
        if len(self._por_clabe) != len(self.lista) or len(self._por_clave) != len(self.lista):
            raise ErrorCatalogo("clave repetida en el catalogo")

    def por_clave(self, clave):
        return self._por_clave.get(str(clave or "").strip())

    def por_clabe(self, clabe):
        digitos = re.sub(r"\D", "", str(clabe or ""))
        if len(digitos) not in (3, 18):
            return None
        return self._por_clabe.get(digitos[:3])

    def por_nombre(self, texto):
        buscado = normal(texto)
        if not buscado:
            return None
        exactas = [i for i in self.lista if buscado in (normal(i.nombre),) + i.alias + i.ambiguos]
        if len(exactas) == 1:
            return exactas[0]
        dentro = self.en_texto(texto, con_ambiguos=True)
        return dentro[0] if len(dentro) == 1 else None

    def en_texto(self, texto, con_ambiguos=False):
        plano = f" {normal(texto)} "
        hallazgos = []
        for institucion in self.lista:
            nombres = institucion.alias + (institucion.ambiguos if con_ambiguos else ())
            posiciones = [plano.find(f" {nombre} ") for nombre in nombres if nombre]
            posiciones = [p for p in posiciones if p >= 0]
            if posiciones:
                hallazgos.append((min(posiciones), institucion))
        return [institucion for _, institucion in sorted(hallazgos, key=lambda h: (h[0], h[1].clabe))]


def leer(ruta=RUTA):
    with open(ruta, encoding="utf-8") as archivo:
        datos = json.load(archivo)
    renglones = datos.get("instituciones")
    if not isinstance(renglones, list) or not renglones:
        raise ErrorCatalogo("el catalogo no tiene instituciones")
    return Catalogo(_institucion(r) for r in renglones)


@lru_cache(maxsize=1)
def catalogo():
    return leer()


def de_clabe(clabe):
    return catalogo().por_clabe(clabe)


def por_clave(clave):
    return catalogo().por_clave(clave)


def de_texto(texto, etiquetado=False):
    if etiquetado:
        return catalogo().por_nombre(texto)
    encontradas = catalogo().en_texto(texto)
    return encontradas[0] if len(encontradas) == 1 else None
