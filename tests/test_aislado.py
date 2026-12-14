"""Lectura aislada: resultados, errores, tiempo, memoria y caídas del proceso hijo."""

import multiprocessing
import sys
import threading
import time

import pytest

from folio import aislado
from folio.ingesta import ErrorIngesta, fragmentar
from tests import ayudantes_aislado as ayuda

pytestmark = pytest.mark.skipif(sys.platform == "win32", reason="en Windows se lee en el mismo proceso")


def test_devuelve_lo_mismo_que_en_el_proceso_principal(manual: bytes) -> None:
    aparte = aislado.ejecutar(fragmentar, manual, "manual.pdf", limite_s=30)
    directo = fragmentar(manual, "manual.pdf")
    assert aparte.fragmentos == directo.fragmentos
    assert aparte.calidad == directo.calidad


def test_reenvia_los_errores_del_lector() -> None:
    with pytest.raises(ErrorIngesta, match="PDF válido"):
        aislado.ejecutar(fragmentar, b"%PDF-1.4\nesto no es un pdf\n", "roto.pdf", limite_s=30)


def test_detiene_lo_que_tarda_demasiado() -> None:
    inicio = time.monotonic()
    with pytest.raises(aislado.TiempoAgotado):
        aislado.ejecutar(ayuda.dormir, 60, limite_s=0.5)
    assert time.monotonic() - inicio < 10
    assert multiprocessing.active_children() == []


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="el tope de memoria lee /proc")
def test_detiene_lo_que_pide_demasiada_memoria() -> None:
    tope = 256 * 1024**2
    with pytest.raises(aislado.MemoriaAgotada):
        aislado.ejecutar(ayuda.pedir_memoria, 2048, limite_s=30, memoria_extra=tope)
    assert aislado.ejecutar(ayuda.pedir_memoria, 64, limite_s=30, memoria_extra=tope) == 64 * 1024**2


def test_informa_si_el_proceso_muere() -> None:
    with pytest.raises(aislado.ProcesoCaido, match=r"código 3\)"):
        aislado.ejecutar(ayuda.morir, 3, limite_s=30)


def test_errores_que_no_cruzan_entre_procesos() -> None:
    with pytest.raises(aislado.ErrorAislado, match="ErrorConCandado: trae un candado"):
        aislado.ejecutar(ayuda.lanzar_con_candado, limite_s=30)
    with pytest.raises(aislado.ErrorAislado, match="no se pudo leer"):
        aislado.ejecutar(ayuda.lanzar_con_firma, limite_s=30)


def test_un_pdf_colgado_no_frena_a_los_demas(manual: bytes) -> None:
    colgado = threading.Thread(target=lambda: aislado.ejecutar(ayuda.dormir, 3, limite_s=10))
    colgado.start()
    time.sleep(0.2)
    inicio = time.monotonic()
    assert aislado.ejecutar(fragmentar, manual, "manual.pdf", limite_s=30).fragmentos
    assert time.monotonic() - inicio < 2
    colgado.join()
