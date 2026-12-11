/*
  42 BioTech / BioScan-1 — single-dish camera firmware
  Board: AI Thinker ESP32-CAM  (Arduino IDE: "AI Thinker ESP32-CAM", PSRAM enabled)

  What it does
  - Takes a full-resolution photo every N minutes and saves it to the microSD card
    (/img/000123_20261205_194500.jpg) + one line in /log.csv. Works without Wi-Fi.
  - Camera settings live in /bioscan.cfg on the card and are applied at every boot,
    so after a power cut it continues by itself with the same settings.
  - Photo numbers continue after reboot (stored in flash), so order is never lost.
  - Time comes from the internet (NTP). Without internet the file name has only the number.
  - Web interface (when Wi-Fi works):
      http://IP/          page with live video (for focus) and buttons
      http://IP:81/stream live video only
      /capture            one frame, not saved
      /shoot              take a photo to the card now
      /status             all settings (JSON)
      /control?var=X&val=Y  change one setting (also interval_min, shot_framesize)
      /save               write current settings to /bioscan.cfg
      /list               list of photos on the card (text)
      /file?name=/img/...  download one photo
      /log                download /log.csv

  SD card is used in 1-bit mode: then GPIO4 (flash LED) is free and is kept OFF.
  Backlight: MOSFET module on GPIO12 (light_pin). GPIO13 does not work with a pull-down module (SD DAT3). On only for photos, live video
  and when switched on from the page (/control?var=light&val=1).
*/

#include "esp_camera.h"
#include "esp_http_server.h"
#include <WiFi.h>
#include "FS.h"
#include "SD_MMC.h"
#include <Preferences.h>
#include <time.h>

// ---------- AI Thinker ESP32-CAM pins ----------
#define PWDN_GPIO_NUM 32
#define RESET_GPIO_NUM -1
#define XCLK_GPIO_NUM 0
#define SIOD_GPIO_NUM 26
#define SIOC_GPIO_NUM 27
#define Y9_GPIO_NUM 35
#define Y8_GPIO_NUM 34
#define Y7_GPIO_NUM 39
#define Y6_GPIO_NUM 36
#define Y5_GPIO_NUM 21
#define Y4_GPIO_NUM 19
#define Y3_GPIO_NUM 18
#define Y2_GPIO_NUM 5
#define VSYNC_GPIO_NUM 25
#define HREF_GPIO_NUM 23
#define PCLK_GPIO_NUM 22
#define FLASH_LED_PIN 4

#define CFG_PATH "/bioscan.cfg"
#define LOG_PATH "/log.csv"
#define IMG_DIR "/img"
#define TZ_INFO "EET-2EEST,M3.5.0/3,M10.5.0/4"   // Kyiv time

// ---------- runtime settings (from /bioscan.cfg) ----------
String wifiSsid = "";
String wifiPass = "";
int intervalMin = 30;
int shotFramesize = FRAMESIZE_UXGA;   // size of the saved photos (live video can be smaller)
// backlight control (relay or MOSFET module on a free pin)
int lightPin = 12;   // GPIO12: module's pull-down keeps it LOW at boot (required). NOT GPIO13: it is SD DAT3,
                     // the module's pull-down stops the SD card from starting -> no config, no Wi-Fi
int lightActiveHigh = 1;      // 1: HIGH = light on (MOSFET module, high-trigger relay); 0: LOW = on
int lightWarmupMs = 1500;     // light on -> wait -> photo
bool lightManual = false;     // switched on from the web page
volatile int streamClients = 0;

bool sdOk = false;
uint32_t shotSeq = 0;      // last photo number
uint32_t bootCount = 0;
unsigned long lastShotMs = 0;
bool firstShotDone = false;

Preferences prefs;
SemaphoreHandle_t camMutex;
httpd_handle_t webHttpd = NULL;
httpd_handle_t streamHttpd = NULL;

// =====================================================================
// Camera settings: one place that knows how to set and read every option
// =====================================================================
const char *CAM_KEYS[] = {
  "framesize", "quality", "brightness", "contrast", "saturation", "special_effect",
  "awb", "awb_gain", "wb_mode", "aec", "aec2", "ae_level", "aec_value",
  "agc", "agc_gain", "gainceiling", "bpc", "wpc", "raw_gma", "lenc",
  "hmirror", "vflip", "dcw"
};
const int CAM_KEY_COUNT = sizeof(CAM_KEYS) / sizeof(CAM_KEYS[0]);

