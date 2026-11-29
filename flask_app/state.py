"""Étape 5.2.2 : fichier d'état de la dernière commande (D58, D59).

Le délai de 10 minutes entre deux commandes (D58) doit survivre à un redémarrage de Flask : l'heure
de la dernière commande est donc conservée dans un petit fichier JSON, hors Git (flask_app/state/
est dans .gitignore).

    {"version": 1, "last_command_id": 12, "last_command_at": "2026-11-29T15:30:00Z",
     "last_command_seconds": 127}

L'heure enregistrée est d'abord l'HEURE DE PRÉPARATION (écrite avant l'envoi), puis, si la réponse HTTP
confirme le succès, l'HEURE DE CONFIRMATION DE L'ENVOI (même identifiant, heure postérieure). Si la
seconde écriture échoue, l'heure de préparation reste. Elle ne prouve ni la réception par l'ESP32 ni le
démarrage de la pompe.

  * load_state() : fichier absent -> None ; valide -> LastCommand ; illisible ou invalide -> StateError,
    SANS jamais écraser ni corriger le fichier. str(erreur) se transmet à decide(..., state_error=...).
  * save_state() : écriture atomique (temporaire dans le même dossier, flush, fsync, os.replace). Toute
    erreur du système lève StateError et laisse l'ancien fichier intact.
    SÉQUENCE POUR L'ÉTAPE 5.3 : (1) save_state(préparation) ; échec = AUCUN envoi ; (2) envoi HTTP ;
    (3) succès confirmé -> save_state(confirmation) ; échec de cette écriture = on garde la préparation.
  * Validation stricte : version exactement 1, types exacts (un booléen n'est pas un entier), aucun champ
    inconnu ni manquant, date en UTC au format AAAA-MM-JJThh:mm:ssZ, au plus 4096 octets.
  * Les heures sont arrondies à la seconde SUPÉRIEURE : l'arrondi ne peut pas raccourcir le délai. Il ne
    dit rien de l'heure réelle d'envoi.

Limites connues (D59) : la suppression du fichier (à la main, git clean -fdx, nouveau clone) remet le
délai à zéro ; pas de verrou de fichier, un seul processus Flask doit tourner ; un fichier temporaire
peut rester si le programme est tué pendant l'écriture (inoffensif, jamais lu).
"""
import json
import os
import re
import stat
import tempfile
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path

from . import config

ENV_STATE_FILE = "IRRIGATION_STATE_FILE"
DEFAULT_STATE_PATH = Path(__file__).resolve().parent / "state" / "irrigation_state.json"
STATE_VERSION = 1
STATE_MAX_BYTES = 4096
_KEYS = ("version", "last_command_id", "last_command_at", "last_command_seconds")
_TIME_RE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z")
_TIME_FORMAT = "%Y-%m-%dT%H:%M:%SZ"


class StateError(Exception):
    """Fichier d'état illisible, invalide ou impossible à écrire."""


@dataclass(frozen=True)
class LastCommand:
    command_id: int
    recorded_at: datetime  # aware, UTC : heure de préparation, puis de confirmation de l'envoi
    seconds: int


def default_path(env=None):
    """IRRIGATION_STATE_FILE s'il est défini et non vide, sinon flask_app/state/irrigation_state.json."""
    env = os.environ if env is None else env
    value = env.get(ENV_STATE_FILE)
    if value is not None and value.strip():
        return Path(value)
    return DEFAULT_STATE_PATH


def _is_int(value):
    return isinstance(value, int) and not isinstance(value, bool)


def _check_id(value):
    if not _is_int(value) or value < 1:
        raise ValueError(f"last_command_id doit être un entier supérieur ou égal à 1 (reçu {value!r}).")


def _check_seconds(value):
    if not _is_int(value) or not config.DURATION_MIN_S <= value <= config.DURATION_MAX_S:
        raise ValueError(f"last_command_seconds doit être un entier entre {config.DURATION_MIN_S} et "
                         f"{config.DURATION_MAX_S} (reçu {value!r}).")


def _format_time(recorded_at):
    """datetime aware -> 'AAAA-MM-JJThh:mm:ssZ', arrondi à la seconde supérieure."""
    t = recorded_at.astimezone(timezone.utc)
    if t.microsecond:
        t = t.replace(microsecond=0) + timedelta(seconds=1)
    return t.strftime(_TIME_FORMAT), t.replace(tzinfo=timezone.utc)


