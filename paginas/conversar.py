"""Página principal de Folio: biblioteca, preguntas y evidencia por página."""

from __future__ import annotations

import html
import logging
from collections import OrderedDict
from collections.abc import Mapping, Sequence
from dataclasses import asdict
from datetime import datetime
from hashlib import sha256
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import streamlit as st
from PIL import Image

from folio.busqueda import MOTOR_PREDETERMINADO, MOTORES, NOMBRES_MOTOR, UMBRALES, IndiceLocal, Motor
from folio.config import Config, cargar
from folio.exportar import conversacion_markdown
from folio.ingesta import Documento, ErrorIngesta, Fragmento, espacio_en_sesion, fragmentar, fragmentar_aislado
from folio.nube import Nube
from folio.pagina import renderizar, renderizar_aislado
from folio.texto import contar, corto, md
from folio.trazas import duracion
from folio.vista import cita_html, marca_html, pasajes_html

registro = logging.getLogger("folio.app")
RAIZ = Path(__file__).resolve().parent.parent
EJEMPLOS = RAIZ / "ejemplos"
MANUAL = "manual_huerto.pdf"
BIBLIOTECA_EJEMPLO = [MANUAL, "reglamento_cooperativa.pdf", "guia_plagas.pdf", "bitacora_riego_2026.pdf"]
SUGERENCIAS_MANUAL = ["¿Cada cuánto se voltea el compost?", "¿Qué días se programa el riego?",
                      "¿Quién es responsable del inventario?"]
SUGERENCIAS_BIBLIOTECA = ["¿Por cuánto tiempo me prestan la motocultora?",
                          "¿Qué es ese polvo blanco en las hojas de las calabazas?",
                          "¿Cuántos litros se consumieron en abril?"]
NO_ENCONTRE = ("No encontré un pasaje que responda a esto. Prueba con palabras que aparezcan en el documento "
               "o reformula la pregunta.")
REPOSITORIO = "https://github.com/Andres-DLT/folio-rag"
PAGINAS_POR_SESION = 8


@st.cache_data(show_spinner=False)
def huellas_ejemplo() -> dict[str, str]:
    return {nombre: sha256((EJEMPLOS / nombre).read_bytes()).hexdigest() for nombre in BIBLIOTECA_EJEMPLO}


@st.cache_resource(show_spinner=False)
def obtener_nube(config: Config) -> Nube:
    return Nube(config)


# Entre sesiones solo se comparte lo que viene con la app. Lo que sube cada visitante se lee en un proceso aparte
# y vive solo en su sesión, que se descarta al cerrar la página (ver aviso_privacidad).
@st.cache_data(max_entries=8, show_spinner=False)
def ejemplo_en_cache(huella: str, nombre: str, _data: bytes) -> Documento:
    return fragmentar(_data, nombre)


@st.cache_resource(max_entries=16, show_spinner=False)
def indice_de_ejemplos(claves: tuple[str, ...], motor: Motor, _fragmentos: tuple[Fragmento, ...]) -> IndiceLocal:
    return IndiceLocal(_fragmentos, motor)


@st.cache_data(max_entries=48, show_spinner=False)
def pagina_de_ejemplo(doc_id: str, pagina: int, texto: str, cita: str | None, _data: bytes) -> Image.Image:
    return renderizar(_data, pagina, texto, cita)


s = st.session_state
for clave, inicial in (("docs", {}), ("pdfs", {}), ("mensajes", []), ("seleccion", []), ("por_seleccionar", []),
                       ("pendiente", None), ("motor", MOTOR_PREDETERMINADO), ("k", 4)):
    s.setdefault(clave, inicial)
# Los documentos añadidos en la ejecución anterior se seleccionan antes de crear el widget.
if s.por_seleccionar:
    s.seleccion = list(dict.fromkeys([*s.seleccion, *s.por_seleccionar]))
    s.por_seleccionar = []

config = cargar()
motor_nube: Nube | None = obtener_nube(config) if config.nube_activa else None
HUELLAS = huellas_ejemplo()
HUELLAS_EJEMPLO = frozenset(HUELLAS.values())


def nombre(doc_id: str) -> str:
    return s.docs[doc_id].nombre