// returns 0 on success, -1 if the name is unknown
int setCamVar(const String &var, int val) {
  sensor_t *s = esp_camera_sensor_get();
  if (!s) return -1;
  if (var == "framesize") return s->set_framesize(s, (framesize_t)val);
  if (var == "quality") return s->set_quality(s, val);
  if (var == "brightness") return s->set_brightness(s, val);
  if (var == "contrast") return s->set_contrast(s, val);
  if (var == "saturation") return s->set_saturation(s, val);
  if (var == "special_effect") return s->set_special_effect(s, val);
  if (var == "awb") return s->set_whitebal(s, val);
  if (var == "awb_gain") return s->set_awb_gain(s, val);
  if (var == "wb_mode") return s->set_wb_mode(s, val);
  if (var == "aec") return s->set_exposure_ctrl(s, val);
  if (var == "aec2") return s->set_aec2(s, val);
  if (var == "ae_level") return s->set_ae_level(s, val);
  if (var == "aec_value") return s->set_aec_value(s, val);
  if (var == "agc") return s->set_gain_ctrl(s, val);
  if (var == "agc_gain") return s->set_agc_gain(s, val);
  if (var == "gainceiling") return s->set_gainceiling(s, (gainceiling_t)val);
  if (var == "bpc") return s->set_bpc(s, val);
  if (var == "wpc") return s->set_wpc(s, val);
  if (var == "raw_gma") return s->set_raw_gma(s, val);
  if (var == "lenc") return s->set_lenc(s, val);
  if (var == "hmirror") return s->set_hmirror(s, val);
  if (var == "vflip") return s->set_vflip(s, val);
  if (var == "dcw") return s->set_dcw(s, val);
  return -1;
}

int getCamVar(const String &var) {
  sensor_t *s = esp_camera_sensor_get();
  if (!s) return 0;
  camera_status_t &st = s->status;
  if (var == "framesize") return st.framesize;
  if (var == "quality") return st.quality;
  if (var == "brightness") return st.brightness;
  if (var == "contrast") return st.contrast;
  if (var == "saturation") return st.saturation;
  if (var == "special_effect") return st.special_effect;
  if (var == "awb") return st.awb;
  if (var == "awb_gain") return st.awb_gain;
  if (var == "wb_mode") return st.wb_mode;
  if (var == "aec") return st.aec;
  if (var == "aec2") return st.aec2;
  if (var == "ae_level") return st.ae_level;
  if (var == "aec_value") return st.aec_value;
  if (var == "agc") return st.agc;
  if (var == "agc_gain") return st.agc_gain;
  if (var == "gainceiling") return st.gainceiling;
  if (var == "bpc") return st.bpc;
  if (var == "wpc") return st.wpc;
  if (var == "raw_gma") return st.raw_gma;
  if (var == "lenc") return st.lenc;
  if (var == "hmirror") return st.hmirror;
  if (var == "vflip") return st.vflip;
  if (var == "dcw") return st.dcw;
  return 0;
}

bool saveConfig();

void lightWrite(bool on) {
  if (lightPin < 0) return;
  digitalWrite(lightPin, (on == (lightActiveHigh != 0)) ? HIGH : LOW);
}
// light stays on while someone watches the video or it was switched on by hand
void lightIdle() { lightWrite(lightManual || streamClients > 0); }

// =====================================================================
// Config file on the SD card: simple "key=value" lines, '#' = comment
// =====================================================================
void loadConfig() {
  if (!sdOk) return;
  if (!SD_MMC.exists(CFG_PATH)) {
    Serial.println("No /bioscan.cfg on the card, writing a default one");
    saveConfig();
    return;
  }
  File f = SD_MMC.open(CFG_PATH, FILE_READ);
  if (!f) return;
  while (f.available()) {
    String line = f.readStringUntil('\n');
    line.trim();
    if (line.length() == 0 || line.startsWith("#")) continue;
    int eq = line.indexOf('=');
    if (eq < 1) continue;
    String key = line.substring(0, eq);
    String val = line.substring(eq + 1);
    key.trim();
    val.trim();
    if (key == "ssid") wifiSsid = val;
    else if (key == "password") wifiPass = val;
    else if (key == "interval_min") intervalMin = max(1, (int)val.toInt());
    else if (key == "framesize") { shotFramesize = val.toInt(); setCamVar(key, shotFramesize); }
    else if (key == "light_pin") lightPin = val.toInt();
    else if (key == "light_active_high") lightActiveHigh = val.toInt();
    else if (key == "light_warmup_ms") lightWarmupMs = val.toInt();
    else if (setCamVar(key, val.toInt()) != 0) Serial.printf("cfg: unknown key %s\n", key.c_str());
  }
  f.close();
  Serial.printf("Config loaded: interval %d min, ssid '%s'\n", intervalMin, wifiSsid.c_str());
}

