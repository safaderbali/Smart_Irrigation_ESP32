"""Étape 5.3 (D62, D63) : processus enfant qui écrit UNE commande sur le canal B de ThingSpeak.

Lancé par flask_app/sender.py : python -m flask_app.send_worker --id N --seconds S [--limit-s L]
La clé d'écriture est lue dans la variable d'environnement TS_WRITE_KEY_B (jamais en argument, jamais
dans l'URL : elle part dans le corps d'un POST). Le processus :
  * se limite lui-même à L secondes (15 par défaut) : un minuteur appelle os._exit même si le fil
    principal est bloqué (DNS, connexion) ; il ne peut donc pas survivre à cette limite ;
  * annonce son PID réel sur la première ligne de sortie (JSON) ;
  * écrit UNE requête POST, sans redirection ni réessai, et imprime UNE ligne JSON de résultat :
    {"phase": "not_sent" | "sent_no_response" | "response", "status": ..., "body": ..., "error": ...}
    "not_sent" n'est utilisé que si la requête n'a PROUVABLEMENT jamais été transmise (D62) ;
  * n'imprime jamais la clé ni l'URL ; son erreur standard est écartée par le parent.
"""
import argparse
import json
import os
import re
import sys
import threading

from . import config

PROD_BASE_URL = "https://api.thingspeak.com"
ENV_WRITE_KEY = "TS_WRITE_KEY_B"
CONNECT_TIMEOUT_S = 5
READ_TIMEOUT_S = 5
DEFAULT_LIMIT_S = 15
EXIT_WATCHDOG = 124
MAX_BODY_CHARS = 64

# Types d'exception qui prouvent qu'aucun octet de la requête n'est parti (connexion non établie).
_NOT_SENT_TYPES = {"NameResolutionError", "NewConnectionError", "ConnectTimeoutError", "ConnectTimeout"}
# Types qui montrent que la requête a pu partir : leur présence rend le résultat incertain.
_MAYBE_SENT_TYPES = {"ReadTimeoutError", "ReadTimeout", "ProtocolError", "RemoteDisconnected",
                     "ConnectionResetError", "ConnectionAbortedError", "BrokenPipeError", "SSLError",
                     "IncompleteRead", "ChunkedEncodingError", "ProxyError"}
_LOCAL_URL = re.compile(r"http://127\.0\.0\.1:[0-9]{1,5}")


def build_command(command_id, seconds):
    """Texte de la commande « <id>:on <secondes> » (D43)."""
    if isinstance(command_id, bool) or not isinstance(command_id, int) or command_id < 1:
        raise ValueError("identifiant de commande : entier supérieur ou égal à 1 attendu")
    if (isinstance(seconds, bool) or not isinstance(seconds, int)
            or not config.DURATION_MIN_S <= seconds <= config.DURATION_MAX_S):
        raise ValueError(f"durée : entier entre {config.DURATION_MIN_S} et {config.DURATION_MAX_S} attendu")
    return f"{command_id}:on {seconds}"


def _chain(exc):
    """L'exception et toutes ses causes (cause, contexte, arguments et raison), de façon bornée."""
    seen, stack, out = set(), [exc], []
    while stack and len(out) < 30:
        e = stack.pop()
        if id(e) in seen:
            continue
        seen.add(id(e))
        out.append(e)
        for nxt in (e.__cause__, e.__context__, getattr(e, "reason", None), *getattr(e, "args", ())):
            if isinstance(nxt, BaseException):
                stack.append(nxt)
    return out


def _names(exc):
    return {c.__name__ for c in type(exc).__mro__}


def proves_not_sent(exc):
    """D62 : vrai seulement si la chaîne contient un type « connexion non établie » ET aucun type
    qui indique que la requête a pu partir. Une ConnectionError générique donne donc FAUX."""
    names = set()
    for e in _chain(exc):
        names |= _names(e)
    return bool(names & _NOT_SENT_TYPES) and not (names & _MAYBE_SENT_TYPES)


def perform_write(key, command, base_url, session=None):
    """Une requête POST. Renvoie le dictionnaire de résultat (sans clé ni URL)."""
    import requests
    from requests.adapters import HTTPAdapter
    http = session
    if http is None:
        http = requests.Session()
        http.mount("http://", HTTPAdapter(max_retries=0))      # aucun réessai caché de urllib3
        http.mount("https://", HTTPAdapter(max_retries=0))
    url = base_url.rstrip("/") + "/update"
    try:
        resp = http.post(url, data={"api_key": key, "field1": command},
                         timeout=(CONNECT_TIMEOUT_S, READ_TIMEOUT_S), allow_redirects=False)
        status, body = resp.status_code, (resp.text or "")[:MAX_BODY_CHARS]
    except Exception as e:                       # noqa: BLE001 : on ne transmet que le NOM du type
        phase = "not_sent" if proves_not_sent(e) else "sent_no_response"
        return {"phase": phase, "status": None, "body": None, "error": type(e).__name__}
    return {"phase": "response", "status": status, "body": body, "error": None}


def _emit(obj):
    sys.stdout.write(json.dumps(obj) + "\n")
    sys.stdout.flush()


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--id", type=int, required=True)
    ap.add_argument("--seconds", type=int, required=True)
    ap.add_argument("--limit-s", type=float, default=DEFAULT_LIMIT_S)
    ap.add_argument("--base-url", default=PROD_BASE_URL)
    args = ap.parse_args(argv)
    if args.base_url != PROD_BASE_URL and not _LOCAL_URL.fullmatch(args.base_url):
        return 2                                  # URL de test refusée : jamais d'envoi de la clé ailleurs
    timer = threading.Timer(args.limit_s, lambda: os._exit(EXIT_WATCHDOG))
    timer.daemon = True
    timer.start()
    _emit({"pid": os.getpid()})
    command = build_command(args.id, args.seconds)
    key = os.environ.get(ENV_WRITE_KEY, "").strip()
    if not key:
        _emit({"phase": "not_sent", "status": None, "body": None, "error": "KeyMissing"})
        return 0
    _emit(perform_write(key, command, args.base_url))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
