"""Étape 2.4b : prédiction avec contrôle du domaine de validité.

Utilisation (depuis la racine du projet) :
    from ml_model.predict import Predictor
    p = Predictor()
    r = p.predict({"soil_hum_pre1h": 20.0, "soil_temp_pre1h": 24.0,
                   "air_temp_pre1h": 30.0, "air_rh_pre1h": 50.0})
    r["volume_counter_units"], r["in_domain"], r["out_of_domain"]

Ou en ligne de commande :
    python -m ml_model.predict --soil-hum 20 --soil-temp 24 --air-temp 30 --air-rh 50

Principes :
  * une entrée hors du domaine d'entraînement [train_min, train_max] est SIGNALÉE
    (in_domain=False, liste des variables concernées), jamais corrigée en silence ;
  * avec strict=True, une entrée hors domaine lève OutOfDomainError ;
  * une valeur manquante, non finie, ou une variable absente/en trop est toujours refusée ;
  * le modèle chargé doit correspondre à la fiche (empreinte SHA-256), sinon refus ;
  * la sortie est en unités du compteur (u.c.), jamais en litres.
"""
import argparse
import hashlib
import json
import math
from pathlib import Path

import joblib
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
ARTIFACTS = ROOT / "ml_model" / "artifacts"
CARD_FILE = ARTIFACTS / "model_card.json"


class PredictionError(ValueError):
    """Entrée invalide (variable manquante, en trop, non numérique ou non finie)."""


class OutOfDomainError(PredictionError):
    """Entrée en dehors du domaine d'entraînement (mode strict)."""


class Predictor:
    def __init__(self, card_file=CARD_FILE):
        card_file = Path(card_file)
        if not card_file.exists():
            raise FileNotFoundError(f"{card_file} introuvable. Lance : python -m ml_model.train_final")
        self.card = json.loads(card_file.read_text(encoding="utf-8"))
        model_file = ROOT / self.card["model"]["file"]
        if not model_file.exists():
            raise FileNotFoundError(f"{model_file} introuvable.")
        if hashlib.sha256(model_file.read_bytes()).hexdigest() != self.card["model"]["file_sha256"]:
            raise RuntimeError("le fichier du modèle ne correspond pas à la fiche (empreinte "
                               "SHA-256 différente) : modèle modifié ou fiche périmée.")
        self.model = joblib.load(model_file)
        self.features = list(self.card["feature_order"])
        if list(self.model.feature_names_in_) != self.features:
            raise RuntimeError("l'ordre des variables du modèle diffère de la fiche.")
        self.domain = {i["name"]: (i["train_min"], i["train_max"]) for i in self.card["inputs"]}
        self.target = self.card["output"]["name"]

    def _validate(self, inputs):
        if not isinstance(inputs, dict):
            raise PredictionError("les entrées doivent être un dictionnaire {variable: valeur}.")
        manquantes = [f for f in self.features if f not in inputs]
        en_trop = [k for k in inputs if k not in self.features]
        if manquantes or en_trop:
            raise PredictionError(f"variables manquantes : {manquantes} ; en trop : {en_trop} ; "
                                  f"attendu : {self.features}")
        values = {}
        for f in self.features:
            v = inputs[f]
            if isinstance(v, bool) or not isinstance(v, (int, float)):
                raise PredictionError(f"{f} : valeur non numérique ({v!r}).")
            if not math.isfinite(v):
                raise PredictionError(f"{f} : valeur manquante ou non finie ({v!r}).")
            values[f] = float(v)
        return values

    def predict(self, inputs, strict=False):
        values = self._validate(inputs)
        out_of_domain = {}
        for f, v in values.items():
            lo, hi = self.domain[f]
            if v < lo or v > hi:
                out_of_domain[f] = {"value": v, "train_min": lo, "train_max": hi}
        if out_of_domain and strict:
            raise OutOfDomainError(f"hors domaine d'entraînement : {out_of_domain}")
        row = pd.DataFrame([values], columns=self.features)   # ordre exact du modèle
        y = float(self.model.predict(row)[0])
        return {
            self.target: y,
            "unit": "u.c. (unités du compteur, NON converties en litres)",
            "in_domain": not out_of_domain,
            "out_of_domain": out_of_domain,
            "inputs": values,
        }


def main():
    ap = argparse.ArgumentParser(description="Prédiction du volume par le Random Forest (jeu A)")
    ap.add_argument("--soil-hum", type=float, required=True, help="humidité du sol, %%RH (moy. 1 h)")
    ap.add_argument("--soil-temp", type=float, required=True, help="température du sol, °C (moy. 1 h)")
    ap.add_argument("--air-temp", type=float, required=True, help="température de l'air, °C (moy. 1 h)")
    ap.add_argument("--air-rh", type=float, required=True, help="humidité de l'air, %%RH (moy. 1 h)")
    ap.add_argument("--strict", action="store_true", help="refuser les entrées hors domaine")
    a = ap.parse_args()
    p = Predictor()
    try:
        r = p.predict({"soil_hum_pre1h": a.soil_hum, "soil_temp_pre1h": a.soil_temp,
                       "air_temp_pre1h": a.air_temp, "air_rh_pre1h": a.air_rh}, strict=a.strict)
    except PredictionError as e:
        print("REFUSÉ :", e)
        raise SystemExit(1)
    print(f"Volume prédit : {r[p.target]:.0f} u.c. (unités du compteur, pas des litres)")
    if r["in_domain"]:
        print("Entrées dans le domaine d'entraînement : OK")
    else:
        print("ATTENTION : entrées HORS du domaine d'entraînement, prédiction peu fiable :")
        for f, d in r["out_of_domain"].items():
            print(f"  {f} = {d['value']} (entraîné sur {d['train_min']:.2f} à {d['train_max']:.2f})")


if __name__ == "__main__":
    main()