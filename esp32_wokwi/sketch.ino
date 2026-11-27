// smart-irrigation-esp32 : sketch.ino, etape 4.4.3
// Capteurs + LCD + commande de la pompe + Wi-Fi + MQTT : publication (canal A) et commandes (canal B, champ 1).
// Les identifiants MQTT sont dans secrets.h (hors Git) : voir secrets.h.example.
// Base : version 3.4 (boucle non bloquante, DS18B20 non bloquant, cache LCD, delay(10)).
#include <math.h>
#include <ctype.h>
#include <stdio.h>
#include <string.h>
#include <stdlib.h>
#include <DHT.h>
#include <OneWire.h>
#include <DallasTemperature.h>
#include <Wire.h>
#include <LiquidCrystal_I2C.h>
#include <WiFi.h>
#include <PubSubClient.h>
#include "secrets.h"   // MQTT_CLIENT_ID, MQTT_USER, MQTT_PASSWORD (jamais dans Git)

// ---- Broches (tableau de cablage de la phase 3) ----
const int PIN_DHT = 4;        // DHT22 : temperature et humidite de l'air
const int PIN_DS18B20 = 16;   // DS18B20 : temperature du sol
const int PIN_SOIL = 34;      // potentiometre : humidite du sol simulee (ADC1)
const int PIN_LDR = 35;       // LDR, sortie analogique AO (ADC1)
const int PIN_RELAY = 26;     // module relais (pompe)
const int PIN_LED_PUMP = 27;  // LED temoin de la pompe
const int PIN_SDA = 21;       // ecran LCD I2C
const int PIN_SCL = 22;

// ---- Pompe ----
// Niveau qui ACTIVE le relais (verifie en simulation : ON = HIGH). Un seul endroit a modifier.
const int RELAY_ON_LEVEL = HIGH;
const int RELAY_OFF_LEVEL = (RELAY_ON_LEVEL == HIGH) ? LOW : HIGH;
const unsigned long PUMP_MAX_S = 600;   // limite de securite de la simulation (secondes)

// ---- Conversions ----
const int ADC_MAX = 4095;               // ESP32 : 12 bits
const float VREF = 3.3;                 // ESP32 : 3,3 V
const float SOIL_PCT_MIN = 14.0;        // potentiometre au minimum -> 14 %
const float SOIL_PCT_MAX = 30.0;        // potentiometre au maximum -> 30 %
const float LDR_GAMMA = 0.7;            // = attribut "gamma" de la piece LDR
const float LDR_RL10 = 50;              // = attribut "rl10" de la piece LDR (kOhm)
const float LDR_R_FIXED = 10000.0;      // resistance fixe du module LDR (10 kOhm)

// ---- JOUR / NUIT ----
// Mesures Wokwi : plus la valeur brute est ELEVEE, plus il fait SOMBRE (500 lux -> 1001, 55 lux -> 2468).
// Seuil central 2000 (environ 107 lux) avec une hysteresis de +/-100 pour eviter le clignotement.
const int LDR_NIGHT_RAW = 2100;         // brut > 2100 -> NUIT
const int LDR_DAY_RAW = 1900;           // brut < 1900 -> JOUR (entre les deux : etat inchange)

// ---- Temporisations ----
const unsigned long SENSOR_PERIOD_MS = 2000;  // le DHT22 ne se lit pas plus vite que toutes les 2 s
const unsigned long LCD_PERIOD_MS = 500;
const unsigned long DS_CONVERSION_MS = 750;   // conversion 12 bits du DS18B20
const unsigned long DS_RETRY_MS = 5000;       // nouvelle recherche du DS18B20 s'il est absent
const int LCD_COLS = 20, LCD_ROWS = 4;

// ---- Reseau (etape 4.4.1 : Wi-Fi seul) ----
const char *WIFI_SSID = "Wokwi-GUEST";       // reseau ouvert de Wokwi, sans mot de passe
const char *WIFI_PASS = "";
const int WIFI_CHANNEL = 6;                  // evite le balayage des canaux (gain d'environ 4 s)
const unsigned long WIFI_RETRY_MS = 20000;   // nouvelle demande si le Wi-Fi reste absent
const unsigned long LOOP_WARN_MS = 250;      // alerte si un tour de boucle dure plus longtemps

