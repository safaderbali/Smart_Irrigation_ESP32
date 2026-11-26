"""Phase 4.3 : test de la chaine ThingSpeak (MQTT + HTTP). Aucun secret dans ce fichier.

Les secrets sont lus dans des variables d'environnement de la session PowerShell :
TS_MQTT_CLIENT, TS_MQTT_USER, TS_MQTT_PASSWORD, TS_WRITE_KEY_B, TS_READ_KEY_A.
Le script n'affiche jamais ces valeurs.
"""
import os
import sys
import time
import threading

import requests
import paho.mqtt.client as mqtt

CHANNEL_A = 3599077   # mesures (l'ESP32 publie)
CHANNEL_B = 3599084   # commandes (Flask ecrit en HTTP, l'ESP32 s'abonne)
BROKER = "mqtt3.thingspeak.com"
PORT = 1883           # sans TLS (choix pour la simulation)

NEEDED = ["TS_MQTT_CLIENT", "TS_MQTT_USER", "TS_MQTT_PASSWORD", "TS_WRITE_KEY_B", "TS_READ_KEY_A"]
missing = [n for n in NEEDED if not os.environ.get(n)]
if missing:
    print("Variables manquantes :", ", ".join(missing))
    sys.exit(1)

CLIENT_ID = os.environ["TS_MQTT_CLIENT"]
USER = os.environ["TS_MQTT_USER"]
PASSWORD = os.environ["TS_MQTT_PASSWORD"]
WRITE_KEY_B = os.environ["TS_WRITE_KEY_B"]
READ_KEY_A = os.environ["TS_READ_KEY_A"]

T0 = time.perf_counter()
lock = threading.Lock()
connected = threading.Event()
subscribed = threading.Event()
received = []      # (temps, topic, payload)
state = {"connect_rc": None, "suback": None}


def now():
    return "%6.2f s" % (time.perf_counter() - T0)


def on_connect(client, userdata, flags, reason_code, properties):
    state["connect_rc"] = str(reason_code)
    print("[%s] connexion MQTT : %s" % (now(), reason_code))
    if not reason_code.is_failure:
        connected.set()


def on_subscribe(client, userdata, mid, reason_code_list, properties):
    state["suback"] = [str(r) for r in reason_code_list]
    print("[%s] SUBACK : %s" % (now(), state["suback"]))
    subscribed.set()


def on_message(client, userdata, msg):
    payload = msg.payload.decode("utf-8", errors="replace")
    with lock:
        received.append((time.perf_counter(), msg.topic, payload))
    print("[%s] MESSAGE recu sur %s : %s" % (now(), msg.topic, payload))


def on_disconnect(client, userdata, disconnect_flags, reason_code, properties):
    print("[%s] deconnexion MQTT : %s" % (now(), reason_code))


def http_post_update(fields):
    """Ecrit dans le canal B (comme le fera Flask). Retourne (code HTTP, corps) sans jamais afficher la cle."""
    data = {"api_key": WRITE_KEY_B}
    data.update(fields)
    try:
        r = requests.post("https://api.thingspeak.com/update.json", data=data, timeout=15)
        return r.status_code, r.text
    except Exception as exc:  # le message d'erreur peut contenir l'URL : on n'affiche que le type
        return None, "erreur reseau : %s" % type(exc).__name__


def http_get_last_a():
    try:
        r = requests.get("https://api.thingspeak.com/channels/%d/feeds/last.json" % CHANNEL_A,
                         params={"api_key": READ_KEY_A}, timeout=15)
        return r.status_code, r.text
    except Exception as exc:
        return None, "erreur reseau : %s" % type(exc).__name__


def wait_messages(seconds, since_index):
    end = time.perf_counter() + seconds
    while time.perf_counter() < end:
        with lock:
            if len(received) > since_index:
                break
        time.sleep(0.2)
    time.sleep(1.0)  # laisse arriver un eventuel second message (autre abonnement)
    with lock:
        return list(received[since_index:])


client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=CLIENT_ID,
                     protocol=mqtt.MQTTv311, clean_session=True)
client.username_pw_set(USER, PASSWORD)
client.on_connect = on_connect
client.on_subscribe = on_subscribe
client.on_message = on_message
client.on_disconnect = on_disconnect

print("=== Connexion a %s:%d (sans TLS) ===" % (BROKER, PORT))
try:
    client.connect(BROKER, PORT, keepalive=60)