def load_state(path=None, env=None):
    p = Path(path) if path is not None else default_path(env)
    try:
        st = p.stat()
    except FileNotFoundError:
        return None
    except OSError as e:
        raise StateError(f"lecture impossible ({type(e).__name__})") from None
    if not stat.S_ISREG(st.st_mode):
        raise StateError("le chemin du fichier d'état n'est pas un fichier")
    if st.st_size > STATE_MAX_BYTES:
        raise StateError(f"fichier trop gros ({st.st_size} octets, maximum {STATE_MAX_BYTES})")
    try:
        raw = p.read_bytes()
    except OSError as e:
        raise StateError(f"lecture impossible ({type(e).__name__})") from None
    if len(raw) > STATE_MAX_BYTES:
        raise StateError(f"fichier trop gros ({len(raw)} octets, maximum {STATE_MAX_BYTES})")
    if raw.startswith(b"\xef\xbb\xbf"):
        raise StateError("le fichier commence par un BOM UTF-8 (enregistrer en UTF-8 sans BOM)")
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        raise StateError("le fichier n'est pas de l'UTF-8 valide") from None
    try:
        data = json.loads(text)
    except json.JSONDecodeError as e:
        raise StateError(f"JSON illisible ({e.msg}, ligne {e.lineno})") from None
    except RecursionError:
        raise StateError("JSON trop imbriqué") from None
    if not isinstance(data, dict):
        raise StateError("le contenu doit être un objet JSON")
    unknown = sorted(str(k) for k in data if k not in _KEYS)
    missing = [k for k in _KEYS if k not in data]
    if unknown:
        raise StateError(f"champ(s) inconnu(s) : {', '.join(unknown)}")
    if missing:
        raise StateError(f"champ(s) manquant(s) : {', '.join(missing)}")
    if not _is_int(data["version"]) or data["version"] != STATE_VERSION:
        raise StateError(f"version {data['version']!r} non prise en charge (attendu : {STATE_VERSION})")
    try:
        _check_id(data["last_command_id"])
        _check_seconds(data["last_command_seconds"])
    except ValueError as e:
        raise StateError(str(e)) from None
    stamp = data["last_command_at"]
    if not isinstance(stamp, str) or not _TIME_RE.fullmatch(stamp):
        raise StateError("last_command_at doit être au format AAAA-MM-JJThh:mm:ssZ (UTC)")
    try:
        recorded_at = datetime.strptime(stamp, _TIME_FORMAT).replace(tzinfo=timezone.utc)
    except ValueError:
        raise StateError(f"last_command_at n'est pas une date valide ({stamp})") from None
    return LastCommand(command_id=data["last_command_id"], recorded_at=recorded_at,
                       seconds=data["last_command_seconds"])


def save_state(command_id, recorded_at, seconds, path=None, env=None):
    """Écrit l'état de façon atomique (heure de préparation, ou de confirmation de l'envoi) et renvoie le
    LastCommand écrit (heure arrondie à la seconde supérieure). ValueError si un argument est invalide (erreur de programmation) ; StateError si
    l'écriture échoue : dans ce cas l'ancien fichier est intact et AUCUNE commande ne doit être envoyée."""
    _check_id(command_id)
    _check_seconds(seconds)
    if (not isinstance(recorded_at, datetime) or recorded_at.tzinfo is None
            or recorded_at.utcoffset() is None):
        raise ValueError("recorded_at doit être un datetime avec fuseau horaire (utcoffset non nul : pas None).")
    text, rounded = _format_time(recorded_at)
    payload = {"version": STATE_VERSION, "last_command_id": command_id,
               "last_command_at": text, "last_command_seconds": seconds}
    data = (json.dumps(payload) + "\n").encode("ascii")

    p = Path(path) if path is not None else default_path(env)
    directory = p.parent
    try:
        directory.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(prefix=p.name + ".", suffix=".tmp", dir=str(directory))
    except OSError as e:
        raise StateError(f"écriture impossible ({type(e).__name__})") from None
    try:
        try:
            f = os.fdopen(fd, "wb")
        except BaseException:
            os.close(fd)
            raise
        with f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, p)
    except OSError as e:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise StateError(f"écriture impossible ({type(e).__name__})") from None
    if os.name == "posix":                       # durabilité du renommage : au mieux, sans effet sur la validité
        try:
            dfd = os.open(str(directory), os.O_RDONLY)
            try:
                os.fsync(dfd)
            finally:
                os.close(dfd)
        except OSError:
            pass
    return LastCommand(command_id=command_id, recorded_at=rounded, seconds=seconds)
