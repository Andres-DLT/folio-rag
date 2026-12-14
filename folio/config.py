"""Configuración leída del entorno (o de los secretos de Streamlit Community Cloud)."""

from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import dataclass

# Precios de lista en USD por millón de tokens (entrada, salida). Se pueden sobrescribir con
# FOLIO_PRECIO_ENTRADA y FOLIO_PRECIO_SALIDA si cambian o si usas otro modelo.
PRECIOS: dict[str, tuple[float, float]] = {"gpt-6-luna": (0.10, 0.50)}


@dataclass(frozen=True)
class Config:
    openai_api_key: str | None = None
    supabase_url: str | None = None
    supabase_clave: str | None = None
    modelo_chat: str = "gpt-6-luna"
    modelo_embeddings: str = "text-embedding-3-small"
    esfuerzo: str | None = None
    temperatura: float | None = None
    reordenar: bool = True
    candidatos: int = 20
    precio_entrada: float | None = None
    precio_salida: float | None = None

    @property
    def nube_activa(self) -> bool:
        return bool(self.openai_api_key and self.supabase_url and self.supabase_clave)

    @property
    def configuracion_parcial(self) -> bool:
        return any((self.openai_api_key, self.supabase_url, self.supabase_clave)) and not self.nube_activa


def _flotante(valor: str | None) -> float | None:
    if valor is None or not valor.strip():
        return None
    return float(valor)


def cargar(entorno: Mapping[str, str] | None = None) -> Config:
    e = os.environ if entorno is None else entorno
    modelo = e.get("FOLIO_MODELO_CHAT") or "gpt-6-luna"
    entrada, salida = PRECIOS.get(modelo, (None, None))
    return Config(
        openai_api_key=e.get("OPENAI_API_KEY") or None,
        supabase_url=e.get("SUPABASE_URL") or None,
        supabase_clave=e.get("SUPABASE_SERVICE_ROLE_KEY") or None,
        modelo_chat=modelo,
        modelo_embeddings=e.get("FOLIO_MODELO_EMBEDDINGS") or "text-embedding-3-small",
        esfuerzo=e.get("FOLIO_ESFUERZO") or None,
        temperatura=_flotante(e.get("FOLIO_TEMPERATURA")),
        reordenar=(e.get("FOLIO_REORDENAR") or "1").strip().lower() not in {"0", "false", "no"},
        candidatos=int(e.get("FOLIO_CANDIDATOS") or 20),
        precio_entrada=_flotante(e.get("FOLIO_PRECIO_ENTRADA")) or entrada,
        precio_salida=_flotante(e.get("FOLIO_PRECIO_SALIDA")) or salida,
    )
