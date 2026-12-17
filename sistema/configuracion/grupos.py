import unicodedata

from django.db.models import PROTECT, Count

from nucleo import marca
from tarifas.models import TarifaAgrupacion
from titulares.models import Agrupacion

MAXIMO_GRUPOS = 20


def nombre_limpio(texto):
    return " ".join(str(texto).split())


def clave_de_nombre(texto):
    sin_acentos = "".join(c for c in unicodedata.normalize("NFD", nombre_limpio(texto)) if unicodedata.category(c) != "Mn")
    return sin_acentos.casefold()


def guardar_grupos(nombres):
    existentes = list(Agrupacion.objects.all())
    por_clave = {clave_de_nombre(a.nombre): a for a in existentes}
    ocupados = {a.nombre for a in existentes}
    conservar = []
    for nombre in nombres:
        agrupacion = por_clave.get(clave_de_nombre(nombre))
        if agrupacion is None:
            agrupacion = Agrupacion.objects.create(nombre=nombre)
        else:
            _actualizar(agrupacion, nombre, ocupados)
        conservar.append(agrupacion.pk)
    _retirar_sobrantes(Agrupacion.objects.exclude(pk__in=conservar))


def _actualizar(agrupacion, nombre, ocupados):
    cambios = []
    if not agrupacion.activa:
        agrupacion.activa = True
        cambios.append("activa")
    if agrupacion.nombre != nombre and nombre not in ocupados:
        agrupacion.nombre = nombre
        cambios.append("nombre")
    if cambios:
        agrupacion.save(update_fields=cambios)


def _con_referencias(agrupaciones):
    referidas = set()
    for relacion in Agrupacion._meta.get_fields(include_hidden=True):
        if relacion.auto_created and not relacion.concrete and relacion.on_delete is PROTECT and relacion.related_model is not TarifaAgrupacion:
            columna = relacion.field.attname
            referidas.update(relacion.related_model._base_manager.filter(**{f"{columna}__in": agrupaciones}).values_list(columna, flat=True))
    return referidas


def _retirar_sobrantes(sobrantes):
    referidas = _con_referencias(sobrantes)
    libres = sobrantes.exclude(pk__in=referidas)
    TarifaAgrupacion.objects.filter(agrupacion__in=libres).delete()
    libres.delete()
    Agrupacion.objects.filter(pk__in=referidas).update(activa=False)


def precios_que_se_pierden(nombres, por_grupo):
    if por_grupo:
        claves = {clave_de_nombre(n) for n in nombres}
        sobrantes = Agrupacion.objects.exclude(pk__in=[a.pk for a in Agrupacion.objects.all() if clave_de_nombre(a.nombre) in claves])
        afectadas = sobrantes.exclude(pk__in=_con_referencias(sobrantes))
    else:
        afectadas = Agrupacion.objects.all()
    return [(a.nombre, a.precios) for a in afectadas.annotate(precios=Count("tarifas")).filter(precios__gt=0).order_by("nombre")]


def aviso_de_borrado(perdidos, nombres):
    quitados = [nombre for nombre, _ in perdidos]
    total = sum(cantidad for _, cantidad in perdidos)
    existentes = {clave_de_nombre(n) for n in Agrupacion.objects.values_list("nombre", flat=True)}
    nuevos = [n for n in nombres if clave_de_nombre(n) not in existentes]
    escritos = ", ".join(f"«{n}»" for n in quitados)
    cambio = len(quitados) == 1 and len(nuevos) == 1
    titulo = f"¿Cambiar «{quitados[0]}» por «{nuevos[0]}»?" if cambio else f"¿Quitar {escritos}?"
    inicio = f"{marca.NOMBRE} lo toma como uno distinto." if cambio else "Ya no estará en tu lista."
    precios = ("Se borra el precio que ya tenía", "escribirlo") if total == 1 else (f"Se borran los {total} precios que ya tenían", "escribirlos")
    texto = f"{inicio} {precios[0]} {escritos} y tendrás que {precios[1]} otra vez."
    return {"titulo": titulo, "texto": texto, "cambio": cambio}


def reiniciar_grupos():
    quitar_tarifas()
    libres = Agrupacion.objects.exclude(pk__in=_con_referencias(Agrupacion.objects.all()))
    libres.delete()


def quitar_tarifas():
    TarifaAgrupacion.objects.all().delete()


def guardar_tarifas(importes):
    actuales = {(t.concepto_id, t.agrupacion_id): t for t in TarifaAgrupacion.objects.all()}
    nuevas, cambiadas, quitar = [], [], []
    for (concepto_id, agrupacion_id), centavos in importes.items():
        tarifa = actuales.get((concepto_id, agrupacion_id))
        if centavos is None:
            if tarifa is not None:
                quitar.append(tarifa.pk)
        elif tarifa is None:
            nuevas.append(TarifaAgrupacion(concepto_id=concepto_id, agrupacion_id=agrupacion_id, importe_centavos=centavos))
        else:
            tarifa.importe_centavos, tarifa.activa = centavos, True
            cambiadas.append(tarifa)
    TarifaAgrupacion.objects.filter(pk__in=quitar).delete()
    TarifaAgrupacion.objects.bulk_create(nuevas)
    TarifaAgrupacion.objects.bulk_update(cambiadas, ["importe_centavos", "activa"])
