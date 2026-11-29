"""Tests hors ligne de flask_app/state.py (étape 5.2.2) : dossiers temporaires, aucun réseau."""
import json
import os
from datetime import datetime, timedelta, timezone, tzinfo
from pathlib import Path

import pytest

from flask_app import state as st
from flask_app.decision import decide
from flask_app.state import LastCommand, StateError, load_state, save_state

T0 = datetime(2026, 11, 29, 15, 30, 0, tzinfo=timezone.utc)
VALID = {"version": 1, "last_command_id": 12, "last_command_at": "2026-11-29T15:30:00Z",
         "last_command_seconds": 127}
DOMAIN = {
    "soil_hum_pre1h": (13.886666666666665, 29.836666666666662),
    "soil_temp_pre1h": (19.7, 27.316666666666666),
    "air_temp_pre1h": (24.5, 37.483333333333334),
    "air_rh_pre1h": (36.083333333333336, 66.08333333333333),
}
GOOD = {"soil_hum_pre1h": 18.4, "soil_temp_pre1h": 23.5, "air_temp_pre1h": 33.0, "air_rh_pre1h": 47.0}


class _SansOffset(tzinfo):
    def utcoffset(self, dt):
        return None

    def dst(self, dt):
        return None


class MiniPredictor:
    def __init__(self):
        self.domain = dict(DOMAIN)
        self.target = "volume_counter_units"
        self.card = {"output": {"train_min": 1036.0, "train_max": 4489.0}}
        self.calls = 0

    def predict(self, inputs, strict=False):
        self.calls += 1
        return {self.target: 2000.0, "in_domain": True}


def raw(**over):
    d = dict(VALID)
    d.update(over)
    return json.dumps(d).encode("utf-8")


def write(tmp_path, content, name="etat.json"):
    p = tmp_path / name
    p.write_bytes(content)
    return p


# ---------- chemin par défaut ----------

def test_chemin_par_defaut_et_variable_d_environnement(tmp_path):
    assert st.default_path({}) == st.DEFAULT_STATE_PATH
    assert st.default_path({"IRRIGATION_STATE_FILE": ""}) == st.DEFAULT_STATE_PATH
    assert st.default_path({"IRRIGATION_STATE_FILE": "   "}) == st.DEFAULT_STATE_PATH
    assert st.default_path({"IRRIGATION_STATE_FILE": str(tmp_path / "x.json")}) == tmp_path / "x.json"
    assert st.DEFAULT_STATE_PATH.parts[-3:] == ("flask_app", "state", "irrigation_state.json")
    assert st.ENV_STATE_FILE == "IRRIGATION_STATE_FILE"


def test_env_pilote_load_et_save(tmp_path):
    env = {"IRRIGATION_STATE_FILE": str(tmp_path / "sous" / "e.json")}
    assert load_state(env=env) is None
    save_state(3, T0, 100, env=env)
    assert (tmp_path / "sous" / "e.json").exists()
    assert load_state(env=env).command_id == 3


# ---------- lecture : absent et valide ----------

def test_fichier_absent_donne_none(tmp_path):
    assert load_state(tmp_path / "absent.json") is None
    assert load_state(tmp_path / "dossier_absent" / "absent.json") is None


def test_fichier_valide(tmp_path):
    r = load_state(write(tmp_path, raw()))
    assert r == LastCommand(command_id=12, recorded_at=T0, seconds=127)
    assert r.recorded_at.utcoffset() == timedelta(0)


def test_fichier_valide_avec_fins_de_ligne_windows(tmp_path):
    text = json.dumps(VALID, indent=2).replace("\n", "\r\n") + "\r\n"
    assert load_state(write(tmp_path, text.encode("utf-8"))).command_id == 12


def test_la_lecture_ne_modifie_jamais_le_fichier(tmp_path):
    for content in (raw(), b"{ invalide", raw(version=2), b""):
        p = write(tmp_path, content)
        before = (p.read_bytes(), p.stat().st_mtime_ns)
        try:
            load_state(p)
        except StateError:
            pass
        assert (p.read_bytes(), p.stat().st_mtime_ns) == before


# ---------- lecture : fichiers invalides ----------

