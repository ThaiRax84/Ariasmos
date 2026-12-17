import re

from django.db.backends.sqlite3 import base as sqlite3

from enlace import motor

ESCRITURA = re.compile(r"\s*(INSERT|UPDATE|DELETE|REPLACE|CREATE|DROP|ALTER|SAVEPOINT|RELEASE|ROLLBACK)\b", re.IGNORECASE)
DDL = re.compile(r"\s*(CREATE|DROP|ALTER)\b", re.IGNORECASE)
DEVUELVE_FILAS = re.compile(r"\bRETURNING\b", re.IGNORECASE)
NO_DETERMINISTA = re.compile(r"\brandom(blob)?\s*\(|'now'|\bcurrent_(time|date|timestamp)\b|\bchanges\s*\(|\blast_insert_rowid\s*\(", re.IGNORECASE)


class Captura:
    def __init__(self, cruda):
        self.cruda = cruda
        self.sentencias = []
        self.inicio = cruda.total_changes
        self.locales = 0

    def cambios_totales(self):
        return self.cruda.total_changes - self.inicio - self.locales

    def cambia_algo(self):
        # Una transacción que no cambió filas ni esquema deja la base igual; publicarla solo gastaría un turno.
        return self.cambios_totales() > 0 or any(DDL.match(s[0]) for s in self.sentencias)

    def contar_local(self, execute, sql, params, many, context):
        antes = self.cruda.total_changes
        try:
            return execute(sql, params, many, context)
        finally:
            self.locales += self.cruda.total_changes - antes

    def registrar(self, execute, sql, params, many, context):
        registro = [sql, motor.codificar_parametros(params, many), bool(many), None, None]
        antes = self.cruda.total_changes
        try:
            resultado = execute(sql, params, many, context)
        except Exception as error:
            registro[4] = type(error).__name__
            self.sentencias.append(registro)
            raise
        # Con RETURNING, SQLite cuenta el cambio cuando Django termina de leer las filas, no aquí.
        registro[3] = None if DEVUELVE_FILAS.search(sql) else self.cruda.total_changes - antes
        self.sentencias.append(registro)
        return resultado


class Guardia:
    def __init__(self, conexion):
        self.conexion = conexion

    def __call__(self, execute, sql, params, many, context):
        c = self.conexion
        if c.enlace_cursor_unico is not None:
            c.confirmar_unica()
        if c.enlace_aplicando or c.enlace_suspendido or not ESCRITURA.match(sql) or not c.enlace_esta_activo():
            return execute(sql, params, many, context)
        tabla = motor.TABLA.match(sql)
        if tabla and motor.es_local(tabla.group(1)):
            if c.enlace_captura is None:
                return execute(sql, params, many, context)
            return c.enlace_captura.contar_local(execute, sql, params, many, context)
        if NO_DETERMINISTA.search(sql):
            raise motor.NoDeterminista(sql)
        if many and not isinstance(params, (list, tuple)):
            params = list(params)
        suelta = c.enlace_captura is None and not c.in_atomic_block
        if suelta:
            c.abrir_unica(context["cursor"].cursor)
        elif c.enlace_captura is None:
            c.enlace_captura = Captura(c.connection)
        try:
            return c.enlace_captura.registrar(execute, sql, params, many, context)
        except Exception:
            if suelta:
                c.descartar_unica()
            raise


class CursorEnlace(sqlite3.SQLiteCursorWrapper):
    conexion = None

    def close(self):
        super().close()
        if self.conexion is not None and self.conexion.enlace_cursor_unico is self:
            self.conexion.confirmar_unica()


class DatabaseWrapper(sqlite3.DatabaseWrapper):
    def __init__(self, *argumentos, **opciones):
        super().__init__(*argumentos, **opciones)
        self.enlace_activo = None
        self.enlace_captura = None
        self.enlace_aplicando = False
        self.enlace_suspendido = False
        self.enlace_cursor_unico = None
        self.execute_wrappers.append(Guardia(self))

    def create_cursor(self, name=None):
        cursor = self.connection.cursor(factory=CursorEnlace)
        cursor.conexion = self
        return cursor

    def enlace_esta_activo(self):
        if self.enlace_activo is None:
            self.ensure_connection()
            self.enlace_activo = motor.consultar_activo(self.connection)
        return self.enlace_activo

    def abrir_unica(self, cursor):
        with self.wrap_database_errors:
            self.connection.execute("BEGIN IMMEDIATE")
        self.enlace_captura = Captura(self.connection)
        self.enlace_cursor_unico = cursor

    def descartar_unica(self):
        self.enlace_captura = None
        self.enlace_cursor_unico = None
        self.connection.rollback()

    def confirmar_unica(self):
        self.enlace_cursor_unico = None
        try:
            self.enlace_publicar()
        except BaseException:
            self.connection.rollback()
            raise
        with self.wrap_database_errors:
            self.connection.commit()

    def enlace_publicar(self):
        captura, self.enlace_captura = self.enlace_captura, None
        if captura is not None and captura.cambia_algo():
            motor.publicar(captura)

    def _commit(self):
        self.enlace_publicar()
        super()._commit()

    def _rollback(self):
        self.enlace_captura = None
        self.enlace_cursor_unico = None
        super()._rollback()

    def close(self):
        try:
            if self.enlace_cursor_unico is not None:
                self.confirmar_unica()
        finally:
            self.enlace_captura = None
            self.enlace_cursor_unico = None
            self.enlace_activo = None
            super().close()
