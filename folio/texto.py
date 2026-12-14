"""Utilidades de texto compartidas por la ingesta, la búsqueda y la interfaz."""

from __future__ import annotations

import html
import itertools
import re
import unicodedata

PALABRAS_VACIAS: list[str] = [
    "a", "al", "con", "de", "del", "el", "en", "es", "la", "las", "lo", "los",
    "para", "por", "que", "qué", "se", "un", "una", "y",
]
_FIN_DE_FRASE = (".", ":", ";", "!", "?")


def normalizar(texto: str) -> str:
    """Minúsculas y sin acentos, para comparar palabras sin importar la tilde."""
    return unicodedata.normalize("NFKD", texto.lower()).encode("ascii", "ignore").decode()


_VACIAS_NORMALIZADAS = {normalizar(p) for p in PALABRAS_VACIAS}


def contar(n: int, singular: str, plural: str | None = None) -> str:
    """«1 página», «3 páginas»."""
    return f"{n} {singular if n == 1 else plural or singular + 's'}"


def corto(texto: str, limite: int = 36) -> str:
    return texto if len(texto) <= limite else texto[: limite - 1] + "…"


def md(texto: str) -> str:
    """Escapa los caracteres que Markdown interpretaría, incluido $, que activa LaTeX."""
    return re.sub(r"([\\`*_\[\]<>#|~$])", r"\\\1", texto)


def legible(texto: str) -> str:
    """Une los saltos de línea que el PDF usa solo para ajustar el ancho; conserva títulos y párrafos."""
    lineas = [linea.strip() for linea in texto.splitlines() if linea.strip()]
    if len(lineas) < 2:  # noqa: PLR2004
        return " ".join(lineas)
    largos = sorted(map(len, lineas))
    ancho = largos[int(len(largos) * 0.75)]
    salida = lineas[0]
    for anterior, linea in itertools.pairwise(lineas):
        if re.search(r"\w-$", anterior) and linea[:1].islower():
            salida = salida[:-1] + linea
        elif len(anterior) >= 0.8 * ancho and not anterior.endswith(_FIN_DE_FRASE):
            salida += " " + linea
        else:
            salida += "\n" + linea
    return salida


def dividir_oraciones(texto: str) -> list[str]:
    """Separa un texto ya legible en oraciones y líneas sueltas, sin perder caracteres."""
    partes: list[str] = []
    for linea in texto.split("\n"):
        partes.extend(p for p in re.split(r"(?<=[.!?])\s+(?=[¿¡\"«(]?[A-ZÁÉÍÓÚÑ0-9])", linea) if p.strip())
    return partes


def claves_consulta(consulta: str) -> set[str]:
    claves = {normalizar(p) for p in re.findall(r"\w+", consulta)} - _VACIAS_NORMALIZADAS
    return {c for c in claves if len(c) > 2 or c.isdigit()}  # noqa: PLR2004


def resaltar(texto: str, consulta: str, oracion: str | None = None) -> str:
    """Escapa el pasaje como HTML, marca las palabras que comparte con la consulta y subraya la oración elegida."""
    claves = claves_consulta(consulta)

    def marcar(fragmento: str) -> str:
        partes = re.split(r"(\w+)", fragmento)
        return "".join(
            f"<mark>{html.escape(p)}</mark>" if i % 2 and normalizar(p) in claves else html.escape(p)
            for i, p in enumerate(partes)
        )

    if oracion and oracion in texto:
        inicio = texto.index(oracion)
        fin = inicio + len(oracion)
        return f'{marcar(texto[:inicio])}<span class="oracion">{marcar(oracion)}</span>{marcar(texto[fin:])}'
    return marcar(texto)


def _comparable(texto: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[^\w\s]", " ", normalizar(texto))).strip()


def verificar_cita(cita: str, pasaje: str) -> bool:
    """True si la cita aparece literalmente en el pasaje (sin contar mayúsculas, acentos ni puntuación)."""
    pasaje_comparable = _comparable(legible(pasaje))
    trozos = [_comparable(t) for t in re.split(r"\.\.\.|…", cita)]
    trozos = [t for t in trozos if t]
    if not trozos or sum(map(len, trozos)) < 8:  # noqa: PLR2004
        return False
    return all(t in pasaje_comparable for t in trozos)