// ---- MQTT (etape 4.4.3 : publication vers le canal A, commandes depuis le canal B) ----
const char *MQTT_HOST = "mqtt3.thingspeak.com";
const int MQTT_PORT = 1883;                          // sans TLS (decision D27)
const long CHANNEL_A_ID = 3599077;                   // canal "Irrigation mesures" (identifiant public)
const long CHANNEL_B_ID = 3599084;                   // canal "Irrigation commandes" (identifiant public)
const unsigned long MQTT_PUBLISH_MS = 20000;         // une publication toutes les 20 s (D24)
const unsigned long MQTT_RETRY_MIN_MS = 10000;       // espacement des tentatives : 10 s, 20 s, 40 s, puis 60 s
const unsigned long MQTT_RETRY_MAX_MS = 60000;
const long MQTT_PUMP_GUARD_S = 5;                    // pas de tentative de connexion si la pompe doit s'arreter dans moins de 5 s
const size_t PAYLOAD_SIZE = 200;

DHT dht(PIN_DHT, DHT22);
OneWire oneWire(PIN_DS18B20);
DallasTemperature ds18b20(&oneWire);
LiquidCrystal_I2C lcd(0x27, LCD_COLS, LCD_ROWS);

// Dernieres mesures. NAN = mesure invalide : aucune valeur perimee n'est conservee.
float airT = NAN, airRH = NAN, soilT = NAN, lux = NAN;
int soilRaw = 0, ldrRaw = 0;
bool isNight = false;

// DS18B20 (non bloquant)
DeviceAddress dsAddress;
bool dsFound = false;
bool dsPending = false;
unsigned long lastDsRequestMs = 0, lastDsDetectMs = 0;

// Etat de la pompe
bool pumpOn = false;
unsigned long pumpEndMs = 0;

unsigned long lastSensorMs = 0, lastLcdMs = 0;

// Reseau
bool netEnabled = true;            // false apres la commande "net off"
bool wifiUp = false;
unsigned long wifiRequestMs = 0;   // dernier moment ou une connexion a ete demandee
unsigned long lastLoopMs = 0;      // pour detecter un tour de boucle trop long

// MQTT
WiFiClient wifiClient;
PubSubClient mqtt(wifiClient);
char mqttTopic[48];
char mqttCmdTopic[64];
bool mqttSubscribed = false;
unsigned long lastCmdId = 0;           // identifiant de la derniere commande recue (0 = aucune depuis le demarrage)
int lastAckCode = 0;                   // 0 aucune, 1 executee, 2 refusee, 3 inconnue
bool mqttUp = false;
unsigned long mqttLastAttemptMs = 0;   // 0 = aucune tentative en cours d'espacement
unsigned long mqttRetryMs = MQTT_RETRY_MIN_MS;
int mqttFails = 0;
unsigned long lastPublishMs = 0;       // 0 = publier des la connexion

// Reception serie (sans String)
const int CMD_BUF_SIZE = 32;
char cmdBuf[CMD_BUF_SIZE];
int cmdLen = 0;
bool cmdOverflow = false;

// Cache LCD : contenu actuellement affiche sur chaque ligne
char lcdShown[LCD_ROWS][LCD_COLS + 1];

// Resultat d'une commande (utile pour acquitter une commande MQTT plus tard)
enum CmdResult { CMD_OK, CMD_EMPTY, CMD_BAD_ARG, CMD_UNKNOWN };

bool dhtOk() { return !isnan(airT) && !isnan(airRH); }
bool dsOk() { return !isnan(soilT); }

float soilPercent(int raw) {
  return SOIL_PCT_MIN + (SOIL_PCT_MAX - SOIL_PCT_MIN) * raw / ADC_MAX;
}

