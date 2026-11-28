"""Tests hors ligne de flask_app/thingspeak_client.py (étape 5.1.3).

Aucun réseau : une fausse session HTTP remplace la bibliothèque requests. La clé utilisée ici
est une fausse valeur de test.
"""
import traceback

import pytest
import requests

from flask_app import config
from flask_app.thingspeak_client import ThingSpeakError, fetch_channel_a

FAKE_KEY = "CLE-FACTICE-POUR-TEST-0123456789"
ENV = {config.ENV_READ_KEY: FAKE_KEY}


class FakeResponse:
    def __init__(self, status_code=200, payload=None, json_error=False):
        self.status_code = status_code
        self._payload = payload
        self._json_error = json_error

    def json(self):
        if self._json_error:
            raise ValueError("pas du JSON")
        return self._payload


class FakeSession:
    def __init__(self, response=None, error=None):
        self.response = response
        self.error = error
        self.calls = []

    def get(self, url, params=None, timeout=None):
        self.calls.append({"url": url, "params": params, "timeout": timeout})
        if self.error:
            raise self.error
        return self.response


def all_text(exc):
    """Tout ce qu'une erreur peut afficher : message, représentation et trace complète."""
    return str(exc) + repr(exc) + "".join(traceback.format_exception(exc))


def test_lecture_reussie_et_parametres_de_la_requete():
    feeds = [{"entry_id": 1}, {"entry_id": 2}]
    s = FakeSession(FakeResponse(200, {"channel": {}, "feeds": feeds}))
    assert fetch_channel_a(session=s, env=ENV) == feeds
    call = s.calls[0]
    assert call["url"] == f"https://api.thingspeak.com/channels/{config.CHANNEL_A_ID}/feeds.json"
    assert call["params"] == {"api_key": FAKE_KEY, "results": config.FETCH_RESULTS}
    assert call["timeout"] == config.HTTP_SOCKET_TIMEOUT_S
    assert config.FETCH_RESULTS > config.WINDOW_SIZE          # D53


def test_nombre_d_entrees_demandees_modifiable():
    s = FakeSession(FakeResponse(200, {"feeds": []}))
    assert fetch_channel_a(results=30, session=s, env=ENV) == []
    assert s.calls[0]["params"]["results"] == 30


@pytest.mark.parametrize("results", [config.FETCH_RESULTS_MIN, config.FETCH_RESULTS_MAX, 15, 20])
def test_results_valides_aux_bornes(results):
    s = FakeSession(FakeResponse(200, {"feeds": []}))
    fetch_channel_a(results=results, session=s, env=ENV)
    assert s.calls[0]["params"]["results"] == results


@pytest.mark.parametrize("results", [0, -1, config.FETCH_RESULTS_MIN - 1, config.FETCH_RESULTS_MAX + 1,
                                     10**9, 20.0, 20.5, "20", None, True, False, [20], float("nan")])
def test_results_invalides_refuses_sans_requete(results):
    s = FakeSession(FakeResponse(200, {"feeds": []}))
    with pytest.raises(ValueError) as e:
        fetch_channel_a(results=results, session=s, env=ENV)
    assert "entre 1 et 8000" in str(e.value)
    assert s.calls == []
    assert FAKE_KEY not in all_text(e.value)


@pytest.mark.parametrize("timeout", [0.5, 1, 3.05, 10, 10.0, 600])
def test_timeout_valides(timeout):
    s = FakeSession(FakeResponse(200, {"feeds": []}))
    fetch_channel_a(timeout=timeout, session=s, env=ENV)
    assert s.calls[0]["timeout"] == timeout


@pytest.mark.parametrize("timeout", [None, 0, 0.0, -1, -0.5, True, False, "10", [10], (3, 10),
                                     float("nan"), float("inf"), float("-inf")])
def test_timeout_invalides_refuses_sans_requete(timeout):
    s = FakeSession(FakeResponse(200, {"feeds": []}))
    with pytest.raises(ValueError) as e:
        fetch_channel_a(timeout=timeout, session=s, env=ENV)
    assert "strictement positif" in str(e.value)
    assert s.calls == []
    assert FAKE_KEY not in all_text(e.value)


