from django.conf import settings
from django.db import models
from django.db.models import Q

FALTA_DATO = "falta_dato"
ESPERANDO = "esperando"
APLICADO = "aplicado"
POR_REVISAR = "por_revisar"
YA_REGISTRADO = "ya_registrado"
RECHAZADO = "rechazado"
DEVUELTO = "devuelto"
ESTADOS = [
    (FALTA_DATO, "Falta un dato"),
    (ESPERANDO, "Por reflejarse"),
    (APLICADO, "Confirmado"),
    (POR_REVISAR, "Necesita tu ayuda"),
    (YA_REGISTRADO, "Ya registrado"),
    (RECHAZADO, "No es de tu cuenta"),
    (DEVUELTO, "Devuelta o cancelada"),
]
RECEPCION = "recepcion"
WHATSAPP = "whatsapp"
CORREO = "correo"
ORIGENES = [(RECEPCION, "Clave tecleada en recepción"), (WHATSAPP, "Comprobante por WhatsApp"), (CORREO, "Correo de aviso del banco")]


class Comprobante(models.Model):
    origen = models.CharField(max_length=10, choices=ORIGENES)
    estado = models.CharField(max_length=13, choices=ESTADOS, default=ESPERANDO)
    motivo = models.CharField(max_length=200, blank=True)
    clave_rastreo = models.CharField(max_length=30, blank=True)
    fecha = models.DateField(null=True, blank=True)
    monto_centavos = models.PositiveBigIntegerField(null=True, blank=True)
    emisor = models.CharField(max_length=5, blank=True)
    referencia = models.CharField(max_length=7, blank=True)
    concepto = models.CharField(max_length=40, blank=True)
    cuenta_ordenante = models.CharField(max_length=18, blank=True)
    nombre_ordenante = models.CharField(max_length=150, blank=True)
    titular = models.ForeignKey("titulares.Titular", null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    movimiento = models.ForeignKey("banco.MovimientoBancario", null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    contacto = models.ForeignKey("titulares.Contacto", null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    intentos = models.PositiveSmallIntegerField(default=0)
    aviso_en = models.DateTimeField()
    proxima_consulta = models.DateTimeField(null=True, blank=True, db_index=True)
    creado_por = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    resuelto_por = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    resuelto_en = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-aviso_en", "-id"]
        constraints = [
            models.UniqueConstraint(fields=["clave_rastreo"], condition=~Q(clave_rastreo=""), name="comprobante_clave_unica"),
            models.CheckConstraint(condition=Q(origen__in=[RECEPCION, WHATSAPP, CORREO]), name="comprobante_origen_valido"),
        ]
        indexes = [models.Index(fields=["aviso_en"], name="comprobante_aviso_en")]

    def __str__(self):
        return self.clave_rastreo or f"Comprobante {self.pk}"
