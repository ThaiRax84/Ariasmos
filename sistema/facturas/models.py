from django.conf import settings
from django.db import models
from django.db.models import Q

PREESCOLAR = "Preescolar"
NIVELES = (PREESCOLAR, "Primaria", "Secundaria", "Profesional técnico", "Bachillerato o su equivalente")


class PerfilFiscal(models.Model):
    familia = models.OneToOneField("titulares.Familia", null=True, blank=True, on_delete=models.PROTECT, related_name="perfil_fiscal")
    titular = models.OneToOneField("titulares.Titular", null=True, blank=True, on_delete=models.PROTECT, related_name="perfil_fiscal")
    rfc = models.CharField(max_length=13)
    nombre = models.CharField(max_length=254)
    codigo_postal = models.CharField(max_length=5)
    regimen = models.CharField(max_length=3)
    uso = models.CharField(max_length=4)
    correo = models.EmailField(blank=True)
    actualizado_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    actualizado_en = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=(Q(familia__isnull=False) & Q(titular__isnull=True)) | (Q(familia__isnull=True) & Q(titular__isnull=False)),
                name="perfil_fiscal_un_dueno",
            ),
            models.CheckConstraint(condition=Q(rfc__regex=r"^[^\n]{12,13}\Z"), name="perfil_fiscal_rfc_largo"),
            models.CheckConstraint(condition=Q(codigo_postal__regex=r"^[0-9]{5}\Z"), name="perfil_fiscal_cp"),
        ]


class NivelEscolar(models.Model):
    nombre = models.CharField(max_length=40, unique=True, choices=[(n, n) for n in NIVELES])
    rvoe = models.CharField(max_length=20, blank=True)

    class Meta:
        ordering = ["id"]

    def __str__(self):
        return self.nombre


class DatoEscolar(models.Model):
    titular = models.OneToOneField("titulares.Titular", on_delete=models.PROTECT, related_name="dato_escolar")
    curp = models.CharField(max_length=18, blank=True)
    nivel = models.ForeignKey(NivelEscolar, null=True, blank=True, on_delete=models.PROTECT, related_name="+")

    class Meta:
        constraints = [models.CheckConstraint(condition=Q(curp="") | Q(curp__regex=r"^[^\n]{18}\Z"), name="dato_escolar_curp_largo")]


class SolicitudFactura(models.Model):
    PENDIENTE = "pendiente"
    FACTURADA = "facturada"
    ESTADOS = [(PENDIENTE, "Pendiente"), (FACTURADA, "Facturada")]

    recibo = models.OneToOneField("cobros.Recibo", on_delete=models.PROTECT, related_name="solicitud_factura")
    perfil = models.ForeignKey(PerfilFiscal, on_delete=models.PROTECT, related_name="solicitudes")
    estado = models.CharField(max_length=10, choices=ESTADOS, default=PENDIENTE, db_index=True)
    folio_fiscal = models.CharField(max_length=36, blank=True)
    datos = models.JSONField(default=dict, blank=True)
    pedida_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    pedida_en = models.DateTimeField(auto_now_add=True, db_index=True)
    facturada_por = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    facturada_en = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-pedida_en", "-id"]
        constraints = [
            models.UniqueConstraint(fields=["folio_fiscal"], condition=~Q(folio_fiscal=""), name="solicitud_factura_folio_unico"),
            models.CheckConstraint(condition=Q(estado__in=["pendiente", "facturada"]), name="solicitud_factura_estado"),
            models.CheckConstraint(condition=Q(estado="facturada") | Q(folio_fiscal=""), name="solicitud_factura_pendiente_sin_folio"),
        ]