def evento(tipo: str, texto: str) -> dict[str, str]:
    return {"evento": tipo, "texto": texto}


def agregar(lote: list[tuple[str, bytes]]) -> None:
    """Fragmenta (e indexa en la nube); deja constancia en la conversación y marca los PDF para consultar."""
    for nombre_archivo, data in lote:
        etiqueta = md(Path(nombre_archivo).name)
        huella = sha256(data).hexdigest()
        if huella in s.docs:
            s.mensajes.append(evento("info", f"{etiqueta} ya estaba en tu biblioteca."))
            s.por_seleccionar.append(huella)
            continue
        motivo = espacio_en_sesion([len(b) for b in s.pdfs.values()], len(data))
        if motivo:
            s.mensajes.append(evento("error", f"No se añadió {etiqueta}: {motivo}. Quita alguno en «Quitar "
                                              "documentos» para hacer espacio."))
            continue
        try:
            documento = (ejemplo_en_cache(huella, nombre_archivo, data) if huella in HUELLAS_EJEMPLO
                         else fragmentar_aislado(data, nombre_archivo))
        except ErrorIngesta as exc:
            s.mensajes.append(evento("error", f"No se pudo añadir {etiqueta}. {exc}"))
            continue
        except Exception:
            registro.exception("Error inesperado al leer %s", nombre_archivo)
            s.mensajes.append(evento("error", f"No se pudo leer {etiqueta}. Comprueba que sea un PDF válido."))
            continue
        if motor_nube:
            try:
                motor_nube.indexar(documento)
            except Exception:
                registro.exception("No se pudo indexar %s", nombre_archivo)
                s.mensajes.append(evento("error", f"No se pudo indexar {etiqueta}. "
                                                  "Revisa la conexión con OpenAI y Supabase."))
                continue
        s.docs[huella] = documento
        s.pdfs[huella] = data
        texto = (f"Añadiste {etiqueta}: {contar(documento.calidad.paginas, 'página')}, "
                 f"{contar(len(documento.fragmentos), 'fragmento')}.")
        avisos = documento.calidad.avisos()
        if avisos:
            texto += " Revisa el archivo: " + "; ".join(avisos) + "."
        s.mensajes.append(evento("aviso" if avisos else "ok", texto))
        s.por_seleccionar.append(huella)


def abrir_ejemplos(nombres: list[str]) -> None:
    with st.spinner("Abriendo los ejemplos…" if len(nombres) > 1 else "Abriendo el manual de ejemplo…"):
        agregar([(n, (EJEMPLOS / n).read_bytes()) for n in nombres if HUELLAS[n] not in s.docs])
    st.rerun()


def quitar(doc_id: str) -> None:
    documento = s.docs.pop(doc_id)
    s.pdfs.pop(doc_id, None)
    s.seleccion = [d for d in s.seleccion if d != doc_id]
    paginas = s.get("paginas", {})
    for clave in [c for c in paginas if c[0] == doc_id]:
        del paginas[clave]
    if doc_id in s.get("indice_clave", ((), None))[0]:
        s.pop("indice", None)
        s.pop("indice_clave", None)
    texto = f"Quitaste {md(documento.nombre)} de la biblioteca."
    if motor_nube:
        try:
            motor_nube.borrar(doc_id)
            texto = f"Quitaste {md(documento.nombre)} de la biblioteca y borraste su índice en Supabase."
        except Exception:
            registro.exception("No se pudo borrar %s en Supabase", documento.nombre)
            texto += " No se pudo borrar su índice en Supabase; revisa la conexión."
    s.mensajes.append(evento("info", texto))


def otra_pagina(hits: Sequence[Mapping[str, Any]]) -> int | None:
    """Posición (desde 1) del mejor pasaje de una página distinta a la del primero."""
    lugar = (hits[0]["doc_id"], hits[0]["pagina"])
    return next((i for i, h in enumerate(hits[1:], 2) if (h["doc_id"], h["pagina"]) != lugar), None)


