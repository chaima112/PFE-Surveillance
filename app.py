from flask import Flask, render_template, Response, request, jsonify, redirect, session
from predictor import predict_risk, predict_hourly_risk_profile, train_model
from ultralytics import YOLO
from azure.storage.blob import BlobServiceClient
from azure.data.tables import TableServiceClient
from functools import wraps
import cv2
import numpy as np
import threading
import queue
import time
import os
from datetime import datetime
import sqlite3
from dotenv import load_dotenv

load_dotenv()

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY", "dev-key-change-en-prod")

USERS = {
    os.environ.get("ADMIN_USER", "admin"): os.environ.get("ADMIN_PASSWORD", "admin123")
}

AZURE_CONNECTION_STRING = os.environ.get("AzureBlobStorageConnectionString")
CONTAINER_NAME = os.environ.get("AzureBlobContainerName", "captures")
DB_PATH = "alertes.db"

train_model()

def login_required(f):
    @wraps(f)
    def decorated(*args, **kwargs):
        if 'user' not in session:
            return redirect('/login')
        return f(*args, **kwargs)
    return decorated

def init_db():
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS alertes (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            timestamp DATETIME DEFAULT CURRENT_TIMESTAMP,
            device_id TEXT NOT NULL,
            objet TEXT NOT NULL,
            confidence REAL NOT NULL,
            image_url TEXT NOT NULL
        )
    ''')
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS pannes (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            timestamp DATETIME DEFAULT CURRENT_TIMESTAMP,
            type TEXT NOT NULL,
            source TEXT NOT NULL,
            description TEXT,
            statut TEXT DEFAULT 'actif'
        )
    ''')
    conn.commit()
    conn.close()
    print("Base SQLite initialisée")

def sauvegarder_alerte(device_id, objet, confidence, image_url):
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()
    cursor.execute('''
        INSERT INTO alertes (device_id, objet, confidence, image_url)
        VALUES (?, ?, ?, ?)
    ''', (device_id, objet, confidence, image_url))
    conn.commit()
    conn.close()

def sauvegarder_panne(type_panne, source, description):
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()
    cursor.execute('''
        INSERT INTO pannes (type, source, description)
        VALUES (?, ?, ?)
    ''', (type_panne, source, description))
    conn.commit()
    conn.close()

init_db()

if not os.path.exists('static/captures'):
    os.makedirs('static/captures')

model = YOLO('best.pt')
CONF_THRESH = 0.5

frame_queue = queue.Queue(maxsize=5)
latest_annotated = None
latest_score = 0
movement_detected = False
total_detections = 0
last_detection_time = "-"
lock = threading.Lock()

def fetch_from_azure():
    try:
        blob_service_client = BlobServiceClient.from_connection_string(
            AZURE_CONNECTION_STRING
        )
        container_client = blob_service_client.get_container_client(CONTAINER_NAME)
        known_blobs = set()
        while True:
            blobs = list(container_client.list_blobs())
            for blob in blobs:
                if blob.name not in known_blobs:
                    blob_client = container_client.get_blob_client(blob.name)
                    img_data = blob_client.download_blob().readall()
                    nparr = np.frombuffer(img_data, np.uint8)
                    img = cv2.imdecode(nparr, cv2.IMREAD_COLOR)
                    if img is not None and not frame_queue.full():
                        frame_queue.put(img)
                        known_blobs.add(blob.name)
            time.sleep(2)
    except Exception as e:
        sauvegarder_panne("connexion", "Azure Blob", str(e))
        print(f"Azure Storage Error: {e}")

def process_frames():
    global latest_annotated, latest_score, movement_detected
    global total_detections, last_detection_time
    while True:
        if not frame_queue.empty():
            img = frame_queue.get()
            results = model(img, conf=CONF_THRESH)
            found_persons = [
                box for box in results[0].boxes
                if model.names[int(box.cls[0])] == 'person'
            ]
            with lock:
                if len(found_persons) > 0:
                    if not movement_detected:
                        total_detections += 1
                        movement_detected = True
                    latest_score = round(found_persons[0].conf[0].item() * 100, 2)
                    last_detection_time = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                    img_name = f"intruder_{datetime.now().strftime('%H%M%S')}.jpg"
                    annotated_plot = results[0].plot()
                    cv2.imwrite(f"static/captures/{img_name}", annotated_plot)
                    cv2.imwrite('static/captures/latest.jpg', annotated_plot)
                    sauvegarder_alerte("cam_01", "personne", latest_score / 100,
                                       f"/static/captures/{img_name}")
                else:
                    movement_detected = False
                    latest_score = 0
                _, buffer = cv2.imencode('.jpg', results[0].plot())
                latest_annotated = buffer.tobytes()
        time.sleep(0.01)