// Formule de la documentation Wokwi, adaptee a l'ESP32 (3,3 V, 12 bits). Indicatif.
float ldrLux(int raw) {
  float voltage = raw / (float)ADC_MAX * VREF;
  if (voltage <= 0.0 || voltage >= VREF) return NAN;
  float resistance = LDR_R_FIXED * voltage / (VREF - voltage);
  float l = pow(LDR_RL10 * 1e3 * pow(10, LDR_GAMMA) / resistance, 1.0 / LDR_GAMMA);
  return isfinite(l) ? l : NAN;
}

// Ecrit une ligne de 20 caracteres, SEULEMENT si son contenu a change depuis le dernier affichage.
// L'ecran n'affiche pas les accents : tous les messages sont en ASCII.
void lcdLine(int row, const char *text) {
  char buf[LCD_COLS + 1];
  snprintf(buf, sizeof(buf), "%-*.*s", LCD_COLS, LCD_COLS, text);
  if (strcmp(buf, lcdShown[row]) == 0) return;
  lcd.setCursor(0, row);
  lcd.print(buf);
  strcpy(lcdShown[row], buf);
}

// ---------------------------------------------------------------- Pompe
void pumpSet(bool on) {
  pumpOn = on;
  digitalWrite(PIN_RELAY, on ? RELAY_ON_LEVEL : RELAY_OFF_LEVEL);
  digitalWrite(PIN_LED_PUMP, on ? HIGH : LOW);
}

void pumpStart(unsigned long seconds) {
  pumpEndMs = millis() + seconds * 1000UL;
  pumpSet(true);
  Serial.printf("[%5lu s] POMPE ON pour %lu s\n", millis() / 1000, seconds);
}

void pumpStop(const char *reason) {
  pumpSet(false);
  Serial.printf("[%5lu s] POMPE OFF (%s)\n", millis() / 1000, reason);
}

long pumpRemainingS() {
  long ms = (long)(pumpEndMs - millis());
  return ms > 0 ? (ms + 999) / 1000 : 0;
}

// ---------------------------------------------------------------- Commandes
// Point d'entree UNIQUE des commandes : "on <secondes>" | "off" | "status".
// Appelee par le moniteur serie ; plus tard, la meme fonction recevra les commandes MQTT
// (le texte recu doit simplement etre termine par '\0'). Insensible a la casse.
CmdResult executeCommand(const char *text) {
  char line[CMD_BUF_SIZE];
  strncpy(line, text, sizeof(line) - 1);
  line[sizeof(line) - 1] = '\0';
  for (char *p = line; *p; ++p) *p = tolower((unsigned char)*p);

  char word[16] = "";
  long n = -1;
  int k = sscanf(line, "%15s %ld", word, &n);
  if (k < 1) return CMD_EMPTY;

  if (strcmp(word, "on") == 0) {
    if (k < 2 || n <= 0 || n > (long)PUMP_MAX_S) {
      Serial.printf("Commande refusee : utiliser  on <secondes>  avec 1 <= secondes <= %lu\n", PUMP_MAX_S);
      return CMD_BAD_ARG;
    }
    pumpStart((unsigned long)n);
    return CMD_OK;
  }
  if (strcmp(word, "off") == 0) {
    if (pumpOn) pumpStop("commande off");
    else Serial.println("La pompe est deja arretee.");
    return CMD_OK;
  }
  if (strcmp(word, "status") == 0) {
    if (pumpOn) Serial.printf("Pompe ON, reste %ld s\n", pumpRemainingS());
    else Serial.println("Pompe OFF");
    return CMD_OK;
  }
  Serial.println("Commande inconnue. Commandes : on <secondes> | off | status");
  return CMD_UNKNOWN;
}

// ---------------------------------------------------------------- Reseau (Wi-Fi)
// Demande de connexion : ne bloque pas (le resultat est lu plus tard avec WiFi.status()).
void wifiRequest() {
  wifiRequestMs = millis();
  WiFi.begin(WIFI_SSID, WIFI_PASS, WIFI_CHANNEL);
}

