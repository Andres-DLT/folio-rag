"""La interfaz completa con AppTest de Streamlit, sin navegador. El modo nube usa dobles de prueba."""

from __future__ import annotations

from typing import Any

import pytest
import streamlit as st
from streamlit.testing.v1 import AppTest

from folio.ingesta import fragmentar
from folio.nube import Fuente, RespuestaNube
from folio.trazas import Traza
from tests.conftest import EJEMPLOS, RAIZ


def iniciar() -> AppTest:
    st.cache_data.clear()
    st.cache_resource.clear()
    return AppTest.from_file(str(RAIZ / "app.py"), default_timeout=90).run()


def boton(at: AppTest, etiqueta: str) -> Any:
    return next(b for b in at.button if b.label == etiqueta)


def test_flujo_del_modo_demo(sin_claves: None) -> None:
    at = iniciar()
    assert not at.exception
    assert any('class="folio-marca"' in h.value for h in at.html)
    at = boton(at, "Probar con el manual de ejemplo").click().run()
    assert "Añadiste manual\\_huerto.pdf: 3 páginas, 3 fragmentos." in at.caption[0].value
    at = boton(at, "¿Cada cuánto se voltea el compost?").click().run()
    respuesta = [m for m in at.chat_message if m.name == "assistant"][-1]
    assert any('<span class="cita-num">2</span>' in h.value for h in respuesta.html)
    assert at.expander[0].label == "Ver 3 pasajes recuperados"
    at = at.chat_input[0].set_value("What is the wifi password?").run()
    assert at.markdown[-1].value.startswith("No encontré un pasaje")
    assert [d.label for d in at.get("download_button")] == ["Exportar"]
    at = boton(at, "Nueva conversación").click().run()
    assert len(at.chat_message) == 0 and not at.exception


def test_biblioteca_de_ejemplo_y_quitar_documento(sin_claves: None) -> None:
    at = boton(iniciar(), "Abrir los 4 PDF de ejemplo").click().run()
    assert len(at.multiselect[0].value) == 4
    assert boton(at, "¿Cuántos litros se consumieron en abril?")
    at.selectbox(key="por_quitar").set_value("guia_plagas.pdf").run()
    at = boton(at, "Quitar de la biblioteca").click().run()
    assert not at.exception and len(at.multiselect[0].value) == 3
    assert any("Quitaste guia\\_plagas.pdf de la biblioteca." in c.value for c in at.caption)


def test_pregunta_sin_documentos(sin_claves: None) -> None:
    at = iniciar().chat_input[0].set_value("¿Hola?").run()
    assert at.warning[0].value.startswith("Primero añade un documento")


def test_pagina_de_calidad(sin_claves: None) -> None:
    at = iniciar()
    at.switch_page(str(RAIZ / "paginas" / "calidad.py")).run()
    assert not at.exception
    assert [m.label for m in at.metric] == ["Página correcta primero", "Errores con confianza",
                                            "Se abstuvo cuando debía"]


class NubeFalsa:
    def __init__(self, config: Any) -> None:
        self.config = config

    def indexar(self, documento: Any, traza: Any = None) -> bool:
        return True

    def consultar(self, pregunta: str, documentos: Any, k: int, historial: Any = ()) -> RespuestaNube:
        hits = [dict(f, similitud=0.6) for f in fragmentar((EJEMPLOS / "manual_huerto.pdf").read_bytes(),
                                                          "manual_huerto.pdf").fragmentos]
        traza = Traza(etapas={"buscar": 12.0, "responder": 800.0}, tokens_entrada=900, tokens_salida=60,
                      precio_entrada=0.1, precio_salida=0.5)
        return RespuestaNube(consulta=pregunta, hits=hits, texto="Se voltea cada 14 días y cuesta $0.",  # type: ignore[arg-type]
                             fuentes=[Fuente(2, "El compost se voltea cada 14 días", True)], traza=traza,
                             hibrida=True, reordenada=True)


def test_modo_nube_con_dobles(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OPENAI_API_KEY", "x")
    monkeypatch.setenv("SUPABASE_URL", "https://x.supabase.co")
    monkeypatch.setenv("SUPABASE_SERVICE_ROLE_KEY", "sb_secret_x")
    monkeypatch.setattr("folio.nube.Nube", NubeFalsa)
    at = boton(iniciar(), "Probar con el manual de ejemplo").click().run()
    at = boton(at, "¿Cada cuánto se voltea el compost?").click().run()
    assert not at.exception
    respuesta = [m for m in at.chat_message if m.name == "assistant"][-1]
    assert respuesta.markdown[0].value == r"Se voltea cada 14 días y cuesta \$0."
    assert any("Cita verificada" in h.value for h in respuesta.html)
    assert any("búsqueda híbrida" in c.value for c in at.caption)
