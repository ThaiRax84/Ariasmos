import hmac
from dataclasses import dataclass

LIBRE, PROPIO, AJENO = "libre", "propio", "ajeno"


@dataclass(frozen=True)
class Peticion:
    instalacion: str
    ficha: str


@dataclass(frozen=True)
class Turno:
    peticion: Peticion
    token: str
    vence: float


class Fila:
    def __init__(self, nuevo_token):
        self.plazo = None
        self.nuevo_token = nuevo_token
        self.espera = []
        self.turno = None
        self.veces = {}

    def _presentes(self):
        return self.espera + ([self.turno.peticion] if self.turno else [])

    def _olvidar_ausentes(self):
        presentes = set(self._presentes())
        self.veces = {p: v for p, v in self.veces.items() if p in presentes}

    def _traspasar(self, ahora):
        if self.turno is None and self.espera:
            self.turno = Turno(
                self.espera.pop(0), self.nuevo_token(), ahora + self.plazo
            )

    def al_dia(self, ahora):
        if self.turno is not None and ahora >= self.turno.vence:
            self.turno = None
        self._traspasar(ahora)
        self._olvidar_ausentes()

    def pedir(self, peticion, ahora, tope_por_equipo, plazo):
        self.plazo = plazo
        self.al_dia(ahora)
        if peticion not in self._presentes():
            suyas = sum(
                1 for p in self._presentes() if p.instalacion == peticion.instalacion
            )
            if suyas >= tope_por_equipo:
                return None
            self.espera.append(peticion)
        self.veces[peticion] = self.veces.get(peticion, 0) + 1
        vez = self.veces[peticion]
        self.al_dia(ahora)
        return vez

    def turno_de(self, peticion, ahora):
        self.al_dia(ahora)
        if self.turno is not None and self.turno.peticion == peticion:
            return self.turno
        return None

    def vigente(self, peticion, vez):
        return self.veces.get(peticion) == vez

    def retirar(self, peticion, ahora):
        self.espera = [p for p in self.espera if p != peticion]
        if self.turno is not None and self.turno.peticion == peticion:
            self.turno = None
        self.al_dia(ahora)

    def juicio(self, token, ahora):
        self.al_dia(ahora)
        if self.turno is None:
            return LIBRE
        if token is not None and hmac.compare_digest(token, self.turno.token):
            return PROPIO
        return AJENO

    def consumir(self, ahora):
        self.turno = None
        self.al_dia(ahora)

    def soltar(self, token, ahora):
        if self.juicio(token, ahora) == PROPIO:
            self.consumir(ahora)

    def quitar(self, instalacion, ahora):
        self.espera = [p for p in self.espera if p.instalacion != instalacion]
        if self.turno is not None and self.turno.peticion.instalacion == instalacion:
            self.turno = None
        self.al_dia(ahora)