// Commandes de test "net on" / "net off" (moniteur serie seulement). Retourne true si la ligne
// commence par "net" (elle est alors traitee ici et n'est pas passee a executeCommand()).
bool handleNetCommand(const char *text) {
  char line[CMD_BUF_SIZE];
  strncpy(line, text, sizeof(line) - 1);
  line[sizeof(line) - 1] = '\0';
  for (char *p = line; *p; ++p) *p = tolower((unsigned char)*p);

  char word[16] = "", arg[16] = "";
  int k = sscanf(line, "%15s %15s", word, arg);
  if (k < 1 || strcmp(word, "net") != 0) return false;

  if (k == 2 && strcmp(arg, "off") == 0) {
    netEnabled = false;
    if (mqtt.connected()) mqtt.disconnect();
    WiFi.setAutoReconnect(false);
    WiFi.disconnect(false);
    Serial.println("Reseau desactive (net off)");
  } else if (k == 2 && strcmp(arg, "on") == 0) {
    if (netEnabled) {
      Serial.println("Reseau deja actif (net on ignore)");
    } else {
      netEnabled = true;
      WiFi.setAutoReconnect(true);
      wifiRequest();
      Serial.println("Reseau active (net on) : connexion demandee");
    }
  } else {
    Serial.println("Utilisation : net on | net off");
  }
  return true;
}

// ---------------------------------------------------------------- MQTT (publication seule)
// Ajoute "partie" au message, separee par '&'.
void addPart(char *out, size_t n, const char *part) {
  size_t len = strlen(out);
  if (len > 0 && len + 1 < n) { out[len++] = '&'; out[len] = '\0'; }
  strncat(out, part, n - strlen(out) - 1);
}

// Message du canal A. Une mesure invalide est OMISE (jamais "nan"). field7/field8 = accuse de reception
// de la derniere commande (0 et 0 tant qu'aucune commande n'a ete recue).
void buildPayload(char *out, size_t n) {
  char p[40];
  out[0] = '\0';
  if (!isnan(airT))  { snprintf(p, sizeof(p), "field1=%.2f", airT);  addPart(out, n, p); }
  if (!isnan(airRH)) { snprintf(p, sizeof(p), "field2=%.1f", airRH); addPart(out, n, p); }
  if (dsOk())        { snprintf(p, sizeof(p), "field3=%.2f", soilT); addPart(out, n, p); }
  snprintf(p, sizeof(p), "field4=%.1f", soilPercent(soilRaw)); addPart(out, n, p);
  snprintf(p, sizeof(p), "field5=%d", ldrRaw);                 addPart(out, n, p);
  snprintf(p, sizeof(p), "field6=%d", pumpOn ? 1 : 0);         addPart(out, n, p);
  snprintf(p, sizeof(p), "field7=%lu", lastCmdId);             addPart(out, n, p);
  snprintf(p, sizeof(p), "field8=%d", lastAckCode);            addPart(out, n, p);
  snprintf(p, sizeof(p), "status=%s_%s_up%lu", dhtOk() ? "dhtOK" : "dhtERR", dsOk() ? "dsOK" : "dsERR",
           millis() / 1000);
  addPart(out, n, p);
}

