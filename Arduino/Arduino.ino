


#define CAMERA_MODEL_AI_THINKER
#include "esp_camera.h"
#include <WiFi.h>
#include <WiFiClientSecure.h>
#include <PubSubClient.h>
#include <mbedtls/md.h>
#include <mbedtls/base64.h>
#include <time.h>
#include "iot_configs.h"

// ============================================
// PINS
// ============================================
#define PIR_PIN    13
#define BUZZER_PIN 14

// ============================================
// MQTT CONFIG
// ============================================
#define MQTT_PORT     8883
#define MQTT_TOPIC    "devices/" IOT_CONFIG_DEVICE_ID "/messages/events/"
#define MQTT_USERNAME IOT_CONFIG_IOTHUB_FQDN "/" IOT_CONFIG_DEVICE_ID "/?api-version=2021-04-12"

// ============================================
// BROCHES CAMÉRA (AI Thinker)
// ============================================
#define PWDN_GPIO_NUM     32
#define RESET_GPIO_NUM    -1
#define XCLK_GPIO_NUM      0
#define SIOD_GPIO_NUM     26
#define SIOC_GPIO_NUM     27
#define Y9_GPIO_NUM       35
#define Y8_GPIO_NUM       34
#define Y7_GPIO_NUM       39
#define Y6_GPIO_NUM       36
#define Y5_GPIO_NUM       21
#define Y4_GPIO_NUM       19
#define Y3_GPIO_NUM       18
#define Y2_GPIO_NUM        5
#define VSYNC_GPIO_NUM    25
#define HREF_GPIO_NUM     23
#define PCLK_GPIO_NUM     22

// ============================================
// OBJETS GLOBAUX
// ============================================
WiFiClientSecure wifiClient;
PubSubClient mqttClient(wifiClient);

// ============================================
// BUZZER
// ============================================
void bip(int duree = 200) {
    digitalWrite(BUZZER_PIN, HIGH);
    delay(duree);
    digitalWrite(BUZZER_PIN, LOW);
}

// ============================================
// BASE64 ENCODE
// ============================================
const char b64_alphabet[] = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/";

String base64_encode(const unsigned char* data, size_t len) {
    String encoded = "";
    int i = 0;
    unsigned char buf[3];
    while (len--) {
        buf[i++] = *(data++);
        if (i == 3) {
            encoded += b64_alphabet[buf[0] >> 2];
            encoded += b64_alphabet[((buf[0] & 0x03) << 4) | (buf[1] >> 4)];
            encoded += b64_alphabet[((buf[1] & 0x0F) << 2) | (buf[2] >> 6)];
            encoded += b64_alphabet[buf[2] & 0x3F];
            i = 0;
        }
    }
    if (i) {
        for (int j = i; j < 3; j++) buf[j] = 0;
        encoded += b64_alphabet[buf[0] >> 2];
        encoded += b64_alphabet[((buf[0] & 0x03) << 4) | (buf[1] >> 4)];
        encoded += (i == 1) ? '=' : b64_alphabet[((buf[1] & 0x0F) << 2) | (buf[2] >> 6)];
        encoded += '=';
    }
    return encoded;
}

// ============================================
// SAS TOKEN
// ============================================
String generateSasToken(const String& resourceUri, const String& key, int expirySeconds) {
    time_t now = time(nullptr);
    long expiry = now + expirySeconds;

    String toSign = resourceUri + "\n" + String(expiry);

    unsigned char keyDecoded[64];
    size_t keyLen = 0;
    mbedtls_base64_decode(keyDecoded, sizeof(keyDecoded), &keyLen,
                          (const unsigned char*)key.c_str(), key.length());

    unsigned char hmacResult[32];
    mbedtls_md_context_t ctx;
    mbedtls_md_init(&ctx);
    mbedtls_md_setup(&ctx, mbedtls_md_info_from_type(MBEDTLS_MD_SHA256), 1);
    mbedtls_md_hmac_starts(&ctx, keyDecoded, keyLen);
    mbedtls_md_hmac_update(&ctx, (const unsigned char*)toSign.c_str(), toSign.length());
    mbedtls_md_hmac_finish(&ctx, hmacResult);
    mbedtls_md_free(&ctx);

    String signature = base64_encode(hmacResult, 32);

    String sigEncoded = "";
    for (char c : signature) {
        if (c == '+') sigEncoded += "%2B";
        else if (c == '/') sigEncoded += "%2F";
        else if (c == '=') sigEncoded += "%3D";
        else sigEncoded += c;
    }

    return "SharedAccessSignature sr=" + resourceUri +
           "&sig=" + sigEncoded +
           "&se=" + String(expiry);
}

