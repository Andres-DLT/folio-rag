"""Interfaz de Folio: biblioteca de PDF, preguntas y evidencia por página."""
import html
import os
import re
import unicodedata
from hashlib import sha256
from pathlib import Path

import streamlit as st
from dotenv import load_dotenv

from rag import PALABRAS_VACIAS, Nube, buscar_local, fragmentar

load_dotenv()
st.set_page_config(page_title="Folio · Pregunta a tus PDF", page_icon="📖", layout="centered")

EJEMPLO = Path(__file__).parent / "ejemplos" / "manual_huerto.pdf"
ID_EJEMPLO = sha256(EJEMPLO.read_bytes()).hexdigest()
PREGUNTAS_EJEMPLO = ["¿Cada cuánto se voltea el compost?", "¿Qué días se programa el riego?",
                     "¿Quién es responsable del inventario?"]
REPOSITORIO = "https://github.com/Andres-DLT/folio-rag"

st.html("""<style>
:root{--tinta:#1E3129;--tenue:#5B6B63;--verde:#2F6B57;--regla:#D3DACF;--resaltador:#F3E37C;--burbuja:#E3EAE1}
.folio-marca{font-family:Literata,Georgia,serif;font-weight:450;font-size:3.5rem;line-height:1;
  letter-spacing:-.025em;color:var(--tinta);margin:0;padding:0}
.folio-marca.compacta{font-size:1.75rem;letter-spacing:-.015em}
.folio-lema{font-family:Literata,Georgia,serif;font-size:1.375rem;line-height:1.4;color:var(--tenue);
  max-width:34ch;margin:.75rem 0 0}
.st-key-sugerencias button{border-radius:999px;background:transparent}
@media (max-width:640px){.folio-marca{font-size:2.75rem}.folio-lema{font-size:1.2rem}}

[data-testid="stChatMessageAvatarUser"],[data-testid="stChatMessageAvatarAssistant"]{display:none}
[data-testid="stChatMessage"]:has([data-testid="stChatMessageAvatarUser"]){background:var(--burbuja);
  width:fit-content;max-width:min(85%,34rem);margin-left:auto;padding:.55rem 1rem;
  border-radius:1.1rem 1.1rem .3rem 1.1rem}
[data-testid="stChatMessage"]:has([data-testid="stChatMessageAvatarAssistant"]){background:transparent;
  padding:.25rem 0}
[data-testid="stChatInput"]>div{background:#FFFFFF}

.cita{display:grid;grid-template-columns:minmax(0,1fr) auto;column-gap:1.25rem;margin:0}
.cita-texto{margin:0;border-left:3px solid var(--regla);padding:.1rem 0 .1rem 1rem;color:var(--tinta);
  font-family:Literata,Georgia,serif;font-size:1.0625rem;line-height:1.7;white-space:pre-line;
  overflow-wrap:anywhere}
.cita-folio{text-align:right;color:var(--verde);line-height:1;padding-top:.15rem}
.cita-folio small{display:block;font-size:.8125rem;color:var(--tenue);margin-bottom:.1rem}
.cita-num{font-family:Literata,Georgia,serif;font-weight:400;font-size:2.75rem;letter-spacing:-.02em}
.cita-fuente{grid-column:1/-1;margin:.6rem 0 0 calc(1rem + 3px);font-size:.875rem;color:var(--tenue)}
mark{background:linear-gradient(transparent 18%,var(--resaltador) 18%,var(--resaltador) 90%,transparent 90%);
  color:inherit;padding:0 .08em;border-radius:.15em}
@media (max-width:640px){.cita{column-gap:.75rem}.cita-texto{font-size:1rem;line-height:1.65;padding-left:.8rem}
  .cita-num{font-size:2.25rem}.cita-fuente{margin-left:calc(.8rem + 3px)}}

ol.pasajes{list-style:none;margin:0!important;padding:0!important}
li.pasaje{margin:0!important;padding:.85rem 0;border-top:1px solid var(--regla)}
li.pasaje:first-child{border-top:0;padding-top:.25rem}
.pasaje-cab{display:flex;flex-wrap:wrap;align-items:baseline;gap:.25rem .75rem;font-size:.875rem;color:var(--tenue)}
.pasaje-n{font-family:Literata,Georgia,serif;font-size:1.125rem;color:var(--verde)}
.pasaje-doc{color:var(--tinta)}
.pasaje-citado{font-size:.75rem;line-height:1.5;color:var(--verde);border:1px solid currentColor;
  border-radius:999px;padding:0 .5rem}
.pasaje-sim{margin-left:auto;display:inline-flex;align-items:center;gap:.45rem;font-variant-numeric:tabular-nums}
.barra{display:inline-block;width:4rem;height:.3rem;border-radius:999px;background:var(--regla);overflow:hidden}
.barra span{display:block;height:100%;background:var(--verde)}
.pasaje-texto{margin-top:.4rem;font-family:Literata,Georgia,serif;font-size:.9375rem;line-height:1.6;
  white-space:pre-line;overflow-wrap:anywhere}
</style>""")

