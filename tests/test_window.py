"""Tests hors ligne de flask_app/window.py (étape 5.1). Aucun réseau, aucune clé."""
import copy
import json
import math
from datetime import datetime, timedelta, timezone, tzinfo
from pathlib import Path

import pytest

from flask_app import config
from flask_app.window import compute_window

NOW = datetime(2026, 11, 28, 12, 0, 0, tzinfo=timezone.utc)
BASE = {"field1": "33.0", "field2": "47.0", "field3": "23.5", "field4": "18.0"}


def iso(t):
    return t.strftime("%Y-%m-%dT%H:%M:%SZ")


def make_entries(n=15, newest_age_s=10, step_s=20, first_id=100, **override):
    """n entrées espacées de step_s secondes ; la plus récente a l'âge newest_age_s."""
    entries = []
    for k in range(n):
        age = newest_age_s + (n - 1 - k) * step_s
        e = {"created_at": iso(NOW - timedelta(seconds=age)), "entry_id": first_id + k}
        e.update(BASE)
        e.update({"field5": "1001", "field6": "0", "field7": "0", "field8": "0"})
        e.update(override)
        entries.append(e)
    return entries


def test_fenetre_complete_moyennes_et_correspondance_des_noms():
    entries = make_entries()
    for k, e in enumerate(entries):
        e["field4"] = str(10 + k)                      # 10..24 : moyenne 17
    r = compute_window(entries, NOW)
    assert r["ok"] and r["reasons"] == []
    assert r["means"]["air_temp_pre1h"] == pytest.approx(33.0)
    assert r["means"]["air_rh_pre1h"] == pytest.approx(47.0)
    assert r["means"]["soil_temp_pre1h"] == pytest.approx(23.5)
    assert r["means"]["soil_hum_pre1h"] == pytest.approx(17.0)
    assert r["counts"] == {n: 15 for n in config.FIELD_TO_FEATURE.values()}
    assert r["latest_valid"]["soil_hum_pre1h"] == 24.0
    assert r["n_entries"] == 15 and r["newest_entry_id"] == 114


def test_correspondance_avec_la_fiche_du_modele():
    card_file = Path(__file__).resolve().parents[1] / "ml_model" / "artifacts" / "model_card.json"
    card = json.loads(card_file.read_text(encoding="utf-8"))
    # l'ordre des colonnes est imposé à l'étape 5.2 ; ici, mêmes noms, sans doublon
    assert len(set(config.FIELD_TO_FEATURE.values())) == 4
    assert set(config.FIELD_TO_FEATURE.values()) == set(card["feature_order"])


def test_seules_les_15_dernieres_entrees_comptent():
    entries = make_entries(n=20, step_s=10, newest_age_s=5)   # 20 entrées sur 190 s
    for k, e in enumerate(entries):
        e["field1"] = "0.0" if k < 5 else "30.0"                # les 5 premières sortent de la fenêtre
    r = compute_window(entries, NOW)
    assert r["ok"] and r["n_entries"] == 15
    assert r["means"]["air_temp_pre1h"] == pytest.approx(30.0)


def test_champs_manquants_au_dessus_du_minimum_sont_ignores():
    entries = make_entries()
    for e in entries[:5]:                                      # 5 mesures d'air omises : 10 valides
        del e["field1"]
    r = compute_window(entries, NOW)
    assert r["ok"] and r["counts"]["air_temp_pre1h"] == 10
    assert r["means"]["air_temp_pre1h"] == pytest.approx(33.0)
    assert r["counts"]["air_rh_pre1h"] == 15


def test_champs_manquants_sous_le_minimum_refus():
    entries = make_entries()
    for e in entries[:6]:                                      # 9 valides : refus
        e["field3"] = None
    r = compute_window(entries, NOW)
    assert not r["ok"] and r["means"] is None and r["latest_valid"] is None
    assert any("soil_temp_pre1h" in m for m in r["reasons"])
    assert r["counts"]["soil_temp_pre1h"] == 9


def test_donnees_perimees_refus():
    r = compute_window(make_entries(newest_age_s=config.MAX_AGE_NEWEST_S + 1), NOW)
    assert not r["ok"] and any("périmées" in m for m in r["reasons"])


def test_limite_de_fraicheur_acceptee():
    r = compute_window(make_entries(newest_age_s=config.MAX_AGE_NEWEST_S), NOW)
    assert r["ok"]


def test_horodatage_dans_le_futur_hors_tolerance_refus():
    r = compute_window(make_entries(newest_age_s=-(config.CLOCK_SKEW_TOLERANCE_S + 5)), NOW)
    assert not r["ok"] and any("futur" in m for m in r["reasons"])


def test_horodatage_legerement_dans_le_futur_accepte():
    r = compute_window(make_entries(newest_age_s=-3), NOW)
    assert r["ok"]


def test_fenetre_trop_etalee_refus():
    # 15 entrées espacées de 60 s : 840 s d'écart, dernière entrée récente
    r = compute_window(make_entries(step_s=60), NOW)
    assert not r["ok"] and any("étalée" in m for m in r["reasons"])
    assert r["span_s"] == pytest.approx(840)


