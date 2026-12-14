"""La evaluación es parte del producto: estas pruebas protegen su integridad."""

import json

import pytest

from folio import evaluacion as ev
from folio.busqueda import MOTORES, UMBRAL_ORACION, UMBRALES, Motor, Umbrales


def test_cada_evidencia_esta_en_su_pagina() -> None:
    assert ev.evidencias_faltantes() == []


def test_conjunto_bien_formado() -> None:
    preguntas = ev.cargar_preguntas()
    assert len({p.id for p in preguntas}) == len(preguntas) == 64
    assert {p.split for p in preguntas} == {"desarrollo", "prueba"}
    assert all((p.documento is None) == (p.tipo == "sin respuesta") for p in preguntas)


@pytest.mark.parametrize("motor", MOTORES)
def test_umbrales_del_codigo_salen_del_ajuste(motor: Motor) -> None:
    """Nadie movió los umbrales a mano: el código coincide con lo que produce el ajuste en desarrollo."""
    assert ev.ajustar(motor) == UMBRALES[motor]
    assert ev.ajustar_oracion(motor) == UMBRAL_ORACION[motor]


def test_resultados_guardados_coinciden_y_pasan_los_pisos() -> None:
    actuales = json.loads(json.dumps(ev.generar(), ensure_ascii=False))
    assert ev.cargar_resultados() == actuales, "ejecuta python -m folio.evaluacion --guardar"
    assert ev.problemas(actuales) == []


def test_wilson() -> None:
    assert ev.wilson(0, 0) is None
    bajo, alto = ev.wilson(19, 22)  # type: ignore[misc]
    assert 0.66 < bajo < 0.67 and 0.95 < alto < 0.96


def medicion(respondible: bool, primero: float, margen: float, rango: int | None) -> ev.Medicion:
    pregunta = ev.Pregunta(id="x", split="prueba", tipo="t", pregunta="¿?",
                           documento="d.pdf" if respondible else None, pagina=1 if respondible else None)
    return ev.Medicion(pregunta, primero, margen, rango, ("d.pdf", 1))


def test_confianza_y_utilidad() -> None:
    u = Umbrales(minimo=0.2, seguro=0.3, margen=0.05)
    assert ev.confianza(medicion(True, 0.1, 0.5, 1), u) == "nula"
    assert ev.confianza(medicion(True, 0.25, 0.5, 1), u) == "dudosa"
    assert ev.confianza(medicion(True, 0.5, 0.01, 1), u) == "dudosa"
    assert ev.confianza(medicion(True, 0.5, 0.5, 1), u) == "alta"
    assert ev.utilidad(medicion(True, 0.5, 0.5, 1), u) == 1
    assert ev.utilidad(medicion(True, 0.5, 0.5, 2), u) == -1
    assert ev.utilidad(medicion(False, 0.1, 0.5, None), u) == 1
    assert ev.utilidad(medicion(False, 0.5, 0.5, None), u) == -1
