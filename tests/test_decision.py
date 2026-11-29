"""Tests hors ligne de flask_app/decision.py (étape 5.2.1) : faux modèle, aucune lecture réseau."""
import copy
import math
from datetime import datetime, timedelta, timezone, tzinfo

import pytest

from flask_app import config
from flask_app.decision import Decision, decide, uc_to_seconds
from flask_app.window import compute_window

NOW = datetime(2026, 11, 28, 23, 0, 0, tzinfo=timezone.utc)
DOMAIN = {
    "soil_hum_pre1h": (13.886666666666665, 29.836666666666662),
    "soil_temp_pre1h": (19.7, 27.316666666666666),
    "air_temp_pre1h": (24.5, 37.483333333333334),
    "air_rh_pre1h": (36.083333333333336, 66.08333333333333),
}
UC_MIN, UC_MAX = 1036.0, 4489.0
GOOD = {"soil_hum_pre1h": 18.4, "soil_temp_pre1h": 23.5, "air_temp_pre1h": 33.0, "air_rh_pre1h": 47.0}


class FakeModelError(ValueError):
    pass


class FakeOutOfDomain(FakeModelError):
    pass


class FakePredictor:
    """Même interface que ml_model.predict.Predictor pour ce que decide() utilise."""

    def __init__(self, value=2000.0, raises=None, result=None, card_output=None):
        self.domain = dict(DOMAIN)
        self.target = "volume_counter_units"
        self.card = {"output": card_output if card_output is not None else
                     {"name": self.target, "train_min": UC_MIN, "train_max": UC_MAX}}
        self.value = value
        self.raises = raises
        self.result = result
        self.calls = []

    def predict(self, inputs, strict=False):
        self.calls.append((dict(inputs), strict))
        if self.raises is not None:
            raise self.raises
        if self.result is not None:
            return self.result
        return {self.target: self.value, "in_domain": True, "out_of_domain": {}, "inputs": dict(inputs)}


def win(**over):
    means = dict(GOOD)
    means.update(over)
    return {"ok": True, "reasons": [], "means": means, "latest_valid": dict(means)}


# ---------- D47 : conversion ----------

def test_uc_to_seconds_bornes_et_milieu():
    assert uc_to_seconds(1036.0, UC_MIN, UC_MAX) == 60
    assert uc_to_seconds(4489.0, UC_MIN, UC_MAX) == 300
    assert uc_to_seconds(1036.0 + 3453.0 / 2, UC_MIN, UC_MAX) == 180


def test_uc_to_seconds_formule_d47_et_monotone_dans_les_bornes():
    prev = 0
    for k in range(0, 3454, 7):
        uc = 1036.0 + k
        s = uc_to_seconds(uc, UC_MIN, UC_MAX)
        assert s == round(60 + 240 * (uc - 1036) / 3453)
        assert 60 <= s <= 300 and s >= prev
        prev = s


def test_uc_to_seconds_arrondi_des_demis_au_pair():
    # comportement observé de round() de Python : 60,5 -> 60 et 61,5 -> 62 (valeurs exactes en flottant)
    assert uc_to_seconds(1, 0, 480) == 60
    assert uc_to_seconds(3, 0, 480) == 62


@pytest.mark.parametrize("uc", [1035.9, 4489.1, float("nan"), float("inf"), True, None, "2000"])
def test_uc_to_seconds_refuse_hors_plage_ou_non_numerique(uc):
    with pytest.raises(ValueError):
        uc_to_seconds(uc, UC_MIN, UC_MAX)


@pytest.mark.parametrize("lo,hi", [(10, 10), (11, 10), (float("nan"), 10), (0, float("inf"))])
def test_uc_to_seconds_plage_invalide(lo, hi):
    with pytest.raises(ValueError):
        uc_to_seconds(5, lo, hi)


# ---------- constantes ----------