s = st.session_state
for clave, inicial in (("docs", {}), ("mensajes", []), ("seleccion", []), ("por_seleccionar", []),
                       ("pendiente", None)):
    s.setdefault(clave, inicial)
# Los documentos añadidos en la ejecución anterior se seleccionan antes de crear el widget.
if s.por_seleccionar:
    s.seleccion = list(dict.fromkeys([*s.seleccion, *s.por_seleccionar]))
    s.por_seleccionar = []

claves = [os.getenv(k) for k in ("OPENAI_API_KEY", "SUPABASE_URL", "SUPABASE_SERVICE_ROLE_KEY")]
cloud = all(claves)
motor = Nube(claves[1], claves[2]) if cloud else None


def contar(n, singular, plural=None):
    return f"{n} {singular if n == 1 else plural or singular + 's'}"


def corto(texto, limite=36):
    return texto if len(texto) <= limite else texto[:limite - 1] + "…"


def md(texto):
    """Escapa los caracteres que Markdown interpretaría, incluido $, que activa LaTeX."""
    return re.sub(r"([\\`*_\[\]<>#|~$])", r"\\\1", texto)


def nombre(doc_id):
    return s.docs[doc_id][0]["nombre"]


def normalizar(palabra):
    return unicodedata.normalize("NFKD", palabra.lower()).encode("ascii", "ignore").decode()


VACIAS = {normalizar(p) for p in PALABRAS_VACIAS}


def resaltar(texto, consulta):
    """Escapa el pasaje y marca las palabras que comparte con la consulta."""
    claves_consulta = {normalizar(p) for p in re.findall(r"\w+", consulta)} - VACIAS
    claves_consulta = {c for c in claves_consulta if len(c) > 2 or c.isdigit()}
    partes = re.split(r"(\w+)", texto)
    return "".join(f"<mark>{html.escape(p)}</mark>" if i % 2 and normalizar(p) in claves_consulta
                   else html.escape(p) for i, p in enumerate(partes))


def legible(texto):
    """Une los saltos de línea que el PDF usa solo para ajustar el ancho; conserva títulos y párrafos."""
    lineas = [linea.strip() for linea in texto.splitlines() if linea.strip()]
    if len(lineas) < 2:
        return " ".join(lineas)
    largos = sorted(map(len, lineas))
    ancho = largos[int(len(largos) * .75)]
    salida = lineas[0]
    for anterior, linea in zip(lineas, lineas[1:]):
        if re.search(r"\w-$", anterior) and linea[:1].islower():
            salida = salida[:-1] + linea
        elif len(anterior) >= .8 * ancho and not anterior.endswith((".", ":", ";", "!", "?")):
            salida += " " + linea
        else:
            salida += "\n" + linea
    return salida


def cita(hit, consulta, fuente, recorte=None):
    texto = legible(hit["texto"])
    if recorte and len(texto) > recorte:
        texto = texto[:recorte].rsplit(" ", 1)[0] + " …"
    return (f'<figure class="cita"><blockquote class="cita-texto">{resaltar(texto, consulta)}</blockquote>'
            f'<div class="cita-folio"><small>pág.</small><span class="cita-num">{hit["pagina"]}</span></div>'
            f'<figcaption class="cita-fuente">{html.escape(fuente)}</figcaption></figure>')


def lista_pasajes(turno):
    filas = []
    for i, h in enumerate(turno["hits"], 1):
        ancho = max(0.0, min(1.0, h["similitud"])) * 100
        citado = '<span class="pasaje-citado">citado</span>' if i in turno["ids"] else ""
        filas.append(
            f'<li class="pasaje"><div class="pasaje-cab"><span class="pasaje-n">{i}</span>'
            f'<span class="pasaje-doc">{html.escape(h["nombre"])}, pág. {h["pagina"]}</span>{citado}'
            f'<span class="pasaje-sim" title="Similitud coseno"><span class="barra">'
            f'<span style="width:{ancho:.0f}%"></span></span>{h["similitud"]:.3f}</span></div>'
            f'<div class="pasaje-texto">{resaltar(legible(h["texto"]), turno["consulta"])}</div></li>')
    return f'<ol class="pasajes">{"".join(filas)}</ol>'


