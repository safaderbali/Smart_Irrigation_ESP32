"""Tests de flask_app/send_worker.py et flask_app/sender.py (5.3, D62, D63, D64).

Faux serveurs sur 127.0.0.1 et VRAIS processus enfants : aucun accès à Internet, aucune vraie clé.
Ils vérifient la terminaison effective de l'enfant, la confirmation de sa mort et le maintien du verrou.
"""
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest
import requests

sys.path.insert(0, str(Path(__file__).resolve().parent))      # tests/ n'est pas un paquet

from flask_app import send_worker as sw
from flask_app import sender
from flask_app.sender import CERTAIN, SUCCESS, UNCERTAIN, WriteRunner, classify_result, pid_alive

from fake_thingspeak import FakeTS, closed_port  # noqa: E402

KEY = "CLE-FACTICE-NE-JAMAIS-AFFICHER-123"


@pytest.fixture
def ts():
    made = []

    def make(mode="ok", body="57"):
        s = FakeTS(mode, body)
        made.append(s)
        return s
    yield make
    for s in made:
        s.close()


@pytest.fixture(autouse=True)
def cle(monkeypatch):
    monkeypatch.setenv(sw.ENV_WRITE_KEY, KEY)


def runner_for(url, **kw):
    args = dict(startup_guard_s=0, spacing_s=0.1, limit_s=1.0, parent_wait_s=4.0, extra_args=("--base-url", url))
    args.update(kw)
    return WriteRunner(**args)


# ---------- D62 : classification ----------

@pytest.mark.parametrize("result,expected", [
    ({"phase": "response", "status": 200, "body": "57"}, SUCCESS),
    ({"phase": "response", "status": 200, "body": " 8\n"}, SUCCESS),
    ({"phase": "response", "status": 200, "body": "0"}, CERTAIN),
    ({"phase": "response", "status": 200, "body": "000"}, CERTAIN),
    ({"phase": "response", "status": 200, "body": ""}, UNCERTAIN),
    ({"phase": "response", "status": 200, "body": "-3"}, UNCERTAIN),
    ({"phase": "response", "status": 200, "body": "1.5"}, UNCERTAIN),
    ({"phase": "response", "status": 200, "body": "{\"a\": 1}"}, UNCERTAIN),
    ({"phase": "response", "status": 200, "body": "٣"}, UNCERTAIN),
    ({"phase": "response", "status": 200, "body": None}, UNCERTAIN),
    ({"phase": "response", "status": 400, "body": "x"}, CERTAIN),
    ({"phase": "response", "status": 401, "body": "x"}, CERTAIN),
    ({"phase": "response", "status": 403, "body": "x"}, CERTAIN),
    ({"phase": "response", "status": 404, "body": "x"}, CERTAIN),
    ({"phase": "response", "status": 429, "body": "x"}, CERTAIN),
    ({"phase": "response", "status": 301, "body": ""}, UNCERTAIN),
    ({"phase": "response", "status": 302, "body": ""}, UNCERTAIN),
    ({"phase": "response", "status": 500, "body": "x"}, UNCERTAIN),
    ({"phase": "response", "status": 502, "body": "x"}, UNCERTAIN),
    ({"phase": "response", "status": 204, "body": ""}, UNCERTAIN),
    ({"phase": "response", "status": True, "body": "57"}, UNCERTAIN),
    ({"phase": "response", "status": "200", "body": "57"}, UNCERTAIN),
    ({"phase": "not_sent", "error": "NewConnectionError"}, CERTAIN),
    ({"phase": "sent_no_response", "error": "ReadTimeout"}, UNCERTAIN),
    ({"phase": "inconnue"}, UNCERTAIN),
    ({}, UNCERTAIN),
    (None, UNCERTAIN),
    ("texte", UNCERTAIN),
])
def test_classification_d62(result, expected):
    assert classify_result(result)[0] == expected


# ---------- D62 : une ConnectionError générique est INCERTAINE ----------

class _Session:
    def __init__(self, exc):
        self.exc = exc

    def post(self, *a, **k):
        raise self.exc