def consultar(pregunta: str, seleccion: list[str], k: int, motor: Motor) -> dict[str, Any]:
    turno: dict[str, Any] = {"pregunta": pregunta, "consulta": pregunta, "docs": sorted(seleccion),
                             "hits": [], "ids": []}
    try:
        if motor_nube:
            historial = [(t["pregunta"], t["texto"]) for t in s.mensajes
                         if t.get("modo") == "nube" and t["docs"] == turno["docs"]]
            r = motor_nube.consultar(pregunta, seleccion, k, historial)
            return {**turno, "modo": "nube", "consulta": r.consulta, "hits": r.hits, "texto": r.texto,
                    "ids": [f.id for f in r.fuentes], "fuentes": [asdict(f) for f in r.fuentes],
                    "traza": r.traza.como_dict(), "hibrida": r.hibrida, "reordenada": r.reordenada,
                    "motor": config.modelo_chat}
        resultado = indice_local(tuple(sorted(seleccion)), motor).buscar(pregunta, k)
        ids: list[int] = []
        if resultado.confianza == "alta":
            ids = [1]
        elif resultado.confianza == "dudosa":
            segunda = otra_pagina(resultado.hits)
            ids = [1] if segunda is None else [1, segunda]
        texto = resultado.oracion or (resultado.hits[0]["texto"] if ids else NO_ENCONTRE)
        return {**turno, "modo": "local", "hits": resultado.hits, "ids": ids, "texto": texto,
                "confianza": resultado.confianza, "oracion": resultado.oracion, "motor": motor,
                "traza": {"etapas_ms": {"buscar": round(resultado.ms, 1)}}}
    except Exception:
        registro.exception("Falló la consulta")
        return {**turno, "modo": "error", "texto": "No se pudo completar la consulta. Comprueba la conexión, "
                                                   "las claves y que ejecutaste supabase.sql."}


def indice_local(claves: tuple[str, ...], motor: Motor) -> IndiceLocal:
    """Índice TF-IDF de la selección: el de los ejemplos se comparte; el de tus PDF se guarda solo en tu sesión."""
    fragmentos = tuple(f for d in claves for f in s.docs[d].fragmentos)
    if HUELLAS_EJEMPLO.issuperset(claves):
        return indice_de_ejemplos(claves, motor, fragmentos)
    if s.get("indice_clave") != (claves, motor):
        s.indice, s.indice_clave = IndiceLocal(fragmentos, motor), (claves, motor)
    indice: IndiceLocal = s.indice
    return indice


def imagen_de_pagina(hit: Mapping[str, Any], cita: str | None, data: bytes) -> Image.Image:
    """Página original con el pasaje resaltado. Las de tus PDF se dibujan aparte y se guardan solo en tu sesión."""
    clave = (str(hit["doc_id"]), int(hit["pagina"]), str(hit["texto"]), cita)
    if clave[0] in HUELLAS_EJEMPLO:
        return pagina_de_ejemplo(*clave, data)
    paginas: OrderedDict[tuple[str, int, str, str | None], Image.Image] = s.setdefault("paginas", OrderedDict())
    if clave not in paginas:
        paginas[clave] = renderizar_aislado(data, *clave[1:])
        while len(paginas) > PAGINAS_POR_SESION:
            paginas.popitem(last=False)
    paginas.move_to_end(clave)
    return paginas[clave]


def mostrar_cita(hit: dict[str, Any], consulta: str, fuente: str, clave: str, *, oracion: str | None = None,
                 recorte: int | None = None, cita: str | None = None, verificada: bool | None = None) -> None:
    st.html(cita_html(hit, consulta, fuente, oracion=oracion or cita, recorte=recorte, verificada=verificada))
    data = s.pdfs.get(hit["doc_id"])
    if data and st.toggle("Ver la página original", key=clave):
        try:
            imagen = imagen_de_pagina(hit, cita or oracion, data)
        except Exception:
            registro.exception("No se pudo dibujar la página %s de %s", hit["pagina"], hit["nombre"])
            st.caption(":material/error: No se pudo dibujar la página original. El PDF puede estar dañado.")
        else:
            st.image(imagen, caption=f"{hit['nombre']}, página {hit['pagina']}", width="stretch",
                     alt=f"Página {hit['pagina']} de {hit['nombre']} con el pasaje resaltado")


