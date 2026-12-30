# Folio

**[Probar Folio con un PDF de ejemplo](https://folio-rag-andres-dlt.streamlit.app/)** · [Ficha en el portafolio](https://andres-dlt.github.io/?lang=es&q=folio-rag) · [English guide](README.en.md)

Haz una pregunta y abre la página citada. Folio divide el texto en fragmentos y conserva la página de origen al ordenarlos por relevancia. Así puedes comprobar la evidencia aunque la respuesta parezca convincente. Usa los ejemplos para empezar sin subir archivos propios.

[Código](#guía-del-código) · [Inicio local](#ejecutar-en-local) · [Pruebas y evaluación](#pruebas-y-evaluación) · [Arquitectura](#arquitectura)

[![CI](https://github.com/Andres-DLT/folio-rag/actions/workflows/ci.yml/badge.svg)](https://github.com/Andres-DLT/folio-rag/actions/workflows/ci.yml)
[![Hit@1 en prueba](https://img.shields.io/badge/dynamic/json?url=https%3A%2F%2Fraw.githubusercontent.com%2FAndres-DLT%2Ffolio-rag%2Fmain%2Fevaluacion%2Fresultados.json&query=%24.insignia.hit1_prueba&label=Hit%401%20en%20prueba&color=2F6B57)](evaluacion/resultados.json)
![Python 3.12](https://img.shields.io/badge/python-3.12-2F6B57)
[![Licencia MIT](https://img.shields.io/badge/licencia-MIT-2F6B57)](LICENSE)

Pregunta a tus PDF y comprueba cada respuesta en la página de donde sale.

![Recorrido por Folio: abre los PDF de ejemplo, responde con la cita y su página, muestra la página original resaltada, se abstiene ante una pregunta sin respuesta y abre la página Calidad](docs/demo.gif)

Folio es una aplicación de RAG (generación aumentada por recuperación) en Python y Streamlit. Funciona en dos modos:

- **Demo**, sin claves ni costo: búsqueda TF-IDF en memoria. La respuesta es la cita textual del mejor pasaje, con su página.
- **Nube**, con OpenAI y Supabase: búsqueda híbrida en pgvector, reordenado con el modelo y una respuesta redactada con citas que la aplicación verifica en el pasaje.

## Guía del código

Para investigar una cita incorrecta, sigue el PDF desde [`folio/ingesta.py`](folio/ingesta.py) hasta [`folio/busqueda.py`](folio/busqueda.py). Contrasta la página citada con el original y añade un caso a [`tests/`](tests/). La aplicación Streamlit arranca en [`app.py`](app.py).

### Comprobación práctica

Si la cita parece incorrecta, comprueba si el número impreso coincide con la posición de la página en el archivo. Repite la consulta en modo local con un PDF de ejemplo. Si la página correcta no aparece entre los pasajes recuperados, revisa la extracción y la búsqueda antes de cambiar el generador.

## Prueba guiada

Pulsa **Abrir los 4 PDF de ejemplo** y pregunta **¿Cada cuánto se voltea el compost?** En el modo local TF-IDF busca **cada 14 días** y selecciona **Ver la página original**. Se resalta el pasaje en la **página 2** de `manual_huerto.pdf`. Comprueba tanto el intervalo como la acción a la que se refiere. [Hit@1](evaluacion/resultados.json) mide si la primera recuperación acierta en el conjunto evaluado. La fidelidad de la respuesta requiere otra comprobación.

## Qué hace

- **Cita con página y sección** en cada respuesta, con las palabras de la pregunta resaltadas.
- **Página original** del PDF, recortada alrededor del pasaje y con la cita subrayada.
- **Se abstiene** cuando no encuentra un pasaje que responda, en lugar de presentar el más parecido como respuesta.
- **Respuesta de una frase** en el modo demo, solo cuando una oración destaca con claridad.
- **Avisos de extracción**: páginas sin texto, texto dudoso o PDF que requieren OCR o contraseña.
- **Exporta la conversación** en Markdown, con las citas y sus páginas.
- **Traza por consulta**: tiempo de cada etapa y, en el modo nube, tokens y costo estimado.
- **Página Calidad** con la evaluación completa, pregunta por pregunta.

En el modo demo, los PDF que subes no se guardan en disco ni en una base de datos: viven solo en la memoria de tu sesión y se descartan al cerrar la página. Solo los cuatro PDF de ejemplo se comparten entre sesiones. En el modo nube, el texto se envía a OpenAI y se guarda en Supabase hasta que lo quitas de la biblioteca.

## Resultados

64 preguntas sobre cuatro PDF de ejemplo, en una división fija: 37 de desarrollo, para ajustar, y 27 de prueba, que no se usan para ajustar nada. Incluye paráfrasis, sinónimos, conjugaciones, errores de dedo, preguntas en inglés y 12 preguntas que los documentos no responden. Resultados en prueba, con k = 5:

| Motor | Hit@1 | Hit@3 | MRR | Errores con confianza | Abstención correcta |
|---|---|---|---|---|---|
| **Fragmentos de palabra** (predeterminado) | **86 %** (19/22) | 95 % | 0,91 | **7 %** (2/27) | 60 % (3/5) |
| Palabras exactas | 77 % (17/22) | 86 % | 0,83 | 7 % (2/27) | 80 % (4/5) |
| Mezcla de ambos | 86 % (19/22) | 95 % | 0,91 | 11 % (3/27) | 60 % (3/5) |

Hit@1 es la proporción de preguntas con respuesta cuya página correcta sale primero; su intervalo de confianza de Wilson al 95 % va de 67 % a 95 %. Un error con confianza es una cita equivocada presentada como respuesta: es el peor resultado posible. La integración continua falla si Hit@1 en prueba baja de 70 %, si los errores con confianza superan 15 % o si `evaluacion/resultados.json` deja de coincidir con el código.

## Arquitectura

```mermaid
flowchart TB
    pdf[/PDF/] --> ingesta["Ingesta por página<br/>sin encabezados ni pies<br/>repetidos, con secciones"]
    ingesta --> tfidf
    ingesta --> emb
    subgraph demo["Modo demo, sin claves"]
        direction TB
        tfidf["TF-IDF de n-gramas<br/>de caracteres"] --> reglas["Confianza: umbral y<br/>margen contra<br/>otra página"]
    end
    subgraph nube["Modo nube, OpenAI + Supabase"]
        direction TB
        emb["Embeddings con<br/>documento y sección<br/>como contexto"] --> sb[("Supabase: pgvector<br/>y texto completo<br/>en español")]
        sb --> busqueda["Búsqueda híbrida con RRF<br/>y reordenado con el modelo"]
        busqueda --> resp["Respuesta con citas<br/>exactas, verificadas<br/>en el pasaje"]
    end
    reglas --> ui["Interfaz Streamlit: cita,<br/>página original, pasajes,<br/>traza y exportación"]
    resp --> ui
```

| Módulo | Responsabilidad |
|---|---|
| `folio/ingesta.py` | Lee el PDF con pypdf, quita encabezados y pies repetidos, detecta secciones y fragmenta sin cruzar páginas (1.000 caracteres, solape de 160). |
| `folio/busqueda.py` | Índice TF-IDF local con tres motores y reglas de confianza. |
| `folio/nube.py` | Embeddings, búsqueda híbrida, reordenado, respuesta estructurada y verificación de citas. |
| `folio/pagina.py` | Renderiza la página con pdfplumber y pypdfium2 y resalta el pasaje. |
| `folio/aislado.py` | Lee y dibuja cada PDF subido en un proceso aparte, con tiempo y memoria limitados. |
| `folio/evaluacion.py`, `folio/juez.py` | Evaluación local reproducible y juez LLM del modo nube. |
| `paginas/` | Las páginas **Preguntar** y **Calidad**. |

## Decisiones y lo que aprendí

- **N-gramas de caracteres en lugar de palabras.** Con palabras exactas, «voltear la composta» no encuentra «el compost se voltea». En las 17 preguntas del manual, Hit@1 subió de 53 % (9) a 88 % (15); en la división de prueba, de 77 % a 86 %.
- **Umbrales que no se transfieren.** Los primeros umbrales se ajustaron con el manual de tres páginas. Al pasar a cuatro documentos callaban 9 respuestas correctas. Desde entonces la división de desarrollo incluye preguntas de los cuatro PDF, los umbrales se ajustan solo ahí y una prueba de CI comprueba que el código use exactamente los que produce el ajuste.
- **Confianza por margen contra otra página.** Dos fragmentos casi iguales de la misma página no son ambigüedad; dos páginas distintas con puntajes parecidos sí. La respuesta se marca como dudosa en ese caso.
- **Una frase solo cuando destaca.** La primera versión de la respuesta de una frase eligió una oración equivocada en 18 % de los casos. Ahora aparece solo si la mejor oración supera a la segunda por un margen relativo, calibrado para 95 % de precisión en desarrollo. En prueba se mostró 7 veces, las 7 correctas, en 47 % de los casos posibles.
- **Búsqueda híbrida en el modo nube.** Los embeddings suelen fallar con números, nombres y términos exactos; la búsqueda de texto completo en español los encuentra. Ambas listas se combinan con fusión de rangos recíprocos (RRF) dentro de Postgres.
- **Citas que se verifican.** El modelo debe copiar la frase exacta que sostiene la respuesta. La aplicación la busca en el pasaje sin distinguir acentos ni puntuación y marca la que no aparece.
- **Pasajes como datos.** Los pasajes viajan como JSON y las instrucciones del sistema piden ignorar cualquier orden dentro de ellos. Un PDF de prueba contiene una instrucción maliciosa, un `<script>` y signos de pesos: la interfaz los muestra como texto, sin ejecutar ni interpretar nada.
- **Licencias compatibles.** La página original se dibuja con pdfplumber y pypdfium2 en lugar de PyMuPDF, cuya licencia AGPL no es compatible con publicar el proyecto bajo MIT.
- **Lectura aislada.** Todas las sesiones de Streamlit comparten un proceso, así que un PDF que colgara al lector frenaría la app para todos. Cada PDF subido se lee en un proceso aparte, con 30 segundos y 512 MiB de memoria adicional como máximo. Un PDF de 300 páginas se lee en 1,4 s con unos 55 MiB, y cada sesión admite hasta 10 PDF o 60 MB.
- **Accesibilidad medida.** Los textos secundarios de Streamlit usan 60 % de opacidad y no alcanzaban el contraste AA. Hoy los estados principales de la interfaz pasan axe-core con WCAG 2.2 AA, en escritorio y en móvil, dentro de CI.

## Ejecutar en local

Con Python 3.12:

```bash
python -m venv .venv
source .venv/bin/activate        # Windows PowerShell: .venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
streamlit run app.py
```

Pulsa **Abrir los 4 PDF de ejemplo** y elige una de las preguntas sugeridas. Para usar tus documentos, adjúntalos con el botón **+** de la caja de preguntas (hasta 15 MB y 300 páginas por archivo, y 10 PDF o 60 MB por sesión).

## Modo nube con OpenAI y Supabase

1. Crea un proyecto de Supabase y ejecuta `supabase.sql` en el SQL Editor. El script es idempotente: vuelve a ejecutarlo para actualizar un esquema anterior.
2. Copia `.env.example` a `.env` y define `OPENAI_API_KEY`, `SUPABASE_URL` y `SUPABASE_SERVICE_ROLE_KEY` (la clave secreta de servidor). En Streamlit Community Cloud, ponlas como claves de primer nivel en **Secrets**.
3. Reinicia la aplicación. La cabecera mostrará **OpenAI + Supabase**.

Las claves solo se usan en el servidor. Las funciones de la base fijan `search_path` vacío y solo `service_role` puede llamarlas.

| Variable | Predeterminado | Para qué sirve |
|---|---|---|
| `FOLIO_MODELO_CHAT` | `gpt-6-luna` | Modelo que reformula, reordena y responde. |
| `FOLIO_MODELO_EMBEDDINGS` | `text-embedding-3-small` | Debe producir vectores de 1.536 dimensiones. |
| `FOLIO_ESFUERZO` | vacío | `reasoning_effort` que se envía al modelo, si lo admite. |
| `FOLIO_TEMPERATURA` | vacío | Temperatura; vacía, no se envía. |
| `FOLIO_REORDENAR` | `1` | `0` desactiva el reordenado con el modelo. |
| `FOLIO_CANDIDATOS` | `20` | Candidatos de la búsqueda híbrida antes de reordenar. |
| `FOLIO_PRECIO_ENTRADA`, `FOLIO_PRECIO_SALIDA` | `0.10`, `0.50` | USD por millón de tokens, para estimar el costo de cada consulta. |
| `FOLIO_MODELO_JUEZ` | el modelo de chat | Modelo que califica las respuestas en la evaluación del modo nube. |

El modelo es configurable porque OpenAI retira `gpt-4o-mini`, el modelo de la primera versión, el 14 de enero de 2027. Si cambias de modelo de embeddings, borra el índice con `select public.folio_purgar(0);` para que los documentos se vuelvan a indexar.

Para borrar automáticamente lo que lleve más de 30 días, activa la extensión pg_cron y programa:

```sql
select cron.schedule('folio-purgar', '0 4 * * *', $$select public.folio_purgar(30)$$);
```

## Pruebas y evaluación

```bash
python -m pip install -r requirements-dev.txt
ruff check . && mypy && pytest           # lint, tipos y 84 pruebas, incluida la interfaz con AppTest
python -m folio.evaluacion               # tabla de resultados por motor y división
python -m folio.evaluacion --verificar   # lo que corre CI
```

Las pruebas de navegador y del esquema SQL usan Node 22:

```bash
python -m playwright install chromium
(cd tests && npm ci && npm run test:sql)  # el esquema de Supabase contra PGlite con pgvector
pytest -m e2e                             # Chromium en escritorio y móvil, con auditoría axe-core
```

Si cambias el motor o las preguntas, `python -m folio.evaluacion --ajustar` muestra los umbrales que produce el conjunto de desarrollo y `--guardar` actualiza `evaluacion/resultados.json`. La insignia de Hit@1 lee ese archivo.

El flujo de GitHub Actions **CI** corre en cada push a `main` y en cada pull request: lint, tipos, pruebas, evaluación, esquema SQL y navegador. El flujo **Juez LLM** se lanza a mano con los secretos del modo nube: responde las 64 preguntas y 3 casos de inyección de instrucciones, y un modelo juez califica exactitud y fidelidad. Para medir al juez, etiqueta `evaluacion/etiquetas_humanas.csv` y ejecuta `python -m folio.juez --acuerdo`, que calcula el acuerdo y la kappa de Cohen.

Los PDF de ejemplo son ficticios y se generan con `python ejemplos/generar_ejemplos.py`.

## Licencia

MIT © Andres De La Torre F. La fuente Literata se distribuye bajo la SIL Open Font License (`static/OFL-Literata.txt`).
