"""Evaluación reproducible de la búsqueda local con el conjunto de referencia.

    python -m folio.evaluacion              # resumen en consola
    python -m folio.evaluacion --ajustar    # busca umbrales con la división de desarrollo
    python -m folio.evaluacion --guardar    # escribe evaluacion/resultados.json
    python -m folio.evaluacion --verificar  # falla si resultados.json no coincide con el código actual
"""

from __future__ import annotations

import argparse
import json
import math
import statistics
import sys
from collections import defaultdict
from dataclasses import asdict, dataclass
from functools import cache
from pathlib import Path
from typing import Any

import numpy as np

from folio.busqueda import (MOTOR_PREDETERMINADO, MOTORES, SIN_UMBRALES, UMBRAL_ORACION, UMBRALES, IndiceLocal,
                            Motor, Umbrales)
from folio.ingesta import Documento, fragmentar
from folio.texto import legible, normalizar

RAIZ = Path(__file__).resolve().parent.parent
PREGUNTAS = RAIZ / "evaluacion" / "preguntas.json"
RESULTADOS = RAIZ / "evaluacion" / "resultados.json"
EJEMPLOS = RAIZ / "ejemplos"
K = 5
# Piso de calidad para CI: el motor predeterminado no puede bajar de aquí en la división de prueba.
PISO_HIT1_PRUEBA = 0.70
PISO_ERRORES_CONFIADOS = 0.15
PRECISION_ORACION = 0.95


@dataclass(frozen=True)
class Pregunta:
    id: str
    split: str
    tipo: str
    pregunta: str
    documento: str | None = None
    pagina: int | None = None
    respuesta: str | None = None
    evidencia: str | None = None

    @property
    def respondible(self) -> bool:
        return self.documento is not None


def cargar_preguntas(ruta: Path = PREGUNTAS) -> list[Pregunta]:
    datos = json.loads(ruta.read_text(encoding="utf-8"))
    return [Pregunta(**p) for p in datos["preguntas"]]


@cache
def cargar_biblioteca() -> tuple[Documento, ...]:
    corpus = json.loads(PREGUNTAS.read_text(encoding="utf-8"))["corpus"]
    return tuple(fragmentar((EJEMPLOS / nombre).read_bytes(), nombre) for nombre in corpus)


def evidencias_faltantes(preguntas: list[Pregunta] | None = None) -> list[str]:
    """Comprueba el propio conjunto: la evidencia de cada pregunta debe estar en la página indicada."""
    paginas: dict[tuple[str, int], str] = defaultdict(str)
    for doc in cargar_biblioteca():
        for f in doc.fragmentos:
            paginas[(f["nombre"], f["pagina"])] += " " + normalizar(legible(f["texto"]))
    faltan = []
    for p in preguntas or cargar_preguntas():
        if p.respondible and p.evidencia and p.pagina is not None and p.documento is not None:
            texto = " ".join(paginas[(p.documento, p.pagina)].split())
            if " ".join(normalizar(p.evidencia).split()) not in texto:
                faltan.append(p.id)
    return faltan


@dataclass(frozen=True)
class Medicion:
    """Lo que hace falta para decidir la confianza con cualquier umbral, sin volver a buscar."""

    pregunta: Pregunta
    primero: float
    margen: float
    rango: int | None  # posición de la primera página correcta entre los K primeros fragmentos
    pagina_top: tuple[str, int] | None
    oracion_correcta: bool | None = None  # con la página correcta arriba: ¿la mejor oración trae la evidencia?
    ventaja_oracion: float = 0.0