def _bad_contents():
    good = VALID
    cases = {
        "vide": b"",
        "tronque": b'{"version": 1, "last_command_id"',
        "tableau": b"[]",
        "null": b"null",
        "chaine": b'"x"',
        "nombre": b"12",
        "bom": b"\xef\xbb\xbf" + raw(),
        "utf8 invalide": b"\xff\xfe{}",
        "trop imbrique": b"[" * 2000 + b"]" * 2000,          # 4000 octets : sous la limite de taille
        "trop gros": raw() + b" " * 5000,
        "champ inconnu": raw(extra=1),
        "version 2": raw(version=2),
        "version texte": raw(version="1"),
        "version booleenne": raw(version=True),
        "version decimale": raw(version=1.5),
        "id booleen": raw(last_command_id=True),
        "id zero": raw(last_command_id=0),
        "id negatif": raw(last_command_id=-3),
        "id decimal": raw(last_command_id=1.5),
        "id texte": raw(last_command_id="1"),
        "id null": raw(last_command_id=None),
        "secondes 59": raw(last_command_seconds=59),
        "secondes 301": raw(last_command_seconds=301),
        "secondes booleen": raw(last_command_seconds=True),
        "secondes texte": raw(last_command_seconds="60"),
        "secondes decimales": raw(last_command_seconds=60.5),
        "date naive": raw(last_command_at="2026-11-29T15:30:00"),
        "date avec offset": raw(last_command_at="2026-11-29T16:30:00+01:00"),
        "date z minuscule": raw(last_command_at="2026-11-29T15:30:00z"),
        "date seule": raw(last_command_at="2026-11-29"),
        "date avec fraction": raw(last_command_at="2026-11-29T15:30:00.5Z"),
        "date impossible": raw(last_command_at="2026-13-45T15:30:00Z"),
        "date nombre": raw(last_command_at=1764430200),
        "date null": raw(last_command_at=None),
        "date avec espace": raw(last_command_at=" 2026-11-29T15:30:00Z"),
        "date chiffres non ascii": raw(last_command_at="٢٠٢٦-11-29T15:30:00Z"),
    }
    for k in st._KEYS:
        d = {x: y for x, y in good.items() if x != k}
        cases[f"manquant {k}"] = json.dumps(d).encode("utf-8")
    return cases


@pytest.mark.parametrize("name,content", list(_bad_contents().items()))
def test_fichier_invalide_leve_state_error_sans_toucher_au_fichier(tmp_path, name, content):
    p = write(tmp_path, content)
    with pytest.raises(StateError):
        load_state(p)
    assert p.read_bytes() == content


def test_chemin_qui_est_un_dossier(tmp_path):
    with pytest.raises(StateError) as e:
        load_state(tmp_path)
    assert "pas un fichier" in str(e.value)


def test_json_trop_imbrique_leve_state_error(tmp_path, monkeypatch):
    # selon la version de Python, 4000 octets de crochets imbriqués ne suffisent pas à provoquer une
    # RecursionError : on la simule pour vérifier que load_state la transforme en StateError.
    def boom(text):
        raise RecursionError("maximum recursion depth exceeded")
    monkeypatch.setattr(st.json, "loads", boom)
    with pytest.raises(StateError) as e:
        load_state(write(tmp_path, raw()))
    assert "imbriqué" in str(e.value)


def test_messages_precis_pour_les_cas_courants(tmp_path):
    cas = {"BOM": b"\xef\xbb\xbf" + raw(), "trop gros": raw() + b" " * 5000,
           "champ(s) inconnu(s)": raw(extra=1),
           "champ(s) manquant(s)": b"{}", "version": raw(version=2), "JSON illisible": b"{ x"}
    for attendu, content in cas.items():
        with pytest.raises(StateError) as e:
            load_state(write(tmp_path, content))
        assert attendu in str(e.value), (attendu, str(e.value))


def test_dossier_parent_qui_est_un_fichier(tmp_path):
    # selon le système (Linux : NotADirectoryError ; Windows : parfois FileNotFoundError), la lecture
    # donne StateError ou None ; dans les deux cas l'écriture échoue (test d'écriture plus bas).
    f = write(tmp_path, b"x", "fichier")
    try:
        assert load_state(f / "etat.json") is None
    except StateError:
        pass


def test_erreur_de_lecture_du_systeme(tmp_path, monkeypatch):
    p = write(tmp_path, raw())

    def boom(self):
        raise PermissionError("refusé")
    monkeypatch.setattr(Path, "read_bytes", boom)
    with pytest.raises(StateError) as e:
        load_state(p)
    assert "PermissionError" in str(e.value)


# ---------- écriture ----------

def test_aller_retour_et_contenu_exact(tmp_path):
    p = tmp_path / "e.json"
    r = save_state(12, T0, 127, p)
    assert r == LastCommand(12, T0, 127)
    assert load_state(p) == r
    data = p.read_bytes()
    assert not data.startswith(b"\xef\xbb\xbf") and data.endswith(b"\n") and b"\r" not in data
    assert json.loads(data) == VALID


