"""Étape 2.1 : validation leave-one-day-out (LODO).

Ce script ajuste les modèles du protocole validé et enregistre leurs prédictions
HORS ENTRAÎNEMENT. Il ne calcule pas de verdict et ne sauvegarde AUCUN modèle final.

Exécution (depuis la racine du projet, environnement virtuel activé) :
    python -m ml_model.evaluate

Modèles (protocole validé) :
    mean    : prédit la moyenne des jours d'entraînement
    linear  : régression linéaire sur la température max de l'air (24 h)
    rf_A    : Random Forest, 4 variables instantanées
    rf_B    : Random Forest, 4 variables instantanées + 2 agrégats 24 h

Analyses :
    17j : les 17 jours
    16j : sans le 21 juillet (retiré de l'entraînement ET du test)

Sorties dans ml_model/results/ :
    loo_predictions.csv : une ligne par (analyse, modèle, graine, jour testé)
    run_params.json     : paramètres, versions, empreinte du fichier de données
"""
import hashlib
import json
import platform
import sys
import time
from datetime import datetime
from pathlib import Path

import numpy as np
import pandas as pd
import sklearn
from sklearn.ensemble import RandomForestRegressor
from sklearn.linear_model import LinearRegression
from sklearn.metrics import r2_score
from sklearn.model_selection import LeaveOneGroupOut

ROOT = Path(__file__).resolve().parents[1]
TABLE = ROOT / "dataset" / "processed" / "training_table_line1.csv"
RESULTS = ROOT / "ml_model" / "results"

# ---------------------------------------------------------------- Protocole validé
TARGET = "volume_counter_units"      # unité d'origine du compteur (u.c.), NON convertie
GROUP = "day"                         # un jour = un groupe = un exemple
FEATURES_A = ["soil_hum_pre1h", "soil_temp_pre1h", "air_temp_pre1h", "air_rh_pre1h"]
FEATURES_B = FEATURES_A + ["air_temp_max_24h", "air_rh_mean_24h"]
BASELINE_FEATURE = "air_temp_max_24h"
HIGH_LEVERAGE_DAY = "2023-07-21"

RF_PARAMS = {"n_estimators": 500, "min_samples_leaf": 2}   # fixés d'avance, non réglés
MAIN_SEED = 42
STABILITY_SEEDS = [1, 2, 3, 4]        # robustesse uniquement, jamais pour choisir

SPECS = [
    {"name": "mean", "kind": "mean", "features": [], "seeds": [None]},
    {"name": "linear", "kind": "linear", "features": [BASELINE_FEATURE], "seeds": [None]},
    {"name": "rf_A", "kind": "rf", "features": FEATURES_A,
     "seeds": [MAIN_SEED] + STABILITY_SEEDS},
    {"name": "rf_B", "kind": "rf", "features": FEATURES_B,
     "seeds": [MAIN_SEED] + STABILITY_SEEDS},
]


def fail(message):
    print("ERREUR :", message)
    sys.exit(1)


