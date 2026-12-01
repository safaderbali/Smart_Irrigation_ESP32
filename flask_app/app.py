"""Étape 5.4 : points d'accès Flask (réseau local seulement : 127.0.0.1) et démarrage.

    GET  /                                -> tableau de bord (flask_app/web)
    GET  /api/health                      -> {"ok": true}
    GET  /api/status                      -> état complet (drapeaux, dernière décision, dernière commande, accusé)
    GET  /api/decision?mode=auto|manual&source=live|demo   -> décision À BLANC (n'écrit rien, n'envoie rien)
    POST /api/send   {"confirm": true, "source": "live"|"demo"}   -> mode manuel
          sans IRRIGATION_ALLOW_REAL_SEND=1 au démarrage, ou sans "confirm": true : résultat « dry_run »
          (rien n'est envoyé). Sinon : « started » (202), l'envoi se poursuit en arrière-plan ; l'état se lit
          avec /api/status. Corps JSON obligatoire (Content-Type: application/json).

Démarrage : python -m flask_app.app   (un seul processus, sans rechargeur : D63). Variables d'environnement
(noms seulement, voir .env.example) : TS_READ_KEY_A, TS_WRITE_KEY_B, IRRIGATION_ALLOW_REAL_SEND,
IRRIGATION_AUTO, IRRIGATION_DEMO_MODE, IRRIGATION_PORT. Les clés ne sont jamais affichées ni renvoyées.
"""
import os
import sys
import threading
from pathlib import Path

from flask import Flask, jsonify, request, send_from_directory
from werkzeug.exceptions import HTTPException

from . import config
from .service import DEMO_LABEL, Service, ServiceUnavailable, decision_dict, make_ack_reader, window_dict
from .thingspeak_client import ThingSpeakError

ROOT = Path(__file__).resolve().parents[1]
WEB_DIR = Path(__file__).resolve().parent / "web"
CARD_FILE = ROOT / "ml_model" / "artifacts" / "model_card.json"
HOST = "127.0.0.1"
DEFAULT_PORT = 5000


def _body():
    if not request.is_json:
        return None
    data = request.get_json(silent=True)
    return data if isinstance(data, dict) else None


def create_app(service):
    app = Flask(__name__, static_folder=str(WEB_DIR), static_url_path="/static")
    app.json.ensure_ascii = False

    @app.after_request
    def headers(resp):
        # Page locale seulement : ni script ni ressource extérieurs, pas de mise en cache.
        resp.headers["Content-Security-Policy"] = "default-src 'self'; frame-ancestors 'none'"
        resp.headers["X-Content-Type-Options"] = "nosniff"
        resp.headers["Cache-Control"] = "no-store"
        return resp

    @app.get("/")
    def index():
        return send_from_directory(WEB_DIR, "index.html")

    def run(fn):
        try:
            return fn()
        except ServiceUnavailable as e:
            return jsonify(error=f"modèle indisponible : {e}"), 503
        except ThingSpeakError as e:
            return jsonify(error=f"lecture du canal A impossible : {e}"), 502
        except PermissionError as e:
            return jsonify(error=str(e)), 403
        except ValueError as e:
            return jsonify(error=str(e)), 400

    @app.get("/api/health")
    def health():
        return jsonify(ok=True)

    @app.get("/api/status")
    def status():
        return jsonify(service.status())

    @app.get("/api/decision")
    def decision():
        mode = request.args.get("mode", "manual")
        source = request.args.get("source", "live")

        def go():
            ev = service.evaluate(mode, source)
            return jsonify(source=source, label=DEMO_LABEL if source == "demo" else None,
                           now=ev.now.isoformat(), decision=decision_dict(ev.decision),
                           window=window_dict(ev.window), rien_envoye=True)
        return run(go)

    @app.post("/api/send")
    def send():
        body = _body()
        if body is None:
            return jsonify(error="corps JSON (objet) obligatoire, Content-Type: application/json"), 415
        confirm = body.get("confirm") is True
        source = body.get("source", "live")
        res = run(lambda: jsonify(service.send("manual", confirm=confirm, source=source)))
        if isinstance(res, tuple):
            return res
        data = res.get_json()
        code = {"started": 202, "busy": 409, "refused": 409}.get(data.get("result"), 200)
        res.status_code = code
        return res

    @app.errorhandler(Exception)
    def unexpected(e):
        if isinstance(e, HTTPException):            # 404, 405... : leur propre code, jamais 500
            return jsonify(error=e.name), e.code
        return jsonify(error=f"erreur interne ({type(e).__name__})"), 500

    return app


def build_service(env=None):
    from .command_flow import CommandFlow
    from .sender import WriteRunner
    predictor, model_error = None, None
    try:
        sys.path.insert(0, str(ROOT))
        from ml_model.predict import Predictor
        predictor = Predictor(CARD_FILE)
    except Exception as e:                      # noqa: BLE001
        model_error = f"{type(e).__name__} : {e}"
    flow = CommandFlow(WriteRunner(), make_ack_reader())
    return Service(predictor, flow, env=env, model_error=model_error)


def run_server(app, port):
    """Un seul processus, sans rechargeur (D63 : jamais deux processus pouvant écrire) ; réseau local seulement."""
    app.run(host=HOST, port=port, debug=False, use_reloader=False, threaded=True)


def main():
    service = build_service()
    app = create_app(service)
    if service.auto_enabled():
        service.start_auto(threading.Event())
    port = int(os.environ.get("IRRIGATION_PORT") or DEFAULT_PORT)
    print(f"Flask : http://{HOST}:{port}  envoi réel autorisé : {service.real_send_allowed()}  "
          f"automatique : {service.auto_enabled()}  démo : {service.demo_enabled()}  "
          f"modèle : {'OK' if service.model_error is None else 'INDISPONIBLE'}")
    run_server(app, port)


if __name__ == "__main__":
    main()