def test_constantes_decisions():
    assert config.SOIL_HUM_THRESHOLD == 20.0
    assert config.COOLDOWN_S == 600
    assert (config.DURATION_MIN_S, config.DURATION_MAX_S) == (60, 300)
    assert config.MODES == ("auto", "manual")


# ---------- arguments ----------

def test_arguments_invalides():
    p = FakePredictor()
    with pytest.raises(ValueError):
        decide(win(), p, "semi", NOW)
    with pytest.raises(ValueError):
        decide(win(), p, "auto", datetime(2026, 11, 28, 23, 0, 0))          # now naïf
    with pytest.raises(ValueError):
        decide(win(), p, "auto", NOW, last_sent_at=datetime(2026, 11, 28, 22, 0, 0))   # naïf
    assert p.calls == []


class _SansOffset(tzinfo):
    """tzinfo présent mais utcoffset() None : Python considère alors l'heure comme naïve."""
    def utcoffset(self, dt):
        return None

    def dst(self, dt):
        return None


def test_fuseau_sans_utcoffset_refuse_comme_un_datetime_naif():
    p = FakePredictor()
    bad = datetime(2026, 11, 28, 23, 0, 0, tzinfo=_SansOffset())
    assert bad.tzinfo is not None and bad.utcoffset() is None
    with pytest.raises(ValueError):
        decide(win(), p, "auto", bad)
    with pytest.raises(ValueError):
        decide(win(), p, "auto", NOW, last_sent_at=bad)
    assert p.calls == []


# ---------- structure du domaine du modèle ----------

def _domain_without(name):
    return {k: v for k, v in DOMAIN.items() if k != name}


@pytest.mark.parametrize("bad", [
    {}, None, "domaine", [("a", 1.0)],
    _domain_without("soil_temp_pre1h"),
    {**DOMAIN, "extra": (0.0, 1.0)},
    {**DOMAIN, "soil_hum_pre1h": (1.0, 2.0, 3.0)},
    {**DOMAIN, "soil_hum_pre1h": (1.0,)},
    {**DOMAIN, "soil_hum_pre1h": "ab"},
    {**DOMAIN, "soil_hum_pre1h": ("a", "b")},
    {**DOMAIN, "soil_hum_pre1h": (None, 30.0)},
    {**DOMAIN, "soil_hum_pre1h": (True, 30.0)},
    {**DOMAIN, "soil_hum_pre1h": (float("nan"), 30.0)},
    {**DOMAIN, "soil_hum_pre1h": (10.0, float("nan"))},
    {**DOMAIN, "soil_hum_pre1h": (10.0, float("inf"))},
    {**DOMAIN, "soil_hum_pre1h": (29.0, 10.0)},
    {**DOMAIN, "soil_hum_pre1h": (10.0, 10.0)},
])
@pytest.mark.parametrize("mode", ["auto", "manual"])
def test_domaine_du_modele_inutilisable_refuse_sans_appeler_le_modele(bad, mode):
    p = FakePredictor()
    p.domain = bad
    d = decide(win(), p, mode, NOW)
    assert d.action == "refuse" and d.seconds is None
    assert any("domaine du modèle inutilisable" in r for r in d.reasons)
    assert p.calls == []


def test_domaine_absent_est_une_erreur_de_programmation():
    p = FakePredictor()
    del p.domain
    with pytest.raises(AttributeError):
        decide(win(), p, "auto", NOW)


def test_domaine_valide_en_liste_est_accepte():
    p = FakePredictor()
    p.domain = {k: list(v) for k, v in DOMAIN.items()}
    assert decide(win(), p, "auto", NOW).action == "send"


def test_domaine_non_valide_pas_examine_si_la_fenetre_est_refusee():
    p = FakePredictor()
    p.domain = {}
    d = decide({"ok": False, "reasons": ["x"]}, p, "auto", NOW)
    assert d.action == "refuse" and any("5.1" in r for r in d.reasons)