bool saveConfig() {
  if (!sdOk) return false;
  File f = SD_MMC.open(CFG_PATH, FILE_WRITE);
  if (!f) return false;
  f.println("# BioScan-1 camera config. Edit on a PC or save from http://IP/save");
  f.printf("ssid=%s\n", wifiSsid.c_str());
  f.printf("password=%s\n", wifiPass.c_str());
  f.printf("interval_min=%d\n", intervalMin);
  f.printf("light_pin=%d\n", lightPin);
  f.printf("light_active_high=%d\n", lightActiveHigh);
  f.printf("light_warmup_ms=%d\n", lightWarmupMs);
  for (int i = 0; i < CAM_KEY_COUNT; i++) {
    // framesize = size of the saved photos, not the current live-video size
    int v = (String(CAM_KEYS[i]) == "framesize") ? shotFramesize : getCamVar(CAM_KEYS[i]);
    f.printf("%s=%d\n", CAM_KEYS[i], v);
  }
  f.close();
  return true;
}

// =====================================================================
// Taking a photo to the card
// =====================================================================
bool timeValid() {
  time_t now = time(nullptr);
  return now > 1735689600;  // after 2025-01-01: NTP worked
}

String shootToCard() {
  if (!sdOk) return "ERROR: no SD card";
  if (xSemaphoreTake(camMutex, pdMS_TO_TICKS(15000)) != pdTRUE) return "ERROR: camera busy";

  // photos are always taken at shotFramesize, even if live video uses a smaller size
  int liveFramesize = getCamVar("framesize");
  if (liveFramesize != shotFramesize) setCamVar("framesize", shotFramesize);

  // backlight on only for the photo (less heat on the dish, less condensation)
  lightWrite(true);
  delay(lightWarmupMs);

  // throw away old frames: the first ones can be from before a settings change
  for (int i = 0; i < 2; i++) {
    camera_fb_t *old = esp_camera_fb_get();
    if (old) esp_camera_fb_return(old);
  }
  camera_fb_t *fb = esp_camera_fb_get();
  if (!fb) {
    if (liveFramesize != shotFramesize) setCamVar("framesize", liveFramesize);
    lightIdle();
    xSemaphoreGive(camMutex);
    return "ERROR: capture failed";
  }

  shotSeq++;
  prefs.putUInt("seq", shotSeq);

  char stamp[24] = "";
  time_t now = time(nullptr);
  struct tm t = {};
  if (timeValid()) {
    localtime_r(&now, &t);
    strftime(stamp, sizeof(stamp), "_%Y%m%d_%H%M%S", &t);
  }
  char path[64];
  snprintf(path, sizeof(path), IMG_DIR "/%06u%s.jpg", (unsigned)shotSeq, stamp);

  File f = SD_MMC.open(path, FILE_WRITE);
  size_t written = 0;
  if (f) {
    written = f.write(fb->buf, fb->len);
    f.close();
  }
  size_t len = fb->len;
  esp_camera_fb_return(fb);
  lightIdle();
  if (liveFramesize != shotFramesize) setCamVar("framesize", liveFramesize);

  // log line: seq,file,epoch,local_time,boot,bytes,rssi,aec_value,agc_gain
  File lg = SD_MMC.open(LOG_PATH, FILE_APPEND);
  if (lg) {
    char iso[24] = "";
    if (timeValid()) strftime(iso, sizeof(iso), "%Y-%m-%d %H:%M:%S", &t);
    lg.printf("%u,%s,%ld,%s,%u,%u,%d,%d,%d\n", (unsigned)shotSeq, path,
              timeValid() ? (long)now : 0L, iso, (unsigned)bootCount, (unsigned)len,
              WiFi.isConnected() ? WiFi.RSSI() : 0,
              getCamVar("aec_value"), getCamVar("agc_gain"));
    lg.close();
  }
  xSemaphoreGive(camMutex);

  if (written != len) return String("ERROR: write failed ") + path;
  Serial.printf("Saved %s (%u bytes)\n", path, (unsigned)len);
  return String(path);
}

