"""Consumidor MQTT que carga el modelo ML y genera alertas en tiempo real.
Modo dry-run: python alert_consumer.py --dry-run --sample-file ../ML/day1_lactate_challenge.csv
Modo real: python alert_consumer.py --broker localhost --port 1883

Publica alertas en topic 'ciclismo/alertas' con payload JSON:
{ "pred_lactate": <float>, "risk": "bajo|moderado|alto", "timestamp": <float>, "source": "ml" }
"""
import argparse
import json
import time
from collections import deque
from pathlib import Path

import numpy as np
import pandas as pd

try:
    import joblib
    SKLEARN_AVAILABLE = True
except Exception:
    joblib = None
    SKLEARN_AVAILABLE = False

try:
    import paho.mqtt.client as mqtt
    MQTT_AVAILABLE = True
except Exception:
    mqtt = None
    MQTT_AVAILABLE = False

import pickle

# Try several reasonable defaults so the script works whether run from repo root or sim folder
MODEL_PATH_CANDIDATES = [
    Path('ML') / 'modelo_lactato_rf.pkl',
    Path('.') / 'ML' / 'modelo_lactato_rf.pkl',
    Path('..') / 'ML' / 'modelo_lactato_rf.pkl',
    Path(__file__).resolve().parent.parent / 'ML' / 'modelo_lactato_rf.pkl',
]

def _resolve_model_path(explicit: Path = None):
    if explicit:
        p = Path(explicit)
        if p.exists():
            return p
    for c in MODEL_PATH_CANDIDATES:
        if c.exists():
            return c
    # fallback to first candidate (may raise later)
    return MODEL_PATH_CANDIDATES[0]


def mapa_riesgo(lac):
    if lac < 2:
        return 'bajo'
    if lac < 4:
        return 'moderado'
    return 'alto'


class ModelWrapper:
    def __init__(self, path: Path):
        self.path = Path(path)
        self.model = None
        self.features = None
        self._load()

    def _load(self):
        # try joblib load first
        try:
            if SKLEARN_AVAILABLE:
                self.model = joblib.load(str(self.path))
                # infer features not trivial for sklearn model; assume same order as our training script
                self.features = ['power', 'vo2', 'cadence', 'resp_rate', 'hr', 'sat', 'power_ma10', 'hr_ma10', 'd_power']
                print('Modelo cargado con joblib (sklearn).')
                return
        except Exception as e:
            print('joblib load falló, intentando pickle...', e)
        # try pickle
        try:
            with open(self.path, 'rb') as fh:
                obj = pickle.load(fh)
            if isinstance(obj, dict) and obj.get('model_type') == 'linear_lstsq':
                self.model = obj
                self.features = obj.get('features', [])
                print('Modelo lineal cargado (pickle fallback).')
                return
            else:
                # might be a joblib dump but joblib not available; treat as sklearn model if possible
                self.model = obj
                self.features = ['power', 'vo2', 'cadence', 'resp_rate', 'hr', 'sat', 'power_ma10', 'hr_ma10', 'd_power']
                print('Modelo cargado por pickle (posible sklearn object).')
        except Exception as e:
            raise RuntimeError('No se pudo cargar el modelo: ' + str(e))

    def predict(self, X_dict: dict):
        # X_dict must contain feature keys
        x = []
        for f in self.features:
            x.append(float(X_dict.get(f, 0.0)))
        arr = np.array(x).reshape(1, -1)
        # If sklearn is available, construct a DataFrame with exact column names to avoid warnings
        if SKLEARN_AVAILABLE and hasattr(self.model, 'predict'):
            # Always pass a DataFrame with correct column names to sklearn models
            df = pd.DataFrame(arr, columns=self.features)
            return float(self.model.predict(df)[0])
        # fallback linear
        if isinstance(self.model, dict) and self.model.get('model_type') == 'linear_lstsq':
            coeffs = np.array(self.model['intercept_and_coeffs'])
            A = np.hstack([1.0, arr.flatten()])
            return float(A.dot(coeffs))
        # if a pickled sklearn object loaded without joblib
        if hasattr(self.model, 'predict'):
            return float(self.model.predict(arr)[0])
        raise RuntimeError('Modelo no soportado para predict')


