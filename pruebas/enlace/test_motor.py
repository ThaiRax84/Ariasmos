import datetime
import decimal
import random
import sqlite3
import zlib

import pytest
from django.apps import apps
from enlace import foto, motor
from enlace.base_sqlite.base import Captura, Guardia

SEMILLA = 20261217

LOCALES_ESPERADAS = {
    "django_session", "cuentas_dispositivo", "cuentas_equiporecordado", "licencias_instalacion", "configuracion_avanceasistente",
    "envios_enviousado", "banco_cargatemporal", "banco_archivovigilado", "respaldos_respaldo", "actualizaciones_configuracion",
    "actualizaciones_llavedeuso", "actualizaciones_versionpublicada", "actualizaciones_descarga", "actualizaciones_rechazoreciente",
    "django_content_type", "auth_permission", "auth_group", "auth_group_permissions", "django_migrations",
}


def test_sentencias_ida_y_vuelta():
    azar = random.Random(SEMILLA)
    valores = [None, 0, -1, 2**62, 1.5, float("inf"), "ñandú ☃", "", b"\x00\xff", decimal.Decimal("123.45"), datetime.datetime(2026, 12, 17, 9, 30, tzinfo=datetime.timezone.utc), datetime.date(2026, 1, 1), datetime.time(23, 59)]
    for _ in range(300):
        params = [azar.choice(valores) for _ in range(azar.randrange(0, 8))]
        sentencias = [["INSERT INTO t VALUES (%s)", motor.codificar_parametros(params, False), False, 1, None], ["UPDATE t SET a = %s", motor.codificar_parametros([params, params], True), True, 2, None]]
        vuelta = motor.desempaquetar_sentencias(motor.empaquetar_sentencias({"s": sentencias, "c": 3}))
        assert motor.decodificar_parametros(vuelta["s"][0][1], False) == params
        assert motor.decodificar_parametros(vuelta["s"][1][1], True) == [params, params]
    with pytest.raises(TypeError):
        motor.codificar_parametros([object()], False)


class _Conexion:
    enlace_cursor_unico = None
    enlace_aplicando = False
    enlace_suspendido = False
    enlace_captura = None
    in_atomic_block = True

    def __init__(self, cruda):
        self.connection = cruda

    def enlace_esta_activo(self):
        return True


def test_captura_rechaza_sql_no_determinista_y_omite_lo_local():
    cruda = sqlite3.connect(":memory:")
    cruda.execute("CREATE TABLE t (a)")
    cruda.execute("CREATE TABLE django_session (a)")
    conexion = _Conexion(cruda)
    guardia = Guardia(conexion)

    def ejecutar(sql, params, many, context):
        return cruda.execute(sql.replace("%s", "?"), params or ())

    with pytest.raises(motor.NoDeterminista):
        guardia(ejecutar, "INSERT INTO t VALUES (random())", None, False, {})
    with pytest.raises(motor.NoDeterminista):
        guardia(ejecutar, "UPDATE t SET a = CURRENT_TIMESTAMP", None, False, {})
    guardia(ejecutar, 'INSERT INTO "django_session" VALUES (%s)', [1], False, {})
    guardia(ejecutar, "SELECT * FROM t", None, False, {})
    guardia(ejecutar, 'INSERT INTO "t" VALUES (%s)', [1], False, {})
    captura = conexion.enlace_captura
    assert isinstance(captura, Captura)
    assert [s[0] for s in captura.sentencias] == ['INSERT INTO "t" VALUES (%s)'] and captura.cambios_totales() == 1


def test_locales_son_las_del_contrato_y_las_replicadas_no_apuntan_a_ellas():
    assert motor.LOCALES == LOCALES_ESPERADAS
    assert motor.es_local("_replica_estado") and not motor.es_local("cobros_pago")
    for modelo in apps.get_models():
        tabla = modelo._meta.db_table
        for campo in modelo._meta.get_fields():
            destino = getattr(campo, "related_model", None)
            if getattr(campo, "concrete", False) and destino is not None and not motor.es_local(tabla):
                assert not motor.es_local(destino._meta.db_table), f"{tabla} apunta a {destino._meta.db_table}"


@pytest.mark.django_db
def test_la_foto_no_lleva_filas_locales():
    from cuentas.models import Dispositivo
    from django.utils import timezone

    Dispositivo.objects.create(hash_credencial="x" * 64, codigo="PRUEBA", estado=Dispositivo.APROBADO, aprobado_en=timezone.now())
    cruda = sqlite3.connect(":memory:")
    cruda.deserialize(zlib.decompress(foto.tomar()))
    for (tabla,) in cruda.execute("SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%'").fetchall():
        if motor.es_local(tabla) and tabla != "django_migrations":
            assert cruda.execute(f'SELECT count(*) FROM "{tabla}"').fetchone()[0] == 0, tabla

