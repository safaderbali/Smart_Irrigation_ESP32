"""Tests de l'étape 5.4 (service) : modèle, flux et ThingSpeak SIMULÉS ; aucun réseau, aucun envoi réel."""
import json
import os
import sys
import threading
import time
from datetime import timedelta

import pytest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from fakes_5_4 import NOW, SECRET, FakeFlow, FakePredictor, build, make_feeds  # noqa: E402

from flask_app import send_worker as sw  # noqa: E402
from flask_app import state as st  # noqa: E402
from flask_app.command_flow import SendRefused  # noqa: E402
from flask_app.service import (DEMO_LABEL, DEMO_MEANS, ENV_ALLOW_REAL_SEND, ENV_AUTO, ENV_DEMO_MODE,  # noqa: E402
                               ServiceUnavailable, make_ack_reader)
from flask_app.thingspeak_client import ThingSpeakError  # noqa: E402

@pytest.fixture
def env():
    return {ENV_ALLOW_REAL_SEND: "1", sw.ENV_WRITE_KEY: SECRET}


def wait_done(svc):
    svc._thread.join(10)
    assert not svc._thread.is_alive()


# ---------- décision à blanc ----------

def test_evaluate_auto_envoi_144_s(tmp_path):
    svc, flow, _, path = build(tmp_path)
    ev = svc.evaluate("auto")
    assert ev.decision.action == "send" and ev.decision.seconds == 144 and ev.source == "live"
    assert flow.sent == [] and not path.exists()                    # rien d'écrit, rien d'envoyé


def test_evaluate_fenetre_perimee_refuse(tmp_path):
    svc, *_ = build(tmp_path, feeds=make_feeds(age=200))
    d = svc.evaluate("manual").decision
    assert d.action == "refuse" and any("périmées" in r for r in d.reasons)


def test_evaluate_erreur_thingspeak_remontee(tmp_path):
    svc, *_ = build(tmp_path, feeds=ThingSpeakError("réponse HTTP 500"))
    with pytest.raises(ThingSpeakError):
        svc.evaluate("auto")


def test_evaluate_mode_et_source_invalides(tmp_path):
    svc, *_ = build(tmp_path)
    with pytest.raises(ValueError):
        svc.evaluate("turbo")
    with pytest.raises(ValueError):
        svc.evaluate("auto", "autre")


def test_evaluate_modele_indisponible(tmp_path):
    svc, *_ = build(tmp_path, predictor=None, model_error="ImportError")
    with pytest.raises(ServiceUnavailable):
        svc.evaluate("auto")


def test_auto_au_dessus_du_seuil_pas_d_arrosage(tmp_path):
    svc, *_ = build(tmp_path, feeds=make_feeds(soil="25.0"))
    assert svc.evaluate("auto").decision.action == "no_irrigation"
    assert svc.evaluate("manual").decision.action == "send"           # D57 : le manuel ignore le seuil


def test_delai_d58_applique(tmp_path):
    svc, _, _, path = build(tmp_path)
    st.save_state(3, NOW - timedelta(seconds=100), 120, path)
    d = svc.evaluate("manual").decision
    assert d.action == "refuse" and any("D58" in r for r in d.reasons)


def test_etat_illisible_refuse(tmp_path):
    svc, _, _, path = build(tmp_path)
    path.write_text("pas du json", encoding="utf-8")
    ev = svc.evaluate("manual")
    assert ev.decision.action == "refuse" and ev.state_error
    assert path.read_text(encoding="utf-8") == "pas du json"           # jamais corrigé ni écrasé


# ---------- source de démonstration ----------

def test_demo_non_active_interdit(tmp_path):
    svc, _, calls, _ = build(tmp_path)
    with pytest.raises(PermissionError):
        svc.evaluate("manual", "demo")
    assert calls["fetch"] == 0


def test_demo_active_fenetre_fixe_sans_lecture_et_marquee(tmp_path):
    svc, _, calls, _ = build(tmp_path, env={ENV_DEMO_MODE: "1"}, feeds=ThingSpeakError("canal hors service"))
    ev = svc.evaluate("manual", "demo")
    assert ev.decision.action == "send" and ev.source == "demo" and calls["fetch"] == 0
    assert ev.decision.inputs == DEMO_MEANS
    assert svc.last_evaluation["label"] == DEMO_LABEL and svc.last_evaluation["source"] == "demo"


