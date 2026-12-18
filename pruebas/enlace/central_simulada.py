"""Central simulada: guarda bytes, solo lee el encabezado en claro y habla la interfaz de enlace.central.Central."""
import os
import secrets
import sqlite3
import time
from datetime import datetime, timedelta, timezone

from enlace.central import Ocupado, RechazoCentral, SinRespuesta, Turno

from nucleo import cifrado_enlace as cifrado


class _Cerrable:
    def __init__(self, base):
        self.base = base

    def __enter__(self):
        return self.base

    def __exit__(self, *_):
        self.base.close()


PAUSA_DE_TURNO = 0.005
TURNOS_POR_EQUIPO = 2


class CentralSimulada:
    """Cada computadora de prueba es un proceso con su propio objeto: la fila de turnos vive en el archivo y quien espera revisa con pausas cortas (solo en este doble; la Central de verdad duerme en una condición)."""

    def __init__(self, ruta, instalacion="", plazo=5.0, espera=12.0):
        self.ruta = ruta
        self.instalacion = instalacion
        self.plazo = plazo
        self.espera = espera
        with self._abrir() as base:
            base.execute("CREATE TABLE IF NOT EXISTS entradas (negocio BLOB, seq INTEGER, huella BLOB, entrada BLOB, PRIMARY KEY (negocio, seq))")
            base.execute("CREATE TABLE IF NOT EXISTS fotos (negocio BLOB, seq INTEGER, foto BLOB, PRIMARY KEY (negocio, seq))")
            base.execute("CREATE TABLE IF NOT EXISTS buzones (buzon TEXT, lado TEXT, mensaje BLOB, instalacion TEXT, PRIMARY KEY (buzon, lado))")
            base.execute("CREATE TABLE IF NOT EXISTS quitadas (instalacion TEXT)")
            base.execute("CREATE TABLE IF NOT EXISTS fila (orden INTEGER PRIMARY KEY AUTOINCREMENT, instalacion TEXT, ficha TEXT)")
            base.execute("CREATE TABLE IF NOT EXISTS turno (instalacion TEXT, ficha TEXT, token TEXT, vence REAL)")
        self.cortar_tras_aceptar = False
        self.cortar_antes = False

    def _abrir(self):
        base = sqlite3.connect(self.ruta, timeout=30, isolation_level=None)
        base.execute("PRAGMA journal_mode=WAL")
        return _Cerrable(base)

    def _negocio(self, base):
        fila = base.execute("SELECT negocio FROM entradas LIMIT 1").fetchone()
        return fila[0] if fila else None

    def _guardar(self, base, entrada):
        enc = cifrado.leer_encabezado(entrada)
        base.execute("INSERT INTO entradas VALUES (?, ?, ?, ?)", (enc.negocio, enc.seq, cifrado.huella(entrada), entrada))

    def crear(self, genesis, foto):
        with self._abrir() as base:
            base.execute("BEGIN IMMEDIATE")
            if self._negocio(base) is not None:
                base.execute("COMMIT")
                raise RechazoCentral(409, "crear")
            self._guardar(base, genesis)
            enc = cifrado.leer_encabezado(genesis)
            base.execute("INSERT INTO fotos VALUES (?, 1, ?)", (enc.negocio, foto))
            base.execute("COMMIT")

    def _al_dia(self, base):
        ahora = time.time()
        base.execute("DELETE FROM turno WHERE vence <= ?", (ahora,))
        if base.execute("SELECT 1 FROM turno").fetchone() is None:
            primero = base.execute("SELECT orden, instalacion, ficha FROM fila ORDER BY orden LIMIT 1").fetchone()
            if primero:
                base.execute("DELETE FROM fila WHERE orden = ?", primero[:1])
                base.execute("INSERT INTO turno VALUES (?, ?, ?, ?)", (*primero[1:], secrets.token_hex(16), ahora + self.plazo))

    def _cabeza(self, base):
        return base.execute("SELECT max(seq) FROM entradas").fetchone()[0] or 0

    def turno(self, ficha):
        limite = time.time() + self.espera
        formado = False
        while True:
            with self._abrir() as base:
                base.execute("BEGIN IMMEDIATE")
                self._al_dia(base)
                vigente = base.execute("SELECT token FROM turno WHERE instalacion = ? AND ficha = ?", (self.instalacion, ficha)).fetchone()
                en_fila = base.execute("SELECT 1 FROM fila WHERE instalacion = ? AND ficha = ?", (self.instalacion, ficha)).fetchone()
                if vigente:
                    cabeza = self._cabeza(base)
                    base.execute("COMMIT")
                    return Turno(vigente[0], cabeza, int(self.plazo))
                if formado and not en_fila:
                    base.execute("COMMIT")
                    raise SinRespuesta("Central se reinició.")
                suyas = base.execute("SELECT count(*) FROM fila WHERE instalacion = ?", (self.instalacion,)).fetchone()[0]
                if not en_fila and suyas >= TURNOS_POR_EQUIPO:
                    base.execute("COMMIT")
                    raise Ocupado()
                if not en_fila:
                    base.execute("INSERT INTO fila (instalacion, ficha) VALUES (?, ?)", (self.instalacion, ficha))
                    formado = True
                elif time.time() >= limite:
                    base.execute("DELETE FROM fila WHERE instalacion = ? AND ficha = ?", (self.instalacion, ficha))
                    base.execute("COMMIT")
                    raise Ocupado()
                base.execute("COMMIT")
            time.sleep(PAUSA_DE_TURNO)

    def soltar(self, token):
        with self._abrir() as base:
            base.execute("BEGIN IMMEDIATE")
            base.execute("DELETE FROM turno WHERE token = ?", (token,))
            self._al_dia(base)
            base.execute("COMMIT")

    def reiniciar(self):
        with self._abrir() as base:
            base.execute("DELETE FROM fila")
            base.execute("DELETE FROM turno")

    def _veredicto(self, base, enc, nueva, entrada, permitido):
        ultima = base.execute("SELECT seq, huella FROM entradas WHERE negocio = ? ORDER BY seq DESC LIMIT 1", (enc.negocio,)).fetchone()
        seq, cabeza = ultima if ultima else (0, cifrado.PREVIO_INICIAL)
        if enc.seq <= seq:
            guardada = base.execute("SELECT huella FROM entradas WHERE negocio = ? AND seq = ?", (enc.negocio, enc.seq)).fetchone()
            if guardada and guardada[0] == nueva:
                return {"estado": "ya_estaba", "seq": enc.seq}
            return {"estado": "base_vieja", "seq": seq}
        if enc.seq != seq + 1 or enc.previo != cabeza:
            return {"estado": "base_vieja", "seq": seq}
        if not permitido:
            return {"estado": "en_turno", "seq": seq}
        self._guardar(base, entrada)
        return {"estado": "aceptada", "seq": enc.seq}

    def anexar(self, entrada, turno=None):
        if self.cortar_antes:
            self.cortar_antes = False
            raise SinRespuesta("Se cortó la red antes de llegar.")
        enc = cifrado.leer_encabezado(entrada)
        with self._abrir() as base:
            base.execute("BEGIN IMMEDIATE")
            self._al_dia(base)
            vigente = base.execute("SELECT token FROM turno").fetchone()
            propio = vigente is not None and vigente[0] == turno
            respuesta = self._veredicto(base, enc, cifrado.huella(entrada), entrada, vigente is None or propio)
            if propio and respuesta["estado"] in ("aceptada", "ya_estaba"):
                base.execute("DELETE FROM turno")
                self._al_dia(base)
            base.execute("COMMIT")
        if self.cortar_tras_aceptar and respuesta["estado"] == "aceptada":
            self.cortar_tras_aceptar = False
            raise SinRespuesta("Se cortó la red después de aceptar.")
        return respuesta

    def entradas(self, desde):
        with self._abrir() as base:
            return [fila[0] for fila in base.execute("SELECT entrada FROM entradas WHERE seq >= ? ORDER BY seq", (desde,))]

    def subir_foto(self, seq, foto):
        with self._abrir() as base:
            base.execute("INSERT OR REPLACE INTO fotos VALUES (?, ?, ?)", (self._negocio(base), seq, foto))

    def ultima_foto(self, hasta):
        with self._abrir() as base:
            return base.execute("SELECT seq, foto FROM fotos WHERE seq <= ? ORDER BY seq DESC LIMIT 1", (hasta,)).fetchone()

    def subir_archivo(self, id_hex, sobre):
        raise NotImplementedError

    def bajar_archivo(self, id_hex):
        raise NotImplementedError

    def abrir_buzon(self, buzon_hex):
        with self._abrir() as base:
            base.execute("INSERT OR IGNORE INTO buzones VALUES (?, 'abierto', x'', '')", (buzon_hex,))
        return datetime.now(timezone.utc) + timedelta(minutes=15)

    def _existe(self, base, buzon):
        return base.execute("SELECT 1 FROM buzones WHERE buzon = ? AND lado = 'abierto'", (buzon,)).fetchone() is not None

    def solicitar(self, buzon_hex, solicitud):
        with self._abrir() as base:
            if not self._existe(base, buzon_hex):
                raise RechazoCentral(404, "solicitar")
            if base.execute("SELECT 1 FROM buzones WHERE buzon = ? AND lado = 'nuevo'", (buzon_hex,)).fetchone():
                raise RechazoCentral(409, "solicitar")
            base.execute("INSERT INTO buzones VALUES (?, 'nuevo', ?, ?)", (buzon_hex, solicitud, self.instalacion))

    def _mensaje(self, buzon_hex, lado):
        with self._abrir() as base:
            if not self._existe(base, buzon_hex):
                raise RechazoCentral(404, lado)
            return base.execute("SELECT mensaje, instalacion FROM buzones WHERE buzon = ? AND lado = ?", (buzon_hex, lado)).fetchone()

    def leer_solicitud(self, buzon_hex):
        return self._mensaje(buzon_hex, "nuevo")

    def responder(self, buzon_hex, respuesta):
        with self._abrir() as base:
            if not self._existe(base, buzon_hex):
                raise RechazoCentral(404, "responder")
            base.execute("INSERT OR REPLACE INTO buzones VALUES (?, 'aprobador', ?, '')", (buzon_hex, respuesta))

    def respuesta(self, buzon_hex):
        fila = self._mensaje(buzon_hex, "aprobador")
        return fila[0] if fila else None

    def cerrar_buzon(self, buzon_hex):
        with self._abrir() as base:
            base.execute("DELETE FROM buzones WHERE buzon = ?", (buzon_hex,))

    def quitar(self, instalacion_hex):
        with self._abrir() as base:
            base.execute("INSERT INTO quitadas VALUES (?)", (instalacion_hex,))


def existe(ruta):
    return os.path.exists(ruta)
