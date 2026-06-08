import cv2
import requests
import time


url = "http://127.0.0.1:5000/upload"  

cap = cv2.VideoCapture(0) 
while True:
    ret, frame = cap.read()
    if not ret: break

    
    _, img_encoded = cv2.imencode('.jpg', frame)
    
    
    files = {'imageFile': ('image.jpg', img_encoded.tobytes(), 'image/jpeg')}
    
    try:
        response = requests.post(url, files=files)
        print(f"Status: {response.status_code}") 
    except:
        print("Erreur de connexion")

    time.sleep(0.1) 
