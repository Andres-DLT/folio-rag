import io

import pytest
from pypdf import PdfReader, PdfWriter

from folio import aislado
from folio.ingesta import (
    ErrorIngesta,
    espacio_en_sesion,
    fragmentar,
    fragmentar_aislado,
    lineas_repetidas,
    texto_para_busqueda,
    texto_para_embedding,
)
from tests.conftest import a_bytes, con_paginas_en_blanco


def test_manual_por_pagina_con_secciones_y_sin_encabezados(manual: bytes) -> None:
    doc = fragmentar(manual, "carpeta/manual_huerto.pdf")
    assert doc.nombre == "manual_huerto.pdf"
    assert [(f["pagina"], f["seccion"]) for f in doc.fragmentos] == [(1, "Riego"), (2, "Compostaje"),
                                                                     (3, "Inventario")]
    assert all("CUADERNO DE CAMPO" not in f["texto"] for f in doc.fragmentos)
    assert doc.calidad.lineas_quitadas == 6
    assert doc.calidad.avisos() == []


def test_subsecciones_en_la_misma_pagina(reglamento: bytes) -> None:
    doc = fragmentar(reglamento, "reglamento.pdf")
    assert [f["seccion"] for f in doc.fragmentos if f["pagina"] == 1] == ["Membresía y cuotas", "Bancales"]


def test_mismo_contenido_mismo_identificador(manual: bytes) -> None:
    assert fragmentar(manual, "a.pdf").doc_id == fragmentar(manual, "b.pdf").doc_id


@pytest.mark.parametrize("algoritmo", ["RC4-128", "AES-128", "AES-256"])
def test_pdf_cifrado_solo_para_editar_se_abre(manual: bytes, algoritmo: str) -> None:
    escritor = PdfWriter(clone_from=PdfReader(io.BytesIO(manual)))
    escritor.encrypt(user_password="", owner_password="dueño", algorithm=algoritmo)
    assert len(fragmentar(a_bytes(escritor), "cifrado.pdf").fragmentos) == 3


def test_pdf_con_contrasena_de_apertura(manual: bytes) -> None:
    escritor = PdfWriter(clone_from=PdfReader(io.BytesIO(manual)))
    escritor.encrypt(user_password="secreto", owner_password="dueño", algorithm="AES-256")
    with pytest.raises(ErrorIngesta, match="pide contraseña"):
        fragmentar(a_bytes(escritor), "cifrado.pdf")


def test_pdf_sin_texto() -> None:
    escritor = PdfWriter()
    escritor.add_blank_page(width=612, height=792)
    with pytest.raises(ErrorIngesta, match="OCR"):
        fragmentar(a_bytes(escritor), "escaneado.pdf")


def test_archivo_que_no_es_pdf() -> None:
    with pytest.raises(ErrorIngesta, match="PDF válido"):
        fragmentar(b"%PDF-1.4\nesto no es un pdf\n", "roto.pdf")


def test_limite_de_tamano() -> None:
    with pytest.raises(ErrorIngesta, match="15 MB"):
        fragmentar(b"0" * (15 * 1024**2 + 1), "grande.pdf")


def test_limite_de_paginas() -> None:
    escritor = PdfWriter()
    for _ in range(301):
        escritor.add_blank_page(width=100, height=100)
    with pytest.raises(ErrorIngesta, match="300 páginas"):
        fragmentar(a_bytes(escritor), "largo.pdf")


def test_avisa_paginas_sin_texto(manual: bytes) -> None:
    doc = fragmentar(con_paginas_en_blanco(manual, [1, 3]), "mixto.pdf")
    assert doc.calidad.paginas == 5
    assert doc.calidad.sin_texto == (2, 4)
    assert doc.calidad.avisos() == ["las páginas 2 y 4 no tienen texto extraíble"]


def test_lineas_repetidas_solo_en_bordes() -> None:
    temas = ["riego", "semillas", "compost", "cosecha"]
    paginas = [["ACME / INFORME", f"Tema: {tema}", "texto del cuerpo", "más texto del cuerpo", f"Detalle de {tema}",
                f"Pie de página {i + 1}"] for i, tema in enumerate(temas)]
    paginas[0].insert(3, "ACME / INFORME")  # en medio de la página no cuenta como encabezado
    assert lineas_repetidas(paginas) == {"acme informe", "pie de pagina #"}
    assert lineas_repetidas(paginas[:2]) == set()  # con menos de tres páginas no se adivina


def test_textos_de_contexto(manual: bytes) -> None:
    fragmento = fragmentar(manual, "manual_huerto.pdf").fragmentos[1]
    assert texto_para_busqueda(fragmento).startswith("Compostaje\nEl compost")
    assert texto_para_embedding(fragmento).startswith("Documento: manual huerto\nSección: Compostaje\n\n")


def test_tope_por_sesion() -> None:
    mb = 1024**2
    assert espacio_en_sesion([], 15 * mb) is None
    assert espacio_en_sesion([mb] * 9, mb) is None
    assert espacio_en_sesion([mb] * 10, mb) == "tu biblioteca ya tiene 10 PDF, el máximo por sesión"
    assert espacio_en_sesion([15 * mb] * 3, 15 * mb) is None  # 60 MB justos caben
    assert espacio_en_sesion([15 * mb] * 3, 15 * mb + 1) == ("con él, tu biblioteca pasaría de 60 MB, el máximo "
                                                              "por sesión")


def test_lectura_aislada(manual: bytes) -> None:
    assert fragmentar_aislado(manual, "manual.pdf").fragmentos == fragmentar(manual, "manual.pdf").fragmentos
    with pytest.raises(ErrorIngesta, match="15 MB"):
        fragmentar_aislado(b"0" * (15 * 1024**2 + 1), "grande.pdf")


@pytest.mark.parametrize(("falla", "mensaje"), [
    (aislado.TiempoAgotado("x"), "Leerlo tomó más de 30 segundos"),
    (aislado.MemoriaAgotada("x"), "más memoria de la permitida"),
    (aislado.ProcesoCaido("x"), "El lector de PDF se detuvo con este archivo"),
])
def test_lectura_aislada_explica_cada_falla(monkeypatch: pytest.MonkeyPatch, manual: bytes,
                                            falla: aislado.ErrorAislado, mensaje: str) -> None:
    def fallar(*_: object, **__: object) -> None:
        raise falla

    monkeypatch.setattr(aislado, "ejecutar", fallar)
    with pytest.raises(ErrorIngesta, match=mensaje):
        fragmentar_aislado(manual, "manual.pdf")