def medir(motor: Motor, preguntas: list[Pregunta]) -> list[Medicion]:
    fragmentos = [f for doc in cargar_biblioteca() for f in doc.fragmentos]
    indice = IndiceLocal(fragmentos, motor)
    mediciones = []
    for p in preguntas:
        r = indice.buscar(p.pregunta, K, SIN_UMBRALES)
        rango = next((i for i, h in enumerate(r.hits, 1)
                      if (h["nombre"], h["pagina"]) == (p.documento, p.pagina)), None) if p.respondible else None
        primero = r.hits[0]["similitud"] if r.hits else 0.0
        top = (r.hits[0]["nombre"], r.hits[0]["pagina"]) if r.hits else None
        oracion_correcta = None
        ventaja = 0.0
        if rango == 1 and p.evidencia:
            oracion, ventaja = indice.mejor_oracion(p.pregunta, r.hits[0]["texto"])
            oracion_correcta = oracion is not None and _comparable(p.evidencia) in _comparable(oracion)
        mediciones.append(Medicion(p, primero, r.margen, rango, top, oracion_correcta, ventaja))
    return mediciones


def _comparable(texto: str) -> str:
    return " ".join(normalizar(texto).replace(",", " ").replace(".", " ").split())


def confianza(m: Medicion, u: Umbrales) -> str:
    if m.pagina_top is None or m.primero <= u.minimo:
        return "nula"
    return "dudosa" if m.primero <= u.seguro or m.margen < u.margen else "alta"


def utilidad(m: Medicion, u: Umbrales) -> float:
    """Acertar o abstenerse cuando no hay respuesta vale 1; un error confiado cuesta 1.
    Callar cuando sí hay respuesta, o marcar como dudosa una página equivocada, cuesta 0.25.
    Marcar como dudosa una respuesta que está entre las dos primeras páginas vale 0.5."""
    c = confianza(m, u)
    if m.pregunta.respondible:
        if c == "alta":
            return 1.0 if m.rango == 1 else -1.0
        if c == "dudosa":
            return 0.5 if m.rango in (1, 2) else -0.25
        return -0.25
    return {"nula": 1.0, "dudosa": -0.25, "alta": -1.0}[c]


def ajustar(motor: Motor) -> Umbrales:
    """Elige umbrales solo con la división de desarrollo: el centro de la zona de máxima utilidad."""
    dev = medir(motor, [p for p in cargar_preguntas() if p.split == "desarrollo"])
    valores = [round(float(x), 3) for x in np.arange(0, 0.401, 0.01)]
    margenes = [round(float(x), 3) for x in np.arange(0, 0.151, 0.005)]
    rejilla = [Umbrales(mi, se, ma) for mi in valores for se in valores if se >= mi for ma in margenes]
    puntos = [(round(sum(utilidad(m, u) for m in dev), 4), u) for u in rejilla]
    mejor = max(p for p, _ in puntos)
    optimos = [u for p, u in puntos if p == mejor]
    centro = Umbrales(statistics.median_low(sorted({u.minimo for u in optimos})),
                      statistics.median_low(sorted({u.seguro for u in optimos})),
                      statistics.median_low(sorted({u.margen for u in optimos})))
    return centro if centro in optimos else optimos[0]


def wilson(aciertos: int, n: int, z: float = 1.96) -> tuple[float, float] | None:
    """Intervalo de confianza del 95 % para una proporción; con muestras chicas importa más que el porcentaje."""
    if n == 0:
        return None
    p = aciertos / n
    centro = (p + z * z / (2 * n)) / (1 + z * z / n)
    radio = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / (1 + z * z / n)
    return round(max(0.0, centro - radio), 4), round(min(1.0, centro + radio), 4)


def ajustar_oracion(motor: Motor) -> float:
    """Umbral de ventaja para mostrar la respuesta de una frase.

    Regla: el umbral más bajo cuya precisión en desarrollo sea al menos PRECISION_ORACION (una oración equivocada
    presentada como respuesta es peor que no mostrar ninguna), colocado a medio camino del último error."""
    dev = [m for m in medir(motor, [p for p in cargar_preguntas() if p.split == "desarrollo"])
           if m.oracion_correcta is not None]
    factibles = []
    for t in sorted({m.ventaja_oracion for m in dev}):
        mostradas = [m for m in dev if m.ventaja_oracion >= t]
        if sum(bool(m.oracion_correcta) for m in mostradas) / len(mostradas) >= PRECISION_ORACION:
            factibles.append(t)
    if not factibles:
        return 1.01  # nunca mostrarla
    t = min(factibles)
    debajo = [m.ventaja_oracion for m in dev if m.ventaja_oracion < t]
    return round((max(debajo) + t) / 2, 2) if debajo else round(t, 2)


