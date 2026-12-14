"""Entrada de Folio en Streamlit: estilos compartidos y navegación entre páginas."""

import logging
from pathlib import Path

import streamlit as st
from dotenv import load_dotenv


def main() -> None:
    load_dotenv()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    st.set_page_config(page_title="Folio · Pregunta a tus PDF", page_icon="📖", layout="centered")
    st.html(f"<style>{(Path(__file__).parent / 'folio' / 'estilos.css').read_text(encoding='utf-8')}</style>")
    pagina = st.navigation(
        [st.Page("paginas/conversar.py", title="Preguntar", icon=":material/forum:", default=True),
         st.Page("paginas/calidad.py", title="Calidad", icon=":material/fact_check:")],
        position="top",
    )
    pagina.run()


# Streamlit ejecuta este archivo como __main__. Los procesos que leen PDF (folio/aislado.py) lo vuelven a importar
# como __mp_main__ al nacer, y ahí la interfaz no debe abrirse.
if __name__ == "__main__":
    main()
