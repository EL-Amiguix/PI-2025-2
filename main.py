import subprocess
import time
import os
import sys

# === Detección del entorno de ejecución (exe o script) ===
if getattr(sys, 'frozen', False):
    BASE_DIR = os.path.dirname(sys.executable)
else:
    BASE_DIR = os.path.dirname(os.path.abspath(__file__))

# === Rutas absolutas ===
SIM_DIR = os.path.join(BASE_DIR, "simulador")
alert_consumer = os.path.join(SIM_DIR, "alert_consumer.py")
sensor = os.path.join(SIM_DIR, "sim_sensor_real.py")
dashboard = os.path.join(SIM_DIR, "dashboard.py")

print("🚀 Iniciando Ridemetrics desde:", BASE_DIR)

# 1️⃣ Iniciar consumidor de alertas
print("🛰️ Iniciando alert_consumer (MQTT)...")
consumer_proc = subprocess.Popen(["python", alert_consumer])
time.sleep(3)  # tiempo para iniciar MQTT listener

# 2️⃣ Iniciar simulador
print("⚙️ Iniciando simulador de sensores...")
sim_proc = subprocess.Popen(["python", sensor])
time.sleep(3)

# 3️⃣ Iniciar dashboard (Streamlit)
print("📊 Iniciando dashboard...")
dash_proc = subprocess.Popen(["streamlit", "run", dashboard])

print("\n✅ Sistema Ridemetrics iniciado correctamente.")
print("👉 Abra el navegador en: http://localhost:8501")
print("🛑 Para detener el sistema, cierre esta ventana o presione Ctrl + C.")
