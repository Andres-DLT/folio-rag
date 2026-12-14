"""Fixtures compartidas: PDF de ejemplo y generadores de PDF de prueba."""

from __future__ import annotations

import io
from collections.abc import Iterator
from pathlib import Path

import pytest
from pypdf import PdfReader, PdfWriter

from folio.evaluacion import cargar_biblioteca
from folio.ingesta import Documento

RAIZ = Path(__file__).resolve().parent.parent
EJEMPLOS = RAIZ / "ejemplos"


@pytest.fixture(scope="session")
def manual() -> bytes:
    return (EJEMPLOS / "manual_huerto.pdf").read_bytes()


@pytest.fixture(scope="session")
def reglamento() -> bytes:
    return (EJEMPLOS / "reglamento_cooperativa.pdf").read_bytes()


@pytest.fixture(scope="session")
def biblioteca() -> tuple[Documento, ...]:
    return cargar_biblioteca()


def a_bytes(escritor: PdfWriter) -> bytes:
    salida = io.BytesIO()
    escritor.write(salida)
    return salida.getvalue()


def con_paginas_en_blanco(base: bytes, posiciones: list[int]) -> bytes:
    """Inserta páginas sin texto en las posiciones indicadas (desde 0)."""
    lector = PdfReader(io.BytesIO(base))
    escritor = PdfWriter()
    paginas = list(lector.pages)
    ancho, alto = float(paginas[0].mediabox.width), float(paginas[0].mediabox.height)
    total = len(paginas) + len(posiciones)
    fuente = iter(paginas)
    for i in range(total):
        if i in posiciones:
            escritor.add_blank_page(width=ancho, height=alto)
        else:
            escritor.add_page(next(fuente))
    return a_bytes(escritor)


CLAVES = ("OPENAI_API_KEY", "SUPABASE_URL", "SUPABASE_SERVICE_ROLE_KEY")


@pytest.fixture
def sin_claves(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """Modo demo. Vacías y no borradas: así load_dotenv() tampoco las toma de un .env local."""
    for clave in CLAVES:
        monkeypatch.setenv(clave, "")
    yield
