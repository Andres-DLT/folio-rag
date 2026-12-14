"""Imagen de la página original con el pasaje resaltado (pdfplumber + pypdfium2, licencias permisivas)."""

from __future__ import annotations

import difflib
import re
from collections.abc import Sequence
from io import BytesIO
from typing import Any

import pdfplumber
from PIL import Image, ImageChops, ImageDraw

from folio import aislado
from folio.texto import normalizar

Caja = tuple[float, float, float, float]
RESALTADOR_SUAVE = (251, 243, 190)
RESALTADOR = (243, 227, 124)
TINTA_VERDE = (47, 107, 87)
TIEMPO_MAXIMO_PAGINA = 20
"""Segundos para dibujar una página en el proceso aislado."""


def _palabra(texto: str) -> str:
    return re.sub(r"[^\w]", "", normalizar(texto))


def cajas_del_texto(palabras: Sequence[dict[str, Any]], texto: str, minimo: int = 3) -> list[Caja]:
    """Cajas de las palabras de la página que forman tramos del texto buscado, en el mismo orden."""
    objetivo = [p for p in (_palabra(w) for w in texto.split()) if p]
    fuente = [_palabra(str(p["text"])) for p in palabras]
    if not objetivo or not fuente:
        return []
    minimo = min(minimo, len(objetivo))
    comparador = difflib.SequenceMatcher(a=fuente, b=objetivo, autojunk=False)
    cajas: list[Caja] = []
    for bloque in comparador.get_matching_blocks():
        if bloque.size >= minimo:
            cajas.extend((float(p["x0"]), float(p["top"]), float(p["x1"]), float(p["bottom"]))
                         for p in palabras[bloque.a:bloque.a + bloque.size])
    return cajas


def unir_por_linea(cajas: Sequence[Caja], holgura: float = 2.5) -> list[Caja]:
    """Funde las cajas de una misma línea en una franja, como un trazo de resaltador."""
    lineas: list[list[float]] = []
    for x0, top, x1, bottom in sorted(cajas, key=lambda c: (round(c[1]), c[0])):
        ultima = lineas[-1] if lineas else None
        if ultima and abs(ultima[1] - top) <= holgura and x0 - ultima[2] <= 12:  # noqa: PLR2004
            ultima[2] = max(ultima[2], x1)
            ultima[3] = max(ultima[3], bottom)
        else:
            lineas.append([x0, top, x1, bottom])
    return [(x0 - 1.5, top - 1, x1 + 1.5, bottom + 1) for x0, top, x1, bottom in lineas]


def renderizar(data: bytes, pagina: int, texto: str, cita: str | None = None, *, resolucion: int = 110,
               recortar: bool = True) -> Image.Image:
    """Dibuja la página `pagina` (desde 1) con el fragmento resaltado y la cita, si hay, subrayada.

    El color se aplica en modo multiplicar, como un resaltador real: el texto conserva su negro. Con `recortar`,
    la imagen se limita a la franja del pasaje con algo de contexto, a todo lo ancho de la hoja."""
    with pdfplumber.open(BytesIO(data), password="") as pdf:
        hoja = pdf.pages[pagina - 1]
        palabras = hoja.extract_words(use_text_flow=True)
        base = hoja.to_image(resolution=resolucion).original.convert("RGB")
        escala = resolucion / 72
        x_origen, y_origen = float(hoja.bbox[0]), float(hoja.bbox[1])

        def a_pixeles(c: Caja) -> tuple[float, float, float, float]:
            return ((c[0] - x_origen) * escala, (c[1] - y_origen) * escala,
                    (c[2] - x_origen) * escala, (c[3] - y_origen) * escala)

        capa = Image.new("RGB", base.size, "white")
        dibujo = ImageDraw.Draw(capa)
        franjas = [a_pixeles(c) for c in unir_por_linea(cajas_del_texto(palabras, texto))]
        for franja in franjas:
            dibujo.rectangle(franja, fill=RESALTADOR_SUAVE)
        subrayados = unir_por_linea(cajas_del_texto(palabras, cita, minimo=2)) if cita else []
        for caja in subrayados:
            dibujo.rectangle(a_pixeles(caja), fill=RESALTADOR)
        resultado = ImageChops.multiply(base, capa)
        trazo = ImageDraw.Draw(resultado)
        for caja in subrayados:
            x0, _, x1, y1 = a_pixeles(caja)
            trazo.line([(x0, y1 + 1), (x1, y1 + 1)], fill=TINTA_VERDE, width=max(2, round(escala * 1.2)))
        if recortar and franjas:
            arriba = max(0, int(min(f[1] for f in franjas) - 70 * escala))
            abajo = min(resultado.height, int(max(f[3] for f in franjas) + 90 * escala))
            resultado = resultado.crop((0, arriba, resultado.width, abajo))
        return resultado


def renderizar_aislado(data: bytes, pagina: int, texto: str, cita: str | None = None, *,
                       limite_s: float = TIEMPO_MAXIMO_PAGINA) -> Image.Image:
    """renderizar() en un proceso aparte, con tiempo y memoria limitados. Lanza aislado.ErrorAislado si falla."""
    return aislado.ejecutar(renderizar, data, pagina, texto, cita, limite_s=limite_s)