def test_demo_respecte_toujours_le_delai(tmp_path):
    svc, _, _, path = build(tmp_path, env={ENV_DEMO_MODE: "1"})
    st.save_state(3, NOW - timedelta(seconds=100), 120, path)
    assert svc.evaluate("manual", "demo").decision.action == "refuse"


def test_demo_respecte_le_domaine_du_modele(tmp_path, monkeypatch):
    from flask_app import service as mod
    monkeypatch.setattr(mod, "DEMO_MEANS", {**DEMO_MEANS, "air_rh_pre1h": 99.0})
    svc, *_ = build(tmp_path, env={ENV_DEMO_MODE: "1"})
    d = svc.evaluate("manual", "demo").decision
    assert d.action == "refuse" and any("D45" in r for r in d.reasons)


# ---------- envoi ----------

def test_envoi_non_autorise_est_a_blanc(tmp_path):
    svc, flow, *_ = build(tmp_path, env={sw.ENV_WRITE_KEY: SECRET})
    r = svc.send("manual", confirm=True)
    assert r["result"] == "dry_run" and "autorisé" in r["reason"] and flow.sent == []
    assert not flow.started.is_set()


@pytest.mark.parametrize("confirm", [False, None, "true", 1, "oui"])
def test_envoi_sans_confirmation_est_a_blanc(tmp_path, env, confirm):
    svc, flow, *_ = build(tmp_path, env=env)
    r = svc.send("manual", confirm=confirm)
    assert r["result"] == "dry_run" and not flow.started.is_set()


def test_envoi_reel_confirme_lance_le_flux(tmp_path, env):
    svc, flow, *_ = build(tmp_path, env=env)
    r = svc.send("manual", confirm=True)
    assert r["result"] == "started" and r["decision"]["seconds"] == 144
    wait_done(svc)
    assert flow.sent == [144]
    s = svc.status()
    assert s["send"]["state"] == "done" and s["send"]["record"]["status"] == "ACQUITTÉE"
    assert s["state_file"]["command_id"] == 1


def test_envoi_sans_cle_refuse(tmp_path):
    svc, flow, *_ = build(tmp_path, env={ENV_ALLOW_REAL_SEND: "1"})
    r = svc.send("manual", confirm=True)
    assert r["result"] == "refused" and "clé" in r["reason"] and not flow.started.is_set()


def test_decision_refusee_jamais_envoyee_meme_confirmee(tmp_path, env):
    svc, flow, *_ = build(tmp_path, env=env, feeds=make_feeds(age=500))
    r = svc.send("manual", confirm=True)
    assert r["result"] == "no_send" and not flow.started.is_set()


def test_pas_de_deuxieme_envoi_pendant_et_apres(tmp_path, env):
    path = tmp_path / "state.json"
    gate = threading.Event()
    flow = FakeFlow(path, gate=gate)
    svc, _, calls, _ = build(tmp_path, env=env, flow=flow)
    assert svc.send("manual", confirm=True)["result"] == "started"
    assert flow.started.wait(5)
    before = calls["fetch"]
    assert svc.send("manual", confirm=True)["result"] == "busy"        # pendant : occupé, aucune lecture
    assert calls["fetch"] == before
    gate.set()
    wait_done(svc)
    r = svc.send("manual", confirm=True)                                # après : D58 (heure enregistrée)
    assert r["result"] == "no_send" and any("D58" in x for x in r["decision"]["reasons"])
    assert flow.sent == [144]


def test_deux_clics_simultanes_un_seul_envoi(tmp_path, env):
    path = tmp_path / "state.json"
    gate = threading.Event()
    flow = FakeFlow(path, gate=gate)
    svc, *_ = build(tmp_path, env=env, flow=flow)
    results, barrier = [], threading.Barrier(2)

    def click():
        barrier.wait()
        results.append(svc.send("manual", confirm=True)["result"])
    ts = [threading.Thread(target=click) for _ in range(2)]
    [t.start() for t in ts]
    [t.join(10) for t in ts]
    gate.set()
    wait_done(svc)
    assert sorted(results) == ["busy", "started"] and flow.sent == [144]