def sha256_of(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def load_table():
    """Lit le tableau d'entraînement et vérifie qu'il correspond à la Phase 1."""
    if not TABLE.exists():
        fail(f"{TABLE} introuvable. Lance d'abord : python -m ml_model.build_training_table")
    df = pd.read_csv(TABLE)

    manquantes = ({GROUP, TARGET, "flag_high_leverage"} | set(FEATURES_B)) - set(df.columns)
    if manquantes:
        fail(f"colonnes absentes du tableau : {sorted(manquantes)}")

    # Le drapeau peut être relu comme texte : on le convertit explicitement
    flag = df["flag_high_leverage"]
    if flag.dtype == object:
        flag = flag.map({"True": True, "False": False})
    df["flag_high_leverage"] = flag.astype(bool)

    if len(df) != 17:
        fail(f"{len(df)} lignes au lieu de 17 attendues. Ne pas continuer sans vérifier.")
    if df[GROUP].duplicated().any():
        fail("jours en double : un jour doit correspondre à un seul exemple.")
    if df[FEATURES_B + [TARGET]].isna().any().any():
        fail("valeurs manquantes dans les variables ou la cible.")
    hauts = df.loc[df["flag_high_leverage"], GROUP].tolist()
    if hauts != [HIGH_LEVERAGE_DAY]:
        fail(f"jours marqués à fort effet de levier : {hauts}, attendu : ['{HIGH_LEVERAGE_DAY}'].")
    return df.sort_values(GROUP).reset_index(drop=True)


def fit_predict(spec, train, test, seed):
    """Ajuste le modèle sur `train` uniquement et prédit `test`."""
    y_train = train[TARGET].to_numpy()
    if spec["kind"] == "mean":
        return np.full(len(test), y_train.mean())
    X_train, X_test = train[spec["features"]], test[spec["features"]]
    if spec["kind"] == "linear":
        return LinearRegression().fit(X_train, y_train).predict(X_test)
    model = RandomForestRegressor(**RF_PARAMS, random_state=seed)
    return model.fit(X_train, y_train).predict(X_test)


def run_analysis(df, analysis):
    """Leave-one-day-out : un tour par jour, le jour testé n'est jamais vu à l'entraînement."""
    rows = []
    y = df[TARGET].to_numpy()
    groups = df[GROUP].to_numpy()
    for train_idx, test_idx in LeaveOneGroupOut().split(df, y, groups):
        train, test = df.iloc[train_idx], df.iloc[test_idx]
        if not set(train[GROUP]).isdisjoint(set(test[GROUP])):
            fail("fuite détectée : un jour est à la fois dans l'entraînement et dans le test.")
        for spec in SPECS:
            for seed in spec["seeds"]:
                pred = fit_predict(spec, train, test, seed)
                for day, y_true, y_pred in zip(test[GROUP], test[TARGET], pred):
                    rows.append({
                        "analysis": analysis, "model": spec["name"], "seed": seed,
                        "day": day, "y_true": y_true, "y_pred": y_pred,
                        "abs_error": abs(y_true - y_pred),
                        "n_train": len(train),
                        "train_target_min": train[TARGET].min(),
                        "train_target_max": train[TARGET].max(),
                    })
    return rows


def main():
    t0 = time.time()
    df = load_table()
    print(f"Tableau lu : {len(df)} jours, du {df[GROUP].min()} au {df[GROUP].max()}")
    print(f"Empreinte SHA-256 du tableau : {sha256_of(TABLE)[:16]}...")

    analyses = {"17j": df, "16j": df[~df["flag_high_leverage"]].reset_index(drop=True)}
    rows = []
    for name, data in analyses.items():
        t1 = time.time()
        rows += run_analysis(data, name)
        print(f"Analyse {name} : {len(data)} jours, terminée en {time.time() - t1:.0f} s")
    res = pd.DataFrame(rows)

    # ---------------------------------------------------------- Contrôles automatiques
    attendu = 17 * (2 + 2 * 5) + 16 * (2 + 2 * 5)
    print("\n=== Contrôles ===")
    print(f"Lignes de prédictions : {len(res)} (attendu : {attendu})")
    if len(res) != attendu:
        fail("nombre de lignes inattendu.")
    if not np.isfinite(res["y_pred"]).all():
        fail("prédictions non finies.")
    print("Toutes les prédictions sont finies : OK")

    hors = res[(res["y_pred"] < res["train_target_min"] - 1e-6)
               | (res["y_pred"] > res["train_target_max"] + 1e-6)]
    print(f"Prédictions hors de [min, max] des cibles d'entraînement : {len(hors)} (attendu : 0)")
    if len(hors) != 0:
        fail("une prédiction sort de la plage des cibles vues : vérifier.")

    # La référence « moyenne » a un R² connu d'avance en leave-one-out : 1 - (n/(n-1))^2
    for name, data in analyses.items():
        m = res[(res["analysis"] == name) & (res["model"] == "mean")]
        n = len(data)
        r2 = r2_score(m["y_true"], m["y_pred"])
        theorique = 1 - (n / (n - 1)) ** 2
        print(f"R² de la référence moyenne, {name} : {r2:.4f} (théorique : {theorique:.4f})")
        if abs(r2 - theorique) > 1e-9:
            fail("le R² de la référence moyenne ne correspond pas à la valeur théorique.")

    # ---------------------------------------------------------- Aperçu (graine principale)
    print("\n=== Prédictions hors entraînement, analyse 17j, graine 42 (u.c.) ===")
    apercu = res[(res["analysis"] == "17j") & (res["seed"].isna() | (res["seed"] == MAIN_SEED))]
    tab = apercu.pivot_table(index="day", columns="model", values="y_pred").round(0)
    tab.insert(0, "reel", df.set_index(GROUP)[TARGET])
    print(tab[["reel", "mean", "linear", "rf_A", "rf_B"]].to_string())

    # ---------------------------------------------------------- Sauvegarde
    RESULTS.mkdir(parents=True, exist_ok=True)
    res.to_csv(RESULTS / "loo_predictions.csv", index=False)

    rf_exemple = RandomForestRegressor(**RF_PARAMS, random_state=MAIN_SEED).get_params()
    params = {
        "created": datetime.now().isoformat(timespec="seconds"),
        "step": "2.1 - leave-one-day-out (aucun modèle final sauvegardé)",
        "training_table": str(TABLE.relative_to(ROOT)),
        "training_table_sha256": sha256_of(TABLE),
        "n_days": int(len(df)),
        "target": TARGET,
        "target_unit_status": "NON RESOLU : unités du compteur (u.c.), jamais des litres",
        "analyses": {"17j": "tous les jours", "16j": f"sans {HIGH_LEVERAGE_DAY}"},
        "features_A": FEATURES_A,
        "features_B": FEATURES_B,
        "baseline_linear_feature": BASELINE_FEATURE,
        "rf_params_fixed_in_advance": RF_PARAMS,
        "rf_all_params_seed42": {k: str(v) for k, v in rf_exemple.items()},
        "main_seed": MAIN_SEED,
        "stability_seeds": STABILITY_SEEDS,
        "versions": {"python": platform.python_version(), "numpy": np.__version__,
                     "pandas": pd.__version__, "scikit-learn": sklearn.__version__},
        "duration_seconds": round(time.time() - t0, 1),
    }
    with open(RESULTS / "run_params.json", "w", encoding="utf-8") as f:
        json.dump(params, f, ensure_ascii=False, indent=2)

    print(f"\nFichiers écrits dans {RESULTS}")
    print(f"Durée totale : {time.time() - t0:.0f} s")
    print("Aucune métrique de performance des modèles n'est calculée ici (étape 2.2).")
    print("Le R² de la référence moyenne n'était qu'un contrôle du bon fonctionnement.")


if __name__ == "__main__":
    main()