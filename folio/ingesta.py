"""Lectura de PDF, limpieza de encabezados y pies, secciones y fragmentación por página."""

from __future__ import annotations

import logging
import math
import re
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass, field
from hashlib import sha256
from io import BytesIO
from pathlib import Path
from typing import TypedDict

from langchain_text_splitters import RecursiveCharacterTextSplitter
from pypdf import PageObject, PdfReader

from folio import aislado
from folio.texto import normalizar

registro = logging.getLogger(__name__)

MAX_BYTES = 15 * 1024**2
MAX_PAGINAS = 300
MAX_DOCUMENTOS_SESION = 10
MAX_BYTES_SESION = 60 * 1024**2
TIEMPO_MAXIMO_LECTURA = 30
"""Segundos para leer un PDF en el proceso aislado antes de descartarlo."""
MAX_FRAGMENTOS = 1500
TAMANO_FRAGMENTO = 1000
SOLAPE = 160
LINEAS_DE_BORDE = 2
PROPORCION_REPETIDA = 0.6
_FIN_DE_FRASE = (".", ":", "!", "?")


class ErrorIngesta(ValueError):  # noqa: N818 - nombre en español
    """El PDF no se puede usar; el mensaje dice cómo resolverlo."""


class Fragmento(TypedDict):
    doc_id: str
    nombre: str
    pagina: int
    ordinal: int
    seccion: str | None
    texto: str


def _lista_paginas(paginas: tuple[int, ...]) -> str:
    if len(paginas) == 1:
        return f"la página {paginas[0]}"
    if len(paginas) <= 4:  # noqa: PLR2004
        return "las páginas " + ", ".join(map(str, paginas[:-1])) + f" y {paginas[-1]}"
    return f"{len(paginas)} páginas ({', '.join(map(str, paginas[:3]))}…)"


@dataclass(frozen=True)
class Calidad:
    """Resumen de qué tan bien se extrajo el texto del PDF."""

    paginas: int
    sin_texto: tuple[int, ...] = ()
    dudosas: tuple[int, ...] = ()
    lineas_quitadas: int = 0

    def avisos(self) -> list[str]:
        avisos = []
        if self.sin_texto:
            avisos.append(f"{_lista_paginas(self.sin_texto)} no tiene texto extraíble"
                          if len(self.sin_texto) == 1 else
                          f"{_lista_paginas(self.sin_texto)} no tienen texto extraíble")
        if self.dudosas:
            avisos.append(f"el texto de {_lista_paginas(self.dudosas)} podría estar mal extraído")
        return avisos


@dataclass(eq=False)
class Documento:
    doc_id: str
    nombre: str
    fragmentos: list[Fragmento]
    calidad: Calidad = field(default_factory=lambda: Calidad(0))

    @property
    def paginas_con_texto(self) -> int:
        return len({f["pagina"] for f in self.fragmentos})


def texto_para_busqueda(fragmento: Fragmento) -> str:
    """Texto indexado: la sección se antepone cuando el fragmento no empieza con ella."""
    seccion, texto = fragmento["seccion"], fragmento["texto"]
    return f"{seccion}\n{texto}" if seccion and not texto.startswith(seccion) else texto


def texto_para_embedding(fragmento: Fragmento) -> str:
    """Encabezado de contexto con documento y sección, para que el vector no dependa solo del fragmento."""
    contexto = f"Documento: {Path(fragmento['nombre']).stem.replace('_', ' ')}"
    if fragmento["seccion"]:
        contexto += f"\nSección: {fragmento['seccion']}"
    return f"{contexto}\n\n{fragmento['texto']}"


def _clave(linea: str) -> str:
    return re.sub(r"[^\w#]+", " ", re.sub(r"\d+", "#", normalizar(linea))).strip()


def _bordes(lineas: list[str]) -> list[str]:
    if len(lineas) <= 2 * LINEAS_DE_BORDE:
        return lineas
    return lineas[:LINEAS_DE_BORDE] + lineas[-LINEAS_DE_BORDE:]