def resumir(mediciones: list[Medicion], u: Umbrales, umbral_oracion: float = 0.0) -> dict[str, Any]:
    respondibles = [m for m in mediciones if m.pregunta.respondible]
    sin_respuesta = [m for m in mediciones if not m.pregunta.respondible]
    confianzas = [confianza(m, u) for m in mediciones]
    errores = sum(1 for m, c in zip(mediciones, confianzas, strict=True)
                  if c == "alta" and (not m.pregunta.respondible or m.rango != 1))

    def tasa(n: float, d: int) -> float | None:
        return round(n / d, 4) if d else None

    aciertos1 = sum(m.rango == 1 for m in respondibles)
    con_oracion = [m for m in respondibles if m.oracion_correcta is not None and confianza(m, u) == "alta"]
    mostradas = [m for m in con_oracion if m.ventaja_oracion >= umbral_oracion]
    abstenciones = sum(confianza(m, u) == "nula" for m in sin_respuesta)
    return {
        "n": len(mediciones),
        "n_respondibles": len(respondibles),
        "n_sin_respuesta": len(sin_respuesta),
        "aciertos1": aciertos1,
        "hit1_ic95": wilson(aciertos1, len(respondibles)),
        "errores_confiados_n": errores,
        "abstenciones_correctas_n": abstenciones,
        "hit1": tasa(aciertos1, len(respondibles)),
        "hit3": tasa(sum(m.rango is not None and m.rango <= 3 for m in respondibles), len(respondibles)),  # noqa: PLR2004
        "mrr": tasa(sum(1 / m.rango for m in respondibles if m.rango), len(respondibles)),
        "aciertos_confiados": tasa(sum(confianza(m, u) == "alta" and m.rango == 1 for m in respondibles),
                                   len(respondibles)),
        "errores_confiados": tasa(errores, len(mediciones)),
        "dudosas": tasa(confianzas.count("dudosa"), len(mediciones)),
        "abstencion_correcta": tasa(abstenciones, len(sin_respuesta)),
        "oracion_mostrada_n": len(mostradas),
        "oracion_correcta_n": sum(bool(m.oracion_correcta) for m in mostradas),
        "oracion_posible_n": len(con_oracion),
        "oracion_precision": tasa(sum(bool(m.oracion_correcta) for m in mostradas), len(mostradas)),
        "oracion_cobertura": tasa(len(mostradas), len(con_oracion)),
    }


def evaluar_motor(motor: Motor, u: Umbrales | None = None, umbral_oracion: float | None = None) -> dict[str, Any]:
    u = u or UMBRALES[motor]
    t = UMBRAL_ORACION[motor] if umbral_oracion is None else umbral_oracion
    preguntas = cargar_preguntas()
    mediciones = medir(motor, preguntas)
    por_split = {s: resumir([m for m in mediciones if m.pregunta.split == s], u, t) for s in ("desarrollo", "prueba")}
    tipos = sorted({p.tipo for p in preguntas})
    por_tipo = {tipo: resumir([m for m in mediciones if m.pregunta.tipo == tipo], u, t) for tipo in tipos}
    detalle = [{"id": m.pregunta.id, "split": m.pregunta.split, "tipo": m.pregunta.tipo,
                "pregunta": m.pregunta.pregunta, "esperada": [m.pregunta.documento, m.pregunta.pagina]
                if m.pregunta.respondible else None, "obtenida": list(m.pagina_top) if m.pagina_top else None,
                "rango": m.rango, "confianza": confianza(m, u), "primero": round(m.primero, 4),
                "margen": round(m.margen, 4)} for m in mediciones]
    return {"umbrales": asdict(u), "umbral_oracion": t, **por_split, "por_tipo": por_tipo, "preguntas": detalle}


