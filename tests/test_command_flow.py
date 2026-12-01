"""Tests de flask_app/command_flow.py (5.3, D43, D59, D62, D64) : faux exécuteur, horloge simulée.

Aucun réseau, aucun processus, aucune attente réelle. Les tests d'intégration avec de vrais processus enfants
sont dans tests/test_sender.py et à la fin de ce fichier.
"""
import sys
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from flask_app import command_flow as cf
from flask_app import send_worker as sw
from flask_app import state as st
from flask_app.sender import CERTAIN, SUCCESS, UNCERTAIN, WriteResult, WriteRunner

sys.path.insert(0, str(Path(__file__).resolve().parent))      # tests/ n'est pas un paquet
from fake_thingspeak import FakeTS  # noqa: E402

KEY = "CLE-FACTICE-NE-JAMAIS-AFFICHER-456"
W0 = datetime(2026, 12, 1, 8, 0, 0, tzinfo=timezone.utc)


class Clock:
    def __init__(self):
        self.t = 5000.0
        self.sleeps = []

    def __call__(self):
        return self.t

    def sleep(self, dt):
        self.sleeps.append(dt)
        self.t += dt


class FakeRunner:
    """Même interface que WriteRunner ; sort des résultats scriptés et applique l'espacement de 20 s."""
    def __init__(self, clock, script, spacing=20.0, busy_status="libre"):
        self.clock, self.script, self.spacing = clock, list(script), spacing
        self.calls = []                    # [(id, secondes, instant)]
        self.next_allowed = clock() - 1
        self.duration = 2.0
        self.state = busy_status

    def status(self):
        return self.state

    def remaining_wait(self):
        return max(0.0, self.next_allowed - self.clock())

    def run_write(self, command_id, seconds):
        self.calls.append((command_id, seconds, self.clock()))
        outcome, detail = self.script.pop(0)
        self.clock.t += self.duration
        self.next_allowed = self.clock() + self.spacing
        return WriteResult(outcome=outcome, detail=detail, dead_confirmed=True, pid=1)


def make(tmp_path, script, ack_at=None, ack_id=None, monkeypatch=None, **kw):
    clock = Clock()
    runner = FakeRunner(clock, script, **kw)
    t_start = clock()
    wall_t = {"n": 0}

    def wall():
        wall_t["n"] += 1
        return W0 + timedelta(seconds=wall_t["n"])

    def ack_reader():
        if ack_at is not None and clock() - t_start >= ack_at:
            return (ack_id if ack_id is not None else 1, 0)
        return None
    flow = cf.CommandFlow(runner, ack_reader, state_path=tmp_path / "etat.json", clock=clock, sleep=clock.sleep,
                          wall=wall, env={sw.ENV_WRITE_KEY: KEY})
    return flow, runner, clock


S = (SUCCESS, "entrée n° 9")
C = (CERTAIN, "refus")
U = (UNCERTAIN, "délai")


def test_succes_puis_accuse(tmp_path):
    flow, runner, clock = make(tmp_path, [S], ack_at=30)
    rec = flow.send(127)
    assert rec.status == cf.ACKED and rec.command_id == 1 and rec.attempts == [S]
    last = st.load_state(tmp_path / "etat.json")
    assert (last.command_id, last.seconds) == (1, 127)
    assert last.recorded_at > W0 + timedelta(seconds=1)        # heure de confirmation, postérieure à la préparation


def test_succes_sans_accuse_attend_120_s_depuis_t0(tmp_path):
    flow, runner, clock = make(tmp_path, [S])
    t_first = None
    rec = flow.send(100)
    t0 = runner.calls[0][2]
    assert rec.status == cf.NO_ACK
    assert 120 <= clock() - t0 <= 135                           # échéance T0 + 120 s, pas avant


def test_trois_echecs_certains_meme_identifiant_et_espacement(tmp_path):
    flow, runner, clock = make(tmp_path, [C, C, C], ack_at=5)
    rec = flow.send(100)
    assert rec.status == cf.WRITE_FAILED and len(rec.attempts) == 3
    assert [c[0] for c in runner.calls] == [1, 1, 1]            # même identifiant
    starts = [c[2] for c in runner.calls]
    assert starts[1] - starts[0] >= 22 and starts[2] - starts[1] >= 22     # 2 s d'écriture + 20 s d'espacement
    assert st.load_state(tmp_path / "etat.json").command_id == 1           # l'identifiant est consommé
    assert clock() - starts[0] < 100                            # pas d'attente d'accusé après un échec confirmé