def process_row_and_predict(model: ModelWrapper, row: dict, state: dict):
    # maintain rolling windows for features used in feature engineering
    # state contains deques for 'power' and 'hr' for rolling mean
    # Accept both English and Spanish keys from simulator
    power = float(row.get('power', row.get('potencia', 0.0)))
    hr = float(row.get('heart_rate', row.get('frecuencia_cardiaca', row.get('hr', 0.0))))
    # update rolling deques
    state['power_deque'].append(power)
    state['hr_deque'].append(hr)
    power_ma10 = float(np.mean(state['power_deque']))
    hr_ma10 = float(np.mean(state['hr_deque']))
    d_power = 0.0
    if state['last_power'] is not None:
        d_power = power - state['last_power']
    state['last_power'] = power

    # VO2 and rf may not be present in simulator messages; estimate if missing
    vo2_val = None
    if 'VO2' in row:
        vo2_val = float(row.get('VO2'))
    elif 'vo2' in row:
        vo2_val = float(row.get('vo2'))
    else:
        # simple estimate from power: vo2 ~ 10 + 0.05 * power (same heuristic as exporter)
        vo2_val = max(0.0, 10 + 0.05 * power)

    rf_val = None
    if 'rf' in row:
        rf_val = float(row.get('rf'))
    elif 'resp_rate' in row:
        rf_val = float(row.get('resp_rate'))
    else:
        # estimate respiratory frequency from cadence and HR (very rough): cadence/4
        cadence_val = float(row.get('cadence', row.get('cadencia', 0.0)))
        rf_val = max(0.0, cadence_val / 4.0)

    sat_val = float(row.get('saturation', row.get('sat', 99)) or 99)

    x = {
        'power': power,
        'vo2': vo2_val,
        'cadence': float(row.get('cadence', row.get('cadencia', 0.0))),
        'resp_rate': rf_val,
        'hr': hr,
        'sat': sat_val,
        'power_ma10': power_ma10,
        'hr_ma10': hr_ma10,
        'd_power': d_power,
    }
    # debug log of features used for prediction
    print('Predict features:', {k: round(v, 3) for k, v in x.items()})
    pred = model.predict(x)
    risk = mapa_riesgo(pred)
    out = {
        'pred_lactate': pred,
        'risk': risk,
        'timestamp': time.time(),
        'source': 'ml'
    }
    return out


def dry_run(args):
    model = ModelWrapper(_resolve_model_path())
    sample = None
    if args.sample_file:
        df = pd.read_csv(args.sample_file)
        sample = df.iloc[0].to_dict()
    else:
        # small fake sample
        sample = {
            'power': 300,
            'VO2': 50,
            'cadence': 85,
            'rf': 20,
            'heart_rate': 140,
            'saturation': 99,
        }
    state = {
        'power_deque': deque(maxlen=10),
        'hr_deque': deque(maxlen=10),
        'last_power': None
    }
    # prefill deque with same value for smoothing
    for _ in range(10):
        state['power_deque'].append(sample.get('power', 0.0))
        state['hr_deque'].append(sample.get('heart_rate', 0.0))
    out = process_row_and_predict(model, sample, state)
    print('Dry-run prediction/output:')
    print(json.dumps(out, indent=2))


def run_mqtt(args):
    if not MQTT_AVAILABLE:
        raise RuntimeError('paho.mqtt not instalado en el entorno')
    model = ModelWrapper(_resolve_model_path())
    state = {
        'power_deque': deque(maxlen=10),
        'hr_deque': deque(maxlen=10),
        'last_power': None
    }

    # Resolve and print the absolute path to the SQLite DB so we know exactly
    # which file the consumer will write to (avoids relative-path confusion).
    db_path = Path(__file__).resolve().parent / "ciclismo.db"
    print('Usando DB de alertas:', str(db_path))

    client = mqtt.Client()

    def on_connect(client, userdata, flags, rc):
        print('Conectado MQTT rc=', rc)
        client.subscribe('ciclismo/datos')

    def on_message(client, userdata, msg):
        try:
            payload = json.loads(msg.payload.decode())
            out = process_row_and_predict(model, payload, state)
            # publicar alerta si riesgo moderado/alto
            if out['risk'] in ('moderado', 'alto'):
                client.publish('ciclismo/alertas', json.dumps(out))
                print('Alerta publicada:', out)
                # persist alert in SQLite for dashboard/history
                try:
                    import sqlite3
                    # Use the pre-resolved absolute path so persistence is deterministic
                    print('Persistiendo alerta en DB path:', str(db_path))
                    conn = sqlite3.connect(str(db_path), timeout=10)
                    cursor = conn.cursor()
                    cursor.execute('''
                        CREATE TABLE IF NOT EXISTS alertas (
                            id INTEGER PRIMARY KEY AUTOINCREMENT,
                            timestamp REAL,
                            pred_lactate REAL,
                            risk TEXT,
                            meta TEXT
                        )
                    ''')
                    cursor.execute('INSERT INTO alertas (timestamp, pred_lactate, risk, meta) VALUES (?, ?, ?, ?)',
                                   (out['timestamp'], out['pred_lactate'], out['risk'], json.dumps(out)))
                    conn.commit()
                    # show inserted row id for easy verification in logs
                    try:
                        rowid = cursor.lastrowid
                        print(f'Alerta guardada en DB id={rowid}')
                    except Exception:
                        pass
                    conn.close()
                except Exception as e:
                    print('Error guardando alerta en DB:', e)
                    try:
                        import traceback
                        traceback.print_exc()
                    except Exception:
                        pass
        except Exception as e:
            print('Error procesando mensaje:', e)

    client.on_connect = on_connect
    client.on_message = on_message
    client.connect(args.broker, args.port)
    client.loop_forever()


if __name__ == '__main__':
    p = argparse.ArgumentParser()
    p.add_argument('--dry-run', action='store_true')
    p.add_argument('--sample-file', type=str, default=None)
    p.add_argument('--broker', type=str, default='localhost')
    p.add_argument('--port', type=int, default=1883)
    args = p.parse_args()

    if args.dry_run:
        dry_run(args)
    else:
        run_mqtt(args)
