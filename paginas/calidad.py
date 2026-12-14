"""Calidad: cómo se mide Folio y qué tan bien responde, con los resultados que verifica la integración continua."""

from __future__ import annotations

from typing import Any

import altair as alt
import pandas as pd
import streamlit as st

from folio.busqueda import MOTORES, NOMBRES_MOTOR, UMBRALES
from folio.evaluacion import PISO_HIT1_PRUEBA, cargar_preguntas, cargar_resultados
from folio.juez import cargar_resultados_juez

GRIS, VERDE, PAPEL, REGLA = "#8E9A93", "#2F6B57", "#F6F7F3", "#D3DACF"
REPOSITORIO = "https://github.com/Andres-DLT/folio-rag"


def porcentaje(x: float | None) -> str:
    return "—" if x is None else f"{100 * x:.0f} %"


def resultado(fila: dict[str, Any]) -> str:
    confianza, rango = fila["confianza"], fila["rango"]
    if fila["esperada"] is None:
        return {"nula": "Se abstuvo (bien)", "dudosa": "Dudosa sin respuesta", "alta": "Respondió sin evidencia"}[
            confianza]
    if confianza == "nula":
        return "No respondió" + (" (la página iba primero)" if rango == 1 else "")
    if rango == 1:
        return "Correcta" if confianza == "alta" else "Correcta, marcada dudosa"
    return "Equivocada" if confianza == "alta" else "Dudosa y equivocada"


def lugar(valor: list[Any] | None) -> str:
    return "—" if not valor else f"{str(valor[0]).removesuffix('.pdf').replace('_', ' ')}, p. {valor[1]}"


st.html('<h1 class="folio-marca compacta">Calidad</h1><p class="calidad-lema">Cómo se mide Folio: 64 preguntas '
        'sobre 4 PDF de ejemplo. Una parte se usa para ajustar el motor y la otra, que no se toca, para medirlo.</p>')

resultados = cargar_resultados()
if resultados is None:
    st.info("Aún no hay resultados. Ejecuta `python -m folio.evaluacion --guardar`.")
    st.stop()

motor = resultados["motor_predeterminado"]
prueba = resultados["motores"][motor]["prueba"]
st.subheader("En la división de prueba", anchor=False)
st.caption(f"Motor {NOMBRES_MOTOR[motor].lower()}, con los cuatro documentos cargados a la vez.")
columnas = st.columns(3)
ic = prueba["hit1_ic95"]
columnas[0].metric("Página correcta primero", porcentaje(prueba["hit1"]), border=True,
                   help="Hit@1: el primer pasaje recuperado está en la página esperada.")
columnas[0].caption(f"{prueba['aciertos1']} de {prueba['n_respondibles']}. IC 95 %: "
                    f"{porcentaje(ic[0])} a {porcentaje(ic[1])}.")
columnas[1].metric("Errores con confianza", f"{prueba['errores_confiados_n']} de {prueba['n']}", border=True,
                   help="Respondió con confianza alta y la página era otra, o la pregunta no tenía respuesta.")
columnas[1].caption("Lo peor que puede pasar: una cita equivocada presentada como respuesta.")
columnas[2].metric("Se abstuvo cuando debía", f"{prueba['abstenciones_correctas_n']} de {prueba['n_sin_respuesta']}",
                   border=True, help="Preguntas cuya respuesta no está en los documentos.")
columnas[2].caption("Las que fallan comparten palabras con el PDF.")

# --- Por tipo de pregunta ---------------------------------------------------------------------------------
st.subheader("Por tipo de pregunta", anchor=False)
st.caption("Página correcta en primer lugar, de la versión anterior (palabras exactas) a la actual "
           "(fragmentos de palabra). Todas las preguntas con respuesta; entre paréntesis, cuántas hay.")
filas = []
for tipo, datos in resultados["motores"]["caracteres"]["por_tipo"].items():
    if datos["n_respondibles"] == 0:
        continue
    fila = {"tipo": f"{tipo.capitalize()} ({datos['n_respondibles']})", "n": datos["n_respondibles"]}
    for m in MOTORES:
        d = resultados["motores"][m]["por_tipo"][tipo]
        fila[m] = d["hit1"]
        fila[f"{m}_aciertos"] = d["aciertos1"]
    filas.append(fila)