@pytest.mark.parametrize("exc,phase", [
    (requests.exceptions.ConnectionError("boum"), "sent_no_response"),
    (requests.exceptions.ReadTimeout("lent"), "sent_no_response"),
    (requests.exceptions.ChunkedEncodingError("coupé"), "sent_no_response"),
    (requests.exceptions.SSLError("tls"), "sent_no_response"),
    (RuntimeError("inattendu"), "sent_no_response"),
    (requests.exceptions.ConnectTimeout("délai de connexion"), "not_sent"),
])
def test_exceptions_fausse_session(exc, phase):
    r = sw.perform_write(KEY, "1:on 60", "http://127.0.0.1:9", session=_Session(exc))
    assert r["phase"] == phase and r["status"] is None
    assert KEY not in repr(r)


def test_chaine_melant_connexion_non_etablie_et_envoi_possible_est_incertaine():
    """Si la chaîne contient AUSSI un type qui montre que la requête a pu partir, le résultat est incertain."""
    import urllib3
    try:
        try:
            raise urllib3.exceptions.ProtocolError("connexion coupée après l'envoi")
        except urllib3.exceptions.ProtocolError:
            raise urllib3.exceptions.NewConnectionError(None, "échec de connexion")
    except urllib3.exceptions.NewConnectionError as e:
        mixed = e
    assert sw.proves_not_sent(urllib3.exceptions.NewConnectionError(None, "seul")) is True
    assert sw.proves_not_sent(mixed) is False
    assert sw.proves_not_sent(requests.exceptions.ConnectionError(mixed)) is False
    assert sw.proves_not_sent(requests.exceptions.ConnectionError("générique")) is False


def test_port_ferme_est_un_echec_certain_reel():
    r = sw.perform_write(KEY, "1:on 60", f"http://127.0.0.1:{closed_port()}")
    assert r["phase"] == "not_sent", r


def test_serveur_qui_coupe_apres_la_requete_est_incertain(ts):
    s = ts("close")
    r = sw.perform_write(KEY, "1:on 60", s.url)
    assert r["phase"] == "sent_no_response", r
    assert len(s.requests) == 1


def test_delai_de_lecture_est_incertain(ts, monkeypatch):
    monkeypatch.setattr(sw, "READ_TIMEOUT_S", 0.5)
    s = ts("mute")
    r = sw.perform_write(KEY, "1:on 60", s.url)
    assert r["phase"] == "sent_no_response", r


@pytest.mark.parametrize("mode,status,body", [("ok", 200, "57"), ("zero", 200, "0"), ("status:400", 400, "x"),
                                              ("status:500", 500, "x"), ("redirect", 301, "")])
def test_reponses_http(ts, mode, status, body):
    s = ts(mode)
    r = sw.perform_write(KEY, "12:on 127", s.url)
    assert (r["phase"], r["status"], r["body"]) == ("response", status, body)
    assert len(s.requests) == 1                        # aucune redirection suivie, aucun réessai
    head, payload = s.requests[0]
    assert head.startswith("POST /update ") and KEY not in head      # la clé n'est pas dans l'URL
    assert KEY in payload and "field1=12%3Aon+127" in payload         # elle est dans le corps


def test_commande_invalide():
    for bad in ((0, 100), (True, 100), (1.5, 100), (1, 59), (1, 301), (1, "60"), (1, True)):
        with pytest.raises(ValueError):
            sw.build_command(*bad)
    assert sw.build_command(7, 127) == "7:on 127"


def test_l_enfant_refuse_une_url_non_locale(capsys):
    assert sw.main(["--id", "1", "--seconds", "60", "--base-url", "http://exemple.invalide"]) == 2
    assert sw.main(["--id", "1", "--seconds", "60", "--base-url", "http://127.0.0.1.exemple.invalide:80"]) == 2
    assert capsys.readouterr().out == ""


# ---------- D63 : vrais processus enfants ----------

def test_enfant_succes_mort_confirmee_et_pid_mort(ts):
    s = ts("ok")
    r = runner_for(s.url).run_write(1, 100)
    assert (r.outcome, r.dead_confirmed, r.killed) == (SUCCESS, True, False)
    assert r.pid is not None and not pid_alive(r.pid)
    assert KEY not in repr(r)


@pytest.mark.parametrize("mode,outcome", [("zero", CERTAIN), ("status:404", CERTAIN), ("redirect", UNCERTAIN),
                                          ("close", UNCERTAIN), ("status:500", UNCERTAIN), ("empty", UNCERTAIN)])
