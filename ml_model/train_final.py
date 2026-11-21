"""Étape 2.4a : entraînement final du Random Forest (jeu A) et fiche descriptive du modèle.

Choix validé le 2026-11-21 : option 1 (Random Forest) avec le jeu de variables A.
Hyperparamètres identiques à ceux de l'évaluation (fixés d'avance, non réglés).

Exécution (depuis la racine du projet, environnement virtuel activé) :
    python -m ml_model.train_final

Ce script :
  1. relit le tableau d'entraînement (17 jours) et refait les 17 tours de validation du
     Random Forest A pour vérifier qu'il reproduit EXACTEMENT les prédictions déjà validées
     (ml_model/results/loo_predictions.csv). Si ce n'est pas le cas, il s'arrête sans rien
     sauvegarder ;
  2. entraîne le modèle final sur les 17 jours ;
  3. sauvegarde le modèle (joblib) et sa fiche (JSON) dans ml_model/artifacts/ ;
  4. recharge le modèle sauvegardé et vérifie qu'il donne les mêmes prédictions.

Il ne modifie AUCUN fichier de ml_model/results/ et ne calcule aucune nouvelle métrique de
performance.
"""
import json
import platform
import time
from datetime import datetime

import joblib
import numpy as np
import pandas as pd
import sklearn
from sklearn.ensemble import RandomForestRegressor

from ml_model.evaluate import (FEATURES_A, GROUP, HIGH_LEVERAGE_DAY, MAIN_SEED, RESULTS,
                               RF_PARAMS, ROOT, TABLE, TARGET, fail, load_table, sha256_of)

ARTIFACTS = ROOT / "ml_model" / "artifacts"
MODEL_FILE = ARTIFACTS / "rf_model_A.joblib"
CARD_FILE = ARTIFACTS / "model_card.json"
LOO_FILE = RESULTS / "loo_predictions.csv"
METRICS_FILE = RESULTS / "metrics.csv"
TOL = 1e-6   # tolérance (u.c.) pour la reproduction de l'évaluation

FEATURE_INFO = {
    "soil_hum_pre1h": ("humidité du sol, moyenne sur l'heure précédente",
                       "%RH (capteur Milesight EM500-SMTC, 20 cm)"),
    "soil_temp_pre1h": ("température du sol, moyenne sur l'heure précédente",
                        "°C (capteur Milesight EM500-SMTC, 20 cm)"),
    "air_temp_pre1h": ("température de l'air, moyenne sur l'heure précédente",
                       "°C (capteur Milesight EM500-CO2)"),
    "air_rh_pre1h": ("humidité de l'air, moyenne sur l'heure précédente",
                     "%RH (capteur Milesight EM500-CO2)"),
}

LIMITATIONS = [
    "Entraîné sur 17 jours d'une seule saison (2023), d'un seul site et d'une seule variété.",
    "La cible est la recommandation Irriframe appliquée à la ligne 1 (100 %), pas un besoin "
    "mesuré de la plante : le modèle l'approxime, il ne l'optimise pas.",
    "Non démontré meilleur que les références simples (moyenne, régression linéaire) : voir "
    "docs/PHASE2_results.md.",
    "Une prédiction reste toujours entre le minimum et le maximum des cibles d'entraînement "
    "(un Random Forest ne prédit pas hors de cette plage).",
    "Les entrées sont des MOYENNES SUR L'HEURE PRÉCÉDENTE, pas des lectures instantanées.",
    "Aucun signal de l'humidité du sol n'a été visible en exploration (rho de Spearman "
    "d'environ -0,1) : faire varier cette entrée peut ne pas changer, ou changer de façon "
    "non monotone, la quantité prédite.",
    "Le modèle estime une quantité sachant qu'on irrigue : il ne décide pas quand irriguer.",
    "Unité de la cible non résolue : unités du compteur (u.c.), jamais des litres.",
    "Résultats de simulation : aucune validation sur du matériel réel.",
]


def make_model():
    return RandomForestRegressor(**RF_PARAMS, random_state=MAIN_SEED)


