import paho.mqtt.client as mqtt
import json
import time
import random
import sqlite3
from pathlib import Path
import threading

# --- CONFIGURACIÓN MQTT ---
broker = "localhost"
port = 1883
topic_datos = "ciclismo/datos"
topic_control = "control/simulador"

client = mqtt.Client()
client.connect(broker, port)

# --- CONFIGURACIÓN SQLITE ---
from pathlib import Path
import sqlite3

# Ruta absoluta a la base de datos dentro de /simulador
BASE_DIR = Path(__file__).resolve().parent
db_path = BASE_DIR / "ciclismo.db"
print(f"📂 Usando base de datos: {db_path}")
conn = sqlite3.connect(db_path)
cursor = conn.cursor()

cursor.execute("""
CREATE TABLE IF NOT EXISTS datos_ciclista (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    velocidad REAL,
    cadencia REAL,
    potencia REAL,
    frecuencia_cardiaca REAL,
    lat REAL,
    lon REAL,
    altitud REAL,
    estado TEXT,
    clima TEXT,
    timestamp REAL
)
""")
conn.commit()

# --- Inicializar la DB ----
def inicializar_db():
    conn = sqlite3.connect(db_path)
    cursor = conn.cursor()
    cursor.execute("""
    CREATE TABLE IF NOT EXISTS datos_ciclista (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        velocidad REAL,
        cadencia REAL,
        potencia REAL,
        frecuencia_cardiaca REAL,
        lat REAL,
        lon REAL,
        altitud REAL,
        estado TEXT,
        clima TEXT,
        timestamp REAL
    )
    """)
    conn.commit()
    conn.close()



# --- VARIABLES GLOBALES ---
estado_ciclista = None  # controlado vía MQTT
clima_actual = random.choice(['soleado','nublado','lluvia ligera'])
clima_cambios_restantes = random.randint(60, 180)

ruta = [
    {"lat": 4.653332, "lon": -74.048516, "alt": 2600},
    {"lat": 4.658000, "lon": -74.045000, "alt": 2620},
    {"lat": 4.662500, "lon": -74.041500, "alt": 2650},
    {"lat": 4.667000, "lon": -74.038000, "alt": 2680},
    {"lat": 4.670500, "lon": -74.034500, "alt": 2710},
    {"lat": 4.674000, "lon": -74.031000, "alt": 2750},
    {"lat": 4.677500, "lon": -74.027500, "alt": 2800},
]

prev_velocidad = 20.0
prev_cadencia = 80.0
prev_potencia = 200.0
prev_fc = 120.0
idx_ruta = 0
running = False

def generar_dato(estado, punto, prev_velocidad, prev_cadencia, prev_potencia, prev_fc, clima_actual):
    if estado == 'lento':
        vmin, vmax = 10, 18
        cmin, cmax = 60, 70
        pmin, pmax = 120, 180
    elif estado == 'medio':
        vmin, vmax = 18, 28
        cmin, cmax = 70, 90
        pmin, pmax = 180, 260
    else:  # rapido
        vmin, vmax = 28, 38
        cmin, cmax = 90, 110
        pmin, pmax = 260, 400

    max_dv, max_dc, max_dp = 1.0, 2.0, 8.0
    velocidad_obj = random.uniform(vmin, vmax)
    cadencia_obj = random.uniform(cmin, cmax)
    potencia_obj = random.uniform(pmin, pmax)

    velocidad = prev_velocidad + max(-max_dv, min(max_dv, velocidad_obj - prev_velocidad))
    cadencia = prev_cadencia + max(-max_dc, min(max_dc, cadencia_obj - prev_cadencia))
    potencia = prev_potencia + max(-max_dp, min(max_dp, potencia_obj - prev_potencia))

    fc_obj = 60 + velocidad*2 + potencia/50 + random.uniform(-2,2)
    max_dfc = 2.0
    fc = prev_fc + max(-max_dfc, min(max_dfc, fc_obj - prev_fc))

    return {
        "velocidad": round(velocidad, 2),
        "cadencia": round(cadencia, 2),
        "potencia": round(potencia, 2),
        "frecuencia_cardiaca": round(fc, 2),
        "gps": {"lat": punto["lat"], "lon": punto["lon"]},
        "altitud": punto["alt"],
        "estado": estado,
        "clima": clima_actual,
        "timestamp": time.time()
    }, velocidad, cadencia, potencia, fc


def loop_simulacion():
    global running, estado_ciclista, prev_velocidad, prev_cadencia, prev_potencia, prev_fc, idx_ruta, clima_actual, clima_cambios_restantes

    conn = sqlite3.connect("ciclismo.db")
    cursor = conn.cursor()

    while True:
        if running and estado_ciclista:
            punto = ruta[idx_ruta]
            dato, prev_velocidad, prev_cadencia, prev_potencia, prev_fc = generar_dato(
                estado_ciclista, punto, prev_velocidad, prev_cadencia, prev_potencia, prev_fc, clima_actual
            )

            print(f"Simulando [{estado_ciclista}] →", dato)

            cursor.execute("""
                INSERT INTO datos_ciclista
                (velocidad, cadencia, potencia, frecuencia_cardiaca, lat, lon, altitud, estado, clima, timestamp)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (
                dato["velocidad"], dato["cadencia"], dato["potencia"], dato["frecuencia_cardiaca"],
                dato["gps"]["lat"], dato["gps"]["lon"], dato["altitud"], dato["estado"], dato["clima"], dato["timestamp"]
            ))
            conn.commit()

            client.publish("ciclismo/datos", json.dumps(dato))

            idx_ruta = (idx_ruta + 1) % len(ruta)

            # Cambio de clima cada cierto tiempo
            clima_cambios_restantes -= 1
            if clima_cambios_restantes <= 0:
                clima_actual = random.choice(['soleado', 'nublado', 'lluvia ligera'])
                clima_cambios_restantes = random.randint(60, 180)

        time.sleep(1)

    conn.close()




def on_message(client, userdata, msg):
    global estado_ciclista, running
    payload = json.loads(msg.payload.decode())
    modo = payload.get("modo")
    if modo in ['lento', 'medio', 'rapido']:
        estado_ciclista = modo
        running = True
        print(f"Simulación iniciada en modo: {modo}")
    elif modo == 'detener':
        running = False
        print("Simulación detenida.")


client.on_message = on_message
client.subscribe(topic_control)

inicializar_db()

threading.Thread(target=loop_simulacion, daemon=True).start()

print("Esperando comandos MQTT en 'control/simulador'...")
client.loop_forever()
