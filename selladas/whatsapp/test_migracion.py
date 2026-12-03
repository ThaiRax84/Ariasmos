"""A9 (contrato-19-whatsapp.md, sección 8): la migración de datos de `mensajes` transforma, no borra."""

import uuid

import pytest
from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.utils import timezone

from cobros import libro
from cobros.models import Cargo, ConceptoCobro
from pruebas.conftest import configurar, nuevo_usuario
from pruebas.libro_ayudas import preparar_conceptos, titular_activo
from titulares.models import Agrupacion

# Última migración de `mensajes` en la rama base (fase 18b, 0.13.0). La nueva no se nombra: es la hoja.
ULTIMA_ANTES_DE_LA_FASE = ("mensajes", "0006_momento_del_envio")
VIEJO_A_NUEVO = {
    "pendiente": "sin_enviar",
    "aceptado": "sin_enviar",
    "enviado": "enviado",
    "entregado": "enviado",
    "leido": "enviado",
    "fallido": "sin_enviar",
    "no_enviado": "sin_enviar",
    "incierto": "sin_enviar",
}


def _migrar(destino=None):
    ejecutor = MigrationExecutor(connection)
    ejecutor.loader.build_graph()
    ejecutor.migrate(destino or ejecutor.loader.graph.leaf_nodes())


def _hoja_de_mensajes():
    ejecutor = MigrationExecutor(connection)
    return [nodo for nodo in ejecutor.loader.graph.leaf_nodes() if nodo[0] == "mensajes"]


def _modelos_viejos():
    ejecutor = MigrationExecutor(connection)
    estado = ejecutor.loader.project_state(ULTIMA_ANTES_DE_LA_FASE).apps
    return estado.get_model("mensajes", "PlantillaMensaje"), estado.get_model("mensajes", "Aviso"), estado.get_model("mensajes", "Envio")


@pytest.mark.django_db(transaction=True)
def test_a9_envios_viejos_quedan_enviado_o_sin_enviar_y_plantillas_y_avisos_se_conservan():
    hoja = _hoja_de_mensajes()
    assert len(hoja) == 1 and hoja[0] != ULTIMA_ANTES_DE_LA_FASE, "la fase debe agregar una migración nueva a mensajes"

    roles = configurar("escuela")
    op = nuevo_usuario("operacion", roles["Operación"])
    sup = nuevo_usuario("supervision", roles["Supervisión"])
    preparar_conceptos()
    titular = titular_activo(op, sup, "Ana", iniciales=())
    contacto = titular.contactos.get(principal=True)
    cargo = libro.crear_cargo(titular, ConceptoCobro.objects.get(nombre="Colegiatura"), 125000, timezone.localdate(), Cargo.MANUAL, descripcion="Cargo de prueba")
    grupo = Agrupacion.objects.create(nombre="Grupo de prueba 19")

    try:
        _migrar([ULTIMA_ANTES_DE_LA_FASE])
        Plantilla, Aviso, Envio = _modelos_viejos()
        textos = {
            "ataque19_rechazada": ("Hola [nombre], este texto se conserva.", "rechazada", True),
            "ataque19_revision": ("Recordatorio para [alumno] de [concepto].", "en_revision", False),
            "ataque19_aprobada": ("Gracias [nombre], ya quedó.", "aprobada", False),
        }
        plantillas = {
            clave: Plantilla.objects.create(clave=clave, nombre=clave, texto=texto, estado=estado, con_documento=documento, motivo="Motivo viejo")
            for clave, (texto, estado, documento) in textos.items()
        }
        regla = Aviso.objects.create(momento="atraso", dias=7, plantilla=plantillas["ataque19_revision"], activo=True, activado=timezone.now())
        regla.agrupaciones.set([grupo.pk])
        apagado = Aviso.objects.create(momento="antes", dias=3, plantilla=plantillas["ataque19_aprobada"], activo=False)
        reglas_antes = {
            a.pk: (a.activo, a.momento, a.dias, a.plantilla_id, a.activado, sorted(a.agrupaciones.values_list("pk", flat=True)))
            for a in Aviso.objects.all()
        }
        claves = {}
        for estado in VIEJO_A_NUEVO:
            envio = Envio.objects.create(
                clave_envio=f"ataque19-{estado}",
                plantilla_id=plantillas["ataque19_aprobada"].pk,
                contacto_id=contacto.pk,
                titular_id=titular.pk,
                destino_final="0142",
                id_central=uuid.uuid4(),
                estado=estado,
                motivo=f"motivo {estado}",
            )
            claves[envio.pk] = estado
        con_aviso = Envio.objects.create(
            clave_envio=f"aviso-{regla.pk}-{cargo.pk}",
            plantilla_id=plantillas["ataque19_revision"].pk,
            contacto_id=contacto.pk,
            titular_id=titular.pk,
            aviso_id=regla.pk,
            cargo_id=cargo.pk,
            momento="atraso",
            destino_final="0142",
            estado="leido",
        )
        claves[con_aviso.pk] = "leido"
    finally:
        _migrar()

    from mensajes.models import Aviso as AvisoNuevo
    from mensajes.models import Envio as EnvioNuevo
    from mensajes.models import PlantillaMensaje

    assert _hoja_de_mensajes() == hoja
    assert set(EnvioNuevo.objects.values_list("pk", flat=True)) == set(claves)
    for envio in EnvioNuevo.objects.all():
        assert envio.estado == VIEJO_A_NUEVO[claves[envio.pk]], (claves[envio.pk], envio.estado)
        assert envio.contacto_id == contacto.pk and envio.titular_id == titular.pk
    assert {e.estado for e in EnvioNuevo.objects.all()} == {"enviado", "sin_enviar"}
    nuevo_con_aviso = EnvioNuevo.objects.get(pk=con_aviso.pk)
    assert (nuevo_con_aviso.aviso_id, nuevo_con_aviso.cargo_id, nuevo_con_aviso.clave_envio) == (regla.pk, cargo.pk, f"aviso-{regla.pk}-{cargo.pk}")
    assert not hasattr(nuevo_con_aviso, "id_central")

    for clave, (texto, _, _) in textos.items():
        plantilla = PlantillaMensaje.objects.get(clave=clave)
        assert plantilla.texto == texto
        assert plantilla.imagen is None and plantilla.imagen_tipo == ""
    assert {
        a.pk: (a.activo, a.momento, a.dias, a.plantilla_id, a.activado, sorted(a.agrupaciones.values_list("pk", flat=True)))
        for a in AvisoNuevo.objects.all()
    } == reglas_antes
    assert apagado.pk in reglas_antes