def check_reproduces_evaluation(df):
    """Refait les 17 tours leave-one-day-out du RF A (graine 42) et les compare aux
    prédictions enregistrées par evaluate.py. Retourne (écart maximal, jour concerné)."""
    if not LOO_FILE.exists():
        fail(f"{LOO_FILE} introuvable. Lance d'abord : python -m ml_model.evaluate")
    ref = pd.read_csv(LOO_FILE)
    ref = ref[(ref["analysis"] == "17j") & (ref["model"] == "rf_A")
              & (ref["seed"] == MAIN_SEED)].set_index("day")["y_pred"]
    if len(ref) != 17 or set(ref.index) != set(df[GROUP]):
        fail("loo_predictions.csv ne contient pas les 17 jours attendus pour rf_A, graine 42.")
    diffs = {}
    for day in df[GROUP]:
        train = df[df[GROUP] != day]
        test = df[df[GROUP] == day]
        pred = make_model().fit(train[FEATURES_A], train[TARGET]).predict(test[FEATURES_A])[0]
        diffs[day] = abs(pred - ref[day])
    worst_day = max(diffs, key=diffs.get)
    return diffs[worst_day], worst_day


def evaluation_summary():
    """Lit les métriques déjà validées (metrics.csv) : rien n'est recalculé ni saisi à la main."""
    if not METRICS_FILE.exists():
        fail(f"{METRICS_FILE} introuvable. Lance d'abord : python notebooks\\06_results.py")
    m = pd.read_csv(METRICS_FILE)
    out = {}
    for analysis in ("17j", "16j"):
        out[analysis] = {}
        for model in ("mean", "linear", "rf_A"):
            row = m[(m["analysis"] == analysis) & (m["model"] == model)]
            if len(row) != 1:
                fail(f"metrics.csv : ligne {analysis}/{model} absente ou en double.")
            out[analysis][model] = {"MAE": round(float(row["MAE"].iloc[0]), 1),
                                    "R2": round(float(row["R2"].iloc[0]), 3)}
    rule_met = all(out[a]["rf_A"]["MAE"] < out[a]["mean"]["MAE"]
                   and out[a]["rf_A"]["MAE"] < out[a]["linear"]["MAE"] for a in out)
    return out, rule_met


