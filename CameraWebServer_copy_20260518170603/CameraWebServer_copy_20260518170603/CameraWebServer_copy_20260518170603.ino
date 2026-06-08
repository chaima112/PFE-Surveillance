#define CAMERA_MODEL_AI_THINKER
#include "esp_camera.h"
#include <WiFi.h>
#include <HTTPClient.h>
#include <mbedtls/md.h>
#include <mbedtls/base64.h>
#include <time.h>
#include "iot_configs.h"

// ========== Base64 maison ==========
const char b64_alphabet[] = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/";

String base64_encode(const unsigned char* data, size_t len) {
    String encoded = "";
    int i = 0;
    unsigned char buf[4];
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
// ===================================

// ========== URL encode ==========
String urlEncode(const String& str) {
    String encoded = "";
    for (size_t i = 0; i < str.length(); i++) {
        char c = str[i];
        if ((c >= 'A' && c <= 'Z') || (c >= 'a' && c <= 'z') ||
            (c >= '0' && c <= '9') || c == '-' || c == '_' || c == '.' || c == '~') {
            encoded += c;
        } else {
            encoded += '%';
            char hex[3];
            sprintf(hex, "%02X", (unsigned char)c);
            encoded += hex;
        }
    }
    return encoded;
}
// ===================================

// ========== Génération du token SAS ==========
String generateSasToken(const char* uri, const char* key, int expirySeconds = 3600) {
    char stringToSign[256];
    time_t expiry = time(nullptr) + expirySeconds;
    snprintf(stringToSign, sizeof(stringToSign), "%s\n%ld", uri, expiry);

    unsigned char keyDecoded[32];
    size_t keyLen;
    if (mbedtls_base64_decode(keyDecoded, sizeof(keyDecoded), &keyLen,
                              (const unsigned char*)key, strlen(key)) != 0) {
        Serial.println("Erreur décodage clé");
        return "";
    }

    unsigned char hmac[32];
    mbedtls_md_context_t ctx;
    mbedtls_md_init(&ctx);
    mbedtls_md_setup(&ctx, mbedtls_md_info_from_type(MBEDTLS_MD_SHA256), 1);
    mbedtls_md_hmac_starts(&ctx, keyDecoded, keyLen);
    mbedtls_md_hmac_update(&ctx, (const unsigned char*)stringToSign, strlen(stringToSign));
    mbedtls_md_hmac_finish(&ctx, hmac);
    mbedtls_md_free(&ctx);

    unsigned char signature[64];
    size_t sigLen;
    mbedtls_base64_encode(signature, sizeof(signature), &sigLen, hmac, 32);

    String token = "SharedAccessSignature sr=" + String(uri) +
                   "&sig=" + urlEncode(String((char*)signature)) +
                   "&se=" + String(expiry);
    return token;
}
// ===============================================

// Broches caméra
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

void setup() {
    Serial.begin(115200);
    delay(1000);
    Serial.println("\nESP32-CAM HTTPS Sender");

    // 1. Caméra (RGB565, QQVGA pour réduire la taille)
    camera_config_t config;
    config.ledc_channel = LEDC_CHANNEL_0;
    config.ledc_timer = LEDC_TIMER_0;
    config.pin_d0 = Y2_GPIO_NUM;
    config.pin_d1 = Y3_GPIO_NUM;
    config.pin_d2 = Y4_GPIO_NUM;
    config.pin_d3 = Y5_GPIO_NUM;
    config.pin_d4 = Y6_GPIO_NUM;
    config.pin_d5 = Y7_GPIO_NUM;
    config.pin_d6 = Y8_GPIO_NUM;
    config.pin_d7 = Y9_GPIO_NUM;
    config.pin_xclk = XCLK_GPIO_NUM;
    config.pin_pclk = PCLK_GPIO_NUM;
    config.pin_vsync = VSYNC_GPIO_NUM;
    config.pin_href = HREF_GPIO_NUM;
    config.pin_sccb_sda = SIOD_GPIO_NUM;
    config.pin_sccb_scl = SIOC_GPIO_NUM;
    config.pin_pwdn = PWDN_GPIO_NUM;
    config.pin_reset = RESET_GPIO_NUM;
    config.xclk_freq_hz = 20000000;
    config.pixel_format = PIXFORMAT_RGB565;
    config.frame_size = FRAMESIZE_QQVGA;   // 160x120
    config.jpeg_quality = 0;
    config.fb_count = 1;

    esp_err_t err = esp_camera_init(&config);
    if (err != ESP_OK) {
        Serial.printf("Camera init fail: 0x%x\n", err);
        return;
    }
    Serial.println("Camera OK");

    // 2. WiFi
    WiFi.begin(IOT_CONFIG_WIFI_SSID, IOT_CONFIG_WIFI_PASSWORD);
    Serial.print("WiFi");
    while (WiFi.status() != WL_CONNECTED) { delay(500); Serial.print("."); }
    Serial.println("\nWiFi OK");
    Serial.print("IP: "); Serial.println(WiFi.localIP());

    // 3. NTP (nécessaire pour le token)
    configTime(0, 0, "pool.ntp.org", "time.google.com");
    Serial.print("NTP");
    int ntpAttempts = 0;
    while (time(nullptr) < 100000 && ntpAttempts < 30) {
        delay(500);
        Serial.print(".");
        ntpAttempts++;
    }
    if (time(nullptr) < 100000) {
        Serial.println("  NTP échoué");
        return;
    }
    Serial.println(" OK");
    Serial.print("Timestamp: "); Serial.println(time(nullptr));
}

void loop() {
    // 4. Capturer image
    camera_fb_t *fb = esp_camera_fb_get();
    if (!fb) {
        Serial.println("Capture fail");
        delay(2000);
        return;
    }
    Serial.printf("Image: %d bytes\n", fb->len);

    // 5. Encodage Base64
    String imgB64 = base64_encode(fb->buf, fb->len);
    esp_camera_fb_return(fb);

    // 6. Générer le token SAS (valable 1h)
    String uri = String(IOT_CONFIG_IOTHUB_FQDN) + "/devices/" + IOT_CONFIG_DEVICE_ID;
    String sasToken = generateSasToken(uri.c_str(), IOT_CONFIG_DEVICE_KEY, 3600);
    if (sasToken == "") {
        Serial.println("Erreur génération token");
        delay(10000);
        return;
    }

    // 7. Envoyer en HTTPS POST
    String url = "https://" + String(IOT_CONFIG_IOTHUB_FQDN) + "/devices/" + String(IOT_CONFIG_DEVICE_ID) + "/messages/events?api-version=2020-03-13";
    HTTPClient http;
    http.begin(url);
    http.addHeader("Content-Type", "application/json");
    http.addHeader("Authorization", sasToken);
    String payload = "{\"image\":\"" + imgB64 + "\"}";

    int httpCode = http.POST(payload);
    if (httpCode == 204) {  // Succès
        Serial.println(" Image envoyée à IoT Hub");
    } else {
        Serial.printf(" HTTP %d\n", httpCode);
        String response = http.getString();
        Serial.println("Réponse: " + response);
    }
    http.end();

    delay(TELEMETRY_FREQUENCY_MILLISECS);
}