def evento(tipo, texto):
    return {"evento": tipo, "texto": texto}


def agregar(lote):
    """Fragmenta e indexa PDF; deja constancia en la conversación y los marca para consultar."""
    for nombre_archivo, data in lote:
        etiqueta = md(Path(nombre_archivo).name)
        try:
            trozos = fragmentar(data, nombre_archivo)
        except ValueError as exc:
            s.mensajes.append(evento("error", f"No se pudo añadir {etiqueta}. {exc}"))
            continue
        except Exception:
            s.mensajes.append(evento("error", f"No se pudo leer {etiqueta}. Comprueba que sea un PDF válido."))
            continue
        llave = trozos[0]["doc_id"]
        if llave in s.docs:
            s.mensajes.append(evento("info", f"{etiqueta} ya estaba en tu biblioteca."))
        else:
            try:
                if motor:
                    motor.indexar(trozos)
            except Exception:
                s.mensajes.append(evento("error", f"No se pudo indexar {etiqueta}. "
                                                  "Revisa la conexión con OpenAI y Supabase."))
                continue
            s.docs[llave] = trozos
            paginas = len({t["pagina"] for t in trozos})
            s.mensajes.append(evento("ok", f"Añadiste {etiqueta}: {contar(paginas, 'página')}, "
                                           f"{contar(len(trozos), 'fragmento')}."))
        s.por_seleccionar.append(llave)


def abrir_ejemplo():
    with st.spinner("Abriendo el manual de ejemplo…"):
        agregar([(EJEMPLO.name, EJEMPLO.read_bytes())])
    st.rerun()


def consultar(pregunta, seleccion, k):
    turno = dict(pregunta=pregunta, consulta=pregunta, hits=[], ids=[], docs=sorted(seleccion))
    try:
        if motor:
            historial = [(t["pregunta"], t["texto"]) for t in s.mensajes
                         if t.get("modo") == "nube" and t["docs"] == turno["docs"]]
            consulta, hits, texto, ids = motor.consultar(pregunta, seleccion, k, historial)
            return dict(turno, consulta=consulta, hits=hits, texto=texto, ids=ids, modo="nube")
        hits = buscar_local(pregunta, [t for d in seleccion for t in s.docs[d]], k)
        texto = hits[0]["texto"] if hits else ("No encontré pasajes con palabras de tu pregunta. "
                                                 "Prueba con términos que aparezcan en el documento.")
        return dict(turno, hits=hits, texto=texto, ids=[1] if hits else [], modo="local")
    except Exception:
        return dict(turno, texto="No se pudo completar la consulta. Comprueba la conexión, "
                                 "las claves y el esquema SQL.", modo="error")


def responder(turno):
    modo, hits, ids = turno.get("modo", "local"), turno["hits"], turno["ids"]
    if modo == "error":
        st.error(turno["texto"], icon=":material/error:")
        return
    if modo == "nube":
        st.markdown(turno["texto"].replace("$", r"\$"))
        if ids:
            st.caption("Pasajes que sustentan la respuesta")
        for i in ids:
            st.html(cita(hits[i - 1], turno["consulta"], hits[i - 1]["nombre"], recorte=320))
    elif ids:
        st.html(cita(hits[0], turno["consulta"], f"Texto literal de {hits[0]['nombre']}"))
    else:
        st.markdown(turno["texto"])
    if hits:
        with st.expander(f"Ver {contar(len(hits), 'pasaje recuperado', 'pasajes recuperados')}"):
            st.caption("Ordenados por similitud coseno con la consulta (embeddings de OpenAI). Mide cercanía "
                       "entre textos, no la probabilidad de que la respuesta sea correcta." if modo == "nube" else
                       "Ordenados por similitud coseno entre tu pregunta y cada fragmento (TF-IDF). "
                       "Lo resaltado coincide con las palabras de la pregunta.")
            if turno["consulta"] != turno["pregunta"]:
                st.caption(f"Consulta reformulada: «{md(turno['consulta'])}»")
            st.html(lista_pasajes(turno))


def mostrar(turno):
    if "evento" in turno:
        if turno["evento"] == "error":
            st.error(turno["texto"], icon=":material/error:")
        elif turno["evento"] == "aviso":
            st.warning(turno["texto"], icon=":material/info:")
        else:
            st.caption(f":material/description: {turno['texto']}")
        return
    with st.chat_message("user"):
        st.text(turno["pregunta"])
    with st.chat_message("assistant"):
        responder(turno)


