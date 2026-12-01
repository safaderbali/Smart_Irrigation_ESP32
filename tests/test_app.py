"""Tests de l'étape 5.4 (points d'accès Flask) : tout est simulé, aucun réseau, aucun envoi réel."""
import json
import os
import sys
import threading

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from fakes_5_4 import SECRET, build_service  # noqa: E402

from flask_app import send_worker as sw  # noqa: E402
from flask_app.app import HOST, build_service as build_real_service, create_app, run_server  # noqa: E402
from flask_app.service import ENV_ALLOW_REAL_SEND, ENV_DEMO_MODE  # noqa: E402
from flask_app.thingspeak_client import ThingSpeakError  # noqa: E402

ENV = {ENV_ALLOW_REAL_SEND: "1", sw.ENV_WRITE_KEY: SECRET}


def client_for(tmp_path, **kw):
    svc, flow = build_service(tmp_path, **kw)
    return create_app(svc).test_client(), svc, flow


def post(c, body=None, **kw):
    return c.post("/api/send", json={} if body is None else body, **kw)


def test_health_et_hote_local(tmp_path):
    c, *_ = client_for(tmp_path, env={})
    assert c.get("/api/health").get_json() == {"ok": True} and HOST == "127.0.0.1"


def test_decision_par_defaut_manuelle_a_blanc(tmp_path):
    c, svc, flow = client_for(tmp_path)
    r = c.get("/api/decision")
    j = r.get_json()
    assert r.status_code == 200 and j["decision"]["action"] == "send" and j["decision"]["seconds"] == 144
    assert j["rien_envoye"] is True and "litres" in j["decision"]["unit"] and not flow.started.is_set()


def test_decision_erreurs(tmp_path):
    c, *_ = client_for(tmp_path)
    assert c.get("/api/decision?mode=turbo").status_code == 400
    assert c.get("/api/decision?source=x").status_code == 400
    assert c.get("/api/decision?source=demo").status_code == 403
    c2, *_ = client_for(tmp_path, feeds=ThingSpeakError("réponse HTTP 500"))
    r = c2.get("/api/decision")
    assert r.status_code == 502 and "500" in r.get_json()["error"]
    c3, *_ = client_for(tmp_path, model_error="ImportError")
    assert c3.get("/api/decision").status_code == 503


def test_decision_demo(tmp_path):
    c, *_ = client_for(tmp_path, env={ENV_DEMO_MODE: "1"}, feeds=ThingSpeakError("hors service"))
    j = c.get("/api/decision?source=demo").get_json()
    assert j["label"] == "DEMO_FIXE" and j["decision"]["action"] == "send"


def test_send_exige_un_corps_json(tmp_path):
    c, _, flow = client_for(tmp_path, env=ENV)
    assert c.post("/api/send").status_code == 415
    assert c.post("/api/send", data='{"confirm": true}', content_type="text/plain").status_code == 415
    assert c.post("/api/send", json=[1]).status_code == 415
    assert c.get("/api/send").status_code == 405
    assert c.get("/api/inconnu").status_code == 404
    assert not flow.started.is_set()


def test_send_a_blanc_sans_autorisation(tmp_path):
    c, _, flow = client_for(tmp_path, env={sw.ENV_WRITE_KEY: SECRET})
    r = post(c, {"confirm": True})
    assert r.status_code == 200 and r.get_json()["result"] == "dry_run" and not flow.started.is_set()


def test_send_sans_confirmation_a_blanc(tmp_path):
    c, _, flow = client_for(tmp_path, env=ENV)
    assert post(c, {}).get_json()["result"] == "dry_run"
    assert post(c, {"confirm": "true"}).get_json()["result"] == "dry_run"
    assert not flow.started.is_set()


def test_send_reel_202_puis_409_puis_a_nouveau_refuse(tmp_path):
    gate = threading.Event()
    c, svc, flow = client_for(tmp_path, env=ENV, gate=gate)
    r = post(c, {"confirm": True})
    assert r.status_code == 202 and r.get_json()["result"] == "started"
    assert flow.started.wait(5)
    assert post(c, {"confirm": True}).status_code == 409
    assert c.get("/api/status").get_json()["sending"] is True
    gate.set()
    svc._thread.join(10)
    st = c.get("/api/status").get_json()
    assert st["send"]["state"] == "done" and st["last_command"]["status"] == "ACQUITTÉE"
    r2 = post(c, {"confirm": True})
    assert r2.status_code == 200 and r2.get_json()["result"] == "no_send"          # D58
    assert flow.sent == [144]


def test_send_sans_cle_409(tmp_path):
    c, _, flow = client_for(tmp_path, env={ENV_ALLOW_REAL_SEND: "1"})
    r = post(c, {"confirm": True})
    assert r.status_code == 409 and r.get_json()["result"] == "refused" and not flow.started.is_set()