def test_heure_avec_fuseau_convertie_en_utc(tmp_path):
    p = tmp_path / "e.json"
    local = T0.astimezone(timezone(timedelta(hours=1)))
    r = save_state(1, local, 60, p)
    assert json.loads(p.read_text())["last_command_at"] == "2026-11-29T15:30:00Z"
    assert r.recorded_at == T0 and r.recorded_at.utcoffset() == timedelta(0)


def test_heure_arrondie_a_la_seconde_superieure(tmp_path):
    p = tmp_path / "e.json"
    r = save_state(1, T0 + timedelta(microseconds=1), 60, p)
    assert json.loads(p.read_text())["last_command_at"] == "2026-11-29T15:30:01Z"
    assert r.recorded_at == T0 + timedelta(seconds=1)
    r = save_state(1, T0 + timedelta(milliseconds=999), 60, p)
    assert r.recorded_at == T0 + timedelta(seconds=1)
    r = save_state(1, T0, 60, p)                                    # seconde exacte : inchangée
    assert r.recorded_at == T0


def test_ecriture_cree_le_dossier_et_ne_laisse_aucun_temporaire(tmp_path):
    p = tmp_path / "a" / "b" / "e.json"
    save_state(1, T0, 60, p)
    save_state(2, T0 + timedelta(seconds=700), 300, p)
    assert sorted(x.name for x in p.parent.iterdir()) == ["e.json"]
    assert load_state(p).command_id == 2


@pytest.mark.parametrize("cid", [0, -1, True, 1.5, "1", None])
def test_save_refuse_un_identifiant_invalide(tmp_path, cid):
    p = tmp_path / "e.json"
    with pytest.raises(ValueError):
        save_state(cid, T0, 100, p)
    assert not p.exists()


@pytest.mark.parametrize("sec", [59, 301, True, 60.0, "60", None])
def test_save_refuse_des_secondes_invalides(tmp_path, sec):
    p = tmp_path / "e.json"
    with pytest.raises(ValueError):
        save_state(1, T0, sec, p)
    assert not p.exists()


@pytest.mark.parametrize("when", [datetime(2026, 11, 29, 15, 30), "2026-11-29T15:30:00Z", None,
                                  datetime(2026, 11, 29, 15, 30, tzinfo=_SansOffset())])
def test_save_refuse_une_heure_invalide(tmp_path, when):
    p = tmp_path / "e.json"
    with pytest.raises(ValueError):
        save_state(1, when, 100, p)
    assert not p.exists()


# ---------- écriture : échecs du système (l'ancien fichier reste intact) ----------

def _seed(tmp_path):
    p = tmp_path / "e.json"
    save_state(5, T0, 100, p)
    return p, p.read_bytes()


def _fail(monkeypatch, target, name):
    def boom(*a, **k):
        raise OSError(28, "No space left on device")
    monkeypatch.setattr(target, name, boom)


@pytest.mark.parametrize("target,name", [(os, "replace"), (os, "fsync")])
def test_echec_pendant_l_ecriture_laisse_l_ancien_fichier_et_nettoie(tmp_path, monkeypatch, target, name):
    p, before = _seed(tmp_path)
    _fail(monkeypatch, target, name)
    with pytest.raises(StateError):
        save_state(6, T0 + timedelta(seconds=900), 200, p)
    monkeypatch.undo()
    assert p.read_bytes() == before
    assert sorted(x.name for x in tmp_path.iterdir()) == ["e.json"]
    assert load_state(p).command_id == 5


def test_echec_de_creation_du_temporaire(tmp_path, monkeypatch):
    p, before = _seed(tmp_path)
    _fail(monkeypatch, st.tempfile, "mkstemp")
    with pytest.raises(StateError):
        save_state(6, T0, 200, p)
    monkeypatch.undo()
    assert p.read_bytes() == before


def test_echec_de_creation_du_dossier(tmp_path):
    f = write(tmp_path, b"x", "fichier")
    with pytest.raises(StateError):
        save_state(1, T0, 100, f / "sous" / "e.json")


def test_chemin_cible_qui_est_un_dossier(tmp_path):
    d = tmp_path / "e.json"
    d.mkdir()
    with pytest.raises(StateError):
        save_state(1, T0, 100, d)
    assert d.is_dir() and not list(tmp_path.glob("*.tmp"))


# ---------- redémarrage et décision (D58, D59) ----------

