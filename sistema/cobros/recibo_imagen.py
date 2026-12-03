from io import BytesIO

import pypdfium2
from PIL import Image, ImageChops, ImageOps

from . import recibo_pdf

PUNTOS_POR_PULGADA = 150
PUNTOS_PDF_POR_PULGADA = 72
MARGEN = 40


def _primera_pagina(pdf):
    documento = pypdfium2.PdfDocument(pdf)
    try:
        escala = PUNTOS_POR_PULGADA / PUNTOS_PDF_POR_PULGADA
        return documento[0].render(scale=escala).to_pil().convert("RGB")
    finally:
        documento.close()


def _recortar(imagen):
    caja = ImageChops.difference(
        imagen, Image.new("RGB", imagen.size, "white")
    ).getbbox()
    if caja is None:
        return imagen
    return ImageOps.expand(imagen.crop(caja), border=MARGEN, fill="white")


def generar(recibo, negocio):
    imagen = _recortar(_primera_pagina(recibo_pdf.generar(recibo, negocio)))
    salida = BytesIO()
    imagen.save(salida, format="PNG")
    return salida.getvalue()