def lineas_repetidas(paginas: list[list[str]]) -> set[str]:
    """Claves de líneas que se repiten arriba o abajo en la mayoría de las páginas (encabezados y pies)."""
    con_texto = [lineas for lineas in paginas if lineas]
    if len(con_texto) < 3:  # noqa: PLR2004
        return set()
    conteo: Counter[str] = Counter()
    for lineas in con_texto:
        conteo.update({_clave(linea) for linea in _bordes(lineas)} - {""})
    minimo = max(3, math.ceil(PROPORCION_REPETIDA * len(con_texto)))
    return {clave for clave, n in conteo.items() if n >= minimo and len(clave) <= 120}  # noqa: PLR2004


def _sin_bordes_repetidos(lineas: list[str], repetidas: set[str]) -> tuple[list[str], int]:
    if not repetidas:
        return lineas, 0
    n = len(lineas)
    bordes = set(range(n)) if n <= 2 * LINEAS_DE_BORDE else {*range(LINEAS_DE_BORDE), *range(n - LINEAS_DE_BORDE, n)}
    conservar = [linea for i, linea in enumerate(lineas) if not (i in bordes and _clave(linea) in repetidas)]
    return conservar, n - len(conservar)


def _es_titulo(linea: str, anterior: str | None, siguiente: str | None) -> bool:
    texto = linea.strip()
    if not 3 <= len(texto) <= 70 or texto.endswith((".", ",", ";", ":")) or len(texto.split()) > 9:  # noqa: PLR2004
        return False
    if not (texto[0].isupper() or texto[0].isdigit()):
        return False
    if siguiente is None or len(siguiente.strip()) < 40:  # noqa: PLR2004
        return False
    return anterior is None or anterior.rstrip().endswith(_FIN_DE_FRASE)


def _bloques(lineas: list[str], seccion_previa: str | None) -> list[tuple[str | None, str]]:
    bloques: list[tuple[str | None, list[str]]] = [(seccion_previa, [])]
    for i, linea in enumerate(lineas):
        anterior = lineas[i - 1] if i else None
        siguiente = lineas[i + 1] if i + 1 < len(lineas) else None
        if _es_titulo(linea, anterior, siguiente):
            bloques.append((linea.strip(), [linea]))
        else:
            bloques[-1][1].append(linea)
    return [(seccion, "\n".join(contenido)) for seccion, contenido in bloques if contenido]


def _dudosa(texto: str) -> bool:
    visibles = [c for c in texto if not c.isspace()]
    if len(visibles) < 200:  # noqa: PLR2004
        return False
    if "�" in texto or re.search(r"\(cid:\d+\)", texto):
        return True
    return sum(c.isalpha() for c in visibles) / len(visibles) < 0.35  # noqa: PLR2004


def _extraer(pagina: PageObject) -> str:
    try:
        return pagina.extract_text() or ""
    except Exception:  # pypdf puede fallar en una página dañada; el resto del PDF sigue siendo útil
        registro.warning("No se pudo extraer el texto de una página", exc_info=True)
        return ""


def _abrir(data: bytes) -> PdfReader:
    try:
        lector = PdfReader(BytesIO(data))
        # Muchos PDF cifrados solo restringen la edición: se abren con contraseña vacía.
        if lector.is_encrypted and not lector.decrypt(""):
            raise ErrorIngesta("El PDF pide contraseña para abrirse. Desbloquéalo y vuelve a subirlo.")
        _ = len(lector.pages)
    except ErrorIngesta:
        raise
    except Exception as exc:
        registro.info("PDF ilegible", exc_info=True)
        raise ErrorIngesta("No se pudo leer el archivo. Comprueba que sea un PDF válido.") from exc
    return lector


