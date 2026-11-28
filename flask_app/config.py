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
