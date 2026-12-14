import html
import re

from hypothesis import given
from hypothesis import strategies as st

from folio.texto import contar, corto, dividir_oraciones, legible, md, normalizar, resaltar, verificar_cita


def test_normalizar_quita_acentos_y_mayusculas() -> None:
    assert normalizar("Ñandú ÁRBOL") == "nandu arbol"


def test_contar_y_plurales() -> None:
    assert contar(1, "página") == "1 página"
    assert contar(3, "página") == "3 páginas"
    assert contar(2, "pasaje recuperado", "pasajes recuperados") == "2 pasajes recuperados"


def test_corto() -> None:
    assert corto("abc", 5) == "abc"
    assert corto("abcdefgh", 5) == "abcd…"


def test_md_escapa_markdown_y_latex() -> None:
    assert md("costo_total $500 *nota*") == r"costo\_total \$500 \*nota\*"


def test_legible_une_saltos_de_ajuste_y_conserva_titulos() -> None:
    texto = ("Devoluciones\n"
             "La política permite cambiar cualquier herramienta defectuosa durante los primeros\n"
             "treinta días posteriores a la compra, siempre que el socio presente el comprobante\n"
             "original.\n"
             "Fin")
    assert legible(texto) == ("Devoluciones\nLa política permite cambiar cualquier herramienta defectuosa durante "
                              "los primeros treinta días posteriores a la compra, siempre que el socio presente el "
                              "comprobante original.\nFin")


def test_legible_une_palabras_cortadas_con_guion() -> None:
    texto = ("Esta es una línea suficientemente larga que termina con una infor-\n"
             "mación cortada al final de la línea por el ancho de la página.")
    assert "información cortada" in legible(texto)


def test_dividir_oraciones() -> None:
    assert dividir_oraciones("Riego\nEl agua llega. Se pospone si llueve.") == [
        "Riego", "El agua llega.", "Se pospone si llueve."]


def test_resaltar_escapa_html_y_marca_coincidencias() -> None:
    salida = resaltar("El compost <script>alert(1)</script> se voltea", "¿Cada cuánto se voltea el compost?")
    assert "<script>" not in salida
    assert "&lt;script&gt;" in salida
    assert "<mark>compost</mark>" in salida and "<mark>voltea</mark>" in salida
    assert "<mark>se</mark>" not in salida  # palabra vacía


def test_resaltar_subraya_la_oracion() -> None:
    salida = resaltar("Primera. El compost se voltea cada 14 días.", "compost", "El compost se voltea cada 14 días.")
    assert '<span class="oracion">El <mark>compost</mark>' in salida


def test_verificar_cita() -> None:
    pasaje = "Cada préstamo dura como máximo 48 horas y se reserva\ncon al menos dos días de anticipación."
    assert verificar_cita("Cada prestamo dura como maximo 48 horas", pasaje)
    assert verificar_cita("cada préstamo dura … dos días de anticipación", pasaje)
    assert verificar_cita("se reserva con al menos dos días", pasaje)  # cruza un salto de línea
    assert not verificar_cita("dura 72 horas", pasaje)
    assert not verificar_cita("48", pasaje)  # demasiado corta para verificar algo


# Sin guiones ni separadores de línea poco comunes: legible() une "infor-\nmación" a propósito.
TEXTO = st.text(alphabet=st.characters(exclude_categories=["Cs"],
                                       exclude_characters="-\r\x0b\x0c\x1c\x1d\x1e\x85\u2028\u2029"), max_size=400)


@given(TEXTO, st.text(max_size=60))
def test_resaltar_nunca_deja_html_sin_escapar(texto: str, consulta: str) -> None:
    salida = resaltar(texto, consulta)
    sin_marcas = re.sub(r"</?mark>", "", salida)
    assert "<" not in sin_marcas
    assert html.unescape(sin_marcas) == texto


@given(TEXTO)
def test_legible_no_pierde_contenido(texto: str) -> None:
    assert re.sub(r"\s", "", legible(texto)) == re.sub(r"\s", "", texto)