def fragmentar(data: bytes, nombre: str) -> Documento:
    """Convierte un PDF en fragmentos que nunca cruzan de una página a otra."""
    if len(data) > MAX_BYTES:
        raise ErrorIngesta("El PDF supera los 15 MB.")
    lector = _abrir(data)
    if len(lector.pages) > MAX_PAGINAS:
        raise ErrorIngesta("El límite por PDF es de 300 páginas.")

    paginas = [[linea for linea in _extraer(p).splitlines() if linea.strip()] for p in lector.pages]
    repetidas = lineas_repetidas(paginas)
    divisor = RecursiveCharacterTextSplitter(chunk_size=TAMANO_FRAGMENTO, chunk_overlap=SOLAPE)
    doc_id = sha256(data).hexdigest()
    nombre_archivo = Path(nombre).name
    fragmentos: list[Fragmento] = []
    sin_texto: list[int] = []
    dudosas: list[int] = []
    quitadas = 0
    seccion: str | None = None
    for numero, lineas_crudas in enumerate(paginas, 1):
        lineas, n_quitadas = _sin_bordes_repetidos(lineas_crudas, repetidas)
        quitadas += n_quitadas
        texto_pagina = "\n".join(lineas)
        if sum(not c.isspace() for c in texto_pagina) < 20:  # noqa: PLR2004
            sin_texto.append(numero)
            continue
        if _dudosa(texto_pagina):
            dudosas.append(numero)
        for seccion_bloque, bloque in _bloques(lineas, seccion):
            seccion = seccion_bloque
            for texto in divisor.split_text(bloque):
                fragmentos.append(Fragmento(doc_id=doc_id, nombre=nombre_archivo, pagina=numero,
                                            ordinal=len(fragmentos), seccion=seccion, texto=texto))
                if len(fragmentos) > MAX_FRAGMENTOS:
                    raise ErrorIngesta("Divide el documento en PDF más pequeños.")
    if not fragmentos:
        raise ErrorIngesta("El PDF carece de texto extraíble. Aplica OCR y vuelve a subirlo.")
    calidad = Calidad(paginas=len(paginas), sin_texto=tuple(sin_texto), dudosas=tuple(dudosas),
                      lineas_quitadas=quitadas)
    return Documento(doc_id=doc_id, nombre=nombre_archivo, fragmentos=fragmentos, calidad=calidad)


def espacio_en_sesion(pesos: Sequence[int], nuevo: int) -> str | None:
    """None si un PDF de `nuevo` bytes cabe junto a los que ya hay; si no, por qué no cabe."""
    if len(pesos) >= MAX_DOCUMENTOS_SESION:
        return f"tu biblioteca ya tiene {MAX_DOCUMENTOS_SESION} PDF, el máximo por sesión"
    if sum(pesos) + nuevo > MAX_BYTES_SESION:
        return f"con él, tu biblioteca pasaría de {MAX_BYTES_SESION >> 20} MB, el máximo por sesión"
    return None


def fragmentar_aislado(data: bytes, nombre: str, *, limite_s: float = TIEMPO_MAXIMO_LECTURA) -> Documento:
    """fragmentar() en un proceso aparte: un PDF que cuelga al lector o agota la memoria se descarta con un aviso."""
    if len(data) > MAX_BYTES:  # antes de copiar el archivo al otro proceso
        raise ErrorIngesta("El PDF supera los 15 MB.")
    try:
        return aislado.ejecutar(fragmentar, data, nombre, limite_s=limite_s)
    except aislado.TiempoAgotado:
        raise ErrorIngesta(f"Leerlo tomó más de {limite_s:g} segundos, así que se detuvo. Puede estar dañado o "
                           "ser demasiado complejo.") from None
    except aislado.MemoriaAgotada:
        raise ErrorIngesta("Leerlo necesitaba más memoria de la permitida, así que se detuvo. Puede estar "
                           "dañado.") from None
    except aislado.ErrorAislado:
        raise ErrorIngesta("El lector de PDF se detuvo con este archivo. Puede estar dañado.") from None
