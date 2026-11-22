// smart-irrigation-esp32 : sketch.ino, etape 3.3 (capteurs + LCD + commande de la pompe, sans Wi-Fi)
#include <math.h>
#include <ctype.h>
#include <DHT.h>
#include <OneWire.h>
#include <DallasTemperature.h>
#include <Wire.h>
#include <LiquidCrystal_I2C.h>

// ---- Broches (tableau de cablage de la phase 3) ----
const int PIN_DHT = 4;        // DHT22 : temperature et humidite de l'air
const int PIN_DS18B20 = 16;   // DS18B20 : temperature du sol
const int PIN_SOIL = 34;      // potentiometre : humidite du sol simulee (ADC1)
const int PIN_LDR = 35;       // LDR, sortie analogique AO (ADC1)
const int PIN_RELAY = 26;     // module relais (pompe)
const int PIN_LED_PUMP = 27;  // LED temoin de la pompe
// Ecran LCD I2C : SDA = GPIO 21, SCL = GPIO 22 (broches I2C par defaut de l'ESP32)

// ---- Pompe ----
// Niveau qui ACTIVE le relais. Si, a l'etape de test, le relais est actif quand la pompe est
// arretee (et inversement), mettre LOW ici.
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

const unsigned long SENSOR_PERIOD_MS = 2000;  // le DHT22 ne se lit pas plus vite que toutes les 2 s
const unsigned long LCD_PERIOD_MS = 500;
const int LCD_COLS = 20, LCD_ROWS = 4;

DHT dht(PIN_DHT, DHT22);
OneWire oneWire(PIN_DS18B20);
DallasTemperature ds18b20(&oneWire);
LiquidCrystal_I2C lcd(0x27, LCD_COLS, LCD_ROWS);

// Dernieres mesures
float airT = NAN, airRH = NAN, soilT = NAN, lux = NAN;
bool soilT_ok = false;
int soilRaw = 0, ldrRaw = 0;

// Etat de la pompe
bool pumpOn = false;
unsigned long pumpEndMs = 0;

unsigned long lastSensorMs = 0, lastLcdMs = 0;
char cmdBuf[32];
int cmdLen = 0;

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

