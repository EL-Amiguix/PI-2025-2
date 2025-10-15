import streamlit as st
import sqlite3
import pandas as pd
import time
from pathlib import Path
import datetime
import logging
import paho.mqtt.publish as publish
import streamlit.components.v1 as components

# ======================================================
# CONFIGURACIÓN INICIAL
# ======================================================

st.set_page_config(page_title="Ridemetrics Dashboard", layout="wide")

st.title("🚴‍♂️ Dashboard de Ciclismo — Ridemetrics")

# Mantener posición del scroll entre recargas
scroll_script = """
<script>
window.addEventListener('beforeunload', function() {
    sessionStorage.setItem('scrollPosition', window.scrollY);
});
window.addEventListener('load', function() {
    const scrollY = sessionStorage.getItem('scrollPosition');
    if (scrollY !== null) {
        window.scrollTo(0, parseFloat(scrollY));
    }
});
</script>
"""
components.html(scroll_script, height=0)

# ======================================================
# CONEXIÓN BASE DE DATOS
# ======================================================
# 🔧 Ruta fija hacia la base de datos real del simulador
from pathlib import Path
import sqlite3

# Ruta absoluta a la base de datos dentro de /simulador
BASE_DIR = Path(__file__).resolve().parent
db_path = BASE_DIR / "ciclismo.db"
print(f"📂 Usando base de datos: {db_path}")

conn = sqlite3.connect(db_path)

# Configuración de logs
home_log_dir = Path.home() / '.ridemetrics'
home_log_dir.mkdir(parents=True, exist_ok=True)
log_path = home_log_dir / 'dashboard.log'
logging.basicConfig(filename=str(log_path), level=logging.INFO,
                    format='%(asctime)s %(levelname)s %(message)s')
logger = logging.getLogger('dashboard')
logger.info(f'Streamlit app start - DB: {db_path}')

# ======================================================
# FUNCIONES DE CONSULTA
# ======================================================
def obtener_ultimos_datos(n=10):
    query = f"SELECT * FROM datos_ciclista ORDER BY id DESC LIMIT {n}"
    with sqlite3.connect(str(db_path)) as c:
        return pd.read_sql_query(query, c)

def obtener_alertas(n=50):
    query = f"SELECT * FROM alertas ORDER BY id DESC LIMIT {n}"
    try:
        with sqlite3.connect(str(db_path)) as c:
            return pd.read_sql_query(query, c)
    except Exception:
        return pd.DataFrame(columns=['id','timestamp','pred_lactate','risk','meta'])

def obtener_historico():
    query = "SELECT * FROM datos_ciclista ORDER BY id ASC"
    with sqlite3.connect(str(db_path)) as c:
        return pd.read_sql_query(query, c)

# ======================================================
# PANEL LATERAL: CONTROLES Y NAVEGACIÓN
# ======================================================

st.sidebar.header("⚙️ Panel de Control")

vista = st.sidebar.radio("📊 Seleccione la vista:", ["Tiempo Real", "Histórico"])

BROKER = "localhost"

# --- Control dinámico de los elementos del sidebar ---
if vista == "Tiempo Real":
    st.sidebar.subheader("🎮 Controles de Simulación")
    col1, col2 = st.sidebar.columns(2)

    with col1:
        if st.button("🏃 Lento"):
            publish.single("control/simulador", '{"modo": "lento"}', hostname=BROKER)
            st.sidebar.success("Modo lento activado")
        if st.button("⚙️ Medio"):
            publish.single("control/simulador", '{"modo": "medio"}', hostname=BROKER)
            st.sidebar.success("Modo medio activado")

    with col2:
        if st.button("🚴‍♂️ Rápido"):
            publish.single("control/simulador", '{"modo": "rapido"}', hostname=BROKER)
            st.sidebar.success("Modo rápido activado")
        if st.button("⛔ Detener"):
            publish.single("control/simulador", '{"modo": "detener"}', hostname=BROKER)
            st.sidebar.warning("Simulación detenida")

