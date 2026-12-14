"""Búsqueda local sin claves de API: TF-IDF por n-gramas de caracteres, por palabras o mezcla de ambos."""

from __future__ import annotations

import time
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal

import numpy as np
from scipy.sparse import spmatrix
from sklearn.feature_extraction.text import TfidfVectorizer

from folio.ingesta import Fragmento, texto_para_busqueda
from folio.texto import PALABRAS_VACIAS, dividir_oraciones, legible

Motor = Literal["caracteres", "palabras", "mezcla"]
Confianza = Literal["alta", "dudosa", "nula"]
MOTORES: tuple[Motor, ...] = ("caracteres", "palabras", "mezcla")
MOTOR_PREDETERMINADO: Motor = "caracteres"
NOMBRES_MOTOR: dict[Motor, str] = {
    "caracteres": "Fragmentos de palabra",
    "palabras": "Palabras exactas",
    "mezcla": "Mezcla de ambos",
}


@dataclass(frozen=True)
class Umbrales:
    """Por debajo de `minimo` Folio no responde; por debajo de `seguro`, o si la ventaja sobre la mejor
    página alternativa es menor que `margen`, responde marcando la coincidencia como dudosa."""

    minimo: float
    seguro: float
    margen: float


# Ajustados con `python -m folio.evaluacion --ajustar`, solo con las preguntas de desarrollo.
UMBRALES: dict[Motor, Umbrales] = {
    "caracteres": Umbrales(minimo=0.2, seguro=0.2, margen=0.005),
    "palabras": Umbrales(minimo=0.19, seguro=0.19, margen=0.035),
    "mezcla": Umbrales(minimo=0.17, seguro=0.17, margen=0.005),
}
SIN_UMBRALES = Umbrales(minimo=0.0, seguro=0.0, margen=0.0)
# La respuesta de una frase solo se muestra si la oración elegida aventaja a la segunda en esta proporción de su
# puntaje. Ajustado con las preguntas de desarrollo para una precisión de al menos 95 %; 1.01 significa «nunca».
UMBRAL_ORACION: dict[Motor, float] = {"caracteres": 0.77, "palabras": 1.01, "mezcla": 0.9}


class Hit(Fragmento):
    similitud: float


def como_hit(f: Fragmento, similitud: float) -> Hit:
    return Hit(doc_id=f["doc_id"], nombre=f["nombre"], pagina=f["pagina"], ordinal=f["ordinal"],
               seccion=f["seccion"], texto=f["texto"], similitud=similitud)


@dataclass
class Resultado:
    hits: list[Hit]
    confianza: Confianza
    margen: float
    oracion: str | None
    motor: Motor
    ms: float
    ventaja_oracion: float = 0.0


def _vectorizador(tipo: Literal["palabras", "caracteres"]) -> TfidfVectorizer:
    if tipo == "palabras":
        return TfidfVectorizer(strip_accents="unicode", sublinear_tf=True, token_pattern=r"(?u)\b\w+\b",  # noqa: S106 - no es una contraseña
                               stop_words=PALABRAS_VACIAS)
    return TfidfVectorizer(strip_accents="unicode", sublinear_tf=True, analyzer="char_wb", ngram_range=(3, 5))


class IndiceLocal:
    """Índice TF-IDF en memoria sobre los fragmentos seleccionados."""

    def __init__(self, fragmentos: Sequence[Fragmento], motor: Motor = MOTOR_PREDETERMINADO) -> None:
        self.fragmentos = list(fragmentos)
        self.motor: Motor = motor
        tipos: tuple[Literal["palabras", "caracteres"], ...] = (
            ("palabras", "caracteres") if motor == "mezcla" else (motor,))
        self._divisor = len(tipos)
        self._partes: list[tuple[TfidfVectorizer, spmatrix]] = []
        textos = [texto_para_busqueda(f) for f in self.fragmentos]
        for tipo in tipos:
            vectorizador = _vectorizador(tipo)
            try:
                self._partes.append((vectorizador, vectorizador.fit_transform(textos)))
            except ValueError:  # vocabulario vacío: ningún fragmento tiene palabras útiles
                continue

    def puntajes(self, consulta: str) -> np.ndarray:
        total = np.zeros(len(self.fragmentos))
        for vectorizador, matriz in self._partes:
            total += (matriz @ vectorizador.transform([consulta]).T).toarray().ravel()
        return total / self._divisor

    def mejor_oracion(self, consulta: str, texto: str) -> tuple[str | None, float]:
        """La oración del pasaje que más se parece a la pregunta y su ventaja relativa sobre la segunda (0 a 1)."""
        oraciones = [o for o in dividir_oraciones(legible(texto)) if len(o) >= 25]  # noqa: PLR2004
        if not oraciones or not self._partes:
            return None, 0.0
        total = np.zeros(len(oraciones))
        for vectorizador, _ in self._partes:
            total += (vectorizador.transform(oraciones) @ vectorizador.transform([consulta]).T).toarray().ravel()
        orden = np.argsort(-total, kind="stable")
        primero = float(total[orden[0]])
        if primero <= 0:
            return None, 0.0
        segundo = float(total[orden[1]]) if len(orden) > 1 else 0.0
        return oraciones[int(orden[0])], (primero - segundo) / primero

    def buscar(self, consulta: str, k: int = 4, umbrales: Umbrales | None = None,
               umbral_oracion: float | None = None) -> Resultado:
        inicio = time.perf_counter()
        limites = umbrales or UMBRALES[self.motor]
        puntajes = self.puntajes(consulta) if self.fragmentos else np.zeros(0)
        orden = np.argsort(-puntajes, kind="stable")
        hits = [como_hit(self.fragmentos[i], float(puntajes[i])) for i in orden[:k] if puntajes[i] > 0]
        primero = float(puntajes[orden[0]]) if len(orden) else 0.0
        # El margen se mide contra la mejor página distinta: dos fragmentos de la misma página no son ambigüedad.
        lugar = (self.fragmentos[orden[0]]["doc_id"], self.fragmentos[orden[0]]["pagina"]) if len(orden) else None
        segundo = next((float(puntajes[i]) for i in orden[1:]
                        if (self.fragmentos[i]["doc_id"], self.fragmentos[i]["pagina"]) != lugar), 0.0)
        margen = primero - segundo
        confianza: Confianza
        if not hits or primero <= limites.minimo:
            confianza = "nula"
        elif primero <= limites.seguro or margen < limites.margen:
            confianza = "dudosa"
        else:
            confianza = "alta"
        oracion, ventaja = self.mejor_oracion(consulta, hits[0]["texto"]) if hits else (None, 0.0)
        limite = UMBRAL_ORACION[self.motor] if umbral_oracion is None else umbral_oracion
        if confianza != "alta" or ventaja < limite:
            oracion = None
        return Resultado(hits=hits, confianza=confianza, margen=margen, oracion=oracion, motor=self.motor,
                         ms=(time.perf_counter() - inicio) * 1000, ventaja_oracion=ventaja)


def buscar_local(consulta: str, fragmentos: Sequence[Fragmento], k: int = 4,
                 motor: Motor = MOTOR_PREDETERMINADO, umbrales: Umbrales | None = None) -> Resultado:
    return IndiceLocal(fragmentos, motor).buscar(consulta, k, umbrales)
