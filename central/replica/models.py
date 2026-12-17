from django.db import models

from emision import reloj
from emision.models import Instalacion, Negocio


def _ahora():
    return reloj.ahora()


class Enlace(models.Model):
    negocio = models.OneToOneField(Negocio, on_delete=models.PROTECT)
    creado = models.DateTimeField(default=_ahora)
    cabeza_seq = models.BigIntegerField()
    cabeza_huella = models.BinaryField(max_length=32)
    total_bytes = models.BigIntegerField()


class Admitido(models.Model):
    enlace = models.ForeignKey(Enlace, on_delete=models.CASCADE)
    instalacion = models.OneToOneField(
        Instalacion, on_delete=models.PROTECT, related_name="+"
    )
    desde = models.DateTimeField(default=_ahora)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["enlace", "instalacion"], name="admitido_unico_por_enlace"
            )
        ]


class Entrada(models.Model):
    enlace = models.ForeignKey(Enlace, on_delete=models.CASCADE)
    seq = models.BigIntegerField()
    huella = models.BinaryField(max_length=32)
    contenido = models.BinaryField()
    recibida = models.DateTimeField(default=_ahora)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["enlace", "seq"], name="entrada_unica_por_enlace"
            )
        ]


class Foto(models.Model):
    enlace = models.ForeignKey(Enlace, on_delete=models.CASCADE)
    seq = models.BigIntegerField()
    contenido = models.BinaryField()
    subida = models.DateTimeField(default=_ahora)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["enlace", "seq"], name="foto_unica_por_enlace"
            )
        ]


class Archivo(models.Model):
    enlace = models.ForeignKey(Enlace, on_delete=models.CASCADE)
    identificador = models.CharField(max_length=64)
    contenido = models.BinaryField()

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["enlace", "identificador"], name="archivo_unico_por_enlace"
            )
        ]


class Buzon(models.Model):
    buzon = models.CharField(max_length=32, unique=True)
    enlace = models.ForeignKey(Enlace, on_delete=models.CASCADE)
    abierto_por = models.ForeignKey(
        Instalacion, on_delete=models.PROTECT, related_name="+"
    )
    vence = models.DateTimeField(db_index=True)
    solicitud = models.BinaryField(null=True)
    nueva = models.ForeignKey(
        Instalacion, null=True, on_delete=models.PROTECT, related_name="+"
    )
    respuesta = models.BinaryField(null=True)