// ============================================
// WIFI
// ============================================
void connectWiFi() {
    WiFi.begin(IOT_CONFIG_WIFI_SSID, IOT_CONFIG_WIFI_PASSWORD);
    Serial.print("Connexion WiFi");
    while (WiFi.status() != WL_CONNECTED) {
        delay(500);
        Serial.print(".");
    }
    Serial.println("\n WiFi OK — IP: " + WiFi.localIP().toString());
    bip(100);
}

// ============================================
// NTP
// ============================================
void syncNTP() {
    configTime(3600, 0,
        "pool.ntp.org",
        "time.google.com",
        "time.windows.com"
    );

    Serial.print("Sync NTP");
    int attempts = 0;
    time_t now = time(nullptr);

    while (now < 100000 && attempts < 40) {
        delay(500);
        Serial.print(".");
        attempts++;
        now = time(nullptr);
    }

    if (now > 100000) {
        struct tm* t = localtime(&now);
        Serial.printf("  NTP OK — %02d/%02d/%04d %02d:%02d\n",
            t->tm_mday, t->tm_mon+1, t->tm_year+1900,
            t->tm_hour, t->tm_min);
    } else {
        Serial.println("  NTP timeout");
    }
}

// ============================================
// MQTT CONNECT
// ============================================
void connectMQTT() {
    // SAS Token comme password MQTT
    String resourceUri = String(IOT_CONFIG_IOTHUB_FQDN) +
                         "/devices/" + String(IOT_CONFIG_DEVICE_ID);
    String sasToken = generateSasToken(resourceUri, IOT_CONFIG_DEVICE_KEY, 3600);

    wifiClient.setInsecure(); // TLS sans vérif certificat (OK pour dev)

    mqttClient.setServer(IOT_CONFIG_IOTHUB_FQDN, MQTT_PORT);
    mqttClient.setBufferSize(1024 * 50); // 50KB pour les images

    Serial.print("Connexion MQTT IoT Hub");
    while (!mqttClient.connected()) {
        bool ok = mqttClient.connect(
            IOT_CONFIG_DEVICE_ID,   // client ID
            MQTT_USERNAME,          // username
            sasToken.c_str()        // password = SAS Token
        );
        if (ok) {
            Serial.println("  MQTT connecté");
            bip(200);
        } else {
            Serial.printf("  MQTT fail rc=%d, retry...\n", mqttClient.state());
            delay(3000);
        }
    }
}