// Ecrit une ligne de 20 caracteres (complete par des espaces pour effacer l'ancien texte).
// L'ecran n'affiche pas les accents : tous les messages sont en ASCII.
void lcdLine(int row, const char *text) {
  char buf[LCD_COLS + 1];
  snprintf(buf, sizeof(buf), "%-*.*s", LCD_COLS, LCD_COLS, text);
  lcd.setCursor(0, row);
  lcd.print(buf);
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

// Commandes tapees dans le moniteur serie :  on <secondes>  |  off  |  status
void handleCommand(char *line) {
  for (char *p = line; *p; ++p) *p = tolower((unsigned char)*p);
  char word[16] = "";
  long n = -1;
  int k = sscanf(line, "%15s %ld", word, &n);
  if (k < 1) return;
  if (strcmp(word, "on") == 0) {
    if (k < 2 || n <= 0 || n > (long)PUMP_MAX_S) {
      Serial.printf("Commande refusee : utiliser  on <secondes>  avec 1 <= secondes <= %lu\n", PUMP_MAX_S);
    } else {
      pumpStart((unsigned long)n);
    }
  } else if (strcmp(word, "off") == 0) {
    if (pumpOn) pumpStop("commande off");
    else Serial.println("La pompe est deja arretee.");
  } else if (strcmp(word, "status") == 0) {
    if (pumpOn) Serial.printf("Pompe ON, reste %ld s\n", pumpRemainingS());
    else Serial.println("Pompe OFF");
  } else {
    Serial.println("Commande inconnue. Commandes : on <secondes> | off | status");
  }
}

void readSerial() {
  while (Serial.available()) {
    char c = (char)Serial.read();
    if (c == '\r') continue;
    if (c == '\n') {
      cmdBuf[cmdLen] = '\0';
      cmdLen = 0;
      handleCommand(cmdBuf);
    } else if (cmdLen < (int)sizeof(cmdBuf) - 1) {
      cmdBuf[cmdLen++] = c;
    }
  }
}

// ---------------------------------------------------------------- Capteurs
void readSensors() {
  airT = dht.readTemperature();
  airRH = dht.readHumidity();
  ds18b20.requestTemperatures();
  soilT = ds18b20.getTempCByIndex(0);
  soilT_ok = (soilT != DEVICE_DISCONNECTED_C);
  soilRaw = analogRead(PIN_SOIL);
  ldrRaw = analogRead(PIN_LDR);
  lux = ldrLux(ldrRaw);

  Serial.printf("[%5lu s] ", millis() / 1000);
  if (isnan(airT)) Serial.print("air_T=ERREUR | ");
  else Serial.printf("air_T=%.1f C | ", airT);
  if (isnan(airRH)) Serial.print("air_RH=ERREUR | ");
  else Serial.printf("air_RH=%.1f %% | ", airRH);
  if (!soilT_ok) Serial.print("soil_T=ERREUR | ");
  else Serial.printf("soil_T=%.2f C | ", soilT);
  Serial.printf("soil_hum=%.1f %% (brut %d) | ", soilPercent(soilRaw), soilRaw);
  if (isnan(lux)) Serial.printf("lux=n/a (brut %d) | ", ldrRaw);
  else Serial.printf("lux=%.0f (brut %d) | ", lux, ldrRaw);
  Serial.printf("pompe=%s\n", pumpOn ? "ON" : "OFF");
}

// ---------------------------------------------------------------- Ecran
void updateLcd() {
  char line[32];
  if (isnan(airT) || isnan(airRH)) snprintf(line, sizeof(line), "Air  ERREUR DHT22");
  else snprintf(line, sizeof(line), "Air %4.1fC  HR %3.0f%%", airT, airRH);
  lcdLine(0, line);

  if (!soilT_ok) snprintf(line, sizeof(line), "Sol ERR  Hum %4.1f%%", soilPercent(soilRaw));
  else snprintf(line, sizeof(line), "Sol %4.1fC Hum %4.1f%%", soilT, soilPercent(soilRaw));
  lcdLine(1, line);

  if (isnan(lux)) snprintf(line, sizeof(line), "Lumiere n/a");
  else snprintf(line, sizeof(line), "Lumiere %5.0f lux", lux);
  lcdLine(2, line);

  // Ligne 3 : message d'etat ou d'action
  bool sensorsOk = !isnan(airT) && !isnan(airRH) && soilT_ok;
  if (pumpOn) snprintf(line, sizeof(line), "POMPE ON  reste %lds", pumpRemainingS());
  else snprintf(line, sizeof(line), "Pompe OFF | %s", sensorsOk ? "Capt. OK" : "ERR capt");
  lcdLine(3, line);
}

void setup() {
  // La sortie du relais est mise au niveau "arret" AVANT d'etre configuree en sortie
  digitalWrite(PIN_RELAY, RELAY_OFF_LEVEL);
  pinMode(PIN_RELAY, OUTPUT);
  pinMode(PIN_LED_PUMP, OUTPUT);
  pumpSet(false);

  Serial.begin(115200);
  delay(500);
  dht.begin();
  ds18b20.begin();
  lcd.init();
  lcd.backlight();
  lcdLine(0, "Irrigation IA");
  lcdLine(1, "Simulation Wokwi");
  lcdLine(2, "Demarrage...");
  Serial.println();
  Serial.println("=== Etape 3.3 : capteurs + LCD + commande de la pompe (sans Wi-Fi) ===");
  Serial.printf("DS18B20 detectes : %d (attendu : 1)\n", ds18b20.getDeviceCount());
  Serial.printf("Humidite du sol simulee : potentiometre 0..%d -> %.0f..%.0f %%\n",
                ADC_MAX, SOIL_PCT_MIN, SOIL_PCT_MAX);
  Serial.printf("Commandes (moniteur serie) : on <secondes> | off | status   (max %lu s)\n", PUMP_MAX_S);
  delay(1500);
  readSensors();
  updateLcd();
  lastSensorMs = lastLcdMs = millis();
}

void loop() {
  readSerial();

  if (pumpOn && (long)(millis() - pumpEndMs) >= 0) pumpStop("duree ecoulee");

  if (millis() - lastSensorMs >= SENSOR_PERIOD_MS) {
    lastSensorMs = millis();
    readSensors();
  }
  if (millis() - lastLcdMs >= LCD_PERIOD_MS) {
    lastLcdMs = millis();
    updateLcd();
  }
}