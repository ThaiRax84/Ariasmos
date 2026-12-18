"""Ataque 8, parte estática (contrato 1.2.0 Mac, sección 7.3): cada pieza fija su versión y su SHA-256."""
import json
import re

from .ayudas import DEPENDENCIAS, REQUISITOS, REQUISITOS_MAC, REQUISITOS_WINDOWS

HEX64 = re.compile(r"^[0-9a-f]{64}$")

# Tabla de la sección 7.3: ruedas binarias macOS arm64 con su SHA-256 ya comprobado.
BINARIAS = {
    "argon2-cffi-bindings": ("26.1.0", "21ca0396fe5ec995dd54431c32698189666f9224810acfa752e50d2bd94d9df2"),
    "cffi": ("2.1.1", "f81b3b8f3d4e343550fa4baa0e479bba9f2d29ce9c2e9b51d1ce1718d7442fcf"),
    "charset-normalizer": ("3.5.1", "5b6d1386bf0096d26d3a863dc0a487a5b4eb9aa93cf5ba69683d29dde6b9d60f"),
    "cryptography": ("50.0.1", "b8f852c65863251b9e3a1b8c150ce21e59b522dbb6a7d4bc80e680d38388e986"),
    "pillow": ("12.3.0", "ffd0c5368496f41b0944be820fcb7a838aa6e623d250b01acf2643939c3f99d7"),
    "pypdfium2": ("5.14.0", "2de384df66ba55fcaab0775f30f28ec1090af3dfa60276a07821efc96d993118"),
}


def normalizar(nombre):
    return re.sub(r"[-_.]+", "-", nombre).lower()


def renglones_logicos(texto):
    """Une las continuaciones con «\\» y quita comentarios y renglones vacíos."""
    unidos, actual = [], ""
    for crudo in texto.splitlines():
        renglon = crudo.split("#", 1)[0].rstrip() if not crudo.lstrip().startswith("--hash") else crudo.rstrip()
        if renglon.endswith("\\"):
            actual += renglon[:-1] + " "
            continue
        actual += renglon
        if actual.strip():
            unidos.append(actual.strip())
        actual = ""
    if actual.strip():
        unidos.append(actual.strip())
    return unidos


def requisitos_con_hash(ruta):
    """{paquete: (versión, {sha256…})}; falla con cualquier renglón que no sea `paquete==versión --hash=sha256:…`."""
    piezas, raros = {}, []
    for renglon in renglones_logicos(ruta.read_text(encoding="utf-8")):
        partes = renglon.split()
        fijado = re.fullmatch(r"([A-Za-z0-9][A-Za-z0-9._-]*)==([0-9][0-9A-Za-z.+!-]*)", partes[0])
        hashes = [re.fullmatch(r"--hash=sha256:([0-9a-f]{64})", p) for p in partes[1:]]
        if not fijado or not hashes or not all(hashes):
            raros.append(renglon)
            continue
        nombre = normalizar(fijado.group(1))
        if nombre in piezas:
            raros.append(f"repetido: {renglon}")
        piezas[nombre] = (fijado.group(2), {h.group(1) for h in hashes})
    return piezas, raros


def requisitos_sin_hash(ruta):
    piezas = {}
    for renglon in renglones_logicos(ruta.read_text(encoding="utf-8")):
        nombre, version = renglon.split("==")
        piezas[normalizar(nombre)] = version.strip()
    return piezas


def test_8_dependencias_json_fija_python_con_version_url_y_sha256():
    assert DEPENDENCIAS.is_file(), "Falta mac/dependencias.json (contrato 1.2.0 Mac, sección 7.3)"
    datos = json.loads(DEPENDENCIAS.read_text(encoding="utf-8"))
    python = datos.get("python")
    assert isinstance(python, dict), "dependencias.json no tiene la pieza «python»"
    assert re.fullmatch(r"3\.12\.[0-9]+", python.get("version", "")), f"Versión de Python sin fijar o distinta de 3.12.x: {python.get('version')!r}"
    assert re.fullmatch(r"[0-9]{8}", python.get("publicacion", "")), f"Publicación sin fijar: {python.get('publicacion')!r}"
    esperada = (
        "https://github.com/astral-sh/python-build-standalone/releases/download/"
        f"{python['publicacion']}/cpython-{python['version']}+{python['publicacion']}-aarch64-apple-darwin-install_only.tar.gz"
    )
    assert python.get("url") == esperada, f"La URL no es la de esa versión y publicación: {python.get('url')!r}"
    assert HEX64.fullmatch(python.get("sha256", "")), f"SHA-256 de Python sin fijar o mal escrito: {python.get('sha256')!r}"
    sin_hash = [n for n, p in datos.items() if isinstance(p, dict) and "url" in p and not HEX64.fullmatch(p.get("sha256", ""))]
    assert not sin_hash, f"Piezas con descarga y sin SHA-256: {sin_hash}"
    no_https = [n for n, p in datos.items() if isinstance(p, dict) and "url" in p and not str(p["url"]).startswith("https://")]
    assert not no_https, f"Piezas que se descargan sin https: {no_https}"


def test_8_requisitos_mac_fija_cada_rueda_con_un_solo_sha256():
    assert REQUISITOS_MAC.is_file(), "Falta mac/requisitos-mac.txt (contrato 1.2.0 Mac, sección 7.3)"
    mac, raros = requisitos_con_hash(REQUISITOS_MAC)
    assert not raros, f"Renglones que no son «paquete==versión --hash=sha256:…» (opciones, índices, URLs o sin hash): {raros}"
    generales = requisitos_sin_hash(REQUISITOS)
    assert {n: v for n, (v, _) in mac.items()} == generales, "requisitos-mac.txt no lleva exactamente los mismos paquetes y versiones que requirements.txt"
    varios = {n: sorted(h) for n, (_, h) in mac.items() if len(h) != 1}
    assert not varios, f"Paquetes con más de un hash (aceptarían otra rueda): {varios}"
    windows, _ = requisitos_con_hash(REQUISITOS_WINDOWS)
    distintos = []
    for nombre, (version, hashes) in mac.items():
        if nombre in BINARIAS:
            esperado = {BINARIAS[nombre][1]}
            assert version == BINARIAS[nombre][0], (nombre, version)
        else:
            esperado = windows[nombre][1]
        if hashes != esperado:
            distintos.append(nombre)
    assert not distintos, f"Ruedas con un SHA-256 distinto del fijado (tabla 7.3 o requisitos-windows.txt): {distintos}"
    assert set(BINARIAS) <= set(mac), f"Faltan ruedas binarias de la tabla 7.3: {set(BINARIAS) - set(mac)}"