// ============================================
// CAMÉRA
// ============================================
bool initCamera() {
    camera_config_t config;
    config.ledc_channel = LEDC_CHANNEL_0;
    config.ledc_timer   = LEDC_TIMER_0;
    config.pin_d0 = Y2_GPIO_NUM; config.pin_d1 = Y3_GPIO_NUM;
    config.pin_d2 = Y4_GPIO_NUM; config.pin_d3 = Y5_GPIO_NUM;
    config.pin_d4 = Y6_GPIO_NUM; config.pin_d5 = Y7_GPIO_NUM;
    config.pin_d6 = Y8_GPIO_NUM; config.pin_d7 = Y9_GPIO_NUM;
    config.pin_xclk     = XCLK_GPIO_NUM;
    config.pin_pclk     = PCLK_GPIO_NUM;
    config.pin_vsync    = VSYNC_GPIO_NUM;
    config.pin_href     = HREF_GPIO_NUM;
    config.pin_sccb_sda = SIOD_GPIO_NUM;
    config.pin_sccb_scl = SIOC_GPIO_NUM;
    config.pin_pwdn     = PWDN_GPIO_NUM;
    config.pin_reset    = RESET_GPIO_NUM;
    config.xclk_freq_hz = 10000000;
    config.pixel_format = PIXFORMAT_RGB565;
    config.frame_size   = FRAMESIZE_QVGA;
    config.jpeg_quality = 12;
    config.fb_count     = 1;
    config.fb_location  = CAMERA_FB_IN_PSRAM;
    config.grab_mode    = CAMERA_GRAB_WHEN_EMPTY;

    esp_err_t err = esp_camera_init(&config);
    if (err != ESP_OK) {
        Serial.printf(" Camera fail: 0x%x\n", err);
        return false;
    }

    sensor_t *s = esp_camera_sensor_get();
    if (s) {
        s->set_pixformat(s, PIXFORMAT_JPEG);
        s->set_framesize(s, FRAMESIZE_QVGA);
        s->set_quality(s, 12);
        s->set_brightness(s, 1);
        s->set_whitebal(s, 1);
        s->set_awb_gain(s, 1);
        s->set_exposure_ctrl(s, 1);
        s->set_gain_ctrl(s, 1);
        delay(100);
    }

    Serial.println(" Camera OK");
    return true;
}

// ============================================
// ENVOI MQTT
// ============================================
bool sendViaMQTT(const String& imgB64) {
    if (!mqttClient.connected()) {
        Serial.println(" MQTT déconnecté, reconnexion...");
        connectMQTT();
    }

    // Payload JSON
    String payload = "{\"device_id\":\"" + String(IOT_CONFIG_DEVICE_ID) +
                     "\",\"image\":\"" + imgB64 + "\"}";

    Serial.printf("Envoi MQTT — taille: %d bytes\n", payload.length());

    bool ok = mqttClient.publish(MQTT_TOPIC, payload.c_str(), payload.length());

    if (ok) {
        Serial.println(" Message MQTT envoyé");
        bip(300);
        return true;
    } else {
        Serial.println(" MQTT publish échoué");
        bip(100); delay(100); bip(100);
        return false;
    }
}

// ============================================
// SETUP
// ============================================
void setup() {
    Serial.begin(115200);
    delay(1000);

    pinMode(PIR_PIN, INPUT);
    pinMode(BUZZER_PIN, OUTPUT);
    digitalWrite(BUZZER_PIN, LOW);

    Serial.println("\n ESP32-CAM Démarrage (MQTT)");

    if (!initCamera()) {
        Serial.println(" Arrêt — caméra KO");
        while (true) { bip(500); delay(1000); }
    }

    connectWiFi();
    syncNTP();
    connectMQTT();

    bip(100); delay(100);
    bip(100); delay(100);
    bip(100);
    Serial.println(" Système prêt — en attente de mouvement...");
}

// ============================================
// LOOP
// ============================================
void loop() {
    // Maintenir connexion MQTT
    mqttClient.loop();

    // Vérifier WiFi
    if (WiFi.status() != WL_CONNECTED) {
        Serial.println(" WiFi perdu, reconnexion...");
        connectWiFi();
        syncNTP();
        connectMQTT();
    }

    // Lire PIR
    int pirState = digitalRead(PIR_PIN);

    if (pirState == HIGH) {
        Serial.println(" Mouvement détecté !");
        bip(100);
        delay(300);

        // Capturer image
        camera_fb_t* fb = esp_camera_fb_get();
        if (!fb) {
            Serial.println(" Capture échouée");
            delay(1000);
            return;
        }
        Serial.printf(" Image: %d bytes\n", fb->len);

        // Encoder Base64
        String imgB64 = base64_encode(fb->buf, fb->len);
        esp_camera_fb_return(fb);

        // Envoyer via MQTT
        sendViaMQTT(imgB64);

        Serial.println("Cooldown 10s...");
        delay(TELEMETRY_FREQUENCY_MILLISECS);

    } else {
        delay(100);
    }
}

