"""Trabajo con PDF fuera del proceso de la aplicación, con tiempo y memoria limitados.

Un PDF malformado o hecho a propósito puede dejar colgado al lector o disparar la memoria. Todas las sesiones de
Streamlit comparten un mismo proceso, así que la lectura corre en un proceso hijo: si se pasa del tiempo o de la
memoria, el hijo se termina y la aplicación sigue atendiendo a los demás visitantes.

Los hijos nacen de un servidor de procesos (forkserver) que importa los lectores de PDF una sola vez, así que cada
trabajo arranca en milisegundos. Al nacer, cada hijo vuelve a importar el programa principal como __mp_main__ (así
funciona multiprocessing): app.py solo abre la interfaz cuando se ejecuta como __main__. Si editas folio/ con la
aplicación abierta, reiníciala: el servidor conserva la versión del código que importó al empezar.
"""

from __future__ import annotations

import logging
import multiprocessing
import os
import sys
import threading
from collections.abc import Callable
from typing import TYPE_CHECKING, Any, cast

if sys.platform != "win32":
    import resource

if TYPE_CHECKING:
    from multiprocessing.connection import Connection
    from multiprocessing.context import ForkServerContext

registro = logging.getLogger(__name__)

MEMORIA_EXTRA = 512 * 1024**2
"""Memoria virtual que un hijo puede pedir además de la que ya ocupa al nacer. Un PDF de 300 páginas usa ~60 MiB."""

TRABAJOS_SIMULTANEOS = 2
"""Hijos a la vez: acota la memoria total aunque varias sesiones suban PDF al mismo tiempo."""

# Lo que importa app.py va precargado para que volver a importarlo en cada hijo no cueste nada.
PRECARGA = ["streamlit", "dotenv", "folio.ingesta", "folio.pagina"]
_turnos = threading.BoundedSemaphore(TRABAJOS_SIMULTANEOS)


class ErrorAislado(RuntimeError):  # noqa: N818 - nombre en español
    """El trabajo no terminó bien en el proceso hijo."""


class TiempoAgotado(ErrorAislado):
    """El hijo no respondió a tiempo y se detuvo."""


class MemoriaAgotada(ErrorAislado):
    """El hijo pidió más memoria de la permitida."""


class ProcesoCaido(ErrorAislado):
    """El hijo terminó sin responder; por ejemplo, porque el lector falló o el sistema lo detuvo."""


def _contexto() -> ForkServerContext:
    contexto = multiprocessing.get_context("forkserver")
    contexto.set_forkserver_preload(PRECARGA)
    return contexto


def _limitar_memoria(extra: int) -> None:
    """Fija el tope de memoria virtual del hijo en lo que ya ocupa más `extra`. Solo en Linux (usa /proc)."""
    if sys.platform == "win32":
        return
    try:
        with open("/proc/self/statm", encoding="ascii") as estado:
            actual = int(estado.read().split()[0]) * os.sysconf("SC_PAGE_SIZE")
        _, duro = resource.getrlimit(resource.RLIMIT_AS)
        tope = actual + extra if duro == resource.RLIM_INFINITY else min(actual + extra, duro)
        resource.setrlimit(resource.RLIMIT_AS, (tope, duro))
    except (OSError, ValueError):
        registro.debug("Sin tope de memoria en este sistema; queda el límite de tiempo.")


def _trabajar(salida: Connection, funcion: Callable[..., Any], argumentos: tuple[Any, ...], extra: int) -> None:
    _limitar_memoria(extra)
    try:
        resultado: tuple[str, Any] = ("ok", funcion(*argumentos))
    except MemoryError:
        resultado = ("memoria", None)
    except Exception as exc:
        resultado = ("error", exc)
    try:
        salida.send(resultado)
    except Exception:  # el resultado o la excepción no se pudieron serializar
        estado, valor = resultado
        texto = f"{type(valor).__name__}: {valor}" if estado == "error" else "el resultado no se pudo enviar"
        salida.send(("error", ErrorAislado(texto)))
    finally:
        salida.close()


def ejecutar[R](funcion: Callable[..., R], *argumentos: Any, limite_s: float, memoria_extra: int = MEMORIA_EXTRA) -> R:
    """Llama a `funcion(*argumentos)` en un proceso hijo y devuelve su resultado o vuelve a lanzar su excepción.

    Lanza TiempoAgotado si el hijo tarda más de `limite_s` segundos, MemoriaAgotada si pide más de
    `memoria_extra` bytes y ProcesoCaido si termina sin responder. `funcion` debe poder importarse por nombre.
    En Windows no hay forkserver y cada hijo tardaría segundos en arrancar, así que ahí se llama directamente:
    el aislamiento protege a la aplicación pública, que corre en Linux.
    """
    if sys.platform == "win32":
        return funcion(*argumentos)
    with _turnos:
        contexto = _contexto()
        entrada, salida = contexto.Pipe(duplex=False)
        hijo = contexto.Process(target=_trabajar, args=(salida, funcion, argumentos, memoria_extra), daemon=True)
        try:
            hijo.start()
        except Exception as exc:  # el hijo no llegó a recibir el trabajo; el servidor de procesos lo recoge
            entrada.close()
            salida.close()
            registro.warning("No se pudo iniciar el trabajo aislado %s: %s", funcion.__name__, exc)
            raise ProcesoCaido(f"no se pudo iniciar el proceso para {funcion.__name__}") from exc
        salida.close()
        respuesta: tuple[str, Any] | None = None
        fallo: ErrorAislado | None = None
        try:
            if entrada.poll(limite_s):
                respuesta = entrada.recv()
            else:
                fallo = TiempoAgotado(f"{funcion.__name__} no terminó en {limite_s:g} s")
        except EOFError:
            pass  # el hijo cerró la conexión sin responder; se informa abajo con su código de salida
        except Exception as exc:  # la respuesta llegó, pero no se pudo reconstruir aquí
            fallo = ErrorAislado(f"la respuesta de {funcion.__name__} no se pudo leer: {exc}")
        finally:
            entrada.close()
            if hijo.is_alive():
                hijo.kill()
            hijo.join(timeout=5)
    if fallo is None and respuesta is None:
        fallo = ProcesoCaido(f"{funcion.__name__} terminó sin responder (código {hijo.exitcode})")
    if fallo is not None:
        registro.warning("Trabajo aislado detenido: %s", fallo)
        raise fallo
    estado, valor = cast("tuple[str, Any]", respuesta)
    if estado == "ok":
        return cast("R", valor)
    if estado == "memoria":
        registro.warning("Trabajo aislado detenido: %s pidió más de %d MiB", funcion.__name__, memoria_extra >> 20)
        raise MemoriaAgotada(f"{funcion.__name__} pidió más memoria de la permitida")
    if isinstance(valor, BaseException):
        raise valor
    raise ErrorAislado(f"respuesta inesperada de {funcion.__name__}: {estado}")
