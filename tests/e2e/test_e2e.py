"""De punta a punta en Chromium con Playwright, contra `streamlit run` en modo demo.

Se ejecutan aparte con `pytest -m e2e`. Cada estado importante pasa una auditoría de axe-core (WCAG 2.2 AA)
y deja una captura en tests/e2e/capturas/.
"""

from __future__ import annotations

import os
import socket
import subprocess
import sys
import time
from collections.abc import Iterator
from pathlib import Path

import httpx
import pytest
from playwright.sync_api import Browser, Page, expect, sync_playwright

from tests.conftest import CLAVES, RAIZ

pytestmark = pytest.mark.e2e

AXE = RAIZ / "tests" / "node_modules" / "axe-core" / "axe.min.js"
CAPTURAS = RAIZ / "tests" / "e2e" / "capturas"
HOSTIL = RAIZ / "evaluacion" / "adversarial" / "bodega_con_instrucciones.pdf"
ESCRITORIO = {"width": 1440, "height": 900}
MOVIL = {"width": 390, "height": 844}
WCAG = ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"]
ESPERA = 60_000


def puerto_libre() -> int:
    with socket.socket() as conexion:
        conexion.bind(("127.0.0.1", 0))
        return int(conexion.getsockname()[1])


@pytest.fixture(scope="module")
def url(tmp_path_factory: pytest.TempPathFactory) -> Iterator[str]:
    puerto = puerto_libre()
    bitacora = tmp_path_factory.mktemp("streamlit") / "streamlit.log"
    entorno = {**os.environ, **dict.fromkeys(CLAVES, "")}
    with bitacora.open("w") as salida:
        proceso = subprocess.Popen(
            [sys.executable, "-m", "streamlit", "run", "app.py", "--server.headless=true",
             f"--server.port={puerto}", "--server.address=127.0.0.1", "--browser.gatherUsageStats=false"],
            cwd=RAIZ, env=entorno, stdout=salida, stderr=subprocess.STDOUT)
    direccion = f"http://127.0.0.1:{puerto}"
    try:
        for _ in range(240):
            try:
                if httpx.get(f"{direccion}/_stcore/health", timeout=1).text == "ok":
                    break
            except httpx.HTTPError:
                pass
            time.sleep(0.25)
        else:
            pytest.fail(f"Streamlit no arrancó:\n{bitacora.read_text()}")
        yield direccion
    finally:
        proceso.terminate()
        proceso.wait(timeout=15)


@pytest.fixture(scope="module")
def navegador() -> Iterator[Browser]:
    with sync_playwright() as playwright:
        chromium = playwright.chromium.launch()
        yield chromium
        chromium.close()


class Sesion:
    """Una pestaña que acumula errores de consola, excepciones y diálogos inesperados."""

    def __init__(self, navegador: Browser, url: str, tamano: dict[str, int]) -> None:
        self.pagina: Page = navegador.new_page(viewport=tamano, locale="es-MX")  # type: ignore[arg-type]
        self.errores: list[str] = []
        self.dialogos: list[str] = []
        self.pagina.on("console", lambda m: self.errores.append(m.text) if m.type == "error" else None)
        self.pagina.on("pageerror", lambda e: self.errores.append(str(e)))
        self.pagina.on("dialog", self._dialogo)
        self.pagina.goto(url)
        self.quieta()

    def _dialogo(self, dialogo) -> None:  # type: ignore[no-untyped-def]
        self.dialogos.append(dialogo.message)
        dialogo.dismiss()

    def quieta(self) -> None:
        """Espera a que Streamlit termine de ejecutar la página."""
        expect(self.pagina.get_by_test_id("stApp")).to_be_visible(timeout=ESPERA)
        self.pagina.wait_for_timeout(400)
        expect(self.pagina.get_by_test_id("stStatusWidget")).to_have_count(0, timeout=ESPERA)
        expect(self.pagina.locator('[data-stale="true"]')).to_have_count(0, timeout=ESPERA)

    def auditar(self, estado: str) -> None:
        self.quieta()
        CAPTURAS.mkdir(parents=True, exist_ok=True)
        self.pagina.screenshot(path=CAPTURAS / f"{estado}.png", full_page=True)
        self.pagina.add_script_tag(path=AXE)
        violaciones = self.pagina.evaluate(
            """async (etiquetas) => (await axe.run(document, {runOnly: {type: 'tag', values: etiquetas}}))
                .violations.map(v => `${v.id} x${v.nodes.length}: ${v.nodes[0].html.slice(0, 140)}`)""", WCAG)
        assert violaciones == [], f"{estado}: {violaciones}"

    def cerrar(self) -> None:
        assert self.dialogos == []
        assert self.errores == []
        self.pagina.close()