except Exception as exc:
    print("Connexion impossible :", type(exc).__name__)
    sys.exit(2)
client.loop_start()
if not connected.wait(15):
    print("ECHEC : pas de connexion MQTT en 15 s (identifiants ? reseau ?)")
    client.loop_stop()
    sys.exit(3)

# --- Abonnements (comme l'ESP32 le fera) : le champ 1 seul, puis le flux complet du canal B
topic_field = "channels/%d/subscribe/fields/field1" % CHANNEL_B
topic_feed = "channels/%d/subscribe" % CHANNEL_B
print("\n=== Abonnement a %s ===" % topic_field)
client.subscribe(topic_field, qos=0)
subscribed.wait(10)
subscribed.clear()
print("=== Abonnement a %s ===" % topic_feed)
client.subscribe(topic_feed, qos=0)
subscribed.wait(10)

# --- Test A : l'ESP32 publie ses mesures, Flask les relit en HTTP
print("\n=== TEST A : publication MQTT dans le canal A, relecture HTTP ===")
payload_a = ("field1=24.00&field2=40.0&field3=22.06&field4=17.4&field5=1001&field6=0&field7=17&field8=1"
             "&status=dhtOK_dsOK_up1234")
expected_a = {"field1": "24.00", "field2": "40.0", "field3": "22.06", "field4": "17.4",
              "field5": "1001", "field6": "0", "field7": "17", "field8": "1",
              "status": "dhtOK_dsOK_up1234"}
info = client.publish("channels/%d/publish" % CHANNEL_A, payload_a, qos=0)
info.wait_for_publish(10)
print("[%s] publie : %s" % (now(), payload_a))
ok_a = False
for attempt in (1, 2):
    time.sleep(5)
    code, body = http_get_last_a()
    print("[%s] lecture last.json (essai %d) : HTTP %s" % (now(), attempt, code))
    if code == 200:
        import json
        try:
            feed = json.loads(body)
        except ValueError:
            print("   reponse non JSON :", body[:200])
            continue
        diffs = {k: (v, feed.get(k)) for k, v in expected_a.items() if feed.get(k) != v}
        print("   created_at :", feed.get("created_at"), "| entry_id :", feed.get("entry_id"))
        for k in list(expected_a):
            print("   %-7s attendu=%-18s recu=%s" % (k, expected_a[k], feed.get(k)))
        ok_a = not diffs
        if ok_a:
            break
    else:
        print("   corps :", body[:200])
print("RESULTAT TEST A :", "OK (toutes les valeurs relues sont identiques)" if ok_a else "A VERIFIER")

# --- Test B1 : Flask ecrit une commande (HTTP) ; l'ESP32 la recoit-il en MQTT ?
print("\n=== TEST B1 : ecriture HTTP dans le canal B (avec field1), reception MQTT ? ===")
time.sleep(16)  # respecte les 15 s entre deux ecritures d'un meme canal (par prudence, A et B sont distincts)
with lock:
    idx = len(received)
t_write = time.perf_counter()
code, body = http_post_update({"field1": "1:on 30", "field2": "1234.5", "field3": "30", "field4": "1"})
print("[%s] ecriture HTTP : HTTP %s, corps : %s" % (now(), code, body[:300]))
msgs = wait_messages(30, idx)
print("RESULTAT TEST B1 : %d message(s) recu(s)" % len(msgs))
for t, topic, payload in msgs:
    print("   latence %.2f s | %s | %s" % (t - t_write, topic, payload))

# --- Test B2 : ecriture sans field1 ; un message arrive-t-il sur l'abonnement field1 ?
print("\n=== TEST B2 : ecriture HTTP dans le canal B SANS field1 (field2 seulement) ===")
time.sleep(16)
with lock:
    idx = len(received)
t_write = time.perf_counter()
code, body = http_post_update({"field2": "999.9"})
print("[%s] ecriture HTTP : HTTP %s, corps : %s" % (now(), code, body[:300]))
msgs = wait_messages(20, idx)
print("RESULTAT TEST B2 : %d message(s) recu(s)" % len(msgs))
for t, topic, payload in msgs:
    print("   latence %.2f s | %s | %s" % (t - t_write, topic, payload))

client.loop_stop()
client.disconnect()
print("\n=== Fin du test (duree %.0f s) ===" % (time.perf_counter() - T0))