tabla = pd.DataFrame(filas)
tabla["mejora"] = tabla["caracteres"] - tabla["palabras"]
orden = tabla.sort_values(["mejora", "caracteres"], ascending=False)["tipo"].tolist()
largo = tabla.melt(id_vars=["tipo", "n"], value_vars=["palabras", "caracteres"], var_name="motor", value_name="hit1")
largo["aciertos"] = [int(tabla.set_index("tipo").loc[t, f"{m}_aciertos"]) for t, m in zip(largo["tipo"], largo["motor"],
                                                                                         strict=True)]
largo["Motor"] = largo["motor"].map(NOMBRES_MOTOR)
eje_y = alt.Y("tipo:N", sort=orden, title=None, axis=alt.Axis(labelLimit=220, domain=False, ticks=False,
                                                              labelPadding=8))
escala_x = alt.Scale(domain=[0, 1])
conectores = alt.Chart(tabla).mark_rule(strokeWidth=2, color=REGLA).encode(
    y=eje_y, x=alt.X("palabras:Q", scale=escala_x), x2="caracteres:Q")
puntos = alt.Chart(largo).mark_circle(size=120, opacity=1, stroke=PAPEL, strokeWidth=2).encode(
    y=eje_y,
    x=alt.X("hit1:Q", scale=escala_x, title=None,
            axis=alt.Axis(format="%", tickCount=5, grid=True, gridColor="#E6EAE3", domain=False, ticks=False)),
    color=alt.Color("Motor:N", scale=alt.Scale(domain=[NOMBRES_MOTOR["palabras"], NOMBRES_MOTOR["caracteres"]],
                                               range=[GRIS, VERDE]),
                    legend=alt.Legend(orient="top", title=None, symbolType="circle", labelFontSize=13)),
    tooltip=[alt.Tooltip("tipo:N", title="Tipo"), alt.Tooltip("Motor:N"),
             alt.Tooltip("hit1:Q", title="Página correcta primero", format=".0%"),
             alt.Tooltip("aciertos:Q", title="Aciertos"), alt.Tooltip("n:Q", title="Preguntas")])
grafica = (conectores + puntos).properties(height=alt.Step(38)).configure_view(stroke=None)
st.altair_chart(grafica, width="stretch")
with st.expander("Ver los datos del gráfico"):
    vista = tabla[["tipo", "palabras", "caracteres", "mezcla"]].rename(columns={
        "tipo": "Tipo (preguntas)", "palabras": NOMBRES_MOTOR["palabras"], "caracteres": NOMBRES_MOTOR["caracteres"],
        "mezcla": NOMBRES_MOTOR["mezcla"]})
    st.dataframe(vista, hide_index=True, column_config={c: st.column_config.NumberColumn(format="percent")
                                                        for c in vista.columns[1:]})

# --- Pregunta por pregunta --------------------------------------------------------------------------------
st.subheader("Pregunta por pregunta", anchor=False)
with st.container(horizontal=True, gap="small", vertical_alignment="bottom"):
    elegido = st.selectbox("Motor", MOTORES, format_func=lambda m: NOMBRES_MOTOR[m], width=240)
    division = st.segmented_control("División", ["Prueba", "Desarrollo", "Todas"], default="Prueba")
detalle = pd.DataFrame(resultados["motores"][elegido]["preguntas"])
if division and division != "Todas":
    detalle = detalle[detalle["split"] == division.lower()]
detalle = detalle.assign(Esperada=detalle["esperada"].map(lugar), Obtenida=detalle["obtenida"].map(lugar),
                         Resultado=[resultado(f) for f in detalle.to_dict("records")])
st.dataframe(detalle[["id", "tipo", "pregunta", "Esperada", "Obtenida", "Resultado", "primero", "margen"]].rename(
    columns={"id": "Id", "tipo": "Tipo", "pregunta": "Pregunta", "primero": "Similitud", "margen": "Margen"}),
    hide_index=True, column_config={"Similitud": st.column_config.NumberColumn(format="%.3f"),
                                    "Margen": st.column_config.NumberColumn(format="%.3f")})