threading.Thread(target=process_frames, daemon=True).start()
threading.Thread(target=fetch_from_azure, daemon=True).start()

@app.route("/api/predict", methods=["POST"])
def predict():
    data = request.get_json()
    hour = data.get("hour", datetime.now().hour)
    weekday = data.get("weekday", datetime.now().weekday())
    minute = data.get("minute", datetime.now().minute)
    confidence = data.get("confidence", 0.70)
    return jsonify(predict_risk(hour, weekday, minute, confidence))

@app.route("/api/risk-profile", methods=["GET"])
def risk_profile():
    weekday = request.args.get("weekday", None)
    if weekday is not None:
        weekday = int(weekday)
    return jsonify(predict_hourly_risk_profile(weekday))

@app.route('/login', methods=['GET', 'POST'])
def login():
    error = None
    if request.method == 'POST':
        username = request.form['username']
        password = request.form['password']
        if username in USERS and USERS[username] == password:
            session['user'] = username
            return redirect('/')
        else:
            error = "Nom d'utilisateur ou mot de passe incorrect"
    return render_template('login.html', error=error)

@app.route('/logout')
def logout():
    session.clear()
    return redirect('/login')

@app.route('/')
@login_required
def index():
    return render_template('index.html')

@app.route('/upload', methods=['POST'])
@login_required
def upload():
    if 'imageFile' in request.files:
        file = request.files['imageFile']
        nparr = np.frombuffer(file.read(), np.uint8)
        img = cv2.imdecode(nparr, cv2.IMREAD_COLOR)
        if img is not None and not frame_queue.full():
            frame_queue.put(img)
        return "[SUCCESS]", 201
    return "[FAILED]", 400

@app.route('/video_feed')
@login_required
def video_feed():
    def generate():
        while True:
            with lock:
                if latest_annotated is not None:
                    yield (b'--frame\r\n'
                           b'Content-Type: image/jpeg\r\n\r\n'
                           + latest_annotated + b'\r\n')
            time.sleep(0.05)
    return Response(generate(), mimetype='multipart/x-mixed-replace; boundary=frame')

@app.route('/get_status')
@login_required
def get_status():
    with lock:
        return jsonify({
            "score": latest_score,
            "movement": movement_detected,
            "total": total_detections,
            "time": last_detection_time
        })

@app.route('/api/historique', methods=['GET'])
@login_required
def get_historique():
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()
    cursor.execute('''
        SELECT id, timestamp, device_id, objet, confidence, image_url
        FROM alertes ORDER BY timestamp DESC LIMIT 50
    ''')
    rows = cursor.fetchall()
    conn.close()
    return jsonify([{
        'id': r[0], 'timestamp': r[1], 'device_id': r[2],
        'objet': r[3], 'confidence': r[4], 'image_url': r[5]
    } for r in rows])

@app.route('/api/pannes', methods=['GET'])
@login_required
def get_pannes():
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()
    cursor.execute('''
        SELECT id, timestamp, type, source, description, statut
        FROM pannes ORDER BY timestamp DESC LIMIT 50
    ''')
    rows = cursor.fetchall()
    conn.close()
    return jsonify([{
        'id': r[0], 'timestamp': r[1], 'type': r[2],
        'source': r[3], 'description': r[4], 'statut': r[5]
    } for r in rows])

@app.route('/api/dlq', methods=['GET'])
@login_required
def get_dlq():
    try:
        table_service = TableServiceClient.from_connection_string(
            os.environ.get("AzureBlobStorageConnectionString", "")
        )
        table_client = table_service.get_table_client("dlq")
        entities = list(table_client.list_entities())
        return jsonify([{
            'timestamp': e.get('timestamp', ''),
            'device_id': e.get('device_id', ''),
            'description': e.get('error_description', '')
        } for e in entities])
    except Exception as e:
        return jsonify([])

@app.route('/detect', methods=['POST'])
def detect():
    if 'image' in request.files:
        file = request.files['image']
        nparr = np.frombuffer(file.read(), np.uint8)
        img = cv2.imdecode(nparr, cv2.IMREAD_COLOR)
        if img is not None and not frame_queue.full():
            frame_queue.put(img)
        return jsonify({"status": "ok"}), 200
    return jsonify({"status": "error"}), 400

if __name__ == '__main__':
    app.run(host='0.0.0.0', port=5000, debug=False, threaded=True)