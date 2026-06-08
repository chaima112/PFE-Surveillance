import sqlite3
import pandas as pd
from sklearn.ensemble import RandomForestClassifier
from sklearn.model_selection import train_test_split
import numpy as np
from datetime import datetime

model = None

def train_model():
    global model
    try:
        conn = sqlite3.connect('alertes.db')
        df = pd.read_sql_query("SELECT * FROM alertes", conn)
        conn.close()

        if len(df) < 5:
            model = None
            return

        df['timestamp'] = pd.to_datetime(df['timestamp'])
        df['hour']       = df['timestamp'].dt.hour
        df['weekday']    = df['timestamp'].dt.weekday
        df['minute']     = df['timestamp'].dt.minute
        df['is_night']   = ((df['hour'] >= 22) | (df['hour'] <= 6)).astype(int)

        if 'confidence' not in df.columns:
            df['confidence'] = 0.9

        df['risk_label'] = (
            (df['confidence'] > 0.75) & (df['is_night'] == 1)
        ).astype(int)

        features = ['hour', 'weekday', 'minute', 'confidence', 'is_night']
        X = df[features]
        y = df['risk_label']

        model = RandomForestClassifier(n_estimators=100, random_state=42)
        model.fit(X, y)

    except Exception as e:
        print(f"Erreur entraînement: {e}")
        model = None


def predict_risk(timestamp_str, confidence=0.9):
    global model
    try:
        dt = datetime.fromisoformat(timestamp_str)
        hour     = dt.hour
        weekday  = dt.weekday()
        minute   = dt.minute
        is_night = 1 if (hour >= 22 or hour <= 6) else 0

        features = [[hour, weekday, minute, confidence, is_night]]

        if model is None:
            # règle manuelle si pas assez de données
            if is_night and confidence > 0.75:
                prob = 0.85
            elif confidence > 0.75:
                prob = 0.45
            else:
                prob = 0.15
        else:
            prob = model.predict_proba(features)[0][1]

        # niveaux de risque
        if prob >= 0.75:
            niveau = "CRITIQUE"
        elif prob >= 0.50:
            niveau = "ÉLEVÉ"
        elif prob >= 0.25:
            niveau = "MODÉRÉ"
        else:
            niveau = "FAIBLE"

        return {"probabilite": round(prob, 2), "niveau": niveau}

    except Exception as e:
        return {"probabilite": 0.0, "niveau": "FAIBLE", "erreur": str(e)}


def predict_hourly_risk_profile():
    profil = []
    for hour in range(24):
        is_night = 1 if (hour >= 22 or hour <= 6) else 0
        confidence = 0.85
        features = [[hour, 0, 30, confidence, is_night]]

        if model is not None:
            prob = model.predict_proba(features)[0][1]
        else:
            prob = 0.8 if is_night else 0.2

        profil.append({
            "heure": hour,
            "probabilite": round(prob, 2)
        })
    return profil