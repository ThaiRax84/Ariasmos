from datetime import timedelta

from django.core.exceptions import ValidationError
from django.core.management.base import CommandError

from emision import reloj
from emision.models import Negocio

ULTIMO = "last_id"
VIGENCIA_ULTIMO = timedelta(days=1)


def negocio_de(texto):
    try:
        return Negocio.objects.get(pk=texto)
    except (Negocio.DoesNotExist, ValidationError):
        raise CommandError(
            "No existe un negocio con ese identificador. Usa el comando negocios para ver la lista."
        )


def ultimo_negocio():
    negocio = Negocio.objects.order_by("-creado").first()
    if negocio is None:
        raise CommandError("Todavía no hay negocios dados de alta.")
    if reloj.ahora() - negocio.creado > VIGENCIA_ULTIMO:
        raise CommandError(
            f"El último negocio dado de alta es {negocio.nombre}, de hace más de un día. Para no equivocarte de negocio, usa su identificador: {negocio.pk}"
        )
    return negocio