// =====================================================================
// Web server
// =====================================================================
static const char INDEX_HTML[] PROGMEM = R"HTML(
<!doctype html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width">
<title>BioScan-1 cam</title>
<style>body{background:#111;color:#ddd;font-family:monospace;margin:12px}
img{max-width:100%;border:1px solid #444}a,button{color:#9cf;margin:4px}
input{width:90px;background:#222;color:#ddd;border:1px solid #555}</style></head><body>
<h3>BioScan-1 camera</h3>
<img id="v" src="">
<p><button onclick="v.src=location.protocol+'//'+location.hostname+':81/stream'">video on</button>
<button onclick="v.src=''">video off</button>
<button onclick="fetch('/control?var=light&val=1')">light on</button>
<button onclick="fetch('/control?var=light&val=0')">light off</button>
<a href="/shoot">shoot to card</a> <a href="/save">save settings</a>
<a href="/status">status</a> <a href="/list">photos</a> <a href="/log">log</a></p>
<p>setting <input id="k" value="aec_value"> = <input id="x" value="300">
<button onclick="fetch('/control?var='+k.value+'&val='+x.value).then(r=>r.text()).then(t=>s.textContent=t)">set</button>
<span id="s"></span></p>
<p>framesize numbers (current esp32-camera): 10 = VGA 640x480, 11 = SVGA, 12 = XGA, 13 = HD 1280x720 (16:9!),<br>
14 = SXGA, 15 = UXGA 1600x1200. For focusing set framesize=10; photos are still saved at shot_framesize.<br>
Video off before shooting is faster. Settings are lost on reboot until you press "save settings".</p>
</body></html>
)HTML";

static esp_err_t indexHandler(httpd_req_t *req) {
  httpd_resp_set_type(req, "text/html");
  return httpd_resp_send(req, INDEX_HTML, HTTPD_RESP_USE_STRLEN);
}

static esp_err_t captureHandler(httpd_req_t *req) {
  if (xSemaphoreTake(camMutex, pdMS_TO_TICKS(10000)) != pdTRUE) {
    httpd_resp_send_500(req);
    return ESP_FAIL;
  }
  bool wasOn = lightManual || streamClients > 0;
  lightWrite(true);
  if (!wasOn) delay(lightWarmupMs);
  camera_fb_t *old = esp_camera_fb_get();   // drop a possibly stale frame
  if (old) esp_camera_fb_return(old);
  camera_fb_t *fb = esp_camera_fb_get();
  if (!fb) {
    lightIdle();
    xSemaphoreGive(camMutex);
    httpd_resp_send_500(req);
    return ESP_FAIL;
  }
  httpd_resp_set_type(req, "image/jpeg");
  esp_err_t res = httpd_resp_send(req, (const char *)fb->buf, fb->len);
  esp_camera_fb_return(fb);
  lightIdle();
  xSemaphoreGive(camMutex);
  return res;
}

static esp_err_t shootHandler(httpd_req_t *req) {
  String r = shootToCard();
  lastShotMs = millis();   // manual shot also restarts the interval
  httpd_resp_set_type(req, "text/plain");
  return httpd_resp_send(req, r.c_str(), HTTPD_RESP_USE_STRLEN);
}

static esp_err_t statusHandler(httpd_req_t *req) {
  String j = "{";
  for (int i = 0; i < CAM_KEY_COUNT; i++) {
    j += "\"" + String(CAM_KEYS[i]) + "\":" + String(getCamVar(CAM_KEYS[i])) + ",";
  }
  j += "\"interval_min\":" + String(intervalMin) + ",";
  j += "\"shot_framesize\":" + String(shotFramesize) + ",";
  j += "\"light_pin\":" + String(lightPin) + ",";
  j += "\"light_active_high\":" + String(lightActiveHigh) + ",";
  j += "\"light_warmup_ms\":" + String(lightWarmupMs) + ",";
  j += "\"light_manual\":" + String(lightManual ? 1 : 0) + ",";
  j += "\"seq\":" + String(shotSeq) + ",";
  j += "\"boot\":" + String(bootCount) + ",";
  j += "\"time_valid\":" + String(timeValid() ? 1 : 0) + ",";
  j += "\"epoch\":" + String((long)time(nullptr)) + ",";
  j += "\"rssi\":" + String(WiFi.RSSI()) + ",";
  j += "\"sd_ok\":" + String(sdOk ? 1 : 0) + ",";
  uint64_t freeMb = sdOk ? (SD_MMC.totalBytes() - SD_MMC.usedBytes()) / (1024ULL * 1024ULL) : 0;
  j += "\"sd_free_mb\":" + String((unsigned long)freeMb) + ",";
  j += "\"next_shot_s\":" + String((long)(intervalMin * 60UL - (millis() - lastShotMs) / 1000UL));
  j += "}";
  httpd_resp_set_type(req, "application/json");
  return httpd_resp_send(req, j.c_str(), HTTPD_RESP_USE_STRLEN);
}

static bool queryParam(httpd_req_t *req, const char *name, char *out, size_t outLen) {
  size_t qlen = httpd_req_get_url_query_len(req) + 1;
  if (qlen <= 1 || qlen > 256) return false;
  char q[256];
  if (httpd_req_get_url_query_str(req, q, qlen) != ESP_OK) return false;
  return httpd_query_key_value(q, name, out, outLen) == ESP_OK;
}

static esp_err_t controlHandler(httpd_req_t *req) {
  char var[32], val[16];
  if (!queryParam(req, "var", var, sizeof(var)) || !queryParam(req, "val", val, sizeof(val))) {
    httpd_resp_send_err(req, HTTPD_400_BAD_REQUEST, "need var and val");
    return ESP_FAIL;
  }
  String v(var);
  int iv = atoi(val);
  int res;
  if (v == "interval_min") {
    intervalMin = max(1, iv);
    res = 0;
  } else if (v == "shot_framesize") {
    shotFramesize = iv;
    res = 0;
  } else if (v == "light") {          // manual light: 1 on, 0 off
    lightManual = iv != 0;
    lightIdle();
    res = 0;
  } else if (v == "light_warmup_ms") {
    lightWarmupMs = max(0, iv);
    res = 0;
  } else if (v == "light_active_high") {
    lightActiveHigh = iv;
    lightIdle();
    res = 0;
  } else {
    xSemaphoreTake(camMutex, portMAX_DELAY);
    res = setCamVar(v, iv);
    xSemaphoreGive(camMutex);
  }
  if (res != 0) {
    httpd_resp_send_err(req, HTTPD_400_BAD_REQUEST, "unknown setting");
    return ESP_FAIL;
  }
  String r = v + "=" + String(iv) + " ok (not saved yet)";
  httpd_resp_set_type(req, "text/plain");
  return httpd_resp_send(req, r.c_str(), HTTPD_RESP_USE_STRLEN);
}

static esp_err_t saveHandler(httpd_req_t *req) {
  bool ok = saveConfig();
  httpd_resp_set_type(req, "text/plain");
  return httpd_resp_send(req, ok ? "saved to /bioscan.cfg" : "ERROR: save failed", HTTPD_RESP_USE_STRLEN);
}

static esp_err_t listHandler(httpd_req_t *req) {
  httpd_resp_set_type(req, "text/plain");
  if (!sdOk) return httpd_resp_send(req, "", 0);
  File dir = SD_MMC.open(IMG_DIR);
  if (!dir) return httpd_resp_send(req, "", 0);
  File f = dir.openNextFile();
  while (f) {
    String line = String(IMG_DIR) + "/" + String(f.name()).substring(String(f.name()).lastIndexOf('/') + 1);
    line += "," + String((unsigned)f.size()) + "\n";
    httpd_resp_send_chunk(req, line.c_str(), line.length());
    f.close();
    f = dir.openNextFile();
  }
  dir.close();
  return httpd_resp_send_chunk(req, NULL, 0);
}

static esp_err_t sendFile(httpd_req_t *req, const char *path, const char *type) {
  File f = SD_MMC.open(path, FILE_READ);
  if (!f) {
    httpd_resp_send_404(req);
    return ESP_FAIL;
  }
  httpd_resp_set_type(req, type);
  static uint8_t buf[4096];
  size_t n;
  while ((n = f.read(buf, sizeof(buf))) > 0) {
    if (httpd_resp_send_chunk(req, (const char *)buf, n) != ESP_OK) {
      f.close();
      return ESP_FAIL;
    }
  }
  f.close();
  return httpd_resp_send_chunk(req, NULL, 0);
}

static esp_err_t fileHandler(httpd_req_t *req) {
  char name[80];
  if (!queryParam(req, "name", name, sizeof(name)) || strstr(name, "..") || strncmp(name, IMG_DIR "/", 5) != 0) {
    httpd_resp_send_err(req, HTTPD_400_BAD_REQUEST, "bad name");
    return ESP_FAIL;
  }
  return sendFile(req, name, "image/jpeg");
}

static esp_err_t logHandler(httpd_req_t *req) {
  return sendFile(req, LOG_PATH, "text/csv");
}

// MJPEG stream on port 81 (for focusing)
#define PART_BOUNDARY "123456789000000000000987654321"
static const char *STREAM_TYPE = "multipart/x-mixed-replace;boundary=" PART_BOUNDARY;
static const char *STREAM_BOUNDARY = "\r\n--" PART_BOUNDARY "\r\n";
static const char *STREAM_PART = "Content-Type: image/jpeg\r\nContent-Length: %u\r\n\r\n";

static esp_err_t streamHandler(httpd_req_t *req) {
  esp_err_t res = httpd_resp_set_type(req, STREAM_TYPE);
  char hdr[64];
  streamClients++;
  lightIdle();
  while (res == ESP_OK) {
    if (xSemaphoreTake(camMutex, pdMS_TO_TICKS(5000)) != pdTRUE) continue;
    camera_fb_t *fb = esp_camera_fb_get();
    if (!fb) {
      xSemaphoreGive(camMutex);
      res = ESP_FAIL;
      break;
    }
    size_t hlen = snprintf(hdr, sizeof(hdr), STREAM_PART, (unsigned)fb->len);
    res = httpd_resp_send_chunk(req, STREAM_BOUNDARY, strlen(STREAM_BOUNDARY));
    if (res == ESP_OK) res = httpd_resp_send_chunk(req, hdr, hlen);
    if (res == ESP_OK) res = httpd_resp_send_chunk(req, (const char *)fb->buf, fb->len);
    esp_camera_fb_return(fb);
    xSemaphoreGive(camMutex);
    vTaskDelay(pdMS_TO_TICKS(30));   // let a scheduled shot take the camera
  }
  streamClients--;
  lightIdle();
  return res;
}

void startServers() {
  httpd_config_t cfg = HTTPD_DEFAULT_CONFIG();
  cfg.max_uri_handlers = 12;
  httpd_uri_t uris[] = {
    { "/", HTTP_GET, indexHandler, NULL },
    { "/capture", HTTP_GET, captureHandler, NULL },
    { "/shoot", HTTP_GET, shootHandler, NULL },
    { "/status", HTTP_GET, statusHandler, NULL },
    { "/control", HTTP_GET, controlHandler, NULL },
    { "/save", HTTP_GET, saveHandler, NULL },
    { "/list", HTTP_GET, listHandler, NULL },
    { "/file", HTTP_GET, fileHandler, NULL },
    { "/log", HTTP_GET, logHandler, NULL },
  };
  if (httpd_start(&webHttpd, &cfg) == ESP_OK) {
    for (auto &u : uris) httpd_register_uri_handler(webHttpd, &u);
  }
  cfg.server_port = 81;
  cfg.ctrl_port += 1;
  httpd_uri_t streamUri = { "/stream", HTTP_GET, streamHandler, NULL };
  if (httpd_start(&streamHttpd, &cfg) == ESP_OK) httpd_register_uri_handler(streamHttpd, &streamUri);
}

// =====================================================================
// Setup / loop
// =====================================================================
bool initCamera() {
  camera_config_t c = {};
  c.ledc_channel = LEDC_CHANNEL_0;
  c.ledc_timer = LEDC_TIMER_0;
  c.pin_d0 = Y2_GPIO_NUM;
  c.pin_d1 = Y3_GPIO_NUM;
  c.pin_d2 = Y4_GPIO_NUM;
  c.pin_d3 = Y5_GPIO_NUM;
  c.pin_d4 = Y6_GPIO_NUM;
  c.pin_d5 = Y7_GPIO_NUM;
  c.pin_d6 = Y8_GPIO_NUM;
  c.pin_d7 = Y9_GPIO_NUM;
  c.pin_xclk = XCLK_GPIO_NUM;
  c.pin_pclk = PCLK_GPIO_NUM;
  c.pin_vsync = VSYNC_GPIO_NUM;
  c.pin_href = HREF_GPIO_NUM;
  c.pin_sccb_sda = SIOD_GPIO_NUM;
  c.pin_sccb_scl = SIOC_GPIO_NUM;
  c.pin_pwdn = PWDN_GPIO_NUM;
  c.pin_reset = RESET_GPIO_NUM;
  c.xclk_freq_hz = 20000000;
  c.pixel_format = PIXFORMAT_JPEG;
  c.frame_size = FRAMESIZE_UXGA;
  c.jpeg_quality = 10;
  c.fb_count = 2;
  c.fb_location = CAMERA_FB_IN_PSRAM;
  c.grab_mode = CAMERA_GRAB_LATEST;
  if (!psramFound()) {
    Serial.println("WARNING: no PSRAM, using SVGA and one buffer");
    c.frame_size = FRAMESIZE_SVGA;
    c.fb_count = 1;
    c.fb_location = CAMERA_FB_IN_DRAM;
  }
  esp_err_t err = esp_camera_init(&c);
  if (err != ESP_OK) {
    Serial.printf("Camera init failed 0x%x\n", err);
    return false;
  }
  return true;
}

void setup() {
  Serial.begin(115200);
  Serial.println("\nBioScan-1 camera starting");
  camMutex = xSemaphoreCreateMutex();

  prefs.begin("bioscan", false);
  shotSeq = prefs.getUInt("seq", 0);
  bootCount = prefs.getUInt("boot", 0) + 1;
  prefs.putUInt("boot", bootCount);
  Serial.printf("Boot #%u, last photo #%u\n", (unsigned)bootCount, (unsigned)shotSeq);

  if (!initCamera()) {
    delay(5000);
    ESP.restart();
  }

  // SD in 1-bit mode: GPIO4 (flash LED) stays free
  if (SD_MMC.begin("/sdcard", true)) {
    sdOk = true;
    if (!SD_MMC.exists(IMG_DIR)) SD_MMC.mkdir(IMG_DIR);
    if (!SD_MMC.exists(LOG_PATH)) {
      File lg = SD_MMC.open(LOG_PATH, FILE_WRITE);
      if (lg) {
        lg.println("seq,file,epoch,local_time,boot,bytes,rssi,aec_value,agc_gain");
        lg.close();
      }
    }
    Serial.printf("SD ok, %llu MB free\n", (SD_MMC.totalBytes() - SD_MMC.usedBytes()) / (1024ULL * 1024ULL));
  } else {
    Serial.println("SD card NOT found - photos will not be saved");
  }
  pinMode(FLASH_LED_PIN, OUTPUT);
  digitalWrite(FLASH_LED_PIN, LOW);

  loadConfig();   // applies camera settings from the card
  if (lightPin >= 0) {
    pinMode(lightPin, OUTPUT);
    lightIdle();   // light off at start
  }

  if (wifiSsid.length() > 0) {
    WiFi.mode(WIFI_STA);
    WiFi.setSleep(false);
    WiFi.setAutoReconnect(true);
    WiFi.begin(wifiSsid.c_str(), wifiPass.c_str());
    Serial.print("Wi-Fi");
    unsigned long t0 = millis();
    while (WiFi.status() != WL_CONNECTED && millis() - t0 < 15000) {
      delay(500);
      Serial.print(".");
    }
    Serial.println();
    if (WiFi.isConnected()) {
      Serial.printf("Wi-Fi ok: http://%s  RSSI %d\n", WiFi.localIP().toString().c_str(), WiFi.RSSI());
    } else {
      Serial.println("Wi-Fi not connected yet, shooting continues; it keeps retrying");
    }
    configTzTime(TZ_INFO, "pool.ntp.org", "time.google.com");
  } else {
    Serial.println("No ssid in /bioscan.cfg - offline mode");
  }
  startServers();

  lastShotMs = millis();
}

void loop() {
  unsigned long now = millis();
  // first photo ~10 s after boot (time sync gets a chance), then every interval
  if (!firstShotDone && now - lastShotMs > 10000UL) {
    shootToCard();
    firstShotDone = true;
    lastShotMs = now;
  } else if (firstShotDone && now - lastShotMs >= (unsigned long)intervalMin * 60000UL) {
    lastShotMs = now;
    shootToCard();
  }
  delay(200);
}
