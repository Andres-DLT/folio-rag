"""Exporta la conversación con sus citas a Markdown."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import datetime
from typing import Any

from folio.texto import legible


def _fuente(hit: Mapping[str, Any]) -> str:
    seccion = f", {hit['seccion']}" if hit.get("seccion") else ""
    return f"{hit['nombre']}, página {hit['pagina']}{seccion}"


def _citado(texto: str, limite: int = 400) -> str:
    plano = " ".join(legible(texto).split())
    return plano if len(plano) <= limite else plano[:limite].rsplit(" ", 1)[0] + " …"


def conversacion_markdown(mensajes: Sequence[Mapping[str, Any]], fecha: datetime, motor: str) -> str:
    lineas = ["# Conversación con Folio", "", f"Exportada el {fecha:%d/%m/%Y a las %H:%M}. Motor: {motor}.", ""]
    for turno in mensajes:
        if "evento" in turno:
            lineas += [f"> {turno['texto']}", ""]
            continue
        lineas += [f"## {turno['pregunta']}", ""]
        hits = turno.get("hits", [])
        modo = turno.get("modo", "local")
        if modo == "error" or not turno.get("ids"):
            lineas += [str(turno["texto"]), ""]
        elif modo == "nube":
            lineas += [str(turno["texto"]), "", "**Fuentes**", ""]
            for fuente in turno.get("fuentes", []):
                hit = hits[fuente["id"] - 1]
                marca = "" if fuente["verificada"] else " (cita no encontrada literalmente en el pasaje)"
                lineas.append(f"- {_fuente(hit)}: «{fuente['cita']}»{marca}")
            lineas.append("")
        else:
            if turno.get("confianza") == "dudosa":
                lineas += ["_Coincidencia dudosa: revisa ambos pasajes._", ""]
            if turno.get("oracion"):
                lineas += [f"**{turno['oracion']}**", ""]
            for i in turno["ids"]:
                hit = hits[i - 1]
                lineas += [f"> {_citado(hit['texto'])}", f"> — {_fuente(hit)}", ""]
    return "\n".join(lineas).rstrip() + "\n"
