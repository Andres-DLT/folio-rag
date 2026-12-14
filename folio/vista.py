"""Fragmentos de HTML de la interfaz. Todo texto que viene del PDF o del modelo se escapa aquí."""

from __future__ import annotations

import html
from collections.abc import Mapping, Sequence
from typing import Any

from folio.texto import legible, resaltar


def cita_html(hit: Mapping[str, Any], consulta: str, fuente: str, *, oracion: str | None = None,
              recorte: int | None = None, verificada: bool | None = None) -> str:
    """Pasaje como cita: texto literal con lo que coincide resaltado y el número de página al margen."""
    texto = legible(str(hit["texto"]))
    if recorte and len(texto) > recorte:
        inicio = texto.find(oracion) if oracion and oracion in texto else 0
        inicio = max(0, min(inicio - 80, len(texto) - recorte))
        texto = ("… " if inicio else "") + texto[inicio:inicio + recorte].rsplit(" ", 1)[0] + " …"
    sello = ""
    if verificada is True:
        sello = ' <span class="sello sello-ok">✓ Cita verificada en el pasaje</span>'
    elif verificada is False:
        sello = ' <span class="sello sello-alerta">! La cita no aparece literalmente en el pasaje</span>'
    return (f'<figure class="cita"><blockquote class="cita-texto">{resaltar(texto, consulta, oracion)}</blockquote>'
            f'<div class="cita-folio"><small>pág.</small><span class="cita-num">{int(hit["pagina"])}</span></div>'
            f'<figcaption class="cita-fuente">{html.escape(fuente)}{sello}</figcaption></figure>')


def pasajes_html(hits: Sequence[Mapping[str, Any]], consulta: str, citados: Sequence[int]) -> str:
    """Lista ordenada de pasajes recuperados con su similitud; marca los que sustentan la respuesta."""
    filas = []
    for i, h in enumerate(hits, 1):
        similitud = float(h["similitud"])
        ancho = max(0.0, min(1.0, similitud)) * 100
        citado = '<span class="pasaje-citado">citado</span>' if i in citados else ""
        seccion = f', {html.escape(str(h["seccion"]))}' if h.get("seccion") else ""
        filas.append(
            f'<li class="pasaje"><div class="pasaje-cab"><span class="pasaje-n">{i}</span>'
            f'<span class="pasaje-doc">{html.escape(str(h["nombre"]))}, pág. {int(h["pagina"])}{seccion}</span>'
            f'{citado}<span class="pasaje-sim" title="Similitud coseno"><span class="barra">'
            f'<span style="width:{ancho:.0f}%"></span></span>{similitud:.3f}</span></div>'
            f'<div class="pasaje-texto">{resaltar(legible(str(h["texto"])), consulta)}</div></li>')
    return f'<ol class="pasajes">{"".join(filas)}</ol>'


def marca_html(compacta: bool = False) -> str:
    clase = "folio-marca compacta" if compacta else "folio-marca"
    return f'<h1 class="{clase}">Folio</h1>'