// ---- Commandes recues par MQTT ----
// Message attendu (texte brut) : "<id>:on <secondes>" ou "<id>:off", id = 1 a 9 chiffres (exemple : "17:on 30").
// Accuse (lastCmdId / lastAckCode, publies dans le canal A) : 1 executee, 2 refusee (argument invalide, hors
// 1 a 600, ou commande "status" qui reste reservee au moniteur serie), 3 inconnue.
// Un message sans identifiant valide est ignore (journal seulement) : il ne peut pas etre acquitte.
// Un message dont l'identifiant est celui de la derniere commande est ignore (doublon).
void handleMqttMessage(const byte *payload, unsigned int length) {
  unsigned long nowS = millis() / 1000;
  char buf[CMD_BUF_SIZE];
  if (length == 0 || length >= sizeof(buf)) {
    Serial.printf("[%5lu s] MQTT commande ignoree (longueur %u)\n", nowS, length);
    return;
  }
  memcpy(buf, payload, length);
  buf[length] = '\0';

  // Retire les espaces et fins de ligne aux deux extremites, refuse les autres caracteres de controle.
  char *start = buf;
  while (*start == ' ' || *start == '\t' || *start == '\r' || *start == '\n') start++;
  size_t len = strlen(start);
  while (len > 0 && (start[len - 1] == ' ' || start[len - 1] == '\t' || start[len - 1] == '\r' || start[len - 1] == '\n')) start[--len] = '\0';
  for (size_t i = 0; i < len; i++) {
    unsigned char ch = (unsigned char)start[i];
    if (ch < 32 || ch > 126) {
      Serial.printf("[%5lu s] MQTT commande ignoree (caractere non imprimable)\n", nowS);
      return;
    }
    start[i] = (char)tolower(ch);
  }

  // Identifiant : 1 a 9 chiffres, puis ':'
  size_t nd = 0;
  while (nd < len && isdigit((unsigned char)start[nd])) nd++;
  if (nd < 1 || nd > 9 || start[nd] != ':') {
    Serial.printf("[%5lu s] MQTT commande ignoree (pas d'identifiant valide) : %s\n", nowS, start);
    return;
  }
  unsigned long id = strtoul(start, NULL, 10);
  const char *cmd = start + nd + 1;
  if (id == 0) {
    Serial.printf("[%5lu s] MQTT commande ignoree (identifiant 0 reserve) : %s\n", nowS, start);
    return;
  }
  if (id == lastCmdId) {
    Serial.printf("[%5lu s] MQTT commande %lu ignoree (doublon)\n", nowS, id);
    return;
  }

  int code;
  if (strcmp(cmd, "off") == 0) {
    code = (executeCommand("off") == CMD_OK) ? 1 : 3;
  } else if (strncmp(cmd, "on", 2) == 0 && (cmd[2] == '\0' || cmd[2] == ' ')) {
    // exactement "on <chiffres>" (6 chiffres au plus) ; la plage 1 a 600 est controlee par executeCommand()
    const char *arg = cmd + 2;
    size_t na = 0;
    if (*arg == ' ') { arg++; while (isdigit((unsigned char)arg[na])) na++; }
    if (na < 1 || na > 6 || arg[na] != '\0') {
      Serial.println("Commande MQTT refusee : utiliser  on <secondes>");
      code = 2;
    } else {
      CmdResult r = executeCommand(cmd);
      code = (r == CMD_OK) ? 1 : (r == CMD_BAD_ARG ? 2 : 3);
    }
  } else if (strcmp(cmd, "status") == 0) {
    Serial.println("Commande MQTT refusee : status est reservee au moniteur serie");
    code = 2;
  } else {
    Serial.println("Commande MQTT inconnue (acceptees : on <secondes> | off)");
    code = 3;
  }
  lastCmdId = id;
  lastAckCode = code;
  Serial.printf("[%5lu s] MQTT commande %lu : %s -> accuse %d (publie avec la prochaine mesure)\n", nowS, id, cmd, code);
}

void mqttCallback(char *topic, byte *payload, unsigned int length) {
  (void)topic;   // un seul abonnement : le champ 1 du canal B
  handleMqttMessage(payload, length);
}

void mqttTryConnect(unsigned long now) {
  mqttLastAttemptMs = now;
  Serial.printf("[%5lu s] MQTT : tentative de connexion\n", now / 1000);
  if (!mqtt.connect(MQTT_CLIENT_ID, MQTT_USER, MQTT_PASSWORD)) {
    mqttFails++;
    Serial.printf("[%5lu s] MQTT : echec (etat %d), nouvelle tentative dans %lu s\n", millis() / 1000,
                  mqtt.state(), mqttRetryMs / 1000);
    mqttRetryMs = (mqttRetryMs * 2 > MQTT_RETRY_MAX_MS) ? MQTT_RETRY_MAX_MS : mqttRetryMs * 2;
  }
}

