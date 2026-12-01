"""Faux composants de l'étape 5.4 (modèle, flux d'envoi, canal A) : aucun réseau, aucun envoi réel."""
import threading
from datetime import datetime, timedelta, timezone

from flask_app import state as st
from flask_app.command_flow import CommandRecord
from flask_app.service import Service

NOW = datetime(2026, 12, 1, 9, 0, 0, tzinfo=timezone.utc)
SECRET = "SECRETKEY1234567"


class FakePredictor:
    domain = {"soil_hum_pre1h": (13.8867, 29.8367), "soil_temp_pre1h": (19.7, 27.3167),
              "air_temp_pre1h": (24.5, 37.4833), "air_rh_pre1h": (36.0833, 66.0833)}
    target = "volume_counter_units"
    card = {"output": {"train_min": 1036.0, "train_max": 4489.0}}

    def __init__(self, uc=2245.6):
        self.uc, self.calls = uc, 0

    def predict(self, inputs, strict=False):
        self.calls += 1
        return {"volume_counter_units": self.uc, "unit": "u.c.", "in_domain": True, "inputs": inputs}


class FakeRunner:
    def status(self):
        return "libre"


class FakeFlow:
    """Imite CommandFlow : écrit l'état de préparation comme le vrai, peut bloquer sur un évènement."""
    def __init__(self, state_path, gate=None, error=None):
        self.runner, self.state_path, self.gate, self.error = FakeRunner(), state_path, gate, error
        self.sent, self.last_record = [], None
        self.started = threading.Event()

    def send(self, seconds):
        self.started.set()
        if self.error:
            raise self.error
        if self.gate is not None:
            assert self.gate.wait(10)
        st.save_state(len(self.sent) + 1, NOW, seconds, self.state_path)
        self.sent.append(seconds)
        self.last_record = CommandRecord(len(self.sent), seconds, "ACQUITTÉE", [("success", "entrée n° 5")], 1, [])
        return self.last_record

    def refresh_late_ack(self):
        return self.last_record


def make_feeds(now=NOW, n=15, soil="18.4", age=5):
    feeds = []
    for i in range(n):
        t = now - timedelta(seconds=age + (n - 1 - i) * 20)
        feeds.append({"entry_id": 100 + i, "created_at": t.strftime("%Y-%m-%dT%H:%M:%SZ"),
                      "field1": "33.0", "field2": "47.0", "field3": "23.5", "field4": soil})
    return feeds


def build(tmp_path, env=None, feeds=None, predictor=None, flow=None, **kw):
    path = tmp_path / "state.json"
    calls = {"fetch": 0}
    data = make_feeds() if feeds is None else feeds

    def fetch(results=None):
        calls["fetch"] += 1
        if isinstance(data, Exception):
            raise data
        return data
    flow = flow or FakeFlow(path)
    svc = Service(predictor or FakePredictor(), flow, fetch=fetch, wall=lambda: NOW,
                  env={} if env is None else env, state_path=path, **kw)
    return svc, flow, calls, path




def build_service(tmp_path, env=None, feeds=None, predictor=None, gate=None, **kw):
    """Pour les tests Flask : (service, flux) avec un flux simulé éventuellement bloqué par `gate`."""
    flow = FakeFlow(tmp_path / "state.json", gate=gate)
    svc, flow, _, _ = build(tmp_path, env=env, feeds=feeds, predictor=predictor, flow=flow, **kw)
    return svc, flow
