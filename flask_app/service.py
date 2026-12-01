"""Étape 5.4 : service de décision et d'envoi (sans Flask : la logique est testable seule).

Service.evaluate(mode, source)  : lit la fenêtre (canal A), l'état, appelle decide() ; N'ÉCRIT RIEN.
Service.send(mode, confirm, source) : décide, puis, SEULEMENT si l'envoi réel est autorisé (variable
    IRRIGATION_ALLOW_REAL_SEND=1 au démarrage) ET confirmé (confirm=True), lance CommandFlow.send dans un
    fil d'arrière-plan (appel bloquant de ~2 min) et répond tout de suite. Sinon : résultat « dry_run »
    (à blanc) ou « no_send ». Une seule commande à la fois ; la décision est refaite au moment du clic.
Service.tick()  : un cycle de la boucle automatique (mode "auto", seuil D55). La boucle n'existe que si
    IRRIGATION_AUTO=1 ; elle n'envoie réellement que si l'envoi réel est autorisé.
Source "demo" (IRRIGATION_DEMO_MODE=1 seulement) : fenêtre FIXE de secours (profil A), ce ne sont PAS des
    mesures. decide() s'applique entièrement (D45, D58, modèle, D60) ; seule la lecture de la fenêtre est
    remplacée. Tout résultat issu de cette source est marqué "DEMO_FIXE". Elle ne sert qu'à la démonstration
    si le simulateur ne publie plus ; elle ne doit jamais être présentée comme une mesure.
Aucune clé n'est lue, affichée ou renvoyée ici ; les messages d'erreur renvoyés ne contiennent ni URL ni clé.
"""
import os
import re
import threading
from dataclasses import dataclass
from datetime import datetime, timezone

from . import config
from . import send_worker as sw
from . import state as st
from .command_flow import SendRefused
from .decision import decide
from .thingspeak_client import fetch_channel_a
from .window import compute_window

ENV_ALLOW_REAL_SEND = "IRRIGATION_ALLOW_REAL_SEND"
ENV_AUTO = "IRRIGATION_AUTO"
ENV_DEMO_MODE = "IRRIGATION_DEMO_MODE"
AUTO_INTERVAL_S = 60
ACK_FETCH_RESULTS = 5
SOURCES = ("live", "demo")
DEMO_LABEL = "DEMO_FIXE"
# Moyennes observées en profil A (essai à blanc 5.2.4) : valeurs de démonstration, pas des mesures.
DEMO_MEANS = {"soil_hum_pre1h": 18.40, "soil_temp_pre1h": 23.50, "air_temp_pre1h": 33.00, "air_rh_pre1h": 47.00}
_INT = re.compile(r"[0-9]+(\.0+)?")


class ServiceUnavailable(Exception):
    """Le modèle n'a pas pu être chargé : aucune décision n'est possible."""


@dataclass(frozen=True)
class Evaluation:
    decision: object
    window: dict
    source: str
    last: object
    state_error: str
    now: datetime


def make_ack_reader(fetch=fetch_channel_a):
    """Lecteur d'accusé pour CommandFlow : (identifiant, code) du dernier accusé du canal A, ou None.
    Champ 7 = identifiant accusé, champ 8 = code (stocké brut, non interprété)."""
    def read():
        feeds = fetch(results=ACK_FETCH_RESULTS)
        rows = []
        for e in feeds if isinstance(feeds, list) else []:
            if not isinstance(e, dict):
                continue
            eid = str(e.get("entry_id", "")).strip()
            v = str(e.get("field7", "")).strip()
            if _INT.fullmatch(eid) and _INT.fullmatch(v):
                code = e.get("field8")
                code = None if code is None or str(code).strip() == "" else str(code).strip()
                rows.append((int(float(eid)), int(float(v)), code))
        if not rows:
            return None
        _, ack_id, code = max(rows, key=lambda r: r[0])
        return ack_id, code
    return read


def decision_dict(d):
    return {"action": d.action, "mode": d.mode, "reasons": list(d.reasons), "seconds": d.seconds,
            "quantity_uc": d.quantity_uc, "unit": "u.c. (jamais des litres)",
            "inputs": d.inputs, "out_of_domain": d.out_of_domain}


def window_dict(w):
    keys = ("ok", "reasons", "means", "n_entries", "newest_entry_id", "newest_age_s", "span_s")
    return {k: w.get(k) for k in keys if k in w}


def record_dict(r):
    if r is None:
        return None
    return {"command_id": r.command_id, "seconds": r.seconds, "status": r.status,
            "attempts": [list(a) for a in r.attempts], "ack_code": r.ack_code, "notes": list(r.notes)}