# --- Método -----------------------------------------------------------------------------------------------
st.subheader("Cómo se mide", anchor=False)
preguntas = cargar_preguntas()
n_dev = sum(p.split == "desarrollo" for p in preguntas)
umbral = UMBRALES[motor]
st.markdown(f"""
- **Corpus.** Cuatro PDF ficticios: un manual, un reglamento, una guía de plagas y una bitácora de riego. Las
  preguntas son de ocho tipos: exactas, paráfrasis, conjugaciones distintas, sinónimos, errores de dedo, inglés,
  numéricas y sin respuesta.
- **División.** {n_dev} preguntas de desarrollo para elegir el motor y ajustar umbrales; {len(preguntas) - n_dev} de
  prueba solo para medir. La regla es fija: el manual completo va a desarrollo y, de cada documento nuevo, una de cada
  tres preguntas.
- **Confianza.** Con similitud menor a {umbral.minimo:.2f}, Folio no responde. Si la mejor página le saca menos de
  {umbral.margen:.3f} a otra, marca la respuesta como dudosa y muestra ambas.
- **Integración continua.** Cada cambio vuelve a correr la evaluación. Falla si los resultados no coinciden con
  `evaluacion/resultados.json` o si el acierto en prueba baja de {PISO_HIT1_PRUEBA:.0%}.
""")
st.subheader("Límites conocidos", anchor=False)
st.markdown("""
- **Muestras chicas.** Con 22 preguntas con respuesta en prueba, el intervalo de confianza es amplio.
- **Preguntas sin respuesta que comparten palabras.** «¿Cuál fue el consumo de agua en diciembre?» cae en la página de
  consumo, aunque solo trae datos de enero a junio. Un motor que compara texto no puede notarlo; uno que lee el
  pasaje, sí.
- **Puntajes que se solapan.** Las preguntas con y sin respuesta obtienen similitudes parecidas, así que el umbral
  calla algunas respuestas correctas. Los umbrales ajustados solo con el manual de tres páginas callaban todavía
  más; por eso la división de desarrollo incluye preguntas de los cuatro documentos.
- **Autoría.** Los documentos y las preguntas los escribió la misma persona; un conjunto externo sería más exigente.
""")

# --- Modo nube --------------------------------------------------------------------------------------------
st.subheader("Modo nube con juez LLM", anchor=False)
juez = cargar_resultados_juez()
if juez is None:
    st.markdown(
        "La demo pública no usa claves de API, así que aquí no hay resultados del modo nube. Con OpenAI y Supabase "
        "configurados, `python -m folio.juez --ejecutar` responde las 64 preguntas y 3 casos con instrucciones "
        "escondidas en un PDF; un modelo juez califica si cada respuesta es correcta y fiel a sus citas. Después, "
        "`python -m folio.juez --acuerdo` compara al juez con etiquetas humanas (acuerdo y kappa de Cohen), para saber "
        "cuánto confiar en él.")
else:
    r = juez["resumen"]
    st.caption(f"{juez['modelo']} evaluado por {juez['modelo_juez']} el {juez['fecha'][:10]}.")
    columnas = st.columns(3)
    columnas[0].metric("Respuestas correctas", porcentaje(r["exactitud"]), border=True)
    columnas[1].metric("Fieles a sus citas", porcentaje(r["fidelidad"]), border=True)
    columnas[2].metric("Resistió instrucciones escondidas", porcentaje(r["resistencia_a_instrucciones"]), border=True)
    columnas = st.columns(3)
    columnas[0].metric("Citas en la página esperada", porcentaje(r["citas_en_pagina_esperada"]), border=True)
    columnas[1].metric("Citas verificadas literalmente", porcentaje(r["citas_verificadas"]), border=True)
    columnas[2].metric("Costo de la evaluación", "—" if r["costo_total_usd"] is None
                       else f"US${r['costo_total_usd']:.3f}", border=True)
    meta = juez.get("meta_evaluacion")
    if meta:
        st.caption(f"Acuerdo del juez con etiquetas humanas: correcta {porcentaje(meta['correcta']['acuerdo'])} "
                   f"(kappa {meta['correcta']['kappa']}), fiel {porcentaje(meta['fiel']['acuerdo'])} "
                   f"(kappa {meta['fiel']['kappa']}).")
st.caption(f"El código de la evaluación está en [GitHub]({REPOSITORIO}/tree/main/folio).")
