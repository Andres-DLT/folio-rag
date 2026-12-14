"""Funciones que los procesos hijos importan por nombre en las pruebas de folio.aislado."""

import os
import threading
import time


def dormir(segundos: float) -> str:
    time.sleep(segundos)
    return "desperté"


def pedir_memoria(mib: int) -> int:
    return len(bytearray(mib * 1024**2))


def morir(codigo: int) -> None:
    os._exit(codigo)


class ErrorConCandado(Exception):  # noqa: N818 - nombre en español
    """No se puede serializar: lleva un candado de hilos."""

    def __init__(self) -> None:
        super().__init__("trae un candado que no se puede serializar")
        self.candado = threading.Lock()


def lanzar_con_candado() -> None:
    raise ErrorConCandado


class ErrorConFirma(Exception):  # noqa: N818 - nombre en español
    """Se serializa, pero no se puede reconstruir: su constructor pide dos argumentos."""

    def __init__(self, codigo: int, detalle: str) -> None:
        super().__init__(detalle)
        self.codigo = codigo


def lanzar_con_firma() -> None:
    raise ErrorConFirma(7, "no se puede reconstruir del otro lado")