def test_enfant_classes_d62(ts, mode, outcome):
    r = runner_for(ts(mode).url).run_write(1, 100)
    assert r.outcome == outcome and r.dead_confirmed and not pid_alive(r.pid)


def test_enfant_port_ferme_certain():
    # Windows met environ 2 s à refuser une connexion locale : la limite de l'enfant doit le permettre.
    r = runner_for(f"http://127.0.0.1:{closed_port()}", limit_s=8.0, parent_wait_s=11.0).run_write(1, 100)
    assert r.outcome == CERTAIN and r.dead_confirmed


def test_enfant_cle_absente_certain(monkeypatch, ts):
    monkeypatch.delenv(sw.ENV_WRITE_KEY)
    s = ts("ok")
    r = runner_for(s.url).run_write(1, 100)
    assert r.outcome == CERTAIN and s.requests == []


@pytest.mark.parametrize("mode", ["mute", "trickle"])
def test_minuteur_de_l_enfant_le_termine_vraiment(ts, mode):
    """Serveur muet ou au goutte-à-goutte : requests seul ne s'arrêterait pas à temps."""
    s = ts(mode)
    t = time.monotonic()
    r = runner_for(s.url, limit_s=1.0, parent_wait_s=6.0).run_write(1, 100)
    assert time.monotonic() - t < 4.0
    assert r.outcome == UNCERTAIN and r.dead_confirmed and not r.killed
    assert r.pid is not None and not pid_alive(r.pid)


def test_arret_force_par_le_parent_tue_vraiment_l_enfant(ts):
    """Le minuteur de l'enfant est repoussé à 30 s : c'est le parent qui doit tuer, et confirmer la mort."""
    s = ts("mute")
    t = time.monotonic()
    r = runner_for(s.url, limit_s=30.0, parent_wait_s=1.0).run_write(1, 100)
    assert time.monotonic() - t < 4.0
    assert r.killed and r.outcome == UNCERTAIN and r.dead_confirmed
    assert r.pid is not None and not pid_alive(r.pid)


def test_jamais_deux_ecritures_simultanees(ts):
    s = ts("slow")
    runner = runner_for(s.url, limit_s=5.0, parent_wait_s=8.0)
    results = []
    threads = [threading.Thread(target=lambda: results.append(runner.run_write(1, 100))) for _ in range(2)]
    threads[0].start()
    time.sleep(0.5)                                    # la première écriture est en cours
    threads[1].start()
    for t in threads:
        t.join(15)
    assert sorted(r.refused for r in results) == [False, True]
    assert any("déjà en cours" in r.reason for r in results if r.refused)
    assert s.max_active == 1 and len(s.requests) == 1


def test_espacement_et_garde_de_demarrage(ts):
    s = ts("ok")
    runner = runner_for(s.url, startup_guard_s=30, spacing_s=30)
    r = runner.run_write(1, 100)
    assert r.refused and "espacement" in r.reason and s.requests == []        # garde de démarrage
    assert runner.remaining_wait() > 20


# ---------- D63 : verrou et état BLOQUÉ (faux processus) ----------

class FakeClock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


class FakeProc:
    def __init__(self, pid=100, out=b"", stuck=False, kill_error=None):
        self.pid, self.out, self.stuck, self.kill_error = pid, out, stuck, kill_error
        self.dead = not stuck

    def communicate(self, timeout=None):
        if self.stuck and not self.dead:
            raise subprocess.TimeoutExpired("x", timeout)
        return self.out, None

    def kill(self):
        if self.kill_error:
            raise self.kill_error

    def poll(self):
        return 0 if self.dead else None


def make_fake(procs, clock, alive=lambda pid: False, **kw):
    calls = []

    def popen(argv, **kwargs):
        calls.append((argv, kwargs))
        return procs.pop(0)
    args = dict(clock=clock, popen=popen, alive=alive, startup_guard_s=0, spacing_s=20)
    args.update(kw)
    return WriteRunner(**args), calls


OK_OUT = b'{"pid": 100}\n{"phase": "response", "status": 200, "body": "5", "error": null}\n'


