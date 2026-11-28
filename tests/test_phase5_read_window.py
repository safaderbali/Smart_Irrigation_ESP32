"""Tests hors ligne des fonctions pures de tools/phase5_read_window.py (étape 5.1.3).

Le script est chargé par son chemin (tools/ n'est pas un paquet). Aucun réseau, aucun modèle.
"""
import importlib.util
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from flask_app import config
from flask_app.window import compute_window

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("phase5_read_window", ROOT / "tools" / "phase5_read_window.py")
script = importlib.util.module_from_spec(spec)
spec.loader.exec_module(script)

NOW = datetime(2026, 11, 28, 12, 0, 0, tzinfo=timezone.utc)
CARD = {"inputs": [
    {"name": "soil_hum_pre1h", "train_min": 13.89, "train_max": 29.84},
    {"name": "soil_temp_pre1h", "train_min": 19.70, "train_max": 27.32},
    {"name": "air_temp_pre1h", "train_min": 24.50, "train_max": 37.48},
    {"name": "air_rh_pre1h", "train_min": 36.08, "train_max": 66.08},
]}


def feeds(n=15, **override):
    out = []
    for k in range(n):
        age = 10 + (n - 1 - k) * 20
        e = {"created_at": (NOW - timedelta(seconds=age)).strftime("%Y-%m-%dT%H:%M:%SZ"),
             "entry_id": str(100 + k), "field1": "33.0", "field2": "47.0",
             "field3": "23.5", "field4": "18.0"}
        e.update(override)
        out.append(e)
    return out


def test_domaine_dans_le_domaine():
    means = {"soil_hum_pre1h": 18.0, "soil_temp_pre1h": 23.5, "air_temp_pre1h": 33.0, "air_rh_pre1h": 47.0}
    rows = script.domain_report(means, CARD)
    assert [r[0] for r in rows] == ["soil_hum_pre1h", "soil_temp_pre1h", "air_temp_pre1h", "air_rh_pre1h"]
    assert all(r[4] for r in rows)


def test_domaine_hors_domaine_et_bornes_incluses():
    means = {"soil_hum_pre1h": 13.89, "soil_temp_pre1h": 33.0, "air_temp_pre1h": 24.49, "air_rh_pre1h": 66.08}
    ok = {r[0]: r[4] for r in script.domain_report(means, CARD)}
    assert ok == {"soil_hum_pre1h": True, "soil_temp_pre1h": False,
                  "air_temp_pre1h": False, "air_rh_pre1h": True}


def test_domaine_sans_moyennes():
    rows = script.domain_report(None, CARD)
    assert all(r[1] is None and r[4] is False for r in rows)


def test_rapport_fenetre_exploitable_dans_le_domaine():
    r = compute_window(feeds(), NOW)
    text = script.format_report(r, CARD, script.newest_raw(feeds()))
    assert "FENÊTRE EXPLOITABLE" in text and "HORS DOMAINE" not in text
    assert "soil_hum_pre1h = 18.00" in text and "dans le domaine" in text
    assert "aucun modèle appelé, aucune commande" in text


def test_rapport_signale_le_hors_domaine():
    r = compute_window(feeds(field3="33.0"), NOW)
    text = script.format_report(r, CARD)
    assert "FENÊTRE EXPLOITABLE" in text            # la fenêtre est valide, c'est D45 (5.2) qui bloquera
    assert "soil_temp_pre1h = 33.00" in text and "HORS DOMAINE" in text


def test_rapport_fenetre_refusee_affiche_les_raisons():
    r = compute_window(feeds(n=14), NOW)
    text = script.format_report(r, CARD)
    assert "FENÊTRE REFUSÉE" in text and "incomplète" in text
    assert "Moyennes" not in text


def test_rapport_liste_vide():
    r = compute_window([], NOW)
    text = script.format_report(r, CARD)
    assert "FENÊTRE REFUSÉE" in text and "aucune entrée exploitable" in text


def test_entree_brute_la_plus_recente():
    f = feeds()
    f.append({"entry_id": "x"})
    f.append("texte")
    raw = script.newest_raw(f)
    assert raw["entry_id"] == "114"
    assert script.newest_raw([]) is None
    assert script.newest_raw([{"entry_id": "abc"}]) is None


def test_la_fiche_reelle_contient_les_quatre_entrees():
    card = json.loads((ROOT / "ml_model" / "artifacts" / "model_card.json").read_text(encoding="utf-8"))
    names = {i["name"] for i in card["inputs"]}
    assert names == set(config.FIELD_TO_FEATURE.values())


def test_le_script_n_appelle_ni_modele_ni_commande():
    text = (ROOT / "tools" / "phase5_read_window.py").read_text(encoding="utf-8")
    code = "\n".join(l for l in text.splitlines() if not l.lstrip().startswith(("#", '"""')))
    for interdit in ("Predictor", "joblib", "requests.post", ".post(", "channels/3599084", "CHANNEL_B"):
        assert interdit not in code