def test_le_delai_survit_a_un_redemarrage(tmp_path):
    p = tmp_path / "e.json"
    save_state(7, T0, 127, p)
    # « redémarrage » : plus rien en mémoire, on relit le fichier
    last = load_state(p)
    win = {"ok": True, "reasons": [], "means": dict(GOOD)}
    for secs, expected in ((599.9, "refuse"), (600.0, "send")):
        d = decide(win, MiniPredictor(), "auto", T0 + timedelta(seconds=secs), last_sent_at=last.recorded_at)
        assert d.action == expected, secs
    d = decide(win, MiniPredictor(), "manual", T0 + timedelta(seconds=300), last_sent_at=last.recorded_at)
    assert d.action == "refuse" and any("D58" in r for r in d.reasons)


def test_fichier_invalide_donne_un_refus_de_decide_sans_modele(tmp_path):
    p = write(tmp_path, b"{ pas du json")
    win = {"ok": True, "reasons": [], "means": dict(GOOD)}
    pred = MiniPredictor()
    try:
        last = load_state(p)
        err = None
    except StateError as e:
        last, err = None, str(e)
    d = decide(win, pred, "manual", T0, last_sent_at=last, state_error=err)
    assert d.action == "refuse" and any("D59" in r and "JSON illisible" in r for r in d.reasons)
    assert pred.calls == 0 and p.read_bytes() == b"{ pas du json"


def test_fichier_absent_premier_demarrage_autorise(tmp_path):
    last = load_state(tmp_path / "absent.json")
    win = {"ok": True, "reasons": [], "means": dict(GOOD)}
    assert decide(win, MiniPredictor(), "auto", T0, last_sent_at=None if last is None else last.recorded_at).action == "send"


def test_arrondi_de_l_heure_enregistree_ne_raccourcit_pas_le_delai(tmp_path):
    # Ce test ne porte que sur l'arrondi : heure de préparation 15:30:00,1 -> enregistrée 15:30:01.
    # À 600 s exactes de la préparation, le délai n'est donc pas encore écoulé. Il ne dit rien de
    # l'heure réelle d'envoi, ni de la réception par l'ESP32.
    p = tmp_path / "e.json"
    prepared = T0 + timedelta(milliseconds=100)
    last = save_state(1, prepared, 100, p)
    assert last.recorded_at >= prepared
    win = {"ok": True, "reasons": [], "means": dict(GOOD)}
    now = prepared + timedelta(seconds=600)
    d = decide(win, MiniPredictor(), "auto", now, last_sent_at=load_state(p).recorded_at)
    assert d.action == "refuse"


# ---------- séquence D59 : préparation, puis confirmation de l'envoi ----------

def test_sequence_preparation_puis_confirmation(tmp_path):
    p = tmp_path / "e.json"
    win = {"ok": True, "reasons": [], "means": dict(GOOD)}
    prepared = T0
    confirmed = T0 + timedelta(seconds=3)                    # fin de la requête HTTP réussie
    save_state(7, prepared, 127, p)                          # (1) avant l'envoi
    assert load_state(p).recorded_at == prepared
    save_state(7, confirmed, 127, p)                         # (3) après une réponse HTTP confirmée
    last = load_state(p)
    assert (last.command_id, last.recorded_at, last.seconds) == (7, confirmed, 127)
    # le délai court depuis la confirmation, plus tardive que la préparation
    d = decide(win, MiniPredictor(), "auto", prepared + timedelta(seconds=600), last_sent_at=last.recorded_at)
    assert d.action == "refuse" and any("D58" in r for r in d.reasons)
    d = decide(win, MiniPredictor(), "auto", confirmed + timedelta(seconds=600), last_sent_at=last.recorded_at)
    assert d.action == "send"
    assert sorted(x.name for x in tmp_path.iterdir()) == ["e.json"]


def test_si_la_seconde_ecriture_echoue_l_heure_de_preparation_reste(tmp_path, monkeypatch):
    p = tmp_path / "e.json"
    win = {"ok": True, "reasons": [], "means": dict(GOOD)}
    save_state(7, T0, 127, p)                                # préparation écrite
    before = p.read_bytes()
    _fail(monkeypatch, os, "replace")                        # la confirmation ne peut pas être écrite
    with pytest.raises(StateError):
        save_state(7, T0 + timedelta(seconds=3), 127, p)
    monkeypatch.undo()
    assert p.read_bytes() == before
    last = load_state(p)
    assert (last.command_id, last.recorded_at) == (7, T0)    # l'heure de préparation est conservée
    # le délai est alors compté depuis la préparation (risque résiduel documenté dans D59)
    assert decide(win, MiniPredictor(), "auto", T0 + timedelta(seconds=599), last_sent_at=last.recorded_at).action == "refuse"
    assert decide(win, MiniPredictor(), "auto", T0 + timedelta(seconds=600), last_sent_at=last.recorded_at).action == "send"
    assert sorted(x.name for x in tmp_path.iterdir()) == ["e.json"]
