"""Phase 4.3 (suite) : champ status et limite de 15 s. Aucun secret dans ce fichier.

Variables d'environnement lues : TS_MQTT_CLIENT, TS_MQTT_USER, TS_MQTT_PASSWORD,
TS_WRITE_KEY_B, TS_READ_KEY_A. Le script n'affiche jamais ces valeurs.
"""
import json
import os
import sys
import threading
import time

import requests
import paho.mqtt.client as mqtt

CHANNEL_A = 3599077
CHANNEL_B = 3599084
BROKER, PORT = "mqtt3.thingspeak.com", 1883

NEEDED = ["TS_MQTT_CLIENT", "TS_MQTT_USER", "TS_MQTT_PASSWORD", "TS_WRITE_KEY_B", "TS_READ_KEY_A"]
missing = [n for n in NEEDED if not os.environ.get(n)]
if missing:
    print("Variables manquantes :", ", ".join(missing))
    sys.exit(1)
WRITE_KEY_B = os.environ["TS_WRITE_KEY_B"]
READ_KEY_A = os.environ["TS_READ_KEY_A"]

T0 = time.perf_counter()
lock = threading.Lock()
connected = threading.Event()
subscribed = threading.Event()
received = []


def now():
    return "%6.2f s" % (time.perf_counter() - T0)


def on_connect(client, userdata, flags, reason_code, properties):
    print("[%s] connexion MQTT : %s" % (now(), reason_code))
    if not reason_code.is_failure:
        connected.set()


def on_subscribe(client, userdata, mid, reason_code_list, properties):
    print("[%s] SUBACK : %s" % (now(), [str(r) for r in reason_code_list]))
    subscribed.set()


def on_message(client, userdata, msg):
    text = msg.payload.decode("utf-8", errors="replace")
    with lock:
        received.append((time.perf_counter(), msg.topic, text))
    print("[%s] MESSAGE MQTT recu : %s" % (now(), text))


def get_json(url, params):
    try:
        r = requests.get(url, params=params, timeout=15)
        return r.status_code, r.text
    except Exception as exc:  # on n'affiche pas l'URL (elle contient la cle)
        return None, "erreur reseau : %s" % type(exc).__name__


def post_b(fields):
    data = {"api_key": WRITE_KEY_B}
    data.update(fields)
    try:
        r = requests.post("https://api.thingspeak.com/update.json", data=data, timeout=15)
        return r.status_code, r.text.strip()
    except Exception as exc:
        return None, "erreur reseau : %s" % type(exc).__name__


def show_feeds_a(results):
    code, body = get_json("https://api.thingspeak.com/channels/%d/feeds.json" % CHANNEL_A,
                          {"api_key": READ_KEY_A, "results": results, "status": "true"})
    print("[%s] lecture feeds.json du canal A : HTTP %s" % (now(), code))
    if code != 200:
        print("   corps :", body[:200])
        return []
    feeds = json.loads(body).get("feeds", [])
    for f in feeds:
        print("   entry_id=%s  created_at=%s  field1=%s  status=%s" %
              (f.get("entry_id"), f.get("created_at"), f.get("field1"), f.get("status")))
    return feeds


client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=os.environ["TS_MQTT_CLIENT"],
                     protocol=mqtt.MQTTv311, clean_session=True)
client.username_pw_set(os.environ["TS_MQTT_USER"], os.environ["TS_MQTT_PASSWORD"])
client.on_connect, client.on_subscribe, client.on_message = on_connect, on_subscribe, on_message
try:
    client.connect(BROKER, PORT, keepalive=60)
except Exception as exc:
    print("Connexion impossible :", type(exc).__name__)
    sys.exit(2)
client.loop_start()
if not connected.wait(15):
    print("ECHEC : pas de connexion MQTT")
    client.loop_stop()
    sys.exit(3)
client.subscribe("channels/%d/subscribe/fields/field1" % CHANNEL_B, qos=0)
subscribed.wait(10)

# --- Partie 1 : le champ status publie en MQTT est-il enregistre ?
print("\n=== PARTIE 1 : champ status (publication MQTT, relecture avec status=true) ===")
client.publish("channels/%d/publish" % CHANNEL_A, "field1=25.00&status=dhtOK_dsOK_up1234", qos=0).wait_for_publish(10)
time.sleep(6)
code, body = get_json("https://api.thingspeak.com/channels/%d/feeds/last.json" % CHANNEL_A,
                      {"api_key": READ_KEY_A, "status": "true"})
print("[%s] last.json?status=true : HTTP %s" % (now(), code))
if code == 200:
    f = json.loads(body)
    print("   entry_id=%s field1=%s status=%s" % (f.get("entry_id"), f.get("field1"), f.get("status")))
    print("RESULTAT PARTIE 1 :", "OK, status enregistre" if f.get("status") == "dhtOK_dsOK_up1234" else "status NON retrouve")
else:
    print("   corps :", body[:200])

# --- Partie 2 : limite d'ecriture sur le canal A (MQTT, 3 messages espaces de 4 s)
print("\n=== PARTIE 2 : limite de 15 s sur le canal A (3 publications MQTT espacees de 4 s) ===")
time.sleep(16)
for value in ("31.00", "32.00", "33.00"):
    client.publish("channels/%d/publish" % CHANNEL_A, "field1=" + value, qos=0).wait_for_publish(10)
    print("[%s] publie field1=%s" % (now(), value))
    time.sleep(4)
time.sleep(4)
feeds = show_feeds_a(6)
stored = [f.get("field1") for f in feeds]
n = sum(1 for v in ("31.00", "32.00", "33.00") if v in stored)
print("RESULTAT PARTIE 2 : %d des 3 publications ont ete enregistrees (31.00 / 32.00 / 33.00)" % n)

# --- Partie 3 : limite d'ecriture sur le canal B (HTTP, 2 ecritures espacees de 5 s, puis une apres 16 s)
print("\n=== PARTIE 3 : limite de 15 s sur le canal B (HTTP) ===")
time.sleep(16)
with lock:
    idx = len(received)
for cmd in ("2:on 5", "3:off"):
    code, body = post_b({"field1": cmd})
    print("[%s] ecriture %-8s -> HTTP %s, corps : %s" % (now(), cmd, code, body[:120]))
    time.sleep(5)
time.sleep(3)
with lock:
    got = [t for _, _, t in received[idx:]]
print("   messages MQTT recus pour ces deux ecritures :", got)
time.sleep(16)
code, body = post_b({"field1": "4:off"})
print("[%s] ecriture 4:off apres 16 s -> HTTP %s, corps : %s" % (now(), code, body[:120]))
time.sleep(4)
with lock:
    got = [t for _, _, t in received[idx:]]
print("RESULTAT PARTIE 3 : messages MQTT recus au total :", got)

client.loop_stop()
client.disconnect()
print("\n=== Fin (duree %.0f s) ===" % (time.perf_counter() - T0))