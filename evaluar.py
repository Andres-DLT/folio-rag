"""Atajo: `python evaluar.py` equivale a `python -m folio.evaluacion` (acepta las mismas opciones)."""

from folio.evaluacion import main

if __name__ == "__main__":
    raise SystemExit(main())