def test_etalement_a_la_limite_accepte():
    # 14 intervalles de 40 s = 560 s <= 600 s
    r = compute_window(make_entries(step_s=40), NOW)
    assert r["ok"] and r["span_s"] == pytest.approx(560)


def test_entrees_en_desordre_et_doublons():
    entries = make_entries()
    shuffled = list(reversed(entries)) + [copy.deepcopy(entries[3])]
    r = compute_window(shuffled, NOW)
    assert r["ok"] and r["n_entries"] == 15 and r["n_ignored"] == 1
    assert r["newest_entry_id"] == 114


def test_valeurs_textuelles_vides_nan_infinies_ne_comptent_pas():
    entries = make_entries()
    bad = ["", "  ", "abc", "nan", "NaN", "inf", "-inf", None]
    for e, b in zip(entries[:8], bad):
        e["field2"] = b
    r = compute_window(entries, NOW)
    assert r["counts"]["air_rh_pre1h"] == 7                    # 15 - 8
    assert not r["ok"]                                         # 7 < 10
    entries2 = make_entries()
    for e, b in zip(entries2[:5], bad):
        e["field2"] = b
    r2 = compute_window(entries2, NOW)
    assert r2["ok"] and r2["counts"]["air_rh_pre1h"] == 10
    assert math.isfinite(r2["means"]["air_rh_pre1h"])
    assert r2["means"]["air_rh_pre1h"] == pytest.approx(47.0)


def test_liste_vide():
    r = compute_window([], NOW)
    assert not r["ok"] and r["means"] is None and r["reasons"] == ["aucune entrée exploitable"]


def test_entrees_mal_formees_ignorees_sans_planter():
    entries = make_entries() + ["texte", 12, None, {"entry_id": "x"}, {"entry_id": 5},
                                {"entry_id": 6, "created_at": "pas une date"},
                                {"entry_id": 3.7, "created_at": iso(NOW)},
                                {"entry_id": True, "created_at": iso(NOW)}]
    r = compute_window(entries, NOW)
    assert r["ok"] and r["n_ignored"] == 8 and r["n_entries"] == 15


def test_entrees_non_liste():
    assert not compute_window({"feeds": []}, NOW)["ok"]
    assert not compute_window(None, NOW)["ok"]


def test_now_sans_fuseau_est_une_erreur_de_programmation():
    with pytest.raises(ValueError):
        compute_window(make_entries(), datetime(2026, 11, 28, 12, 0, 0))


class _TzSansDecalage(tzinfo):
    """tzinfo dont utcoffset() renvoie None : Python traite alors le datetime comme sans fuseau."""
    def utcoffset(self, dt):
        return None

    def dst(self, dt):
        return None

    def tzname(self, dt):
        return None


def test_now_avec_tzinfo_sans_decalage_est_une_erreur_de_programmation():
    now = datetime(2026, 11, 28, 12, 0, 0, tzinfo=_TzSansDecalage())
    assert now.tzinfo is not None and now.utcoffset() is None      # le piège : tzinfo présent, décalage absent
    with pytest.raises(ValueError):
        compute_window(make_entries(), now)


def test_now_avec_decalage_non_utc_est_converti():
    now = datetime(2026, 11, 28, 13, 0, 0, tzinfo=timezone(timedelta(hours=1)))     # même instant que NOW
    r = compute_window(make_entries(), now)
    assert r["ok"] and r["newest_age_s"] == pytest.approx(10)


def test_les_entrees_ne_sont_pas_modifiees():
    entries = make_entries()
    before = copy.deepcopy(entries)
    compute_window(entries, NOW)
    assert entries == before


def test_plusieurs_raisons_sont_listees():
    entries = make_entries(newest_age_s=500, step_s=60)
    r = compute_window(entries, NOW)
    assert not r["ok"] and len(r["reasons"]) >= 2


def test_une_valeur_hors_domaine_n_est_pas_corrigee_ici():
    # le contrôle du domaine (D45) est fait à l'étape 5.2 : la moyenne est renvoyée telle quelle
    entries = make_entries(field3="33.0")
    r = compute_window(entries, NOW)
    assert r["ok"] and r["means"]["soil_temp_pre1h"] == pytest.approx(33.0)


def test_fenetre_incomplete_refus():
    r = compute_window(make_entries(n=14), NOW)
    assert not r["ok"] and r["means"] is None
    assert any("incomplète" in m for m in r["reasons"])
    assert r["n_entries"] == 14


def test_fenetre_incomplete_apres_nettoyage_refus():
    # 14 entrées valides + 1 doublon : le doublon ne comble pas la fenêtre
    entries = make_entries(n=14)
    entries.append(copy.deepcopy(entries[0]))
    r = compute_window(entries, NOW)
    assert not r["ok"] and r["n_entries"] == 14 and r["n_ignored"] == 1
    assert any("incomplète" in m for m in r["reasons"])


def test_plus_de_15_entrees_valides_fenetre_complete():
    # le client peut demander plus de 15 entrées : on retient les 15 dernières
    r = compute_window(make_entries(n=18, step_s=15), NOW)
    assert r["ok"] and r["n_entries"] == 15