def test_flux_qui_refuse_ou_plante(tmp_path, env):
    svc, *_ = build(tmp_path, env=env, flow=FakeFlow(tmp_path / "s.json", error=SendRefused("écriture BLOQUÉE")))
    svc.send("manual", confirm=True)
    wait_done(svc)
    assert svc.status()["send"] == {**svc.status()["send"], "state": "refused", "error": "écriture BLOQUÉE"}
    svc2, *_ = build(tmp_path, env=env, flow=FakeFlow(tmp_path / "s2.json", error=RuntimeError(f"url?api_key={SECRET}")))
    svc2.send("manual", confirm=True)
    wait_done(svc2)
    s = svc2.status()["send"]
    assert s["state"] == "error" and s["error"] == "RuntimeError" and SECRET not in json.dumps(s)


# ---------- boucle automatique ----------

def test_tick_a_blanc_et_erreur_sans_exception(tmp_path):
    svc, flow, *_ = build(tmp_path)
    assert svc.tick()["result"] == "dry_run" and not flow.started.is_set()
    svc2, *_ = build(tmp_path, feeds=ThingSpeakError("x"))
    assert svc2.tick()["result"] == "error"


def test_tick_pas_d_arrosage_au_dessus_du_seuil(tmp_path, env):
    svc, flow, *_ = build(tmp_path, env=env, feeds=make_feeds(soil="25.0"))
    assert svc.tick()["result"] == "no_send" and not flow.started.is_set()


def test_tick_envoi_reel_quand_autorise(tmp_path, env):
    svc, flow, *_ = build(tmp_path, env=env)
    assert svc.tick()["result"] == "started"
    wait_done(svc)
    assert flow.sent == [144]
    assert svc.tick()["result"] == "no_send"                           # D58 : pas de deuxième commande


def test_boucle_automatique_demarre_et_s_arrete(tmp_path):
    svc, *_ = build(tmp_path)
    stop = threading.Event()
    t = svc.start_auto(stop, interval_s=0.05)
    deadline = time.time() + 5
    while svc.last_auto is None and time.time() < deadline:
        time.sleep(0.02)
    stop.set()
    t.join(5)
    assert svc.last_auto["result"] == "dry_run" and not t.is_alive()


# ---------- lecteur d'accusé ----------

def feeds7(*rows):
    return [{"entry_id": e, "field7": f7, "field8": f8} for e, f7, f8 in rows]


@pytest.mark.parametrize("feeds,expected", [
    (feeds7((1, "3", "1"), (2, "4", "1")), (4, "1")),
    (feeds7((2, "4", "1"), (1, "3", "1")), (4, "1")),                  # tri par entry_id, pas par ordre de liste
    (feeds7((1, "3", "1"), (2, None, None)), (3, "1")),                # la dernière entrée sans accusé est ignorée
    (feeds7((1, "7.0", None)), (7, None)),
    (feeds7((1, "abc", "1"), (2, "-4", "1"), (3, "", "1")), None),
    ([], None), ([1, None], None),
])
def test_lecteur_d_accuse(feeds, expected):
    assert make_ack_reader(lambda results=None: feeds)() == expected


def test_lecteur_demande_peu_d_entrees():
    seen = {}
    make_ack_reader(lambda results=None: seen.setdefault("n", results) and [])()
    assert seen["n"] == 5


# ---------- état ----------

def test_statut_sans_secret_et_drapeaux(tmp_path, env):
    svc, *_ = build(tmp_path, env={**env, ENV_AUTO: "1", ENV_DEMO_MODE: "1"})
    s = svc.status()
    assert s["real_send_allowed"] and s["auto_enabled"] and s["demo_enabled"] and s["sending"] is False
    assert s["runner"] == "libre" and s["state_file"] is None and SECRET not in json.dumps(s)


def test_statut_etat_illisible(tmp_path):
    svc, _, _, path = build(tmp_path)
    path.write_text("{", encoding="utf-8")
    assert "error" in svc.status()["state_file"]
