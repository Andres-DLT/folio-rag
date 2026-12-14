"""Medición de latencia, tokens y costo estimado por consulta."""

from __future__ import annotations

import time
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import Any


@dataclass
class Traza:
    etapas: dict[str, float] = field(default_factory=dict)
    tokens_entrada: int = 0
    tokens_salida: int = 0
    precio_entrada: float | None = None
    precio_salida: float | None = None

    @contextmanager
    def medir(self, etapa: str) -> Iterator[None]:
        inicio = time.perf_counter()
        try:
            yield
        finally:
            self.etapas[etapa] = self.etapas.get(etapa, 0.0) + (time.perf_counter() - inicio) * 1000

    def sumar_uso(self, uso: Mapping[str, Any] | None) -> None:
        if not uso:
            return
        self.tokens_entrada += int(uso.get("input_tokens") or 0)
        self.tokens_salida += int(uso.get("output_tokens") or 0)

    @property
    def total_ms(self) -> float:
        return sum(self.etapas.values())

    @property
    def costo_usd(self) -> float | None:
        if self.precio_entrada is None or self.precio_salida is None or not (self.tokens_entrada or self.tokens_salida):
            return None
        return (self.tokens_entrada * self.precio_entrada + self.tokens_salida * self.precio_salida) / 1_000_000

    def como_dict(self) -> dict[str, Any]:
        return {"etapas_ms": {k: round(v, 1) for k, v in self.etapas.items()}, "tokens_entrada": self.tokens_entrada,
                "tokens_salida": self.tokens_salida, "costo_usd": self.costo_usd}


def duracion(ms: float) -> str:
    return f"{ms:.0f} ms" if ms < 1000 else f"{ms / 1000:.1f} s"  # noqa: PLR2004
