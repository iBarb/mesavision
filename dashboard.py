"""Panel web de MesaVision para el personal del restaurante.

Uso (en otra terminal, mientras corre main.py):
    streamlit run dashboard.py
"""
import json
import os

import pandas as pd
import plotly.express as px
import streamlit as st

CARPETA = "data"
RUTA_ESTADO = os.path.join(CARPETA, "estado.json")
RUTA_EVENTOS = os.path.join(CARPETA, "eventos.csv")
ICONOS = {"LIBRE": "✅", "ESPERANDO": "⏳", "ATENDIDA": "🍽️", "LLAMANDO": "✋",
          "SIN_ATENCION": "⏰", "POR_LIMPIAR": "🧽"}
METRICAS = {
    "tiempo_primera_atencion": "Espera hasta la primera atención",
    "tiempo_respuesta_llamado": "Respuesta cuando levantan la mano",
    "tiempo_ocupacion": "Tiempo de ocupación de la mesa",
    "tiempo_limpieza": "Tiempo hasta limpiar la mesa",
}

st.set_page_config(page_title="MesaVision", page_icon="🍽️", layout="wide")
st.title("🍽️ MesaVision · Estado del salón")


def mmss(s):
    if s is None:
        return "-"
    s = int(s)
    return f"{s // 60:02d}:{s % 60:02d}"


def leer_estado():
    try:
        with open(RUTA_ESTADO, encoding="utf-8") as f:
            return json.load(f)
    except (FileNotFoundError, json.JSONDecodeError, PermissionError):
        return None


@st.fragment(run_every=1)
def salon():
    estado = leer_estado()
    if not estado:
        st.info("Esperando datos… Ejecuta `python main.py` en otra terminal.")
        return
    mesas = estado["mesas"]
    alertas = [m for m in mesas if m["estado"] in ("LLAMANDO", "SIN_ATENCION", "POR_LIMPIAR")
               or (m["estado"] == "ESPERANDO" and m["color"] == "#e62828")]
    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Mesas ocupadas", sum(m["estado"] not in ("LIBRE", "POR_LIMPIAR") for m in mesas))
    c2.metric("Mesas libres", sum(m["estado"] == "LIBRE" for m in mesas))
    c3.metric("Alertas activas", len(alertas))
    c4.metric("FPS del detector", estado["fps"])

    for m in alertas:
        st.error(f"{ICONOS[m['estado']]} **{m['nombre']}** — {m['estado_texto']} ({mmss(m['segundos_estado'])})")

    columnas = st.columns(min(4, max(1, len(mesas))))
    for i, m in enumerate(mesas):
        with columnas[i % len(columnas)]:
            st.markdown(
                f"""<div style="background:{m['color']};border-radius:14px;padding:16px;margin-bottom:12px;
                color:white;text-shadow:0 1px 2px rgba(0,0,0,.6)">
                <div style="font-size:22px;font-weight:700">{ICONOS[m['estado']]} {m['nombre']}</div>
                <div style="font-size:18px">{m['estado_texto']} · {mmss(m['segundos_estado'])}</div>
                <div style="font-size:14px;opacity:.95">👥 {m['clientes']} clientes · 🍴 {m['objetos']} objetos</div>
                <div style="font-size:14px;opacity:.95">En la mesa: {mmss(m['segundos_desde_llegada'])}</div>
                </div>""", unsafe_allow_html=True)
    st.caption(f"Actualizado: {estado['actualizado']}" + (" · MODO DEMO" if estado.get("modo_demo") else ""))


@st.fragment(run_every=5)
def indicadores():
    st.subheader("📊 Indicadores de servicio")
    if not os.path.exists(RUTA_EVENTOS):
        st.info("Todavía no hay eventos registrados.")
        return
    df = pd.read_csv(RUTA_EVENTOS)
    met = df[df["evento"] == "metrica"].copy()
    if met.empty:
        st.info("Todavía no hay métricas (se generan cuando las mesas cambian de estado).")
    else:
        cols = st.columns(len(METRICAS))
        for c, (clave, texto) in zip(cols, METRICAS.items()):
            v = met.loc[met["detalle"] == clave, "valor_s"]
            c.metric(texto, mmss(v.mean()) if len(v) else "-", f"{len(v)} casos", delta_color="off")
        met["Indicador"] = met["detalle"].map(METRICAS)
        met["Mesa"] = "Mesa " + met["mesa"].astype(str)
        fig = px.bar(met.groupby(["Mesa", "Indicador"], as_index=False)["valor_s"].mean(),
                     x="Mesa", y="valor_s", color="Indicador", barmode="group",
                     labels={"valor_s": "Segundos (promedio)"})
        st.plotly_chart(fig, use_container_width=True)
    st.markdown("**Últimos eventos**")
    st.dataframe(df.tail(15).iloc[::-1], use_container_width=True, hide_index=True)


salon()
st.divider()
indicadores()