@pytest.mark.parametrize("reasons,expected", [("texte", ["texte"]), (None, []), (42, []), (("a", "b"), ["a", "b"])])
def test_raisons_de_la_fenetre_normalisees(reasons, expected):
    d = decide({"ok": False, "reasons": reasons}, FakePredictor(), "auto", NOW)
    assert list(d.reasons) == ["fenêtre refusée par l'étape 5.1"] + expected


# ---------- 1. fenêtre ----------

def test_fenetre_refusee_aucun_appel_au_modele():
    p = FakePredictor()
    w = {"ok": False, "reasons": ["données périmées : 210 s"], "means": None}
    for mode in ("auto", "manual"):
        d = decide(w, p, mode, NOW)
        assert d.action == "refuse" and d.seconds is None
        assert any("5.1" in r for r in d.reasons) and any("périmées" in r for r in d.reasons)
    assert p.calls == []


@pytest.mark.parametrize("bad", [None, "ok", {"ok": "True"}, {"means": GOOD}, {"ok": True, "means": None},
                                 {"ok": True, "means": {"soil_hum_pre1h": 18.4}}])
def test_fenetre_malformee_est_refusee(bad):
    p = FakePredictor()
    d = decide(bad, p, "auto", NOW)
    assert d.action == "refuse" and p.calls == []


@pytest.mark.parametrize("nan", [float("nan"), float("inf"), None, True, "18"])
def test_moyenne_invalide_refusee(nan):
    p = FakePredictor()
    d = decide(win(soil_hum_pre1h=nan), p, "auto", NOW)
    assert d.action == "refuse" and p.calls == []


# ---------- 2. D45 ----------

@pytest.mark.parametrize("mode", ["auto", "manual"])
@pytest.mark.parametrize("name", list(DOMAIN))
def test_d45_hors_domaine_bloque_sans_appeler_le_modele(name, mode):
    lo, hi = DOMAIN[name]
    for v in (lo - 0.01, hi + 0.01):
        p = FakePredictor()
        d = decide(win(**{name: v}), p, mode, NOW)
        assert d.action == "refuse" and d.seconds is None
        assert name in d.out_of_domain and any("D45" in r and name in r for r in d.reasons)
        assert p.calls == []


@pytest.mark.parametrize("mode", ["auto", "manual"])
@pytest.mark.parametrize("name", list(DOMAIN))
def test_d45_bornes_incluses_acceptees(name, mode):
    lo, hi = DOMAIN[name]
    for v in (lo, hi):
        over = {name: v}
        if name != "soil_hum_pre1h":
            over["soil_hum_pre1h"] = 18.4                       # sous le seuil pour le mode auto
        elif v >= config.SOIL_HUM_THRESHOLD and mode == "auto":
            continue                                           # borne haute : pas d'arrosage automatique
        d = decide(win(**over), FakePredictor(), mode, NOW)
        assert d.action == "send", (name, v, d)


def test_d45_liste_toutes_les_variables_hors_domaine():
    d = decide(win(soil_temp_pre1h=33.0, air_temp_pre1h=18.2), FakePredictor(), "auto", NOW)
    assert set(d.out_of_domain) == {"soil_temp_pre1h", "air_temp_pre1h"} and len(d.reasons) == 2


def test_d45_passe_avant_le_seuil():
    # sol assez humide (aucun arrosage) mais température du sol hors domaine : refus D45, pas "no_irrigation"
    d = decide(win(soil_hum_pre1h=25.0, soil_temp_pre1h=33.0), FakePredictor(), "auto", NOW)
    assert d.action == "refuse"


# ---------- 3. D55 / D57 : seuil ----------

def test_seuil_sur_la_moyenne_strictement_inferieure():
    for v, action in ((19.99, "send"), (20.0, "no_irrigation"), (20.01, "no_irrigation")):
        p = FakePredictor()
        d = decide(win(soil_hum_pre1h=v), p, "auto", NOW)
        assert d.action == action, v
        if action == "no_irrigation":
            assert p.calls == [] and d.seconds is None and any("D55" in r for r in d.reasons)