def test_send_source_demo_interdite_sans_mode_demo(tmp_path):
    c, _, flow = client_for(tmp_path, env=ENV)
    assert post(c, {"confirm": True, "source": "demo"}).status_code == 403
    assert not flow.started.is_set()


def test_send_source_demo_marquee(tmp_path):
    c, svc, flow = client_for(tmp_path, env={**ENV, ENV_DEMO_MODE: "1"}, feeds=ThingSpeakError("hors service"))
    r = post(c, {"confirm": True, "source": "demo"})
    assert r.status_code == 202 and r.get_json()["label"] == "DEMO_FIXE"
    svc._thread.join(10)
    assert flow.sent == [144]


def test_send_source_invalide_400(tmp_path):
    c, *_ = client_for(tmp_path, env=ENV)
    assert post(c, {"confirm": True, "source": 5}).status_code == 400


def test_erreur_inattendue_500_sans_details(tmp_path):
    c, *_ = client_for(tmp_path, feeds=RuntimeError(f"https://x/?api_key={SECRET}"))
    r = c.get("/api/decision")
    assert r.status_code == 500 and SECRET not in r.get_data(as_text=True) and "RuntimeError" in r.get_json()["error"]


def test_statut_sans_secret(tmp_path):
    c, *_ = client_for(tmp_path, env=ENV)
    body = c.get("/api/status").get_data(as_text=True)
    assert SECRET not in body and json.loads(body)["real_send_allowed"] is True


def test_send_est_toujours_manuel_donc_ignore_le_seuil(tmp_path):
    from fakes_5_4 import make_feeds
    c, *_ = client_for(tmp_path, env={sw.ENV_WRITE_KEY: SECRET}, feeds=make_feeds(soil="25.0"))
    d = post(c, {"confirm": True}).get_json()["decision"]          # sol à 25 % : le mode auto ne ferait rien
    assert d["mode"] == "manual" and d["action"] == "send"


def test_demarrage_un_seul_processus_sans_rechargeur_local_seulement():
    seen = {}

    class FakeApp:
        def run(self, **kw):
            seen.update(kw)
    run_server(FakeApp(), 5055)
    assert seen == {"host": "127.0.0.1", "port": 5055, "debug": False, "use_reloader": False, "threaded": True}


def test_construction_reelle_sans_modele_donne_un_service_degrade(tmp_path, monkeypatch):
    import flask_app.app as mod
    monkeypatch.setattr(mod, "CARD_FILE", tmp_path / "absente.json")        # fiche introuvable
    svc = build_real_service(env={})
    assert svc.model_error and svc.flow.runner.status() == "libre"           # rien n'est lancé à la construction
    c = create_app(svc).test_client()
    assert c.get("/api/health").status_code == 200 and c.get("/api/decision").status_code == 503


# ---------- tableau de bord ----------

def test_page_d_accueil_et_en_tetes(tmp_path):
    c, *_ = client_for(tmp_path)
    r = c.get("/")
    html = r.get_data(as_text=True)
    assert r.status_code == 200 and r.mimetype == "text/html" and "Irrigation intelligente" in html
    assert "default-src 'self'" in r.headers["Content-Security-Policy"]
    assert r.headers["X-Content-Type-Options"] == "nosniff" and r.headers["Cache-Control"] == "no-store"
    assert "simulé" in html and "validation expérimentale" in html
    for path in ("/static/dashboard.js", "/static/dashboard.css"):
        assert c.get(path).status_code == 200


def test_page_sans_ressource_exterieure_ni_innerhtml():
    from pathlib import Path
    web = Path(__file__).resolve().parents[1] / "flask_app" / "web"
    import re
    for f in web.iterdir():
        text = f.read_text(encoding="utf-8")
        assert not re.search(r"https?://", text), f.name              # ni CDN ni police externe
        assert "innerHTML" not in text and "eval(" not in text, f.name  # les données ne sont jamais du HTML


def test_statut_donne_le_delai_minimal(tmp_path):
    c, *_ = client_for(tmp_path)
    assert c.get("/api/status").get_json()["cooldown_s"] == 600


def test_les_statuts_d_accuse_du_tableau_de_bord_sont_ceux_du_flux():
    from pathlib import Path
    from flask_app import command_flow as cf
    js = (Path(__file__).resolve().parents[1] / "flask_app" / "web" / "dashboard.js").read_text(encoding="utf-8")
    for s in (cf.REFUSED_BY_ESP, cf.UNKNOWN_BY_ESP, cf.ACK_UNEXPECTED):
        assert f'"{s}"' in js, s                       # un statut renommé dans le flux doit l'être ici aussi
