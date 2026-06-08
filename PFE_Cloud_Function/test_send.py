from azure.eventhub import EventHubProducerClient, EventData
import json, base64

fake_image = base64.b64encode(b"fake_image_data").decode()

message = {
    "device_id": "ESP32-CAM-01",
    "image": fake_image
}

client = EventHubProducerClient.from_connection_string(
    "Endpoint=sb://hubpfee.servicebus.windows.net/;SharedAccessKeyName=RootManageSharedAccessKey;SharedAccessKey=UQTblCvFFTr1DnEorD+8gRUv/xgVYlH1h+AEhDZLnsA=;EntityPath=hubpfe",
    eventhub_name="hubpfe"
)

with client:
    batch = client.create_batch()
    batch.add(EventData(json.dumps(message)))
    client.send_batch(batch)

print("Message envoyé!") 