def test_seuil_utilise_la_moyenne_pas_latest_valid():
    w = win(soil_hum_pre1h=18.4)
    w["latest_valid"]["soil_hum_pre1h"] = 25.0
    assert decide(w, FakePredictor(), "auto", NOW).action == "send"
    w = win(soil_hum_pre1h=25.0)
    w["latest_valid"]["soil_hum_pre1h"] = 15.0
    assert decide(w, FakePredictor(), "auto", NOW).action == "no_irrigation"


def test_manuel_ignore_le_seuil():
    d = decide(win(soil_hum_pre1h=25.0), FakePredictor(), "manual", NOW)
    assert d.action == "send" and d.mode == "manual"


def test_pas_d_arrosage_passe_avant_le_delai():
    d = decide(win(soil_hum_pre1h=25.0), FakePredictor(), "auto", NOW, last_sent_at=NOW - timedelta(seconds=5))
    assert d.action == "no_irrigation"


# ---------- 4. D58 / D59 : délai ----------

@pytest.mark.parametrize("mode", ["auto", "manual"])
def test_delai_599_refuse_600_accepte(mode):
    p = FakePredictor()
    d = decide(win(), p, mode, NOW, last_sent_at=NOW - timedelta(seconds=599.9))
    assert d.action == "refuse" and any("D58" in r for r in d.reasons) and p.calls == []
    assert decide(win(), p, mode, NOW, last_sent_at=NOW - timedelta(seconds=600)).action == "send"
    assert decide(win(), FakePredictor(), mode, NOW, last_sent_at=None).action == "send"


def test_delai_heure_dans_le_futur():
    p = FakePredictor()
    d = decide(win(), p, "auto", NOW, last_sent_at=NOW + timedelta(seconds=11))
    assert d.action == "refuse" and any("horloge" in r for r in d.reasons) and p.calls == []
    d = decide(win(), p, "auto", NOW, last_sent_at=NOW + timedelta(seconds=10))   # dans la tolérance : écoulement 0
    assert d.action == "refuse" and any("D58" in r for r in d.reasons) and p.calls == []


def test_delai_accepte_un_autre_fuseau():
    tz = timezone(timedelta(hours=1))
    last = (NOW - timedelta(seconds=700)).astimezone(tz)
    assert decide(win(), FakePredictor(), "auto", NOW.astimezone(tz), last_sent_at=last).action == "send"


def test_fichier_d_etat_inutilisable_refuse_sans_modele():
    p = FakePredictor()
    d = decide(win(), p, "manual", NOW, state_error="JSON illisible")
    assert d.action == "refuse" and any("D59" in r and "JSON illisible" in r for r in d.reasons) and p.calls == []


# ---------- 5. modèle ----------

def test_predict_appele_une_fois_en_strict_avec_les_quatre_moyennes():
    p = FakePredictor()
    w = win()
    w["means"]["extra"] = 123.0                      # une variable en trop ne doit pas être transmise
    d = decide(w, p, "auto", NOW)
    assert d.action == "send"
    assert p.calls == [(GOOD, True)]


@pytest.mark.parametrize("exc", [FakeOutOfDomain("hors domaine"), FakeModelError("entrée invalide")])
def test_erreur_du_modele_devient_un_refus(exc):
    d = decide(win(), FakePredictor(raises=exc), "auto", NOW)
    assert d.action == "refuse" and any(type(exc).__name__ in r for r in d.reasons)


def test_exception_inattendue_n_est_pas_masquee():
    with pytest.raises(RuntimeError):
        decide(win(), FakePredictor(raises=RuntimeError("bug")), "auto", NOW)


