from datetime import datetime
from typing import Any

import numpy as np

from folio.busqueda import Hit
from folio.exportar import conversacion_markdown
from folio.ingesta import fragmentar
from folio.pagina import cajas_del_texto, renderizar, renderizar_aislado, unir_por_linea
from folio.vista import cita_html, pasajes_html


def hit(texto: str = "El compost se voltea cada 14 días.", nombre: str = "manual.pdf", pagina: int = 2) -> Hit:
    return Hit(doc_id="d", nombre=nombre, pagina=pagina, ordinal=0, seccion="Compostaje", texto=texto, similitud=0.4)


def test_cita_escapa_el_pdf_y_muestra_la_pagina() -> None:
    salida = cita_html(hit("Texto <img src=x onerror=alert(1)> literal"), "texto", "Texto literal de <b>x</b>.pdf")
    assert "<img" not in salida and "&lt;img" in salida
    assert "&lt;b&gt;x&lt;/b&gt;" in salida
    assert '<span class="cita-num">2</span>' in salida


def test_sellos_de_verificacion() -> None:
    assert "Cita verificada" in cita_html(hit(), "x", "f", verificada=True)
    assert "no aparece literalmente" in cita_html(hit(), "x", "f", verificada=False)
    assert "sello" not in cita_html(hit(), "x", "f")


def test_recorte_alrededor_de_la_oracion() -> None:
    texto = "Inicio. " + "relleno " * 80 + "La frase buscada está aquí. " + "más " * 80
    salida = cita_html(hit(texto), "frase", "f", oracion="La frase buscada está aquí.", recorte=200)
    assert salida.count("…") == 2 and "La <mark>frase</mark> buscada" in salida


def test_lista_de_pasajes() -> None:
    salida = pasajes_html([hit(nombre="<x>.pdf"), hit(pagina=3)], "compost", [2])
    assert "&lt;x&gt;.pdf, pág. 2, Compostaje" in salida
    assert salida.count('class="pasaje-citado"') == 1 and 'style="width:40%"' in salida


def test_pagina_original_resaltada_y_recortada(reglamento: bytes) -> None:
    fragmento = next(f for f in fragmentar(reglamento, "r.pdf").fragmentos if f["seccion"] == "Préstamo de maquinaria")
    completa = renderizar(reglamento, fragmento["pagina"], fragmento["texto"], recortar=False)
    cita = "Cada préstamo dura como máximo 48 horas"
    recortada = renderizar(reglamento, fragmento["pagina"], fragmento["texto"], cita)
    assert recortada.width == completa.width and recortada.height < completa.height / 2
    rgb = np.asarray(recortada.convert("RGB")).astype(int)
    amarillos = int(((rgb[..., 0] > 230) & (rgb[..., 1] > 210) & (rgb[..., 2] < 200)).sum())
    assert amarillos > 1000


def test_pagina_dibujada_en_otro_proceso(reglamento: bytes) -> None:
    fragmento = fragmentar(reglamento, "r.pdf").fragmentos[0]
    directa = renderizar(reglamento, fragmento["pagina"], fragmento["texto"])
    aparte = renderizar_aislado(reglamento, fragmento["pagina"], fragmento["texto"])
    assert aparte.size == directa.size
    assert aparte.tobytes() == directa.tobytes()


def test_cajas_y_franjas() -> None:
    palabras = [{"text": t, "x0": i * 10.0, "x1": i * 10.0 + 8, "top": 0.0, "bottom": 10.0}
                for i, t in enumerate(["uno", "dos", "tres", "cuatro", "cinco"])]
    cajas = cajas_del_texto(palabras, "dos tres cuatro")
    assert len(cajas) == 3 and len(unir_por_linea(cajas)) == 1


def test_exportar_conversacion() -> None:
    mensajes: list[dict[str, Any]] = [
        {"evento": "ok", "texto": "Añadiste manual.pdf: 3 páginas."},
        {"pregunta": "¿Cada cuánto?", "modo": "local", "hits": [hit()], "ids": [1], "confianza": "alta",
         "oracion": "El compost se voltea cada 14 días.", "texto": ""},
        {"pregunta": "¿Y en la nube?", "modo": "nube", "hits": [hit()], "ids": [1], "texto": "Cada 14 días.",
         "fuentes": [{"id": 1, "cita": "cada 14 días", "verificada": False}]},
        {"pregunta": "¿Wifi?", "modo": "local", "hits": [], "ids": [], "confianza": "nula", "texto": "No encontré."},
    ]
    salida = conversacion_markdown(mensajes, datetime(2026, 12, 13, 22, 5), "fragmentos de palabra")
    assert "Exportada el 13/12/2026 a las 22:05" in salida
    assert "**El compost se voltea cada 14 días.**" in salida
    assert "> — manual.pdf, página 2, Compostaje" in salida
    assert "«cada 14 días» (cita no encontrada literalmente en el pasaje)" in salida
    assert "## ¿Wifi?\n\nNo encontré." in salida