def test_echec_de_kill_bloque_et_garde_le_verrou():
    clock = FakeClock()
    proc = FakeProc(stuck=True, kill_error=PermissionError("refusé"))
    runner, calls = make_fake([proc], clock)
    r = runner.run_write(1, 100)
    assert r.outcome == UNCERTAIN and r.dead_confirmed is False
    assert runner.status() == "BLOQUÉ"
    r2 = runner.run_write(2, 100)
    assert r2.refused and "BLOQUÉ" in r2.reason and len(calls) == 1            # aucun nouveau processus
    clock.t += 500
    assert runner.status() == "BLOQUÉ" and runner.try_unblock() is False       # le temps ne suffit pas
    proc.dead = True                                                            # la mort est enfin confirmée
    assert runner.try_unblock() is True and runner.status() == "libre"
    assert runner.run_write(3, 100).refused                                     # puis l'espacement s'applique
    clock.t += 20
    runner._popen = lambda *a, **k: FakeProc(out=OK_OUT)
    assert runner.run_write(3, 100).outcome == SUCCESS


def test_kill_ok_mais_mort_non_obtenue_bloque():
    clock = FakeClock()
    proc = FakeProc(stuck=True)                                                 # kill passe, mais communicate expire
    runner, calls = make_fake([proc], clock)
    r = runner.run_write(1, 100)
    assert r.killed and r.dead_confirmed is False and runner.status() == "BLOQUÉ"


def test_lanceur_windows_pid_reel_encore_vivant_garde_le_verrou():
    clock = FakeClock()
    live = {"on": True}
    out = b'{"pid": 200}\n{"phase": "response", "status": 200, "body": "5", "error": null}\n'
    runner, calls = make_fake([FakeProc(pid=100, out=out)], clock, alive=lambda pid: live["on"] and pid == 200)
    r = runner.run_write(1, 100)
    assert r.outcome == SUCCESS and r.dead_confirmed is False and runner.status() == "BLOQUÉ"
    assert runner.run_write(2, 100).refused and len(calls) == 1
    live["on"] = False
    assert runner.try_unblock() is True


def test_pid_inconnu_attend_la_limite_de_l_enfant():
    clock = FakeClock()
    runner, _ = make_fake([FakeProc(pid=100, out=b"")], clock, limit_s=15)
    r = runner.run_write(1, 100)
    assert r.outcome == UNCERTAIN and r.dead_confirmed is False
    clock.t += 16.5
    assert runner.try_unblock() is True


def test_exception_apres_le_lancement_garde_le_verrou():
    clock = FakeClock()

    class Boom(FakeProc):
        def communicate(self, timeout=None):
            raise ValueError("lecture impossible")
    proc = Boom(stuck=True)
    runner, calls = make_fake([proc], clock)
    r = runner.run_write(1, 100)
    assert r.outcome == UNCERTAIN and r.dead_confirmed is False and runner.status() == "BLOQUÉ"


def test_lancement_impossible_est_un_echec_certain_sans_verrou_bloque():
    clock = FakeClock()

    def popen(*a, **k):
        raise FileNotFoundError("python introuvable")
    runner = WriteRunner(clock=clock, popen=popen, startup_guard_s=0)
    r = runner.run_write(1, 100)
    assert r.outcome == CERTAIN and r.dead_confirmed is True and runner.status() == "libre"


def test_espacement_apres_une_ecriture():
    clock = FakeClock()
    runner, calls = make_fake([FakeProc(out=OK_OUT)], clock, spacing_s=20)
    assert runner.run_write(1, 100).outcome == SUCCESS
    r = runner.run_write(2, 100)
    assert r.refused and "espacement" in r.reason
    clock.t += 19.9
    assert runner.remaining_wait() > 0
    clock.t += 0.2
    assert runner.remaining_wait() == 0


def test_la_cle_ne_passe_pas_par_la_ligne_de_commande():
    clock = FakeClock()
    runner, calls = make_fake([FakeProc(out=OK_OUT)], clock)
    runner.run_write(1, 100)
    argv, kwargs = calls[0]
    assert KEY not in " ".join(argv) and argv[:3] == [sys.executable, "-m", "flask_app.send_worker"]
    assert kwargs["stderr"] == subprocess.DEVNULL


def test_pid_alive():
    assert pid_alive(__import__("os").getpid())
    p = subprocess.Popen([sys.executable, "-c", "pass"])
    p.wait()
    assert not pid_alive(p.pid)
