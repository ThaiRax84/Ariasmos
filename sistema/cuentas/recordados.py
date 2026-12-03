import hashlib
import hmac
import secrets
from datetime import timedelta

from django.db import transaction
from django.utils import timezone

from auditoria.servicios import registrar
from configuracion.models import parametro

from .models import EquipoRecordado

COOKIE = "ariasmos_recordado"
OPCIONES = (0, 7, 30, 90)
LARGO_MAXIMO_COOKIE = 100


def dias_vigentes():
    dias = parametro("autenticador_recordar_dias")
    return dias if dias in OPCIONES else 0


def _huella(valor):
    return hashlib.sha256(valor.encode("utf-8")).hexdigest()


def recordar(request, respuesta, usuario):
    dias, dispositivo = dias_vigentes(), request.dispositivo
    if not dias or not usuario.totp_confirmado or dispositivo is None or not dispositivo.aprobado:
        return
    valor = secrets.token_urlsafe(32)
    ahora = timezone.now()
    vence = ahora + timedelta(days=dias)
    with transaction.atomic():
        EquipoRecordado.objects.update_or_create(
            usuario=usuario, dispositivo=dispositivo, defaults={"huella": _huella(valor), "creado": ahora, "vence": vence, "ultimo_uso": None}
        )
        registrar("equipo_recordado", usuario=usuario, datos={"dispositivo": dispositivo.pk, "dias": dias}, request=request)
    respuesta.set_cookie(COOKIE, valor, expires=vence, httponly=True, secure=request.is_secure(), samesite="Lax", path="/")


def vigente(request, usuario):
    valor, dias, dispositivo = request.COOKIES.get(COOKIE, ""), dias_vigentes(), request.dispositivo
    if not valor or len(valor) > LARGO_MAXIMO_COOKIE or not dias or dispositivo is None or not dispositivo.aprobado or not usuario.totp_confirmado:
        return None
    recuerdo = EquipoRecordado.objects.filter(usuario=usuario, dispositivo=dispositivo).first()
    if recuerdo is None or not hmac.compare_digest(recuerdo.huella, _huella(valor)):
        return None
    ahora = timezone.now()
    if recuerdo.vence <= ahora or recuerdo.creado + timedelta(days=dias) <= ahora:
        recuerdo.delete()
        return None
    return recuerdo


def usar(recuerdo, request):
    EquipoRecordado.objects.filter(pk=recuerdo.pk).update(ultimo_uso=timezone.now())
    registrar("entrada_equipo_recordado", usuario=recuerdo.usuario, datos={"dispositivo": recuerdo.dispositivo_id}, request=request)


def olvidar(**filtros):
    return EquipoRecordado.objects.filter(**filtros).delete()[0]
