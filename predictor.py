import sqlite3
import pandas as pd
from sklearn.ensemble import RandomForestClassifier
import numpy as np
from datetime import datetime
 
model = None
FEATURES = ['hour', 'weekday', 'minute', 'confidence', 'is_night']
 
def train_model():
    global model
    try:
        conn = sqlite3.connect('alertes.db')
        df = pd.read_sql_query("SELECT * FROM alertes", conn)
        conn.close()
 
        if len(df) < 5:
            print("[WARN] Données insuffisantes < 5 alertes")
            model = None
            return
 
        df['timestamp'] = pd.to_datetime(df['timestamp'])
        df['hour']      = df['timestamp'].dt.hour
        df['weekday']   = df['timestamp'].dt.weekday
        df['minute']    = df['timestamp'].dt.minute
        df['is_night']  = ((df['hour'] >= 22) | (df['hour'] <= 6)).astype(int)
 
        if 'confidence' not in df.columns:
            df['confidence'] = 0.9
 
        df['risk_label'] = (
            (df['confidence'] > 0.75) & (df['is_night'] == 1)
        ).astype(int)
 
        X = df[FEATURES]
        y = df['risk_label']
 
        model = RandomForestClassifier(n_estimators=100, random_state=42)
        model.fit(X, y)
        print("[OK] Modèle entraîné avec succès")
 
    except Exception as e:
        print(f"Erreur entraînement: {e}")
        model = None
 
 
def predict_risk(hour, weekday, minute, confidence=0.9):
    global model
    try:
        is_night = 1 if (hour >= 22 or hour <= 6) else 0
 
        if model is None:
            if is_night and confidence > 0.75:
                prob = 0.85
            elif confidence > 0.75:
                prob = 0.45
            else:
                prob = 0.15
        else:
            features = pd.DataFrame(
                [[hour, weekday, minute, confidence, is_night]],
                columns=FEATURES
            )
            prob = model.predict_proba(features)[0][1]
 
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
 
 
def predict_hourly_risk_profile(weekday=None):
    profil = []
    for hour in range(24):
        is_night = 1 if (hour >= 22 or hour <= 6) else 0
        confidence = 0.85
 
        if model is not None:
            features = pd.DataFrame(
                [[hour, weekday if weekday is not None else 0, 30, confidence, is_night]],
                columns=FEATURES
            )
            prob = model.predict_proba(features)[0][1]
        else:
            prob = 0.8 if is_night else 0.2
 
        profil.append({
            "heure": hour,
            "probabilite": round(prob, 2)
        })
    return profil