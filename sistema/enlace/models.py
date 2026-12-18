from django.db import models
from django.db.models import Q


class Estado(models.Model):
    negocio = models.BinaryField(max_length=16)
    equipo = models.BinaryField(max_length=16)
    seq = models.BigIntegerField()
    cabeza = models.BinaryField(max_length=32)
    epoca = models.IntegerField()
    pendiente = models.BinaryField(null=True)
    genesis = models.BinaryField()
    recuperacion_pub = models.BinaryField(max_length=32)
    esquema_red = models.BinaryField(max_length=8)
    version_red = models.CharField(max_length=20)
    seq_central = models.BigIntegerField(default=0)
    conectado = models.BooleanField(default=False)
    detenido = models.CharField(max_length=20, blank=True, default="")
    detalle = models.CharField(max_length=300, blank=True, default="")
    aviso = models.CharField(max_length=300, blank=True, default="")

    class Meta:
        db_table = "_replica_estado"
        constraints = [models.CheckConstraint(condition=Q(id=1), name="replica_estado_unico")]


class Equipo(models.Model):
    id = models.BinaryField(max_length=16, primary_key=True)
    pub_firma = models.BinaryField(max_length=32)
    pub_kem = models.BinaryField(max_length=32)
    nombre = models.CharField(max_length=40)
    instalacion = models.CharField(max_length=64, blank=True, default="")
    desde = models.BigIntegerField()
    hasta = models.BigIntegerField(null=True)

    class Meta:
        db_table = "_replica_equipos"


class Llave(models.Model):
    epoca = models.IntegerField(primary_key=True)
    llave = models.BinaryField(max_length=32)

    class Meta:
        db_table = "_replica_llaves"


class EntradaGuardada(models.Model):
    seq = models.BigIntegerField(primary_key=True)
    huella = models.BinaryField(max_length=32)
    entrada = models.BinaryField()

    class Meta:
        db_table = "_replica_entradas"


class Archivo(models.Model):
    nombre = models.CharField(max_length=40, unique=True)
    epoca = models.IntegerField()
    identificador = models.CharField(max_length=64)

    class Meta:
        db_table = "enlace_archivo"
