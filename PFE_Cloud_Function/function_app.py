import azure.functions as func
import logging
import json
import base64
import requests
import os
from datetime import datetime
from azure.storage.blob import BlobServiceClient
from azure.data.tables import TableServiceClient

app = func.FunctionApp()

@app.event_hub_message_trigger(
    arg_name="event",
    event_hub_name="iothub-ehub-system-iot-72117801-38e74a596d",
    connection="EventHubConnectionString",
    consumer_group="functions"
)
def process_iot_message(event: func.EventHubEvent):

    logging.info("Function triggered by Event Hub")
    
    #  device_id défini tôt pour éviter l'erreur dans le except
    device_id = "unknown"
    message   = {}

    try:
        body = event.get_body().decode('utf-8')
        logging.info(f"Body brut reçu : {body[:200]}")  # ← debug: voir le vrai format
        
        data = json.loads(body)

        #  FIX : aplatir récursivement si liste imbriquée
        while isinstance(data, list):
            data = data[0]

        message   = data
        device_id = message.get("device_id", "unknown")
        image_base64 = message.get("image", "")

        logging.info(f"Message reçu de : {device_id}")

        if not image_base64:
            raise ValueError("Pas d'image dans le message")

        image_bytes = base64.b64decode(image_base64)
        logging.info(f"Image décodée : {len(image_bytes)} bytes")

        timestamp = datetime.utcnow().strftime('%Y%m%d_%H%M%S')
        blob_name = f"{device_id}_{timestamp}.jpg"

        # ── Blob Storage ──
        blob_service = BlobServiceClient.from_connection_string(
            os.environ["AzureBlobStorageConnectionString"]
        )
        blob_client = blob_service.get_blob_client(
            container="captures",
            blob=blob_name
        )
        blob_client.upload_blob(image_bytes, overwrite=True)

        image_url = (
            f"https://pfestorage2026.blob.core.windows.net"
            f"/captures/{blob_name}"
        )
        logging.info(f"Image archivée : {image_url}")

        # ── Flask / YOLO ──
        flask_url = os.environ.get(
            "FlaskVM",
            "http://51.124.122.77:5000/detect"
        )

        response = requests.post(
            flask_url,
            files={
                'image': (
                    f"{timestamp}.jpg",
                    image_bytes,
                    'image/jpeg'
                )
            },
            data={
                'device_id': device_id,
                'timestamp': datetime.utcnow().isoformat(),
                'image_url': image_url
            },
            timeout=30,
            verify=False  #  False si Flask HTTP sans certificat
        )

        logging.info(f"Flask réponse : {response.status_code}")

        if response.status_code == 200:
            result = response.json()
            logging.info(f"Détection : {result}")
        else:
            logging.warning(f"Flask erreur : {response.status_code}")

    except Exception as e:
        logging.error(f"Erreur : {str(e)}")

        try:
            table_service = TableServiceClient.from_connection_string(
                os.environ["AzureBlobStorageConnectionString"]
            )
            table_client = table_service.get_table_client("dlq")

            entity = {
                "PartitionKey": "error",
                "RowKey": datetime.utcnow().strftime('%Y%m%d%H%M%S%f'),
                "error_description": str(e),
                "device_id": device_id,  
                "timestamp": datetime.utcnow().isoformat()
            }
            table_client.create_entity(entity)
            logging.info("Message stocké dans DLQ")

        except Exception as dlq_error:
            logging.error(f"DLQ erreur : {str(dlq_error)}")

        raise