void mqttUpdate() {
  unsigned long now = millis();

  bool up = wifiUp && mqtt.connected();
  if (up != mqttUp) {
    mqttUp = up;
    if (up) {
      Serial.printf("[%5lu s] MQTT connecte\n", now / 1000);
      lastPublishMs = 0;                 // premiere publication des la connexion
      mqttFails = 0;
      mqttRetryMs = MQTT_RETRY_MIN_MS;
      mqttSubscribed = false;            // a refaire a chaque connexion
    } else {
      Serial.printf("[%5lu s] MQTT deconnecte (etat %d)\n", now / 1000, mqtt.state());
    }
  }

  if (!wifiUp) {                         // sans Wi-Fi : on repart de zero quand il revient
    mqttLastAttemptMs = 0;
    mqttRetryMs = MQTT_RETRY_MIN_MS;
    return;
  }

  if (mqttUp) {
    if (!mqttSubscribed) {
      if (mqtt.subscribe(mqttCmdTopic)) {
        mqttSubscribed = true;
        Serial.printf("[%5lu s] MQTT abonne aux commandes (canal B, champ 1)\n", now / 1000);
      } else {
        Serial.printf("[%5lu s] MQTT : echec de l'abonnement, connexion fermee\n", now / 1000);
        mqtt.disconnect();               // le prochain tour signale la deconnexion et relance avec espacement
        return;
      }
    }
    mqtt.loop();                         // maintien de la connexion (PINGREQ) et reception des commandes
    if (!mqtt.connected()) return;       // perdue : signalee au prochain tour
    if (lastPublishMs == 0 || now - lastPublishMs >= MQTT_PUBLISH_MS) {
      char payload[PAYLOAD_SIZE];
      buildPayload(payload, sizeof(payload));
      lastPublishMs = now;
      if (mqtt.publish(mqttTopic, payload)) Serial.printf("[%5lu s] MQTT publie : %s\n", now / 1000, payload);
      else Serial.printf("[%5lu s] MQTT : echec de publication\n", now / 1000);
    }
    return;
  }

  // Pas connecte : tentative espacee. Jamais si la pompe doit s'arreter dans moins de 5 s,
  // car une tentative peut bloquer la boucle quelques secondes.
  if (pumpOn && pumpRemainingS() <= MQTT_PUMP_GUARD_S) return;
  if (mqttLastAttemptMs == 0 || now - mqttLastAttemptMs >= mqttRetryMs) mqttTryConnect(now);
}

// Suit l'etat du Wi-Fi, journalise les changements, relance la connexion si elle reste absente.
void netUpdate() {
  unsigned long now = millis();
  bool up = netEnabled && (WiFi.status() == WL_CONNECTED);
  if (up != wifiUp) {
    wifiUp = up;
    if (up) {
      Serial.printf("[%5lu s] Wi-Fi connecte (IP %s, %lu s apres la demande)\n", now / 1000,
                    WiFi.localIP().toString().c_str(), (now - wifiRequestMs) / 1000);
    } else {
      Serial.printf("[%5lu s] Wi-Fi deconnecte\n", now / 1000);
    }
  }
  if (netEnabled && !wifiUp && now - wifiRequestMs >= WIFI_RETRY_MS) {
    Serial.printf("[%5lu s] Wi-Fi absent : nouvelle demande de connexion\n", now / 1000);
    wifiRequest();
  }

  mqttUpdate();
}

void readSerial() {
  while (Serial.available()) {
    char c = (char)Serial.read();
    if (c == '\r') continue;
    if (c == '\n') {
      if (cmdOverflow) {
        Serial.println("Commande trop longue : ignoree");
      } else {
        cmdBuf[cmdLen] = '\0';
        if (!handleNetCommand(cmdBuf)) executeCommand(cmdBuf);
      }
      cmdLen = 0;
      cmdOverflow = false;
    } else if (cmdLen < CMD_BUF_SIZE - 1) {
      cmdBuf[cmdLen++] = c;
    } else {
      cmdOverflow = true;   // le reste de la ligne est ignore jusqu'au retour a la ligne
    }
  }
}