def test_echec_certain_puis_succes(tmp_path):
    flow, runner, _ = make(tmp_path, [C, S], ack_at=60)
    rec = flow.send(100)
    assert rec.status == cf.ACKED and [a[0] for a in rec.attempts] == [CERTAIN, SUCCESS]


def test_resultat_incertain_aucun_reessai_puis_accuse(tmp_path):
    flow, runner, _ = make(tmp_path, [U, S], ack_at=50)
    rec = flow.send(100)
    assert len(runner.calls) == 1 and rec.status == cf.ACKED
    assert st.load_state(tmp_path / "etat.json").recorded_at == W0 + timedelta(seconds=1)   # préparation conservée


def test_resultat_incertain_sans_accuse(tmp_path):
    flow, runner, _ = make(tmp_path, [U, S])
    rec = flow.send(100)
    assert len(runner.calls) == 1 and rec.status == cf.UNCERTAIN_NO_ACK


def test_certain_puis_incertain_s_arrete(tmp_path):
    flow, runner, _ = make(tmp_path, [C, U, S])
    rec = flow.send(100)
    assert len(runner.calls) == 2 and rec.status == cf.UNCERTAIN_NO_ACK


def test_echeance_de_120_s_empeche_une_nouvelle_tentative(tmp_path):
    flow, runner, clock = make(tmp_path, [C, C, C])
    runner.duration = 100.0
    rec = flow.send(100)
    assert len(runner.calls) == 1 and rec.status == cf.WRITE_FAILED
    assert any("120 s" in n for n in rec.notes)


def test_la_preparation_est_ecrite_avant_l_envoi(tmp_path):
    flow, runner, _ = make(tmp_path, [C, C, C])
    seen = {}
    orig = runner.run_write

    def spy(cid, sec):
        seen["state"] = st.load_state(tmp_path / "etat.json")
        return orig(cid, sec)
    runner.run_write = spy
    flow.send(100)
    assert seen["state"].command_id == 1 and seen["state"].seconds == 100


def test_echec_de_la_preparation_aucun_envoi(tmp_path, monkeypatch):
    def boom(*a, **k):
        raise st.StateError("disque plein")
    monkeypatch.setattr(cf.st, "save_state", boom)
    flow, runner, _ = make(tmp_path, [S])
    with pytest.raises(cf.SendRefused) as e:
        flow.send(100)
    assert "aucun envoi" in str(e.value) and runner.calls == [] and not (tmp_path / "etat.json").exists()


def test_echec_de_la_confirmation_garde_la_preparation(tmp_path, monkeypatch):
    flow, runner, _ = make(tmp_path, [S], ack_at=10)
    real = st.save_state
    n = {"i": 0}

    def flaky(*a, **k):
        n["i"] += 1
        if n["i"] == 2:
            raise st.StateError("disque plein")
        return real(*a, **k)
    monkeypatch.setattr(cf.st, "save_state", flaky)
    rec = flow.send(100)
    assert rec.status == cf.ACKED and any("préparation reste" in x for x in rec.notes)
    assert st.load_state(tmp_path / "etat.json").recorded_at == W0 + timedelta(seconds=1)


def test_cle_absente_refus_sans_rien_ecrire(tmp_path):
    clock = Clock()
    runner = FakeRunner(clock, [S])
    flow = cf.CommandFlow(runner, lambda: None, state_path=tmp_path / "e.json", clock=clock, sleep=clock.sleep, env={})
    with pytest.raises(cf.SendRefused):
        flow.send(100)
    assert not (tmp_path / "e.json").exists() and runner.calls == []


def test_ecriture_bloquee_refus(tmp_path):
    flow, runner, _ = make(tmp_path, [S], busy_status="BLOQUÉ")
    with pytest.raises(cf.SendRefused) as e:
        flow.send(100)
    assert "BLOQUÉE" in str(e.value) and runner.calls == [] and not (tmp_path / "etat.json").exists()