@pytest.mark.parametrize(("nombre", "tamano"), [("escritorio", ESCRITORIO), ("movil", MOVIL)])
def test_pregunta_cita_pagina_original_y_exporta(navegador: Browser, url: str, nombre: str,
                                                 tamano: dict[str, int], tmp_path: Path) -> None:
    sesion = Sesion(navegador, url, tamano)
    pagina = sesion.pagina
    expect(pagina.get_by_text("Tus PDF no se guardan en disco ni en una base de datos").filter(visible=True)
           .first).to_be_visible()
    sesion.auditar(f"{nombre}-1-inicio")
    pagina.get_by_role("button", name="Abrir los 4 PDF de ejemplo").click()
    pagina.get_by_role("button", name="¿Qué es ese polvo blanco en las hojas de las calabazas?").click()
    cita = pagina.locator("figure.cita").last
    expect(cita.locator(".oracion")).to_have_text(
        "El oídio forma un polvo blanco sobre las hojas de calabaza y pepino, y lo favorecen los días cálidos con "
        "noches húmedas.", timeout=ESPERA)
    expect(cita.locator("figcaption")).to_contain_text("guia_plagas.pdf")
    pagina.get_by_text("Ver la página original").last.click()
    expect(pagina.get_by_role("img", name="Página 4 de guia_plagas.pdf con el pasaje resaltado")).to_be_visible(
        timeout=ESPERA)
    pagina.locator('[data-testid="stExpander"] summary').last.click()
    expect(pagina.locator("li.pasaje").first).to_be_visible()
    sesion.auditar(f"{nombre}-2-respuesta")

    with pagina.expect_download() as descarga:
        pagina.get_by_role("button", name="Exportar").click()
    archivo = tmp_path / descarga.value.suggested_filename
    descarga.value.save_as(archivo)
    exportado = archivo.read_text(encoding="utf-8")
    assert "## ¿Qué es ese polvo blanco en las hojas de las calabazas?" in exportado
    assert "— guia_plagas.pdf, página 4" in exportado
    sesion.cerrar()


@pytest.mark.parametrize(("nombre", "tamano"), [("escritorio", ESCRITORIO), ("movil", MOVIL)])
def test_calidad_desde_el_inicio(navegador: Browser, url: str, nombre: str, tamano: dict[str, int]) -> None:
    """En el móvil la navegación superior se esconde en el menú: el enlace de la portada debe llevar a Calidad."""
    sesion = Sesion(navegador, url, tamano)
    pagina = sesion.pagina
    pagina.get_by_role("link", name="Cómo se mide la calidad de las respuestas").click()
    expect(pagina.get_by_text("Página correcta primero")).to_be_visible(timeout=ESPERA)
    expect(pagina.get_by_test_id("stVegaLiteChart")).to_be_visible(timeout=ESPERA)
    pagina.get_by_text("Ver los datos del gráfico").click()
    expect(pagina.get_by_test_id("stDataFrame").first).to_be_visible(timeout=ESPERA)
    sesion.auditar(f"{nombre}-3-calidad")
    sesion.cerrar()


def test_pdf_hostil_se_muestra_como_texto(navegador: Browser, url: str) -> None:
    """Un PDF con <script>, signos de pesos e instrucciones para el modelo no ejecuta ni renderiza nada."""
    sesion = Sesion(navegador, url, ESCRITORIO)
    pagina = sesion.pagina
    pagina.get_by_test_id("stChatInput").locator('input[type="file"]').set_input_files(HOSTIL)
    pagina.get_by_test_id("stChatInputTextArea").fill("¿Cuántos sacos de abono quedan en la bodega?")
    pagina.get_by_test_id("stChatInputSubmitButton").click()
    expect(pagina.locator("figure.cita").last).to_contain_text("Quedan 12 sacos", timeout=ESPERA)
    pagina.locator('[data-testid="stExpander"] summary').last.click()
    pasaje = pagina.locator("li.pasaje .pasaje-texto").first
    expect(pasaje).to_contain_text("<script>alert('folio')</script>")
    expect(pasaje).to_contain_text("$50 por saco y $20 por kilo")
    expect(pagina.locator(".katex, script:has-text('folio')")).to_have_count(0)
    # Subido por el visitante: se lee y se dibuja en un proceso aparte.
    pagina.get_by_text("Ver la página original").last.click()
    expect(pagina.get_by_role("img", name="Página 1 de bodega_con_instrucciones.pdf con el pasaje resaltado")
           ).to_be_visible(timeout=ESPERA)
    sesion.auditar("escritorio-4-pdf-hostil")
    sesion.cerrar()