// ---------------------------------------------------------------- DS18B20 non bloquant
void startDsConversion() {
  if (!dsFound || dsPending) return;
  ds18b20.requestTemperatures();      // retourne immediatement (setWaitForConversion(false))
  lastDsRequestMs = millis();
  dsPending = true;
}

// Recherche le DS18B20 (au demarrage, puis toutes les DS_RETRY_MS s'il est absent).
void detectDs() {
  lastDsDetectMs = millis();
  dsPending = false;
  ds18b20.begin();
  ds18b20.setWaitForConversion(false);
  dsFound = ds18b20.getAddress(dsAddress, 0);
  if (dsFound) {
    ds18b20.setResolution(dsAddress, 12);
    Serial.println("DS18B20 detecte.");
    startDsConversion();
  }
}

void updateDsSensor() {
  unsigned long now = millis();

  if (!dsFound) {
    soilT = NAN;
    if (now - lastDsDetectMs >= DS_RETRY_MS) detectDs();
    return;
  }

  if (dsPending && now - lastDsRequestMs >= DS_CONVERSION_MS) {
    float v = ds18b20.getTempC(dsAddress);
    dsPending = false;
    if (v != DEVICE_DISCONNECTED_C && v >= -55.0 && v <= 125.0) {
      soilT = v;
    } else {
      soilT = NAN;           // pas de valeur perimee
      dsFound = false;       // le capteur sera recherche a nouveau
      lastDsDetectMs = now;
    }
  }

  if (dsFound && !dsPending && now - lastDsRequestMs >= SENSOR_PERIOD_MS) startDsConversion();
}

// ---------------------------------------------------------------- Autres capteurs
void readSensors() {
  float t = dht.readTemperature();
  float h = dht.readHumidity();
  if (isnan(t) || isnan(h)) { airT = NAN; airRH = NAN; }   // pas de valeur perimee
  else { airT = t; airRH = h; }

  soilRaw = analogRead(PIN_SOIL);
  ldrRaw = analogRead(PIN_LDR);
  lux = ldrLux(ldrRaw);
  if (ldrRaw > LDR_NIGHT_RAW) isNight = true;
  else if (ldrRaw < LDR_DAY_RAW) isNight = false;

  Serial.printf("[%5lu s] ", millis() / 1000);
  if (isnan(airT)) Serial.print("air_T=ERREUR | ");
  else Serial.printf("air_T=%.1f C | ", airT);
  if (isnan(airRH)) Serial.print("air_RH=ERREUR | ");
  else Serial.printf("air_RH=%.1f %% | ", airRH);
  if (!dsOk()) Serial.print("soil_T=ERREUR | ");
  else Serial.printf("soil_T=%.2f C | ", soilT);
  Serial.printf("soil_hum=%.1f %% (brut %d) | ", soilPercent(soilRaw), soilRaw);
  if (isnan(lux)) Serial.printf("lux=n/a (brut %d) | ", ldrRaw);
  else Serial.printf("lux=%.0f (brut %d) | ", lux, ldrRaw);
  Serial.printf("%s | pompe=%s\n", isNight ? "NUIT" : "JOUR", pumpOn ? "ON" : "OFF");
}

// ---------------------------------------------------------------- Ecran
void updateLcd() {
  char line[32];
  if (!dhtOk()) snprintf(line, sizeof(line), "Air  ERREUR DHT22");
  else snprintf(line, sizeof(line), "Air %4.1fC  HR %3.0f%%", airT, airRH);
  lcdLine(0, line);

  if (!dsOk()) snprintf(line, sizeof(line), "Sol ERR  Hum %4.1f%%", soilPercent(soilRaw));
  else snprintf(line, sizeof(line), "Sol %4.1fC Hum %4.1f%%", soilT, soilPercent(soilRaw));
  lcdLine(1, line);

  // Ligne 3 : etat de la pompe
  if (pumpOn) snprintf(line, sizeof(line), "Pompe ON  reste %lds", pumpRemainingS());
  else snprintf(line, sizeof(line), "Pompe OFF");
  lcdLine(2, line);

  // Ligne 4 : etat des capteurs (aucune information reseau ni luminosite sur l'ecran)
  snprintf(line, sizeof(line), "Capteurs : %s", (dhtOk() && dsOk()) ? "OK" : "ERREUR");
  lcdLine(3, line);
}