def aviso_privacidad() -> str:
    if motor_nube:
        return (":material/lock: El texto de tus PDF se envía a OpenAI y se guarda en Supabase para buscarlo, "
                "hasta que lo quites de la biblioteca.")
    return (":material/lock: Tus PDF no se guardan en disco ni en una base de datos: viven solo en la memoria de "
            "tu sesión y se descartan al cerrar la página.")


def explicar_traza(turno: dict[str, Any]) -> str:
    traza = turno.get("traza") or {}
    etapas = traza.get("etapas_ms", {})
    nombres = {"reformular": "reformular", "buscar": "buscar", "reordenar": "reordenar", "responder": "responder"}
    partes = [f"{nombres.get(e, e)} {duracion(ms)}" for e, ms in etapas.items()]
    if turno.get("modo") == "nube":
        tokens = traza.get("tokens_entrada", 0) + traza.get("tokens_salida", 0)
        partes.append(f"{tokens:,} tokens")
        if traza.get("costo_usd") is not None:
            partes.append(f"≈ US${traza['costo_usd']:.4f}")
        return "Traza: " + ", ".join(partes) + "."
    return f"Traza: {', '.join(partes)} con {NOMBRES_MOTOR.get(turno.get('motor', ''), 'TF-IDF').lower()}."


def responder(turno: dict[str, Any], indice: int) -> None:
    modo, hits, ids = turno.get("modo", "local"), turno["hits"], turno["ids"]
    if modo == "error":
        st.error(turno["texto"], icon=":material/error:")
        return
    if modo == "nube":
        st.markdown(turno["texto"].replace("$", r"\$"))
        fuentes = turno.get("fuentes", [])
        if fuentes:
            st.caption("Pasajes que sustentan la respuesta")
        for f in fuentes:
            hit = hits[f["id"] - 1]
            mostrar_cita(hit, turno["consulta"], hit["nombre"], f"pag-{indice}-{f['id']}", recorte=360,
                         cita=f["cita"] if f["verificada"] else None, verificada=f["verificada"])
    elif turno.get("confianza") == "nula" or not ids:
        st.markdown(NO_ENCONTRE)
    else:
        if turno.get("confianza") == "dudosa":
            st.caption(":material/help: Coincidencia dudosa: estas páginas se parecen casi igual a tu pregunta. "
                       "Revisa ambas.")
        elif turno.get("oracion"):
            st.html(f'<p class="respuesta">{html.escape(turno["oracion"])}</p>')
        for posicion, i in enumerate(ids):
            hit = hits[i - 1]
            mostrar_cita(hit, turno["consulta"], f"Texto literal de {hit['nombre']}", f"pag-{indice}-{i}",
                         oracion=turno.get("oracion") if posicion == 0 else None)
    if hits:
        titulo = (f"Ver {contar(len(hits), 'pasaje recuperado', 'pasajes recuperados')}" if ids or modo == "nube"
                  else "Ver los pasajes más cercanos")
        with st.expander(titulo):
            if modo == "nube":
                metodo = ("búsqueda híbrida (vectores y texto completo en español, unidos con RRF)"
                          if turno.get("hibrida") else "búsqueda vectorial")
                orden = ", reordenados por el modelo" if turno.get("reordenada") else ""
                st.caption(f"Recuperados con {metodo}{orden}. La similitud es coseno entre la consulta y cada "
                           "fragmento: mide cercanía, no la probabilidad de que la respuesta sea correcta.")
                if turno["consulta"] != turno["pregunta"]:
                    st.caption(f"Consulta reformulada: «{md(turno['consulta'])}»")
            elif not ids:
                umbral = UMBRALES[turno.get("motor", MOTOR_PREDETERMINADO)].minimo
                st.caption(f"Ninguno superó el umbral de confianza ({umbral:.2f}), así que Folio no respondió.")
            else:
                st.caption("Ordenados por similitud coseno con tu pregunta (TF-IDF). Lo resaltado coincide con "
                           "palabras de la pregunta.")
            st.caption(explicar_traza(turno))
            st.html(pasajes_html(hits, turno["consulta"], ids))


