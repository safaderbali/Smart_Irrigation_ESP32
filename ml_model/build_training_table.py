"""Construit le tableau d'entraînement final (Phase 1) et le tableau de sensibilité.

Exécution (depuis la racine du projet, environnement virtuel activé) :
    python -m ml_model.build_training_table

Aucun entraînement n'est effectué ici : ce script ne fait que préparer les données.
"""
import json
import os
from datetime import datetime
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
os.chdir(ROOT)   # le chargeur de données cherche dataset/raw depuis le dossier courant

from ml_model.data_loading import load_all
from ml_model.events import build_episode_table

# ---------------------------------------------------------------- Décisions validées
TOL = 48                         # journée d'irrigation : jusqu'à 48 relevés stables (~8 h)
MIN_VOLUME = 100                 # en dessous : bruit de compteur, pas un cycle
FIRST_VALID_DAY = "2023-07-11"   # le 10/07 est un jour de transition (exclu)
HIGH_LEVERAGE_DAYS = ["2023-07-21"]   # gardé, mais marqué pour l'analyse avec/sans

TARGET = "volume_counter_units"  # unité ORIGINALE du compteur : AUCUNE conversion en litres
FEATURES_INSTANT = ["soil_hum_pre1h", "soil_temp_pre1h", "air_temp_pre1h", "air_rh_pre1h"]
FEATURES_24H = FEATURES_INSTANT + ["air_temp_max_24h", "air_rh_mean_24h"]

KEEP = (["day", "line", "start", "end", TARGET, "duration_min",
         "n_increase", "n_stable_inside", "max_gap_s"]
        + FEATURES_24H
        + ["n_soil_pre1h", "n_air_pre1h", "n_air_24h", "regime_factor", "flag_high_leverage"])

OUT = ROOT / "dataset" / "processed"

# ---------------------------------------------------------------- 1. Extraction
water, soil, env = load_all(verbose=False)
t = build_episode_table(water, soil, env, TOL)
t["day"] = t["start"].dt.strftime("%Y-%m-%d")     # date locale (Europe/Rome)
t = t.rename(columns={"volume": TARGET})

# ---------------------------------------------------------------- 2. Sélection
print("Épisodes par ligne, étape par étape :")
print("  tous                      :", t.groupby("line").size().to_dict())
base = t[t["day"] >= FIRST_VALID_DAY]
print(f"  jour >= {FIRST_VALID_DAY}      :", base.groupby("line").size().to_dict())
exclus = base[base[TARGET] < MIN_VOLUME]
print(f"  exclus (volume < {MIN_VOLUME})    :")
print(exclus[["line", "day", TARGET]].to_string(index=False) if len(exclus) else "    aucun")
base = base[base[TARGET] >= MIN_VOLUME].copy()
print("  retenus                   :", base.groupby("line").size().to_dict())
base["flag_high_leverage"] = base["day"].isin(HIGH_LEVERAGE_DAYS)

train = (base[base["line"] == 1][KEEP]
         .sort_values("start").reset_index(drop=True))
sens = base[base["line"].isin([2, 3])][KEEP].sort_values(["line", "start"]).reset_index(drop=True)
# Équivalent ligne 1 : indicatif seulement, car les facteurs 0.6 et 0.3 sont NOMINAUX
sens["volume_line1_equivalent_nominal"] = sens[TARGET] / sens["regime_factor"]

# ---------------------------------------------------------------- 3. Contrôles
print("\n=== Contrôles du tableau d'entraînement (ligne 1) ===")
print("Nombre d'exemples :", len(train), "(attendu : 17)")
if len(train) != 17:
    print("ATTENTION : le nombre attendu était 17. Ne pas continuer sans vérifier.")
doublons = int(train["day"].duplicated().sum())
print("Jours en double :", doublons, "(doit être 0 : un jour = un exemple)")
print("Période :", train["day"].min(), "->", train["day"].max())
print("\nValeurs manquantes :")
print(train[FEATURES_24H + [TARGET]].isna().sum().to_string())
print("\nCouverture des mesures (min sur les exemples) :")
print("  relevés de sol sur 1 h :", int(train["n_soil_pre1h"].min()), "(attendu ~6)")
print("  relevés d'air sur 1 h  :", int(train["n_air_pre1h"].min()), "(attendu ~6)")
print("  relevés d'air sur 24 h :", int(train["n_air_24h"].min()), "(attendu ~144)")
print("\nCible (unités du compteur), tous les exemples :")
print(train[TARGET].describe().round(1).to_string())
print("\nCible sans les jours à fort effet de levier :")
print(train.loc[~train["flag_high_leverage"], TARGET].describe().round(1).to_string())
print("\nVariables d'entrée :")
print(train[FEATURES_24H].describe().round(2).T[["count", "mean", "std", "min", "max"]].to_string())
print("\nTableau de sensibilité (lignes 2 et 3) :", sens.groupby("line").size().to_dict())

# ---------------------------------------------------------------- 4. Sauvegarde
OUT.mkdir(parents=True, exist_ok=True)
train.to_csv(OUT / "training_table_line1.csv", index=False)
sens.to_csv(OUT / "sensitivity_table_lines23.csv", index=False)

meta = {
    "created": datetime.now().isoformat(timespec="seconds"),
    "source": "doi:10.17632/35wh56287y.2 (Mendeley Data), Stuard, Parma, 2023",
    "target": TARGET,
    "target_definition": ("volume apporté à la ligne 1 (100 % de la recommandation Irriframe) "
                          "par journée d'irrigation"),
    "unit_status": "NON RESOLU",
    "unit_note": ("Les auteurs déclarent des m3, mais les valeurs sont des entiers allant jusqu'à "
                  "38280. Unité conservée telle quelle : ne PAS convertir en litres tant que les "
                  "auteurs n'ont pas confirmé."),
    "event_tolerance_readings": TOL,
    "min_volume": MIN_VOLUME,
    "first_valid_day": FIRST_VALID_DAY,
    "high_leverage_days": HIGH_LEVERAGE_DAYS,
    "feature_sets": {"instant": FEATURES_INSTANT, "with_24h": FEATURES_24H},
    "n_training_examples": int(len(train)),
    "n_sensitivity_examples": int(len(sens)),
    "evaluation": "leave-one-day-out (un jour = un groupe)",
}
with open(OUT / "training_table_meta.json", "w", encoding="utf-8") as f:
    json.dump(meta, f, ensure_ascii=False, indent=2)

print("\nFichiers écrits dans", OUT)