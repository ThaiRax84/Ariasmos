import pytest
from django.urls import reverse

from cobros.models import Cargo, ConceptoCobro
from configuracion.models import Parametro, parametro
from inventario import servicios as inventario
from inventario.models import Venta
from rezagos.models import ILIMITADO, VALOR, LimiteAdeudo
from tarifas.models import TarifaAgrupacion
from titulares.models import Agrupacion

from .conftest import cliente
from .test_configurador import instalar_hasta_grupos
from .test_inventario import base  # noqa: F401


@pytest.mark.django_db
def test_paso_credito_guarda_la_eleccion_y_sin_credito_apaga_la_lista():
    c = instalar_hasta_grupos()
    ruta = reverse("asistente:credito")
    con_limite = {"da_credito": "si", "limite": "con_limite", "limite_importe": "1,500.00", "limite_dias": "30", "lista_adeudos": "on", "lista_dia": "3"}
    assert c.post(ruta, {**con_limite, "limite_importe": "", "limite_dias": ""}).status_code == 200 and LimiteAdeudo.actual().modo_importe == ILIMITADO
    assert c.post(ruta, con_limite).url == reverse("asistente:pago")
    limite = LimiteAdeudo.actual()
    assert (limite.modo_importe, limite.importe_maximo, limite.modo_dias, limite.dias_maximos) == (VALOR, 150000, VALOR, 30)
    assert parametro("se_da_credito") == 1 and parametro("dia_semana_cobranza") == 3
    assert c.post(ruta, {"da_credito": "no"}).url == reverse("asistente:pago")
    assert parametro("se_da_credito") == 0 and parametro("dia_semana_cobranza") == 0 and LimiteAdeudo.actual().modo_importe == VALOR
    assert c.post(ruta, {"da_credito": "si", "limite": "sin_limite"}).url == reverse("asistente:pago")
    assert LimiteAdeudo.actual().modo_importe == ILIMITADO and parametro("dia_semana_cobranza") == 0


def test_sin_credito_el_servidor_rechaza_ventas_y_cargos_a_cuenta(base):  # noqa: F811
    personas, ana, libro_a, cuaderno = base
    Parametro.objects.update_or_create(clave="se_da_credito", defaults={"valor": "0"})
    with pytest.raises(inventario.ErrorInventario, match="no da crédito"):
        inventario.vender(ana, [(cuaderno.pk, 1)], Venta.ADEUDO, personas["op"])
    sup = cliente(personas["sup"])
    assert "adeudo" not in sup.get(reverse("inventario:vender_titular", args=[ana.pk])).content.decode().lower().split("¿cómo se paga?")[1][:900]
    antes = Cargo.objects.count()
    respuesta = sup.post(reverse("cobros:cargo_manual", args=[ana.pk]), {"concepto": ConceptoCobro.objects.get(nombre="Libros").pk, "cantidad": 1})
    assert respuesta.status_code == 200 and "no da crédito" in respuesta.content.decode() and Cargo.objects.count() == antes


@pytest.mark.django_db
def test_quitar_un_grupo_con_precios_avisa_y_solo_borra_al_confirmar():
    c = instalar_hasta_grupos()
    ruta = reverse("asistente:grupos")
    c.post(ruta, {"por_grupo": "si", "grupo_1": "Grupo norte", "grupo_2": "Grupo sur"})
    concepto = ConceptoCobro.objects.first()
    for grupo in Agrupacion.objects.all():
        TarifaAgrupacion.objects.create(concepto=concepto, agrupacion=grupo, importe_centavos=1000)
    cambio = {"por_grupo": "si", "grupo_1": "Grupo Norte A", "grupo_2": "Grupo sur"}
    aviso = c.post(ruta, cambio)
    pagina = aviso.content.decode()
    assert aviso.status_code == 200 and "¿Cambiar «Grupo norte» por «Grupo Norte A»?" in pagina and "Se borra el precio" in pagina
    assert TarifaAgrupacion.objects.count() == 2 and Agrupacion.objects.filter(nombre="Grupo norte").exists()
    assert c.post(ruta, {**cambio, "grupo_1": "GRUPO NORTE", "grupo_2": "grupo sur"}).url == reverse("asistente:conceptos")
    assert TarifaAgrupacion.objects.count() == 2
    assert c.post(ruta, {**cambio, "confirmar_borrado": "1"}).url == reverse("asistente:conceptos")
    assert TarifaAgrupacion.objects.count() == 1 and not Agrupacion.objects.filter(nombre="Grupo norte").exists()