def mostrar(turno: dict[str, Any], indice: int) -> None:
    if "evento" in turno:
        if turno["evento"] == "error":
            st.error(turno["texto"], icon=":material/error:")
        elif turno["evento"] == "aviso":
            st.warning(turno["texto"], icon=":material/warning:")
        else:
            st.caption(f":material/description: {turno['texto']}")
        return
    with st.chat_message("user"):
        st.text(turno["pregunta"])
    with st.chat_message("assistant"):
        responder(turno, indice)


def responder_nueva(pregunta: str, seleccion: list[str], k: int, motor: Motor) -> None:
    with st.chat_message("user"):
        st.text(pregunta)
    with st.chat_message("assistant"):
        destino = corto(nombre(seleccion[0])) if len(seleccion) == 1 else contar(len(seleccion), "documento")
        with st.spinner(f"Buscando en {destino}…"):
            turno = consultar(pregunta, seleccion, k, motor)
    s.mensajes.append(turno)
    st.rerun()


def insignia() -> None:
    if motor_nube:
        st.badge("OpenAI + Supabase", color="primary",
                 help=f"Búsqueda híbrida en Supabase y respuestas de {config.modelo_chat} con citas verificadas.")
    else:
        st.badge("Modo demo", color="gray",
                 help="Sin claves de API: Folio busca por similitud de texto (TF-IDF) y responde con la oración "
                      "y el pasaje literal que mejor coinciden.")


def preguntar(texto: str) -> None:
    s.pendiente = texto


def nueva_conversacion() -> None:
    s.mensajes = []


def marcador(seleccion: list[str]) -> str:
    if not s.docs:
        return "Adjunta un PDF para empezar"
    if not seleccion:
        return "Elige un PDF en la biblioteca"
    if len(seleccion) == 1:
        return f"Pregunta sobre {corto(nombre(seleccion[0]), 18)}"
    return f"Pregunta sobre {len(seleccion)} documentos"


# --- Biblioteca -------------------------------------------------------------------------------------------
with st.sidebar:
    st.subheader("Biblioteca", anchor=False)
    seleccion: list[str] = []
    if s.docs:
        seleccion = st.multiselect("Buscar en", list(s.docs), format_func=nombre, key="seleccion",
                                   placeholder="Elige uno o más documentos")
        trozos = [f for d in seleccion for f in s.docs[d].fragmentos]
        paginas = len({(f["doc_id"], f["pagina"]) for f in trozos})
        st.caption(f"{contar(paginas, 'página')} y {contar(len(trozos), 'fragmento')} en la búsqueda."
                   if seleccion else "Elige al menos un documento para poder preguntar.")
        faltan = [n for n in BIBLIOTECA_EJEMPLO if HUELLAS[n] not in s.docs]
        if faltan and st.button("Abrir los PDF de ejemplo", icon=":material/library_books:",
                                help="Un manual, un reglamento, una guía de plagas y una bitácora de riego."):
            abrir_ejemplos(faltan)
    else:
        st.caption("Aún no hay documentos. Adjunta un PDF con el botón + de la caja de preguntas o abre los "
                   "ejemplos.")
    with st.expander("Ajustes de búsqueda"):
        if not motor_nube:
            st.radio("Motor", MOTORES, format_func=lambda m: NOMBRES_MOTOR[m], key="motor",
                     help="Fragmentos de palabra tolera conjugaciones y errores de dedo. Compara los tres en la "
                          "página Calidad.")
        st.slider("Pasajes por pregunta", 1, 8, key="k",
                  help="Cuántos fragmentos se muestran por pregunta. Con OpenAI, más pasajes aportan contexto y "
                       "también aumentan el costo.")
    if s.docs:
        with st.expander("Quitar documentos"):
            nombres = [d.nombre for d in s.docs.values()]
            etiquetas = {(d.nombre if nombres.count(d.nombre) == 1 else f"{d.nombre} ({doc_id[:6]})"): doc_id
                         for doc_id, d in s.docs.items()}
            elegido = st.selectbox("Documento", list(etiquetas), key="por_quitar")
            aviso_nube = " y su índice en Supabase" if motor_nube else ""
            if elegido:
                # En un callback: corre antes de dibujar el selector "Buscar en", que no se puede tocar después.
                st.button("Quitar de la biblioteca", icon=":material/delete:", on_click=quitar,
                          args=(etiquetas[elegido],), help=f"Lo quita de esta sesión{aviso_nube}.")
    st.divider()
    st.caption(f"Búsqueda híbrida en Supabase y respuestas de {config.modelo_chat}." if motor_nube
               else "Búsqueda por similitud de texto (TF-IDF) en memoria, sin claves de API.")
    if config.configuracion_parcial:
        st.warning("Configuración parcial. Completa las tres variables para activar OpenAI y Supabase.")
    if s.docs:  # sin documentos, el aviso ya está en la portada
        st.caption(aviso_privacidad())
    st.caption(f"Hecho por Andres De La Torre F.  \n[Ver el código en GitHub]({REPOSITORIO})")

