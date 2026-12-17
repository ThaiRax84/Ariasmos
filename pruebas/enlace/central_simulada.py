"""Central simulada: guarda bytes, solo lee el encabezado en claro y habla la interfaz de enlace.central.Central."""
import os
import sqlite3
from datetime import datetime, timedelta, timezone

from enlace.central import RechazoCentral, SinRespuesta

from nucleo import cifrado_enlace as cifrado


class _Cerrable:
    def __init__(self, base):
        self.base = base

    def __enter__(self):
        return self.base

    def __exit__(self, *_):
        self.base.close()


class CentralSimulada:
    def __init__(self, ruta, instalacion=""):
        self.ruta = ruta
        self.instalacion = instalacion
        with self._abrir() as base:
            base.execute("CREATE TABLE IF NOT EXISTS entradas (negocio BLOB, seq INTEGER, huella BLOB, entrada BLOB, PRIMARY KEY (negocio, seq))")
            base.execute("CREATE TABLE IF NOT EXISTS fotos (negocio BLOB, seq INTEGER, foto BLOB, PRIMARY KEY (negocio, seq))")
            base.execute("CREATE TABLE IF NOT EXISTS buzones (buzon TEXT, lado TEXT, mensaje BLOB, instalacion TEXT, PRIMARY KEY (buzon, lado))")
            base.execute("CREATE TABLE IF NOT EXISTS quitadas (instalacion TEXT)")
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

    def anexar(self, entrada):
        if self.cortar_antes:
            self.cortar_antes = False
            raise SinRespuesta("Se cortó la red antes de llegar.")
        enc = cifrado.leer_encabezado(entrada)
        nueva = cifrado.huella(entrada)
        with self._abrir() as base:
            base.execute("BEGIN IMMEDIATE")
            ultima = base.execute("SELECT seq, huella FROM entradas WHERE negocio = ? ORDER BY seq DESC LIMIT 1", (enc.negocio,)).fetchone()
            seq, cabeza = ultima if ultima else (0, cifrado.PREVIO_INICIAL)
            if enc.seq <= seq:
                guardada = base.execute("SELECT huella FROM entradas WHERE negocio = ? AND seq = ?", (enc.negocio, enc.seq)).fetchone()
                base.execute("COMMIT")
                if guardada and guardada[0] == nueva:
                    return {"estado": "ya_estaba", "seq": enc.seq}
                return {"estado": "base_vieja", "seq": seq}
            if enc.seq != seq + 1 or enc.previo != cabeza:
                base.execute("COMMIT")
                return {"estado": "base_vieja", "seq": seq}
            self._guardar(base, entrada)
            base.execute("COMMIT")
        if self.cortar_tras_aceptar:
            self.cortar_tras_aceptar = False
            raise SinRespuesta("Se cortó la red después de aceptar.")
        return {"estado": "aceptada", "seq": enc.seq}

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