@pytest.mark.parametrize("res", [
    {"volume_counter_units": 2000.0, "in_domain": False},
    {"volume_counter_units": 2000.0},
    {"in_domain": True},
    {"volume_counter_units": float("nan"), "in_domain": True},
    {"volume_counter_units": True, "in_domain": True},
    {"volume_counter_units": "2000", "in_domain": True},
    [2000.0],
])
def test_reponse_du_modele_inattendue_refusee(res):
    assert decide(win(), FakePredictor(result=res), "auto", NOW).action == "refuse"


# ---------- 6. D60 : plage de sortie ----------

@pytest.mark.parametrize("uc", [1035.9, 4489.1, 0.0, 10000.0])
def test_sortie_hors_plage_refusee_sans_troncature(uc):
    d = decide(win(), FakePredictor(value=uc), "auto", NOW)
    assert d.action == "refuse" and d.seconds is None and d.quantity_uc == uc
    assert any("D60" in r for r in d.reasons)


def test_sortie_aux_bornes_donne_60_et_300_secondes():
    assert decide(win(), FakePredictor(value=1036.0), "auto", NOW).seconds == 60
    assert decide(win(), FakePredictor(value=4489.0), "auto", NOW).seconds == 300


@pytest.mark.parametrize("card_output", [{}, {"train_min": 5.0}, {"train_min": 9.0, "train_max": 3.0},
                                         {"train_min": float("nan"), "train_max": 3.0}])
def test_plage_de_sortie_invalide_dans_la_fiche_refus(card_output):
    p = FakePredictor(card_output=card_output)
    assert decide(win(), p, "auto", NOW).action == "refuse"


def test_la_plage_est_lue_dans_la_fiche_pas_recopiee():
    p = FakePredictor(value=500.0, card_output={"train_min": 0.0, "train_max": 1000.0})
    d = decide(win(), p, "auto", NOW)
    assert d.action == "send" and d.seconds == 60 + 120          # (500-0)/1000*240 = 120


# ---------- cas nominal et propriétés ----------

def test_cas_nominal_profil_a():
    d = decide(win(), FakePredictor(value=2000.0), "auto", NOW)
    assert isinstance(d, Decision)
    assert d.action == "send" and d.reasons == () and d.mode == "auto"
    assert d.seconds == round(60 + 240 * (2000.0 - 1036) / 3453) == 127
    assert d.quantity_uc == 2000.0 and d.inputs == GOOD


def test_auto_et_manuel_donnent_la_meme_duree():
    a = decide(win(), FakePredictor(value=3000.0), "auto", NOW)
    m = decide(win(), FakePredictor(value=3000.0), "manual", NOW)
    assert a.seconds == m.seconds and a.quantity_uc == m.quantity_uc


def test_decide_ne_modifie_pas_la_fenetre_et_decision_immuable():
    w = win()
    before = copy.deepcopy(w)
    d = decide(w, FakePredictor(), "auto", NOW)
    assert w == before
    with pytest.raises(Exception):
        d.seconds = 1


def test_integration_avec_compute_window():
    entries = []
    for i in range(15):
        t = NOW - timedelta(seconds=5 + 20 * (14 - i))
        entries.append({"entry_id": 100 + i, "created_at": t.strftime("%Y-%m-%dT%H:%M:%SZ"),
                        "field1": "33.00", "field2": "47.0", "field3": "23.50", "field4": "18.4"})
    w = compute_window(entries, NOW)
    assert w["ok"]
    d = decide(w, FakePredictor(value=2500.0), "auto", NOW)
    assert d.action == "send" and d.inputs == pytest.approx(GOOD)
    # même fenêtre mais une moyenne de sol à 25 % : pas d'arrosage
    for e in entries:
        e["field4"] = "25.0"
    assert decide(compute_window(entries, NOW), FakePredictor(), "auto", NOW).action == "no_irrigation"
    # fenêtre périmée : refus propagé
    old = compute_window(entries, NOW + timedelta(seconds=300))
    d = decide(old, FakePredictor(), "auto", NOW + timedelta(seconds=300))
    assert d.action == "refuse" and any("périmées" in r for r in d.reasons)
