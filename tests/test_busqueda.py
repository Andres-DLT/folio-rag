import pytest

from folio.busqueda import MOTORES, UMBRALES, IndiceLocal, Umbrales, buscar_local
from folio.ingesta import Documento, Fragmento


def fragmento(texto: str, pagina: int, doc: str = "d") -> Fragmento:
    return Fragmento(doc_id=doc, nombre=f"{doc}.pdf", pagina=pagina, ordinal=pagina, seccion=None, texto=texto)


@pytest.fixture(scope="module")
def fragmentos(biblioteca: tuple[Documento, ...]) -> list[Fragmento]:
    return [f for doc in biblioteca for f in doc.fragmentos]


def test_tolera_conjugaciones_y_errores_de_dedo(fragmentos: list[Fragmento]) -> None:
    for pregunta in ("¿Cada cuánto hay que voltear la composta?", "¿Cada cuanto se boltea el compos?"):
        r = buscar_local(pregunta, fragmentos, 3)
        assert (r.hits[0]["nombre"], r.hits[0]["pagina"]) == ("manual_huerto.pdf", 2)
        assert r.confianza == "alta"


def test_se_abstiene_sin_coincidencias(fragmentos: list[Fragmento]) -> None:
    r = buscar_local("What is the wifi password?", fragmentos, 3)
    assert r.confianza == "nula"
    assert r.oracion is None


def test_respuesta_de_una_frase_solo_si_destaca(fragmentos: list[Fragmento]) -> None:
    indice = IndiceLocal(fragmentos, "caracteres")
    pregunta = "¿Qué es ese polvo blanco en las hojas de las calabazas?"
    assert indice.buscar(pregunta, 3).oracion == ("El oídio forma un polvo blanco sobre las hojas de calabaza y "
                                                  "pepino, y lo favorecen los días cálidos con noches húmedas.")
    assert indice.buscar(pregunta, 3, umbral_oracion=1.01).oracion is None


def test_coincidencia_dudosa_muestra_dos_paginas() -> None:
    textos = [fragmento("La cuota de los socios se paga cada mes en la secretaría.", 1),
              fragmento("La cuota de los socios se paga cada mes en la tesorería.", 2)]
    r = buscar_local("¿Dónde se paga la cuota de los socios cada mes?", textos, 2,
                     umbrales=Umbrales(minimo=0.05, seguro=0.05, margen=0.05))
    assert r.confianza == "dudosa"
    assert r.oracion is None


def test_el_margen_se_mide_contra_otra_pagina() -> None:
    textos = [fragmento("El compost se voltea cada 14 días.", 1), fragmento("El compost se voltea cada 14 días.", 1),
              fragmento("Las herramientas se guardan en el armario.", 2)]
    r = buscar_local("¿Cada cuánto se voltea el compost?", textos, 3)
    assert r.margen > 0.3  # el empate es dentro de la misma página: no es ambigüedad


def test_motores_y_umbrales_definidos() -> None:
    assert set(UMBRALES) == set(MOTORES)
    for motor in MOTORES:
        assert buscar_local("compost", [fragmento("El compost se voltea.", 1)], 1, motor).hits


def test_sin_fragmentos() -> None:
    r = buscar_local("¿algo?", [], 3)
    assert r.hits == [] and r.confianza == "nula"
