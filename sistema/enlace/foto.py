import os
import re
import sqlite3
import tempfile
import zlib
from pathlib import Path

from django.db import connection, connections

from . import motor, textos

TOPE_FOTO = 64 * 1024 * 1024
# El relleno de la foto cifrada suma hasta 12 %: el límite se mide antes de cifrar.
TOPE_COMPRIMIDO = TOPE_FOTO * 8 // 9


def _ruta_de_la_base():
    return connection.settings_dict["NAME"]


def _tablas(cruda, esquema="main"):
    return [nombre for (nombre,) in cruda.execute(f"SELECT name FROM {esquema}.sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%'")]


def _conectar(ruta):
    # Las restricciones de la base usan REGEXP, que SQLite no trae: se registra igual que lo hace Django.
    cruda = sqlite3.connect(ruta)
    cruda.create_function("REGEXP", 2, lambda patron, texto: texto is not None and re.search(patron, texto) is not None, deterministic=True)
    return cruda


def tomar():
    copia = _conectar(":memory:")
    origen = sqlite3.connect(_ruta_de_la_base())
    try:
        origen.backup(copia)
    finally:
        origen.close()
    for tabla in _tablas(copia):
        if motor.es_local(tabla):
            copia.execute(f'DELETE FROM "{tabla}"')
    copia.commit()
    copia.execute("VACUUM")
    comprimido = zlib.compress(copia.serialize(), 6)
    copia.close()
    if len(comprimido) > TOPE_COMPRIMIDO:
        raise motor.ErrorEnlace(textos.BASE_GRANDE)
    return comprimido


def _traer_filas_locales(cruda, ruta_viva):
    cruda.execute("ATTACH DATABASE ? AS previa", (ruta_viva,))
    previas = set(_tablas(cruda, "previa"))
    for tabla in _tablas(cruda):
        if motor.es_local(tabla) and tabla in previas:
            cruda.execute(f'INSERT INTO main."{tabla}" SELECT * FROM previa."{tabla}"')
    cruda.commit()
    cruda.execute("DETACH DATABASE previa")


def _revisar(cruda):
    if cruda.execute("PRAGMA integrity_check").fetchall() != [("ok",)] or cruda.execute("PRAGMA foreign_key_check").fetchall():
        raise motor.ErrorEnlace("La copia de los datos recibida no está íntegra.")


def restaurar(comprimido):
    ruta_viva = _ruta_de_la_base()
    descriptor, temporal = tempfile.mkstemp(suffix=".foto", dir=Path(ruta_viva).parent)
    with os.fdopen(descriptor, "wb") as archivo:
        archivo.write(zlib.decompress(comprimido))
    cruda = _conectar(temporal)
    try:
        _traer_filas_locales(cruda, ruta_viva)
        _revisar(cruda)
        connections.close_all()
        vivo = _conectar(ruta_viva)
        try:
            cruda.backup(vivo)
            vivo.execute("PRAGMA journal_mode=WAL")
        finally:
            vivo.close()
    finally:
        cruda.close()
        for sufijo in ("", "-wal", "-shm"):
            Path(temporal + sufijo).unlink(missing_ok=True)