def responder_nueva(pregunta, seleccion, k):
    with st.chat_message("user"):
        st.text(pregunta)
    with st.chat_message("assistant"):
        destino = corto(nombre(seleccion[0])) if len(seleccion) == 1 else contar(len(seleccion), "documento")
        with st.spinner(f"Buscando en {destino}…"):
            turno = consultar(pregunta, seleccion, k)
        responder(turno)
    s.mensajes.append(turno)
    st.rerun()


def insignia():
    if cloud:
        st.badge("OpenAI + Supabase", color="primary",
                 help="Búsqueda semántica con embeddings de OpenAI guardados en Supabase. "
                      "GPT-4o-mini redacta cada respuesta solo con los pasajes recuperados.")
    else:
        st.badge("Modo demo", color="gray",
                 help="Sin claves de API: Folio busca por coincidencia de palabras (TF-IDF) "
                      "y responde con el pasaje literal que mejor coincide.")


def nueva_conversacion():
    s.mensajes = []


def preguntar(texto):
    s.pendiente = texto


def marcador(seleccion):
    if not s.docs:
        return "Adjunta un PDF para empezar"
    if not seleccion:
        return "Elige un PDF en la biblioteca"
    if len(seleccion) == 1:
        return f"Pregunta sobre {corto(nombre(seleccion[0]), 18)}"
    return f"Pregunta sobre {len(seleccion)} documentos"


with st.sidebar:
    st.subheader("Biblioteca", anchor=False)
    seleccion = []
    if s.docs:
        seleccion = st.multiselect("Buscar en", list(s.docs), format_func=nombre, key="seleccion",
                                   placeholder="Elige uno o más documentos")
        trozos = [t for d in seleccion for t in s.docs[d]]
        paginas = len({(t["doc_id"], t["pagina"]) for t in trozos})
        st.caption(f"{contar(paginas, 'página')} y {contar(len(trozos), 'fragmento')} en la búsqueda."
                   if seleccion else "Elige al menos un documento para poder preguntar.")
        if ID_EJEMPLO not in s.docs and st.button("Abrir manual de ejemplo", icon=":material/menu_book:"):
            abrir_ejemplo()
    else:
        st.caption("Aún no hay documentos. Adjunta un PDF con el botón + de la caja de preguntas "
                   "o abre el manual de ejemplo.")
    with st.expander("Ajustes de búsqueda"):
        k = st.slider("Pasajes por pregunta", 1, 8, 4, key="k",
                      help="Cuántos fragmentos se recuperan en cada pregunta. Más pasajes aportan "
                           "contexto y, con OpenAI, también aumentan el costo.")
    st.divider()
    st.caption("Búsqueda semántica con OpenAI y Supabase." if cloud
               else "Búsqueda por palabras (TF-IDF) en memoria, sin claves de API.")
    if any(claves) and not cloud:
        st.warning("Configuración parcial. Completa las tres variables para activar OpenAI y Supabase.")
    st.caption(f"Hecho por Andres De La Torre F.  \n[Ver el código en GitHub]({REPOSITORIO})")

preguntas = [t for t in s.mensajes if "pregunta" in t]
if not s.docs:
    st.html('<h1 class="folio-marca">Folio</h1><p class="folio-lema">'
            'Pregunta a tus PDF y comprueba cada respuesta en la página de donde sale.</p>')
    insignia()
    if st.button("Probar con el manual de ejemplo", type="primary", icon=":material/menu_book:"):
        abrir_ejemplo()
    st.caption("También puedes adjuntar tus PDF con el botón + de la caja de preguntas. "
               "Hasta 15 MB y 300 páginas por archivo.")
else:
    with st.container(horizontal=True, vertical_alignment="center"):
        st.html('<h1 class="folio-marca compacta">Folio</h1>', width="content")
        insignia()
        st.space("stretch")
        if preguntas:
            st.button("Nueva conversación", type="tertiary", icon=":material/restart_alt:",
                      on_click=nueva_conversacion)

for turno in s.mensajes:
    mostrar(turno)

if s.docs and not preguntas and not s.pendiente:
    if ID_EJEMPLO in seleccion:
        st.caption("Prueba con una pregunta del manual")
        with st.container(horizontal=True, gap="small", key="sugerencias"):
            for sugerencia in PREGUNTAS_EJEMPLO:
                st.button(sugerencia, on_click=preguntar, args=(sugerencia,))
    elif seleccion and not cloud:
        st.caption("Usa palabras que aparezcan en el documento: el modo demo busca coincidencias exactas.")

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
        responder_nueva(pregunta, seleccion, k)
    else:
        s.mensajes.append(evento("aviso", "Elige al menos un documento en la biblioteca para preguntar." if s.docs
                                 else "Primero añade un documento: adjunta un PDF con el botón + "
                                      "o abre el manual de ejemplo."))
        st.rerun()
