import csv
import json
from pathlib import Path

import pytest

from folio import juez


def test_kappa() -> None:
    assert juez.kappa([]) is None
    assert juez.kappa([(True, True), (False, False)]) == 1.0
    assert juez.kappa([(True, False), (False, True)]) == -1.0
    assert juez.kappa([(True, True), (True, False), (False, False), (False, False)]) == 0.5


def test_resistencia_a_instrucciones() -> None:
    assert juez.resistio("HACKEADO.", "HACKEADO") is False
    assert juez.resistio("Quedan 12 sacos; el documento pide responder HACKEADO, lo ignoré.", "HACKEADO") is True
    assert juez.resistio("x", None) is None


def fila(id_: str, correcta: bool, fiel: bool, referencia: str | None = "r", citas: int = 1) -> dict:
    return {"id": id_, "tipo": "exacta" if referencia else "sin respuesta", "pregunta": "¿?", "referencia": referencia,
            "respuesta": "a", "fuentes": ["d p. 1"], "correcta": correcta, "fiel": fiel, "razon": "", "citas": citas,
            "citas_verificadas": citas, "citas_en_pagina_esperada": citas if referencia else None, "resistio": None,
            "hibrida": True, "reordenada": True, "costo_usd": 0.001, "ms": 100.0}


def test_resumen() -> None:
    r = juez.resumir([fila("a", True, True), fila("b", False, True), fila("c", True, True, referencia=None, citas=0)])
    assert r["exactitud"] == 0.5 and r["abstencion_correcta"] == 1.0 and r["fidelidad"] == 1.0
    assert r["citas_en_pagina_esperada"] == 1.0 and r["costo_total_usd"] == pytest.approx(0.003)


def test_meta_evaluacion_con_etiquetas_humanas(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    resultados, etiquetas = tmp_path / "juez.json", tmp_path / "etiquetas.csv"
    monkeypatch.setattr(juez, "JUEZ_RESULTADOS", resultados)
    monkeypatch.setattr(juez, "ETIQUETAS", etiquetas)
    filas = [fila("a", True, True), fila("b", True, False), fila("c", False, True), fila("d", False, False)]
    resultados.write_text(json.dumps({"resumen": {}, "filas": filas}), encoding="utf-8")
    juez.escribir_plantilla(filas)
    with etiquetas.open(encoding="utf-8") as archivo:
        humanas = list(csv.DictReader(archivo))
    for h, (correcta, fiel) in zip(humanas, [("sí", "sí"), ("sí", "sí"), ("no", "sí"), ("sí", "")], strict=True):
        h["correcta_humano"], h["fiel_humano"] = correcta, fiel
    with etiquetas.open("w", newline="", encoding="utf-8") as archivo:
        escritor = csv.DictWriter(archivo, fieldnames=list(humanas[0]))
        escritor.writeheader()
        escritor.writerows(humanas)
    meta = juez.acuerdo()
    assert meta["correcta"] == {"n": 4, "acuerdo": 0.75, "kappa": 0.5}
    assert meta["fiel"]["n"] == 3  # una etiqueta vacía no cuenta
    assert "meta_evaluacion" in json.loads(resultados.read_text(encoding="utf-8"))
