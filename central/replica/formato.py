from nucleo.cifrado_enlace import (  # noqa: F401
    DATOS,
    ENCABEZADO,
    ENCABEZADO_FOTO,
    GENESIS,
    LARGO_FIRMA,
    MAGIA_ENTRADA,
    MAGIA_FOTO,
    PREVIO_INICIAL,
    ErrorEntrada,
    huella,
    leer_encabezado,
)


def empieza_como_foto(foto):
    return foto[: len(MAGIA_FOTO)] == MAGIA_FOTO


def seq_de_foto(foto):
    if len(foto) < ENCABEZADO_FOTO.size or not empieza_como_foto(foto):
        raise ErrorEntrada("foto_corta")
    return ENCABEZADO_FOTO.unpack_from(foto)[4]