elif vista == "Histórico":
    st.sidebar.subheader("📅 Filtro de Fechas (Histórico)")

# ======================================================
# VISTA DE TIEMPO REAL
# ======================================================
if vista == "Tiempo Real":
    st.subheader("📈 Datos en tiempo real del ciclista")

    refresh_interval = 2  # segundos
    tabla = st.empty()
    grafica = st.empty()
    alerta_box = st.empty()

    if 'last_alert_id' not in st.session_state:
        st.session_state['last_alert_id'] = 0
        st.session_state['alert_timestamp'] = 0

    placeholder = st.empty()

    while True:
        with placeholder.container():
            try:
                df = obtener_ultimos_datos()
                if not df.empty:
                    for col in ['velocidad','cadencia','potencia','frecuencia_cardiaca']:
                        if col in df.columns:
                            df[col] = pd.to_numeric(df[col], errors='coerce')

                    cols = [c for c in ['velocidad','cadencia','potencia','frecuencia_cardiaca','estado','clima'] if c in df.columns]
                    tabla.dataframe(df[cols])
                    grafica.line_chart(df[[c for c in ['velocidad','cadencia','potencia'] if c in df.columns]])
                else:
                    st.info("Esperando datos del simulador...")

                # === Alertas ===
                df_alertas = obtener_alertas(10)
                if not df_alertas.empty:
                    latest = df_alertas.iloc[0]
                    if int(latest['id']) > st.session_state['last_alert_id']:
                        st.session_state['last_alert_id'] = int(latest['id'])
                        st.session_state['alert_timestamp'] = time.time()

                        risk = latest['risk'].lower()
                        color = {'bajo':'#66cc66','medio':'#ffb84d','alto':'#ff4d4d'}.get(risk, '#ff4d4d')

                        with alerta_box.container():
                            st.markdown(
                                f"""
                                <div style='padding:15px; background-color:{color}; color:white; border-radius:10px;'>
                                    <b>🚨 ALERTA:</b> {latest['risk'].upper()} — lactato estimado: {float(latest['pred_lactate']):.2f}<br>
                                    <small>Timestamp: {pd.to_datetime(float(latest['timestamp']), unit='s')}</small>
                                </div>
                                """,
                                unsafe_allow_html=True
                            )
                    elif time.time() - st.session_state['alert_timestamp'] > 5:
                        alerta_box.empty()

            except Exception as e:
                st.error(f"Error al leer datos: {e}")

        time.sleep(refresh_interval)

# ======================================================
# VISTA HISTÓRICA
# ======================================================
else:
    st.subheader("📚 Datos históricos")

    df = obtener_historico()
    if df.empty:
        st.warning("No hay registros históricos todavía.")
    else:
        df['fecha'] = pd.to_datetime(df['timestamp'], unit='s')

        fecha_inicio = st.sidebar.date_input("📅 Fecha inicio", df['fecha'].min().date())
        fecha_fin = st.sidebar.date_input("📅 Fecha fin", df['fecha'].max().date())

        fecha_inicio = pd.to_datetime(fecha_inicio)
        fecha_fin = pd.to_datetime(fecha_fin) + pd.Timedelta(days=1) - pd.Timedelta(seconds=1)

        df_filtrado = df[(df['fecha'] >= fecha_inicio) & (df['fecha'] <= fecha_fin)]

        st.write(f"Mostrando registros desde **{fecha_inicio}** hasta **{fecha_fin}**")
        st.dataframe(df_filtrado[['id','velocidad','cadencia','potencia','frecuencia_cardiaca','estado','clima','fecha']])
        st.line_chart(df_filtrado[['velocidad','cadencia','potencia']])

        st.subheader("Alertas históricas")
        df_alerts = obtener_alertas(500)
        if not df_alerts.empty:
            df_alerts['fecha'] = pd.to_datetime(df_alerts['timestamp'], unit='s')
            st.dataframe(df_alerts[['id','pred_lactate','risk','fecha']])
        else:
            st.info("No hay alertas registradas aún.")