def generar() -> dict[str, Any]:
    datos = json.loads(PREGUNTAS.read_text(encoding="utf-8"))
    motores = {m: evaluar_motor(m) for m in MOTORES}
    hit1 = motores[MOTOR_PREDETERMINADO]["prueba"]["hit1"] or 0.0
    return {"corpus": datos["corpus"], "k": K, "motor_predeterminado": MOTOR_PREDETERMINADO,
            "pisos": {"hit1_prueba": PISO_HIT1_PRUEBA, "errores_confiados": PISO_ERRORES_CONFIADOS},
            "insignia": {"hit1_prueba": f"{100 * hit1:.0f}%"}, "motores": motores}


def cargar_resultados(ruta: Path = RESULTADOS) -> dict[str, Any] | None:
    return json.loads(ruta.read_text(encoding="utf-8")) if ruta.exists() else None


def problemas(resultados: dict[str, Any]) -> list[str]:
    """Regresiones que deben detener la integración continua."""
    fallas = []
    prueba = resultados["motores"][resultados["motor_predeterminado"]]["prueba"]
    if (prueba["hit1"] or 0) < PISO_HIT1_PRUEBA:
        fallas.append(f"Hit@1 de prueba {prueba['hit1']:.2f} por debajo del piso {PISO_HIT1_PRUEBA:.2f}")
    if (prueba["errores_confiados"] or 0) > PISO_ERRORES_CONFIADOS:
        fallas.append(f"Errores confiados {prueba['errores_confiados']:.2f} por encima de {PISO_ERRORES_CONFIADOS:.2f}")
    faltan = evidencias_faltantes()
    if faltan:
        fallas.append("Evidencias que no están en la página indicada: " + ", ".join(faltan))
    return fallas


def _porcentaje(x: float | None) -> str:
    return "  —  " if x is None else f"{100 * x:5.1f}%"


def imprimir(resultados: dict[str, Any]) -> None:
    print(f"Corpus: {', '.join(resultados['corpus'])} | K={resultados['k']}")
    cols = ("hit1", "hit3", "mrr", "aciertos_confiados", "errores_confiados", "abstencion_correcta")
    print(f"{'motor':<11} {'split':<11} " + " ".join(f"{c[:10]:>10}" for c in cols))
    for motor, r in resultados["motores"].items():
        for split in ("desarrollo", "prueba"):
            marca = " ←" if motor == resultados["motor_predeterminado"] and split == "prueba" else ""
            print(f"{motor:<11} {split:<11} " + " ".join(f"{_porcentaje(r[split][c]):>10}" for c in cols) + marca)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    grupo = parser.add_mutually_exclusive_group()
    grupo.add_argument("--ajustar", action="store_true")
    grupo.add_argument("--guardar", action="store_true")
    grupo.add_argument("--verificar", action="store_true")
    args = parser.parse_args(argv)
    if args.ajustar:
        for motor in MOTORES:
            print(motor, ajustar(motor), "umbral_oracion =", ajustar_oracion(motor))
        return 0
    actuales = generar()
    imprimir(actuales)
    if args.guardar:
        RESULTADOS.write_text(json.dumps(actuales, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
        print(f"Guardado en {RESULTADOS.relative_to(RAIZ)}")
    fallas = problemas(actuales)
    if args.verificar and cargar_resultados() != json.loads(json.dumps(actuales, ensure_ascii=False)):
        fallas.append("evaluacion/resultados.json no coincide con el código: "
                      "ejecuta python -m folio.evaluacion --guardar")
    for falla in fallas:
        print("FALLA:", falla, file=sys.stderr)
    return 1 if fallas else 0


if __name__ == "__main__":
    raise SystemExit(main())
