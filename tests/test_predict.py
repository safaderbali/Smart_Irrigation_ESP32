"""Tests de ml_model.predict. Exécution : python -m pytest tests -v
Les tests lisent le domaine dans la fiche du modèle : ils ne dépendent d'aucune valeur saisie à la main."""
import hashlib
import json
import math

import pandas as pd
import pytest

from ml_model.predict import OutOfDomainError, PredictionError, Predictor, ROOT


@pytest.fixture(scope="module")
def p():
    return Predictor()


def milieu(p):
    return {f: (lo + hi) / 2 for f, (lo, hi) in p.domain.items()}


def test_ordre_des_variables(p):
    assert p.features == ["soil_hum_pre1h", "soil_temp_pre1h", "air_temp_pre1h", "air_rh_pre1h"]


def test_prediction_dans_le_domaine(p):
    r = p.predict(milieu(p))
    assert r["in_domain"] is True and r["out_of_domain"] == {}
    out = p.card["output"]
    assert out["train_min"] <= r[p.target] <= out["train_max"]
    assert "u.c." in r["unit"] and "litres" in r["unit"]


def test_ordre_du_dictionnaire_sans_effet(p):
    x = milieu(p)
    inverse = dict(reversed(list(x.items())))
    assert p.predict(x)[p.target] == p.predict(inverse)[p.target]


def test_identique_au_modele_direct(p):
    x = milieu(p)
    direct = p.model.predict(pd.DataFrame([x], columns=p.features))[0]
    assert p.predict(x)[p.target] == direct


def test_deterministe(p):
    x = milieu(p)
    assert p.predict(x)[p.target] == p.predict(x)[p.target]


def test_bornes_incluses(p):
    for f, (lo, hi) in p.domain.items():
        for v in (lo, hi):
            x = milieu(p); x[f] = v
            assert p.predict(x)["in_domain"] is True


@pytest.mark.parametrize("cote", ["bas", "haut"])
def test_hors_domaine_signale_et_non_corrige(p, cote):
    for f, (lo, hi) in p.domain.items():
        x = milieu(p)
        x[f] = lo - 1.0 if cote == "bas" else hi + 1.0
        r = p.predict(x)
        assert r["in_domain"] is False
        assert list(r["out_of_domain"]) == [f]
        assert r["inputs"][f] == x[f]          # la valeur n'a pas été modifiée en silence


def test_hors_domaine_valeur_extreme_reste_dans_la_plage_des_cibles(p):
    x = {f: hi + 1000 for f, (lo, hi) in p.domain.items()}
    r = p.predict(x)
    out = p.card["output"]
    assert not r["in_domain"]
    assert out["train_min"] <= r[p.target] <= out["train_max"]   # un RF ne sort pas de cette plage


def test_mode_strict(p):
    x = milieu(p)
    p.predict(x, strict=True)
    x["soil_hum_pre1h"] = p.domain["soil_hum_pre1h"][1] + 5
    with pytest.raises(OutOfDomainError):
        p.predict(x, strict=True)


@pytest.mark.parametrize("bad", [float("nan"), float("inf"), -float("inf"), None, "20", True])
def test_valeurs_invalides_refusees(p, bad):
    x = milieu(p); x["air_rh_pre1h"] = bad
    with pytest.raises(PredictionError):
        p.predict(x)


def test_variable_manquante_ou_en_trop(p):
    x = milieu(p)
    manquant = {k: v for k, v in x.items() if k != "soil_temp_pre1h"}
    with pytest.raises(PredictionError):
        p.predict(manquant)
    with pytest.raises(PredictionError):
        p.predict({**x, "extra": 1.0})
    with pytest.raises(PredictionError):
        p.predict([1, 2, 3, 4])


def test_fiche_coherente_avec_le_tableau(p):
    """Domaine de la fiche = min/max réels du tableau d'entraînement."""
    table = ROOT / p.card["training_data"]["table"]
    assert hashlib.sha256(table.read_bytes()).hexdigest() == p.card["training_data"]["sha256"]
    df = pd.read_csv(table)
    for f, (lo, hi) in p.domain.items():
        assert math.isclose(lo, df[f].min()) and math.isclose(hi, df[f].max())
    assert len(df) == p.card["training_data"]["n_days"] == 17


def test_fiche_unite_et_limites(p):
    assert p.card["output"]["unit_status"].startswith("NON RESOLU")
    assert p.card["model"]["random_state"] == 42
    assert len(p.card["limitations"]) >= 9


def test_modele_modifie_refuse(tmp_path, p):
    card = json.loads(json.dumps(p.card))
    card["model"]["file_sha256"] = "0" * 64
    f = tmp_path / "card.json"
    f.write_text(json.dumps(card), encoding="utf-8")
    with pytest.raises(RuntimeError):
        Predictor(card_file=f)