"""Tests hors ligne des outils 5.2.3 (sondage du modèle) et 5.2.4 (essai à blanc) avec un FAUX modèle.

Aucun réseau, aucun vrai modèle, aucune écriture hors dossiers temporaires. Ils ne disent RIEN du
comportement du vrai modèle : ce sera le rôle des deux outils eux-mêmes, lancés sur le poste.
"""
import importlib.util
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from flask_app.decision import Decision
from flask_app.state import LastCommand, StateError
from flask_app.thingspeak_client import ThingSpeakError

ROOT = Path(__file__).resolve().parents[1]


def _load(name):
    spec = importlib.util.spec_from_file_location(name, ROOT / "tools" / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


probe = _load("phase5_probe_range")
dry = _load("phase5_decide")

NOW = datetime(2026, 11, 30, 12, 0, 0, tzinfo=timezone.utc)
DOMAIN = {
    "soil_hum_pre1h": (13.886666666666665, 29.836666666666662),
    "soil_temp_pre1h": (19.7, 27.316666666666666),
    "air_temp_pre1h": (24.5, 37.483333333333334),
    "air_rh_pre1h": (36.083333333333336, 66.08333333333333),
}
GOOD = {"soil_hum_pre1h": 18.4, "soil_temp_pre1h": 23.5, "air_temp_pre1h": 33.0, "air_rh_pre1h": 47.0}


class FakeModel:
    """Faux Predictor : même interface que ml_model.predict.Predictor, sortie linéaire dans la plage."""
    def __init__(self, slack=0.0, output=None, strict_raises=True):
        self.domain = dict(DOMAIN)
        self.target = "volume_counter_units"
        self.card = {"output": {"train_min": 1036.0, "train_max": 4489.0}}
        self.slack = slack                      # le modèle accepte des valeurs un peu hors domaine
        self.output = output
        self.strict_raises = strict_raises

    def _in(self, inputs):
        return all(lo - self.slack <= inputs[k] <= hi + self.slack for k, (lo, hi) in self.domain.items())

    def predict(self, inputs, strict=False):
        ok = self._in(inputs)
        if strict and not ok and self.strict_raises:
            raise ValueError("hors domaine")
        if self.output is not None:
            uc = self.output(inputs)
        else:
            lo, hi = self.domain["soil_hum_pre1h"]
            uc = 1036.0 + 3453.0 * (inputs["soil_hum_pre1h"] - lo) / (hi - lo)
            uc = min(max(uc, 1036.0), 4489.0)
        return {self.target: uc, "unit": "u.c.", "in_domain": ok, "out_of_domain": {}, "inputs": inputs}


# ---------- 5.2.3 : points ----------

def test_points_nombre_graine_et_domaine():
    pts = probe.build_points(DOMAIN)
    assert len(pts) == 16 + 1 + 1000 + 8
    assert probe.build_points(DOMAIN) == pts                              # même graine : mêmes points
    assert probe.build_points(DOMAIN, seed=1) != pts
    kinds = [k for _, k, _ in pts]
    assert kinds.count("in") == 1017 and kinds.count("out") == 8
    for _, kind, p in pts:
        assert set(p) == set(DOMAIN)
        inside = [DOMAIN[n][0] <= v <= DOMAIN[n][1] for n, v in p.items()]
        assert all(inside) if kind == "in" else inside.count(False) == 1  # une seule variable dépasse


def test_les_coins_contiennent_les_bornes_exactes():
    corners = [p for label, _, p in probe.build_points(DOMAIN) if label.startswith("coin")]
    assert len(corners) == 16 and len({tuple(sorted(c.items())) for c in corners}) == 16
    assert all(v in DOMAIN[n] for c in corners for n, v in c.items())


# ---------- 5.2.3 : sondage ----------

def test_sondage_modele_coherent_rien_a_signaler():
    r = probe.run_probe(FakeModel(), probe.build_points(DOMAIN), NOW)
    assert probe.findings(r) == []
    assert r["n_in"] == 1017 and r["n_out"] == 8 and len(r["outputs"]) == 1017
    assert min(r["seconds"]) >= 60 and max(r["seconds"]) <= 300
    text = probe.format_report(r)
    assert "RIEN À SIGNALER" in text and "PAS une validation" in text and "jamais des litres" in text


def test_sortie_hors_plage_est_signalee():
    r = probe.run_probe(FakeModel(output=lambda p: 5000.0 if p["soil_hum_pre1h"] > 25 else 900.0),
                        probe.build_points(DOMAIN), NOW)
    assert r["below"] and r["above"]
    assert any("D60" in f for f in probe.findings(r))
    assert r["in_refused"] and all("D60" in why for _, why in r["in_refused"])


def test_desaccord_de_domaine_est_signale():
    r = probe.run_probe(FakeModel(slack=0.001), probe.build_points(DOMAIN), NOW)   # le modèle accepte un peu plus large
    assert r["disagree"] and any("désaccord" in f for f in probe.findings(r))


def test_modele_strict_qui_ne_leve_pas_est_signale():
    r = probe.run_probe(FakeModel(strict_raises=False), probe.build_points(DOMAIN), NOW)
    assert len(r["out_strict_no_error"]) == 8 and any("strict=True" in f for f in probe.findings(r))
    assert r["out_not_refused"] == []                                      # decide() refuse quand même (D45)


def test_sortie_non_finie_est_signalee():
    r = probe.run_probe(FakeModel(output=lambda p: float("nan")), probe.build_points(DOMAIN), NOW)
    assert len(r["non_finite"]) == 1017 and any("non finie" in f for f in probe.findings(r))


def test_main_sondage_codes_de_sortie(monkeypatch, capsys):
    monkeypatch.setattr(probe, "load_predictor", lambda: FakeModel())
    assert probe.main() == 0
    monkeypatch.setattr(probe, "load_predictor", lambda: FakeModel(output=lambda p: 9999.0))
    assert probe.main() == 2

    def boom():
        raise FileNotFoundError("model.joblib")
    monkeypatch.setattr(probe, "load_predictor", boom)
    assert probe.main() == 1
    assert "IMPOSSIBLE À CHARGER" in capsys.readouterr().out


# ---------- 5.2.4 : essai à blanc ----------

def _window(means=None):
    return {"ok": True, "reasons": [], "means": dict(GOOD if means is None else means), "n_entries": 15,
            "newest_entry_id": 183, "newest_age_s": 5.0, "span_s": 293.0}


def _run(monkeypatch, tmp_path, window, model=None, last=None, state_error=None, argv=()):
    monkeypatch.setattr(dry, "fetch_channel_a", lambda: [])
    monkeypatch.setattr(dry, "load_predictor", lambda: model or FakeModel())
    monkeypatch.setattr(dry, "compute_window", lambda feeds, now: window)
    monkeypatch.setattr(dry, "read_state", lambda: (last, state_error))

    def interdit(*a, **k):
        raise AssertionError("l'essai à blanc ne doit rien écrire")
    monkeypatch.setattr(dry, "save_state", interdit, raising=False)
    monkeypatch.chdir(tmp_path)
    return dry.main(list(argv))


def test_blanc_auto_humidite_basse_envoi_a_blanc(monkeypatch, tmp_path, capsys):
    assert _run(monkeypatch, tmp_path, _window()) == 0
    out = capsys.readouterr().out
    assert "DÉCISION : ENVOI (à blanc)" in out and "RIEN N'A ÉTÉ ENVOYÉ" in out and "jamais des litres" in out
    assert "absent (premier démarrage)" in out and list(tmp_path.iterdir()) == []


def test_blanc_auto_humidite_haute_pas_d_arrosage(monkeypatch, tmp_path, capsys):
    assert _run(monkeypatch, tmp_path, _window(dict(GOOD, soil_hum_pre1h=25.0))) == 3
    assert "PAS D'ARROSAGE" in capsys.readouterr().out


def test_blanc_manuel_ignore_le_seuil(monkeypatch, tmp_path):
    assert _run(monkeypatch, tmp_path, _window(dict(GOOD, soil_hum_pre1h=25.0)), argv=["--mode", "manual"]) == 0


def test_blanc_hors_domaine_refuse(monkeypatch, tmp_path, capsys):
    assert _run(monkeypatch, tmp_path, _window(dict(GOOD, air_temp_pre1h=18.2))) == 2
    out = capsys.readouterr().out
    assert "REFUS" in out and "D45" in out


def test_blanc_delai_en_cours_refuse(monkeypatch, tmp_path, capsys):
    last = LastCommand(command_id=4, recorded_at=datetime.now(timezone.utc) - timedelta(seconds=100), seconds=120)
    assert _run(monkeypatch, tmp_path, _window(), last=last) == 2
    out = capsys.readouterr().out
    assert "D58" in out and "dernière commande n° 4" in out


def test_blanc_fichier_d_etat_illisible_refuse(monkeypatch, tmp_path, capsys):
    assert _run(monkeypatch, tmp_path, _window(), state_error="JSON illisible") == 2
    out = capsys.readouterr().out
    assert "ILLISIBLE" in out and "D59" in out


def test_blanc_fenetre_refusee_refuse(monkeypatch, tmp_path, capsys):
    refused = {"ok": False, "reasons": ["données périmées"], "means": None}
    assert _run(monkeypatch, tmp_path, refused) == 2
    assert "données périmées" in capsys.readouterr().out


def test_blanc_lecture_impossible_et_modele_impossible(monkeypatch, tmp_path, capsys):
    def boom():
        raise ThingSpeakError("réponse HTTP 500")
    monkeypatch.setattr(dry, "fetch_channel_a", boom)
    monkeypatch.setattr(dry, "load_predictor", lambda: FakeModel())
    assert dry.main([]) == 1 and "LECTURE IMPOSSIBLE" in capsys.readouterr().out
    monkeypatch.setattr(dry, "fetch_channel_a", lambda: [])

    def boom2():
        raise OSError("fichier du modèle absent")
    monkeypatch.setattr(dry, "load_predictor", boom2)
    assert dry.main([]) == 1 and "IMPOSSIBLE À CHARGER" in capsys.readouterr().out


def test_blanc_ne_touche_pas_au_fichier_d_etat(monkeypatch, tmp_path):
    from flask_app import state
    p = tmp_path / "etat.json"
    state.save_state(3, datetime.now(timezone.utc) - timedelta(seconds=1000), 100, p)
    before = (p.read_bytes(), p.stat().st_mtime_ns)
    monkeypatch.setattr(dry, "fetch_channel_a", lambda: [])
    monkeypatch.setattr(dry, "load_predictor", lambda: FakeModel())
    monkeypatch.setattr(dry, "compute_window", lambda feeds, now: _window())
    monkeypatch.setenv("IRRIGATION_STATE_FILE", str(p))
    assert dry.main([]) == 0
    assert (p.read_bytes(), p.stat().st_mtime_ns) == before


def test_code_de_sortie_selon_l_action():
    assert dry.exit_code(Decision(action="send", mode="auto")) == 0
    assert dry.exit_code(Decision(action="no_irrigation", mode="auto")) == 3
    assert dry.exit_code(Decision(action="refuse", mode="auto")) == 2