// ---------------------------------------------------------------- Programme
void setup() {
  // La sortie du relais est mise au niveau "arret" AVANT d'etre configuree en sortie
  digitalWrite(PIN_RELAY, RELAY_OFF_LEVEL);
  pinMode(PIN_RELAY, OUTPUT);
  pinMode(PIN_LED_PUMP, OUTPUT);
  pumpSet(false);

  Serial.begin(115200);
  delay(500);
  analogReadResolution(12);
  Wire.begin(PIN_SDA, PIN_SCL);
  dht.begin();
  ds18b20.begin();
  ds18b20.setWaitForConversion(false);
  lcd.init();
  lcd.backlight();
  lcdLine(0, "Irrigation IA");
  lcdLine(1, "Simulation Wokwi");
  lcdLine(2, "Demarrage...");

  Serial.println();
  Serial.println("=== Etape 4.4.3 : capteurs + LCD + pompe + Wi-Fi + MQTT (mesures et commandes) ===");
  Serial.printf("DS18B20 detectes : %d (attendu : 1)\n", ds18b20.getDeviceCount());
  Serial.printf("Humidite du sol simulee : potentiometre 0..%d -> %.0f..%.0f %%\n",
                ADC_MAX, SOIL_PCT_MIN, SOIL_PCT_MAX);
  Serial.printf("Commandes (moniteur serie) : on <secondes> | off | status   (max %lu s)\n", PUMP_MAX_S);

  snprintf(mqttTopic, sizeof(mqttTopic), "channels/%ld/publish", CHANNEL_A_ID);
  snprintf(mqttCmdTopic, sizeof(mqttCmdTopic), "channels/%ld/subscribe/fields/field1", CHANNEL_B_ID);
  mqtt.setCallback(mqttCallback);
  mqtt.setServer(MQTT_HOST, MQTT_PORT);
  mqtt.setBufferSize(512);
  mqtt.setSocketTimeout(3);   // attente de la reponse du serveur : 3 s au plus
  mqtt.setKeepAlive(60);      // delai de maintien de la connexion : 60 s (tolere mieux une simulation lente)
  WiFi.mode(WIFI_STA);
  WiFi.setAutoReconnect(true);
  wifiRequest();       // la connexion progresse pendant les attentes ci-dessous
  Serial.printf("Wi-Fi : connexion a %s demandee. Commandes de test : net on | net off\n", WIFI_SSID);

  detectDs();          // lance la premiere conversion si le capteur est present
  delay(1500);         // laisse le temps a la premiere conversion (750 ms)
  updateDsSensor();
  readSensors();
  updateLcd();
  lastSensorMs = lastLcdMs = millis();
}

void loop() {
  unsigned long t = millis();
  if (lastLoopMs != 0 && t - lastLoopMs > LOOP_WARN_MS) {
    Serial.printf("[%5lu s] ATTENTION : tour de boucle de %lu ms\n", t / 1000, t - lastLoopMs);
  }
  lastLoopMs = t;

  delay(10);   // laisse du temps a l'emulation Wokwi (vitesse de simulation) ; latence negligeable

  readSerial();

  if (pumpOn && (long)(millis() - pumpEndMs) >= 0) pumpStop("duree ecoulee");

  updateDsSensor();

  unsigned long now = millis();
  if (now - lastSensorMs >= SENSOR_PERIOD_MS) {
    lastSensorMs = now;
    readSensors();
  }
  if (now - lastLcdMs >= LCD_PERIOD_MS) {
    lastLcdMs = now;
    updateLcd();
  }

  netUpdate();   // en dernier : l'arret de la pompe est verifie avant toute operation reseau
}