def test_les_validations_passent_avant_la_lecture_de_la_cle():
    # avec une clé absente, un paramètre invalide lève ValueError (pas ThingSpeakError)
    s = FakeSession(FakeResponse(200, {"feeds": []}))
    with pytest.raises(ValueError):
        fetch_channel_a(results=0, session=s, env={})
    with pytest.raises(ValueError):
        fetch_channel_a(timeout=0, session=s, env={})
    assert s.calls == []


def test_constantes_de_lecture_coherentes():
    assert isinstance(config.HTTP_SOCKET_TIMEOUT_S, (int, float)) and config.HTTP_SOCKET_TIMEOUT_S > 0
    assert config.FETCH_RESULTS_MIN == 1 and config.FETCH_RESULTS_MAX == 8000
    assert config.FETCH_RESULTS_MIN <= config.WINDOW_SIZE <= config.FETCH_RESULTS <= config.FETCH_RESULTS_MAX
    assert not hasattr(config, "HTTP_TIMEOUT_S")              # ancien nom, trompeur : remplacé


@pytest.mark.parametrize("env", [{}, {config.ENV_READ_KEY: ""}, {config.ENV_READ_KEY: "   "}])
def test_cle_absente_ou_vide(env):
    s = FakeSession(FakeResponse(200, {"feeds": []}))
    with pytest.raises(ThingSpeakError) as e:
        fetch_channel_a(session=s, env=env)
    assert config.ENV_READ_KEY in str(e.value)
    assert s.calls == []                                       # aucune requête sans clé


@pytest.mark.parametrize("code", [400, 401, 404, 429, 500])
def test_code_http_different_de_200(code):
    s = FakeSession(FakeResponse(code, {"feeds": []}))
    with pytest.raises(ThingSpeakError) as e:
        fetch_channel_a(session=s, env=ENV)
    assert str(code) in str(e.value)
    assert FAKE_KEY not in all_text(e.value)


def test_reponse_non_json():
    s = FakeSession(FakeResponse(200, json_error=True))
    with pytest.raises(ThingSpeakError) as e:
        fetch_channel_a(session=s, env=ENV)
    assert "JSON" in str(e.value)
    assert FAKE_KEY not in all_text(e.value)


@pytest.mark.parametrize("payload", [None, [], "-1", -1, {}, {"feeds": None}, {"feeds": "x"},
                                     {"feeds": {"a": 1}}])
def test_reponse_sans_liste_feeds(payload):
    s = FakeSession(FakeResponse(200, payload))
    with pytest.raises(ThingSpeakError) as e:
        fetch_channel_a(session=s, env=ENV)
    assert "feeds" in str(e.value)


@pytest.mark.parametrize("error_class", [requests.exceptions.ConnectionError,
                                         requests.exceptions.Timeout,
                                         requests.exceptions.SSLError])
def test_erreur_reseau_sans_fuite_de_la_cle(error_class):
    # requests met l'URL complète, donc la clé, dans le message de ses erreurs
    leaky = error_class(f"HTTPSConnectionPool: url: /channels/1/feeds.json?api_key={FAKE_KEY}&results=20")
    s = FakeSession(error=leaky)
    with pytest.raises(ThingSpeakError) as e:
        fetch_channel_a(session=s, env=ENV)
    text = all_text(e.value)
    assert FAKE_KEY not in text
    assert "api_key" not in text
    assert error_class.__name__ in str(e.value)
    assert e.value.__cause__ is None and e.value.__suppress_context__


def test_les_erreurs_normales_ne_contiennent_pas_la_cle():
    for resp in (FakeResponse(500, {}), FakeResponse(200, json_error=True), FakeResponse(200, [])):
        with pytest.raises(ThingSpeakError) as e:
            fetch_channel_a(session=FakeSession(resp), env=ENV)
        assert FAKE_KEY not in all_text(e.value)


def test_aucune_cle_dans_le_code_source():
    from pathlib import Path
    root = Path(__file__).resolve().parents[1]
    for rel in ("flask_app/config.py", "flask_app/thingspeak_client.py", "tools/phase5_read_window.py"):
        text = (root / rel).read_text(encoding="utf-8")
        assert FAKE_KEY not in text
        assert "THINGSPEAK-API-KEY" not in text