class Service:
    def __init__(self, predictor, flow, fetch=None, wall=None, env=None, state_path=None, model_error=None):
        self.predictor, self.flow, self.model_error = predictor, flow, model_error
        self._fetch = fetch or fetch_channel_a
        self._wall = wall or (lambda: datetime.now(timezone.utc))
        self._env = os.environ if env is None else env
        self._state_path = state_path
        self._send_lock = threading.Lock()
        self._thread = None
        self._send_info = None
        self.last_evaluation = None
        self.last_auto = None

    # ---- drapeaux (lus à chaque fois, fixés au démarrage par l'environnement) ----
    def _flag(self, name):
        return (self._env.get(name) or "").strip() == "1"

    def real_send_allowed(self):
        return self._flag(ENV_ALLOW_REAL_SEND)

    def demo_enabled(self):
        return self._flag(ENV_DEMO_MODE)

    def auto_enabled(self):
        return self._flag(ENV_AUTO)

    def _sending(self):
        return self._thread is not None and self._thread.is_alive()

    # ---- décision (lecture seule) ----
    def evaluate(self, mode, source="live"):
        if self.model_error:
            raise ServiceUnavailable(self.model_error)
        if mode not in config.MODES:
            raise ValueError(f"mode invalide : {mode!r}")
        if source not in SOURCES:
            raise ValueError(f"source invalide : {source!r}")
        if source == "demo" and not self.demo_enabled():
            raise PermissionError(f"mode démonstration non activé ({ENV_DEMO_MODE}=1 au démarrage)")
        now = self._wall()
        if source == "demo":
            window = {"ok": True, "reasons": [], "means": dict(DEMO_MEANS)}
        else:
            window = compute_window(self._fetch(), now)           # ThingSpeakError possible : à l'appelant
        try:
            last, serr = st.load_state(self._state_path), None
        except st.StateError as e:
            last, serr = None, str(e)
        decision = decide(window, self.predictor, mode, now,
                          last_sent_at=None if last is None else last.recorded_at, state_error=serr)
        ev = Evaluation(decision, window, source, last, serr, now)
        self.last_evaluation = {"at": now.isoformat(), "source": source, "decision": decision_dict(decision),
                                "window": window_dict(window), "label": DEMO_LABEL if source == "demo" else None}
        return ev

    # ---- envoi ----
    def send(self, mode="manual", confirm=False, source="live"):
        if not self._send_lock.acquire(blocking=False):
            return {"result": "busy", "reason": "une demande d'envoi est déjà en cours de traitement"}
        try:
            if self._sending():
                return {"result": "busy", "reason": "une commande est déjà en cours d'envoi"}
            ev = self.evaluate(mode, source)
            info = {"source": source, "label": DEMO_LABEL if source == "demo" else None,
                    "decision": decision_dict(ev.decision)}
            if ev.decision.action != "send":
                info["result"] = "no_send"
                return info
            info["command"] = f"<id>:on {ev.decision.seconds}"
            if not self.real_send_allowed():
                info.update(result="dry_run", reason=f"envoi réel non autorisé ({ENV_ALLOW_REAL_SEND}=1 absent au démarrage)")
                return info
            if confirm is not True:
                info.update(result="dry_run", reason="confirmation absente")
                return info
            if not (self._env.get(sw.ENV_WRITE_KEY) or "").strip():
                info.update(result="refused", reason=f"clé d'écriture absente (variable {sw.ENV_WRITE_KEY})")
                return info
            seconds = ev.decision.seconds
            self._send_info = {"state": "running", "seconds": seconds, "source": source,
                               "started_at": self._wall().isoformat()}
            self._thread = threading.Thread(target=self._run_send, args=(seconds, self._send_info), daemon=True)
            self._thread.start()
            info["result"] = "started"
            return info
        finally:
            self._send_lock.release()

    def _run_send(self, seconds, base):
        try:
            rec = self.flow.send(seconds)
            self._send_info = {**base, "state": "done", "record": record_dict(rec)}
        except SendRefused as e:
            self._send_info = {**base, "state": "refused", "error": str(e)}
        except Exception as e:                    # noqa: BLE001 : pas de trace, pas d'URL
            self._send_info = {**base, "state": "error", "error": type(e).__name__}

    # ---- boucle automatique ----
    def tick(self):
        """Un cycle automatique. Ne lève jamais : le résultat (ou l'erreur) est gardé dans last_auto."""
        at = self._wall().isoformat()
        try:
            res = self.send("auto", confirm=True, source="live")
            self.last_auto = {"at": at, "result": res.get("result"), "reason": res.get("reason"),
                              "decision": res.get("decision")}
        except Exception as e:                    # noqa: BLE001
            self.last_auto = {"at": at, "result": "error", "reason": type(e).__name__}
        return self.last_auto

    def start_auto(self, stop_event, interval_s=AUTO_INTERVAL_S):
        def loop():
            while not stop_event.is_set():
                self.tick()
                stop_event.wait(interval_s)
        t = threading.Thread(target=loop, daemon=True)
        t.start()
        return t

    # ---- état ----
    def status(self):
        rec = None
        try:
            rec = self.flow.refresh_late_ack()
        except Exception:                         # noqa: BLE001
            rec = getattr(self.flow, "last_record", None)
        try:
            last, serr = st.load_state(self._state_path), None
        except st.StateError as e:
            last, serr = None, str(e)
        if serr:
            state_file = {"error": serr}
        elif last is None:
            state_file = None
        else:
            state_file = {"command_id": last.command_id, "recorded_at": last.recorded_at.isoformat(),
                          "seconds": last.seconds}
        return {
            "now": self._wall().isoformat(),
            "cooldown_s": config.COOLDOWN_S,
            "real_send_allowed": self.real_send_allowed(),
            "auto_enabled": self.auto_enabled(),
            "demo_enabled": self.demo_enabled(),
            "model_error": self.model_error,
            "runner": self.flow.runner.status() if hasattr(self.flow, "runner") else None,
            "sending": self._sending(),
            "send": self._send_info,
            "last_command": record_dict(rec),
            "state_file": state_file,
            "last_evaluation": self.last_evaluation,
            "last_auto": self.last_auto,
        }
