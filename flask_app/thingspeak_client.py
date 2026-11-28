"""Étape 5.1.3 : lecture du canal A de ThingSpeak en HTTP (lecture seule).

La clé de lecture est prise dans la variable d'environnement dont le nom est config.ENV_READ_KEY.
Elle n'est jamais écrite dans le code, jamais affichée et jamais incluse dans un message d'erreur :
les erreurs de la bibliothèque requests contiennent l'URL complète (donc la clé) ; elles sont
interceptées et remplacées par un message sans URL, avec `from None` pour qu'aucune trace
n'affiche l'exception d'origine.

Ce module ne fait QUE lire. Il n'écrit rien dans ThingSpeak et n'envoie aucune commande.

Délai d'attente : le paramètre `timeout` de requests (config.HTTP_SOCKET_TIMEOUT_S) n'est PAS une
limite de durée totale. Il borne l'attente de la connexion et l'attente de données du serveur
(aucun octet reçu pendant ce délai) ; une réponse très lente, reçue par petits morceaux, peut
dépasser largement ce délai au total.
"""
import math
import os

import requests

from . import config


class ThingSpeakError(Exception):
    """Lecture impossible ou réponse inattendue. Le message ne contient jamais la clé."""


def _read_key(env):
    key = (env.get(config.ENV_READ_KEY) or "").strip()
    if not key:
        raise ThingSpeakError(f"variable d'environnement {config.ENV_READ_KEY} absente ou vide")
    return key


def _check_results(results):
    """results : entier (pas un booléen) entre FETCH_RESULTS_MIN et FETCH_RESULTS_MAX (limite ThingSpeak)."""
    if (isinstance(results, bool) or not isinstance(results, int)
            or not config.FETCH_RESULTS_MIN <= results <= config.FETCH_RESULTS_MAX):
        raise ValueError(f"results doit être un entier entre {config.FETCH_RESULTS_MIN} et "
                         f"{config.FETCH_RESULTS_MAX} (reçu : {results!r})")
    return results


def _check_timeout(timeout):
    """timeout : nombre (pas un booléen) fini et strictement positif ; None, 0 et les négatifs sont refusés."""
    if (isinstance(timeout, bool) or not isinstance(timeout, (int, float))
            or not math.isfinite(timeout) or timeout <= 0):
        raise ValueError(f"timeout doit être un nombre fini strictement positif (reçu : {timeout!r})")
    return timeout


def fetch_channel_a(results=config.FETCH_RESULTS, timeout=config.HTTP_SOCKET_TIMEOUT_S,
                    session=None, env=None):
    """Renvoie la liste des `results` dernières entrées du canal A (format ThingSpeak).

    results : entier de 1 à 8000, sinon ValueError (erreur de programmation, aucune requête).
    timeout : paramètre `timeout` de requests, nombre fini strictement positif, sinon ValueError
              (voir la note du module : ce n'est pas une durée totale).
    Les deux contrôles sont faits avant toute lecture de la clé et avant toute requête.
    session et env ne servent qu'aux tests (fausse session HTTP, faux environnement).
    """
    results = _check_results(results)
    timeout = _check_timeout(timeout)
    env = os.environ if env is None else env
    key = _read_key(env)
    http = session if session is not None else requests
    url = f"{config.THINGSPEAK_API_URL}/channels/{config.CHANNEL_A_ID}/feeds.json"
    try:
        resp = http.get(url, params={"api_key": key, "results": results}, timeout=timeout)
    except requests.exceptions.RequestException as e:
        raise ThingSpeakError(f"échec de la requête HTTP ({type(e).__name__})") from None
    if resp.status_code != 200:
        raise ThingSpeakError(f"réponse HTTP {resp.status_code}")
    try:
        data = resp.json()
    except ValueError:
        raise ThingSpeakError("réponse non JSON") from None
    feeds = data.get("feeds") if isinstance(data, dict) else None
    if not isinstance(feeds, list):
        raise ThingSpeakError("réponse sans liste « feeds »")
    return feeds
