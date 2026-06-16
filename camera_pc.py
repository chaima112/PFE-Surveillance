import cv2
import paho.mqtt.client as mqtt
import base64, json, time, ssl
import hmac, hashlib, urllib.parse
import requests
import threading
import winsound
from datetime import datetime
from azure.storage.blob import BlobServiceClient

IOTHUB_FQDN = "system-iot-pfe.azure-devices.net"
DEVICE_ID   = "ESP32-CAM-01"
DEVICE_KEY  = "orIOmLfW/NzDap7B3T5IUtawvbTah7cyre4NqLMou1M="
MQTT_PORT   = 8883
TOPIC       = f"devices/{DEVICE_ID}/messages/events/"
USERNAME    = f"{IOTHUB_FQDN}/{DEVICE_ID}/?api-version=2021-04-12"
FLASK_URL   = "http://51.124.122.77:5000"
BLOB_CONN   = "DefaultEndpointsProtocol=https;AccountName=pfestorage2026;AccountKey=sEJ8JGcdVQ437uLVXiwDNgh44yWN2agw4mk1RvVJVouPvYFRjfjA/GS3gplpId39k2uB0h1DdDlv+AStyYktyg==;EndpointSuffix=core.windows.net"

def generate_sas(uri, key, expiry=86400):
    ttl = int(time.time()) + expiry
    uri_encoded = urllib.parse.quote_plus(uri)
    to_sign = f"{uri_encoded}\n{ttl}".encode("utf-8")
    key_bytes = base64.b64decode(key)
    sig = base64.b64encode(
        hmac.new(key_bytes, to_sign, hashlib.sha256).digest()
    ).decode()
    sig_encoded = urllib.parse.quote(sig, safe='')
    return f"SharedAccessSignature sr={uri_encoded}&sig={sig_encoded}&se={ttl}"

uri = f"{IOTHUB_FQDN}/devices/{DEVICE_ID}"
sas = generate_sas(uri, DEVICE_KEY)
print(f" SAS généré!")

def on_connect(client, userdata, flags, rc):
    if rc == 0:
        print("MQTT connecté!")
    else:
        print(f" MQTT refusé! code={rc}")

def on_publish(client, userdata, mid):
    print(f" Message envoyé à IoT Hub! mid={mid}")

client = mqtt.Client(client_id=DEVICE_ID, protocol=mqtt.MQTTv311)
client.username_pw_set(USERNAME, sas)
client.tls_set(cert_reqs=ssl.CERT_NONE)
client.tls_insecure_set(True)
client.on_connect = on_connect
client.on_publish = on_publish
client.connect(IOTHUB_FQDN, MQTT_PORT)
client.loop_start()
time.sleep(2)

session = requests.Session()
session.post(f"{FLASK_URL}/login", data={
    "username": "admin",
    "password": "chaima2003@"
})
print(" Flask connecté!")

def save_to_blob(frame):
    try:
        _, buf = cv2.imencode('.jpg', frame)
        timestamp = datetime.utcnow().strftime('%Y%m%d_%H%M%S')
        blob_name = f"{DEVICE_ID}_{timestamp}.jpg"
        blob_service = BlobServiceClient.from_connection_string(BLOB_CONN)
        blob_client = blob_service.get_blob_client(
            container="captures", blob=blob_name
        )
        blob_client.upload_blob(buf.tobytes(), overwrite=True)
        print(f" Image sauvegardée Blob: {blob_name}")
    except Exception as e:
        print(f" Blob erreur: {e}")

def send_frame(frame):
    try:
        _, img = cv2.imencode('.jpg', frame,
                              [cv2.IMWRITE_JPEG_QUALITY, 70])
        response = session.post(
            f"{FLASK_URL}/upload",
            files={"imageFile": img.tobytes()},
            timeout=1
        )
        if response.status_code == 302:
            session.post(f"{FLASK_URL}/login", data={
                "username": "admin",
                "password": "chaima2003@"
            })
    except:
        pass

cap = cv2.VideoCapture(0, cv2.CAP_DSHOW)
cap.set(cv2.CAP_PROP_FRAME_WIDTH, 640)
cap.set(cv2.CAP_PROP_FRAME_HEIGHT, 480)
prev_frame = None
print(" Caméra active — en attente de mouvement...")

while True:
    ret, frame = cap.read()
    if not ret:
        break

    
    threading.Thread(target=send_frame, args=(frame,)).start()

    
    gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
    gray = cv2.GaussianBlur(gray, (21, 21), 0)

    if prev_frame is not None:
        diff = cv2.absdiff(prev_frame, gray)
        _, thresh = cv2.threshold(diff, 25, 255, cv2.THRESH_BINARY)
        movement = cv2.countNonZero(thresh)

        if movement > 5000:
            print(f" Mouvement détecté! pixels={movement}")
            winsound.Beep(1000, 300)

            
            _, buf = cv2.imencode('.jpg', frame,
                                  [cv2.IMWRITE_JPEG_QUALITY, 30])
            image_b64 = base64.b64encode(buf.tobytes()).decode()
            payload = json.dumps({
                "device_id": DEVICE_ID,
                "alert": True,
                "timestamp": str(datetime.utcnow()),
                "image": image_b64
            })
            client.publish(TOPIC, payload)
            print(" Message MQTT → IoT Hub!")

            
            threading.Thread(
                target=save_to_blob, args=(frame,)
            ).start()

            time.sleep(10)

    prev_frame = gray
    time.sleep(0.033)

cap.release()