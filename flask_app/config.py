"""Constantes de la Phase 5 (décisions de docs/PHASE5_documentation.md).

Aucun secret dans ce fichier : la clé de lecture du canal A est lue dans la variable
d'environnement dont le NOM est donné par ENV_READ_KEY, jamais écrite ici.
"""

# Canal A "Irrigation mesures" (ThingSpeak). Lecture par Flask en HTTP.
CHANNEL_A_ID = 3599077
ENV_READ_KEY = "TS_READ_KEY_A"

# Fenêtre de mesures (D44, D48, D49, D51)
WINDOW_SIZE = 15                 # D44, D48 : nombre de publications de la fenêtre
MIN_VALID_PER_VARIABLE = 10      # D48 : valeurs valides minimales par variable
MAX_AGE_NEWEST_S = 120           # D49 : âge maximal de la dernière entrée
MAX_SPAN_S = 600                 # D51 : écart maximal entre la plus ancienne et la plus récente entrée
CLOCK_SKEW_TOLERANCE_S = 10      # tolérance d'horloge pour un horodatage légèrement dans le futur

# Champs du canal A utilisés par le modèle : champ ThingSpeak -> nom de variable du modèle.
# Les noms et leur ordre sont ceux de ml_model/artifacts/model_card.json (feature_order).
FIELD_TO_FEATURE = {
    "field1": "air_temp_pre1h",
    "field2": "air_rh_pre1h",
    "field3": "soil_temp_pre1h",
    "field4": "soil_hum_pre1h",
}

# Lecture HTTP du canal A (étape 5.1.3)
THINGSPEAK_API_URL = "https://api.thingspeak.com"
FETCH_RESULTS = 20               # D53 : plus que WINDOW_SIZE, pour que les entrées écartées ne réduisent pas la fenêtre
FETCH_RESULTS_MIN = 1            # bornes du paramètre `results` de ThingSpeak
FETCH_RESULTS_MAX = 8000         # maximum documenté par ThingSpeak pour `results`

# Paramètre `timeout` de requests, en secondes. ATTENTION : ce n'est PAS une limite de durée totale
# de la requête. Une valeur unique s'applique à deux attentes distinctes : l'établissement de la
# connexion, et l'attente de données du serveur (aucun octet reçu pendant ce délai). Une réponse
# qui arrive très lentement, par petits morceaux, peut donc durer bien plus de 10 s au total.
HTTP_SOCKET_TIMEOUT_S = 10

# Décision d'arrosage (étape 5.2, décisions D45, D47, D48, D55 à D60)
SOIL_HUM_THRESHOLD = 20.0        # D55 : seuil sur la MOYENNE soil_hum_pre1h de la fenêtre ; arrosage si moyenne < seuil
COOLDOWN_S = 600                 # D58 (option A) : délai minimal entre deux commandes, modes auto et manuel, compté depuis l'heure enregistrée (D59) ; conservé même après un échec d'écriture confirmé
DURATION_MIN_S = 60              # D47 : durée de pompe pour la plus petite quantité apprise
DURATION_MAX_S = 300             # D47 : durée de pompe pour la plus grande quantité apprise
MODES = ("auto", "manual")       # D57 : le mode manuel ignore le seuil D55 mais pas D45 ni D58