# --- Encabezado -------------------------------------------------------------------------------------------
preguntas = [t for t in s.mensajes if "pregunta" in t]
if not s.docs:
    st.html(marca_html() + '<p class="folio-lema">Pregunta a tus PDF y comprueba cada respuesta en la página de '
            'donde sale.</p>')
    insignia()
    with st.container(horizontal=True, gap="small"):
        if st.button("Probar con el manual de ejemplo", type="primary", icon=":material/menu_book:"):
            abrir_ejemplos([MANUAL])
        if st.button("Abrir los 4 PDF de ejemplo", type="tertiary", icon=":material/library_books:"):
            abrir_ejemplos(BIBLIOTECA_EJEMPLO)
    st.caption("También puedes adjuntar tus PDF con el botón + de la caja de preguntas: hasta 15 MB y 300 páginas "
               "por archivo, y 10 PDF por sesión.")
    st.caption(aviso_privacidad())
    st.page_link("paginas/calidad.py", label="Cómo se mide la calidad de las respuestas", icon=":material/fact_check:")
else:
    with st.container(horizontal=True, vertical_alignment="center", gap="small"):
        st.html(marca_html(compacta=True), width="content")
        insignia()
        st.space("stretch")
        if preguntas:
            motor_texto = config.modelo_chat if motor_nube else NOMBRES_MOTOR[s.motor].lower()
            ahora = datetime.now(ZoneInfo("America/Mexico_City"))
            st.download_button("Exportar", conversacion_markdown(s.mensajes, ahora, motor_texto),
                               file_name="folio-conversacion.md", mime="text/markdown", type="tertiary",
                               icon=":material/download:", on_click="ignore")
            st.button("Nueva conversación", type="tertiary", icon=":material/restart_alt:",
                      on_click=nueva_conversacion)

for posicion, turno in enumerate(s.mensajes):
    mostrar(turno, posicion)

if s.docs and not preguntas and not s.pendiente:
    sugerencias = (SUGERENCIAS_BIBLIOTECA if len([n for n in BIBLIOTECA_EJEMPLO if HUELLAS[n] in seleccion]) > 1
                   else SUGERENCIAS_MANUAL if HUELLAS[MANUAL] in seleccion else [])
    if sugerencias:
        st.caption("Prueba con una pregunta de los ejemplos")
        with st.container(horizontal=True, gap="small", key="sugerencias"):
            for sugerencia in sugerencias:
                st.button(sugerencia, on_click=preguntar, args=(sugerencia,))
    elif seleccion and not motor_nube:
        st.caption("Usa palabras que aparezcan en el documento: el modo demo compara texto, no significado.")

# --- Caja de preguntas ------------------------------------------------------------------------------------
entrada = st.chat_input(marcador(seleccion), accept_file="multiple", file_type="pdf", max_chars=2000)
pregunta, s.pendiente = s.pendiente, None
if entrada is not None:
    texto = entrada.text.strip()
    if entrada.files:
        with st.spinner(f"Indexando {contar(len(entrada.files), 'archivo')}…"):
            agregar([(f.name, f.getvalue()) for f in entrada.files])
        s.pendiente = texto or None
        st.rerun()
    pregunta = texto or pregunta
if pregunta:
    if seleccion:
        responder_nueva(pregunta, seleccion, s.k, s.motor)
    else:
        s.mensajes.append(evento("aviso", "Elige al menos un documento en la biblioteca para preguntar." if s.docs
                                 else "Primero añade un documento: adjunta un PDF con el botón + o abre el "
                                      "manual de ejemplo."))
        st.rerun()