def main():
    t0 = time.time()
    df = load_table()
    X, y = df[FEATURES_A], df[TARGET]
    print(f"Tableau lu : {len(df)} jours, du {df[GROUP].min()} au {df[GROUP].max()}")
    print(f"Empreinte SHA-256 du tableau : {sha256_of(TABLE)[:16]}...")
    print(f"Variables du jeu A (ordre du modèle) : {FEATURES_A}")

    # ------------------------------------------------ Contrôle 1 : même pipeline que l'évaluation
    print("\n=== Contrôle 1 : le pipeline reproduit l'évaluation déjà validée ===")
    worst, worst_day = check_reproduces_evaluation(df)
    print(f"17 tours refaits (rf_A, graine {MAIN_SEED}). Écart maximal avec "
          f"loo_predictions.csv : {worst:.2e} u.c. (jour {worst_day}, tolérance {TOL:.0e})")
    if worst > TOL:
        fail("le pipeline ne reproduit pas l'évaluation validée (versions des bibliothèques "
             "différentes ?). Aucun modèle n'a été sauvegardé : envoie-moi cette sortie.")
    print("OK : les prédictions de l'évaluation sont reproduites.")

    # ------------------------------------------------ Entraînement final sur les 17 jours
    print("\n=== Entraînement final ===")
    model = make_model().fit(X, y)
    pred = model.predict(X)
    if not np.array_equal(pred, make_model().fit(X, y).predict(X)):
        fail("deux entraînements identiques donnent des prédictions différentes.")
    print(f"Entraîné sur {len(df)} jours ({HIGH_LEVERAGE_DAY} inclus), "
          f"{model.n_estimators} arbres, min_samples_leaf={model.min_samples_leaf}, "
          f"random_state={MAIN_SEED}")
    print("Déterminisme : deux entraînements successifs donnent les mêmes prédictions : OK")
    print(f"Prédictions sur les jours d'entraînement : de {pred.min():.0f} à {pred.max():.0f} u.c. "
          f"(cibles vues : de {y.min():.0f} à {y.max():.0f})")
    print(f"Erreur moyenne sur ces mêmes jours : {np.mean(np.abs(pred - y)):.0f} u.c. "
          "-> CE N'EST PAS UNE MESURE DE PERFORMANCE (le modèle a vu ces jours) ;")
    print("   la performance est celle du leave-one-day-out : voir PHASE2_results.md.")

    # ------------------------------------------------ Sauvegarde et rechargement
    ARTIFACTS.mkdir(parents=True, exist_ok=True)
    joblib.dump(model, MODEL_FILE, compress=3)
    reloaded = joblib.load(MODEL_FILE)
    if not np.array_equal(reloaded.predict(X), pred):
        fail("le modèle rechargé ne donne pas les mêmes prédictions que le modèle d'origine.")
    if list(reloaded.feature_names_in_) != FEATURES_A:
        fail("l'ordre ou les noms des variables du modèle rechargé sont incorrects.")
    print(f"\nModèle sauvegardé : {MODEL_FILE.relative_to(ROOT)} "
          f"({MODEL_FILE.stat().st_size / 1024:.0f} Ko)")
    print("Rechargé : mêmes prédictions, mêmes noms et même ordre de variables : OK")

    # ------------------------------------------------ Fiche du modèle
    evaluation, rule_met = evaluation_summary()
    inputs = []
    for name in FEATURES_A:
        col = df[name]
        description, unit = FEATURE_INFO[name]
        inputs.append({"name": name, "description": description, "unit": unit,
                       "train_min": float(col.min()), "train_max": float(col.max()),
                       "train_mean": float(col.mean()), "train_std": float(col.std())})
    card = {
        "created": datetime.now().isoformat(timespec="seconds"),
        "step": "2.4a - entraînement final, jeu A, 17 jours",
        "decision": "Option 1 (Random Forest) avec le jeu A, validée le 2026-11-21",
        "model": {
            "class": "sklearn.ensemble.RandomForestRegressor",
            "file": MODEL_FILE.relative_to(ROOT).as_posix(),
            "file_sha256": sha256_of(MODEL_FILE),
            "file_size_bytes": MODEL_FILE.stat().st_size,
            "params_fixed_in_advance": RF_PARAMS,
            "random_state": MAIN_SEED,
            "all_params": {k: str(v) for k, v in model.get_params().items()},
        },
        "feature_order": FEATURES_A,
        "inputs": inputs,
        "inference_requirements": (
            "Appeler predict avec un DataFrame dont les colonnes portent exactement les noms "
            "de feature_order, dans cet ordre. Les entrées sont des moyennes sur l'heure "
            "précédente. Entrées en dehors de [train_min, train_max] : hors domaine de validité."),
        "output": {
            "name": TARGET,
            "meaning": "volume apporté à la ligne 1 (100 % de la recommandation Irriframe) "
                       "par journée d'irrigation",
            "unit": "unités du compteur (u.c.)",
            "unit_status": "NON RESOLU : ne jamais présenter comme des litres",
            "train_min": float(y.min()), "train_max": float(y.max()),
            "train_mean": float(y.mean()), "train_median": float(y.median()),
        },
        "training_data": {
            "table": TABLE.relative_to(ROOT).as_posix(),
            "sha256": sha256_of(TABLE),
            "n_days": int(len(df)),
            "first_day": str(df[GROUP].min()), "last_day": str(df[GROUP].max()),
            "includes_high_leverage_day": HIGH_LEVERAGE_DAY,
            "source": "doi:10.17632/35wh56287y.2 (Belli et al., Mendeley Data V2)",
        },
        "evaluation_reference": {
            "protocol": "leave-one-day-out, graine 42 (ml_model/results/metrics.csv)",
            "results_mae_and_r2": evaluation,
            "rule_of_reading_met": rule_met,
            "reading": ("règle de lecture satisfaite" if rule_met else
                        "règle de lecture NON satisfaite : modèle non démontré meilleur que "
                        "les références (voir docs/PHASE2_results.md)"),
        },
        "reproduction_check": {
            "compared_with": LOO_FILE.relative_to(ROOT).as_posix(),
            "days_checked": int(len(df)),
            "max_abs_diff_u_c": float(worst),
            "tolerance_u_c": TOL,
        },
        "versions": {"python": platform.python_version(), "numpy": np.__version__,
                     "pandas": pd.__version__, "scikit-learn": sklearn.__version__,
                     "joblib": joblib.__version__},
        "intended_use": ("Estimer une quantité d'eau recommandée par cycle dans le système "
                         "d'irrigation SIMULÉ (ESP32 Wokwi, ThingSpeak, Flask)."),
        "limitations": LIMITATIONS,
    }
    with open(CARD_FILE, "w", encoding="utf-8") as f:
        json.dump(card, f, ensure_ascii=False, indent=2)
    print(f"Fiche du modèle : {CARD_FILE.relative_to(ROOT)}")

    print("\n=== Domaine de validité enregistré (jours d'entraînement) ===")
    for item in inputs:
        print(f"  {item['name']:<16} de {item['train_min']:7.2f} à {item['train_max']:7.2f}  "
              f"({item['unit'].split(' (')[0]})")
    print(f"  {TARGET} (cible) de {y.min():.0f} à {y.max():.0f} u.c.")
    print(f"\nLecture de l'évaluation : {card['evaluation_reference']['reading']}")
    print(f"Durée : {time.time() - t0:.0f} s. Aucun fichier de ml_model/results/ n'a été modifié.")


if __name__ == "__main__":
    main()