def test_fichier_d_etat_illisible_refus_sans_toucher(tmp_path):
    p = tmp_path / "etat.json"
    p.write_bytes(b"{ pas du json")
    flow, runner, _ = make(tmp_path, [S])
    with pytest.raises(cf.SendRefused):
        flow.send(100)
    assert p.read_bytes() == b"{ pas du json" and runner.calls == []


def test_identifiants_jamais_reutilises(tmp_path):
    flow, runner, clock = make(tmp_path, [C, C, C, S], ack_at=None)
    flow.send(100)                                              # échec confirmé : identifiant 1 consommé
    flow.ack_reader = lambda: (runner.calls[-1][0], 0) if len(runner.calls) == 4 else None
    rec = flow.send(100)
    assert rec.command_id == 2 and rec.status == cf.ACKED


def test_identifiant_depasse_le_dernier_accuse_lu(tmp_path):
    flow, runner, clock = make(tmp_path, [S], ack_at=0, ack_id=9)
    flow.ack_reader = lambda: (9, 0) if not runner.calls else (10, 0)
    rec = flow.send(100)
    assert rec.command_id == 10 and rec.status == cf.ACKED       # max(état, accusé) + 1 : le fichier d'état supprimé n'écrase rien


def test_lecteur_d_accuse_en_erreur_n_empeche_rien(tmp_path):
    def boom():
        raise RuntimeError("lecture impossible")
    flow, runner, _ = make(tmp_path, [S])
    flow.ack_reader = boom
    assert flow.send(100).status == cf.NO_ACK


def test_accuse_tardif_est_enregistre(tmp_path):
    flow, runner, _ = make(tmp_path, [S])
    rec = flow.send(100)
    assert rec.status == cf.NO_ACK
    flow.ack_reader = lambda: (1, 0)
    assert flow.refresh_late_ack().status == cf.ACKED and "accusé tardif" in rec.notes


def test_une_seule_commande_a_la_fois(tmp_path):
    started, release = threading.Event(), threading.Event()
    clock = Clock()
    runner = FakeRunner(clock, [S])
    orig = runner.run_write

    def slow(cid, sec):
        started.set()
        release.wait(5)
        return orig(cid, sec)
    runner.run_write = slow
    flow = cf.CommandFlow(runner, lambda: (runner.calls[-1][0], 0) if runner.calls else None,
                          state_path=tmp_path / "e.json", clock=clock, sleep=clock.sleep, env={sw.ENV_WRITE_KEY: KEY})
    out = {}
    t = threading.Thread(target=lambda: out.setdefault("rec", flow.send(100)))
    t.start()
    assert started.wait(5)
    with pytest.raises(cf.SendRefused) as e:
        flow.send(100)
    assert "déjà en cours" in str(e.value)
    release.set()
    t.join(5)
    assert out["rec"].status == cf.ACKED


def test_duree_invalide_est_refusee_avant_toute_ecriture(tmp_path):
    flow, runner, _ = make(tmp_path, [S])
    with pytest.raises(ValueError):
        flow.send(30)
    assert not (tmp_path / "etat.json").exists() and runner.calls == []


# ---------- intégration : vrai processus enfant, faux serveur local ----------

def test_integration_vrai_enfant(tmp_path, monkeypatch):
    monkeypatch.setenv(sw.ENV_WRITE_KEY, KEY)
    srv = FakeTS("ok", "42")
    try:
        runner = WriteRunner(startup_guard_s=0, spacing_s=0.1, limit_s=3.0, parent_wait_s=6.0,
                             extra_args=("--base-url", srv.url))
        flow = cf.CommandFlow(runner, lambda: (1, 0) if srv.requests else None, state_path=tmp_path / "e.json")
        rec = flow.send(100)
        assert rec.status == cf.ACKED and rec.attempts[0][0] == SUCCESS
        assert len(srv.requests) == 1 and "field1=1%3Aon+100" in srv.requests[0][1]
        assert KEY not in repr(rec)
        assert st.load_state(tmp_path / "e.json").command_id == 1
    finally:
        srv.close()
