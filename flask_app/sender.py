"""Étape 5.3 (D62, D63, D64) : écriture d'UNE commande sur le canal B, dans un processus enfant.

WriteRunner.run_write(id, secondes) lance `python -m flask_app.send_worker`, attend au plus
PARENT_WAIT_S secondes, tue l'enfant si besoin et CONFIRME sa mort. Garanties (D63) :
  * jamais deux écritures en même temps : le verrou n'est libéré qu'après la mort confirmée de
    l'enfant (et de son PID réel, si un lanceur Windows s'interpose) ; sinon l'état est BLOQUÉ et
    aucun processus n'est lancé tant qu'une vérification ultérieure (try_unblock) n'a pas confirmé la mort ;
  * 20 s au moins entre la mort confirmée d'une écriture et le début de la suivante, et 20 s après le
    démarrage (D64), sur l'horloge monotone ;
  * la clé ne passe jamais par la ligne de commande : l'enfant la lit dans l'environnement hérité.
classify_result() applique D62 : succès, échec certain (rien n'a pu être écrit) ou résultat incertain.
Limite : tuer l'enfant ferme la connexion mais n'annule pas une écriture déjà transmise.
"""
import json
import os
import subprocess
import sys
import threading
import time
from dataclasses import dataclass
from pathlib import Path

from . import send_worker as sw

ROOT = Path(__file__).resolve().parents[1]
WRITE_LIMIT_S = 15            # limite propre de l'enfant (minuteur interne)
PARENT_WAIT_S = 17            # attente maximale du parent, puis arrêt forcé
DEAD_CONFIRM_S = 5            # attente de la mort de l'enfant après l'arrêt forcé
SPACING_S = 20                # D64 : entre la mort confirmée d'une écriture et le début de la suivante
STARTUP_GUARD_S = 20          # D64 : aucune écriture dans les 20 s qui suivent le démarrage
CERTAIN_STATUSES = frozenset({400, 401, 403, 404, 429})

SUCCESS, CERTAIN, UNCERTAIN = "success", "certain_failure", "uncertain"


def classify_result(result):
    """D62 : renvoie (classe, détail) à partir du dictionnaire de résultat de l'enfant."""
    if not isinstance(result, dict):
        return UNCERTAIN, "résultat illisible"
    phase = result.get("phase")
    if phase == "not_sent":
        return CERTAIN, f"requête non transmise ({result.get('error')})"
    if phase == "response":
        status, body = result.get("status"), result.get("body")
        if isinstance(status, bool) or not isinstance(status, int):
            return UNCERTAIN, "statut HTTP illisible"
        if status == 200:
            text = body.strip() if isinstance(body, str) else ""
            if text and text.isascii() and text.isdigit():
                n = int(text)
                if n >= 1:
                    return SUCCESS, f"entrée n° {n}"
                return CERTAIN, "ThingSpeak a répondu 0 : écriture refusée"
            return UNCERTAIN, "HTTP 200 avec un corps invalide"
        if status in CERTAIN_STATUSES:
            return CERTAIN, f"rejet explicite HTTP {status}"
        return UNCERTAIN, f"HTTP {status}"
    return UNCERTAIN, f"aucune réponse après un envoi possible ({result.get('error')})"


@dataclass(frozen=True)
class WriteResult:
    refused: bool = False             # True : aucun processus lancé (verrou, espacement, bloqué)
    reason: str = ""                  # raison du refus
    outcome: str = None               # SUCCESS, CERTAIN ou UNCERTAIN (si non refusé)
    detail: str = ""
    dead_confirmed: bool = None       # mort de l'enfant confirmée (si non refusé)
    pid: int = None
    killed: bool = False


def pid_alive(pid):
    """Vrai si le processus existe encore ; en cas de doute, vrai (prudence)."""
    if os.name == "nt":
        import ctypes
        from ctypes import wintypes
        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        k32.OpenProcess.restype = wintypes.HANDLE
        handle = k32.OpenProcess(0x1000, False, int(pid))        # PROCESS_QUERY_LIMITED_INFORMATION
        if not handle:
            return ctypes.get_last_error() == 5                  # accès refusé : il existe
        try:
            code = wintypes.DWORD()
            if not k32.GetExitCodeProcess(handle, ctypes.byref(code)):
                return True
            return code.value == 259                             # STILL_ACTIVE
        finally:
            k32.CloseHandle(handle)
    try:
        os.kill(int(pid), 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


class WriteRunner:
    def __init__(self, clock=time.monotonic, popen=subprocess.Popen, alive=pid_alive, extra_args=(),
                 env=None, limit_s=WRITE_LIMIT_S, parent_wait_s=PARENT_WAIT_S, spacing_s=SPACING_S,
                 startup_guard_s=STARTUP_GUARD_S, dead_confirm_s=DEAD_CONFIRM_S, cwd=ROOT):
        self._clock, self._popen, self._alive = clock, popen, alive
        self._extra, self._env, self._cwd = tuple(extra_args), env, str(cwd)
        self.limit_s, self.parent_wait_s = limit_s, parent_wait_s
        self.spacing_s, self.dead_confirm_s = spacing_s, dead_confirm_s
        self._lock = threading.Lock()
        self._busy = False
        self._blocked = None                      # (proc, pid, instant de lancement) si mort non confirmée
        self._next_allowed = clock() + startup_guard_s

    # ---- état ----
    def status(self):
        with self._lock:
            self._try_unblock_locked()
            return "BLOQUÉ" if self._blocked is not None else ("occupé" if self._busy else "libre")

    def remaining_wait(self):
        with self._lock:
            return max(0.0, self._next_allowed - self._clock())

    def try_unblock(self):
        with self._lock:
            self._try_unblock_locked()
            return self._blocked is None

    def _try_unblock_locked(self):
        if self._blocked is None:
            return
        proc, pid, spawned = self._blocked
        if self._confirm_dead(proc, pid, spawned):
            self._blocked = None
            self._busy = False
            self._next_allowed = self._clock() + self.spacing_s

    def _confirm_dead(self, proc, pid, spawned):
        if proc is None:
            return True
        if proc.poll() is None:
            return False
        if pid is not None and pid != proc.pid and self._alive(pid):
            return False                          # lanceur Windows mort, interpréteur réel encore vivant
        if pid is None and self._clock() - spawned < self.limit_s + 1.0:
            return False                          # PID réel inconnu : on attend la limite de l'enfant
        return True

    # ---- écriture ----
    def run_write(self, command_id, seconds):
        sw.build_command(command_id, seconds)     # ValueError si invalide : erreur de programmation
        with self._lock:
            self._try_unblock_locked()
            if self._blocked is not None:
                return WriteResult(refused=True, reason="BLOQUÉ : l'enfant précédent n'est pas confirmé mort")
            if self._busy:
                return WriteResult(refused=True, reason="une écriture est déjà en cours")
            wait = self._next_allowed - self._clock()
            if wait > 0:
                return WriteResult(refused=True, reason=f"espacement : encore {wait:.0f} s avant la prochaine écriture")
            self._busy = True
        argv = [sys.executable, "-m", "flask_app.send_worker", "--id", str(command_id),
                "--seconds", str(seconds), "--limit-s", str(self.limit_s), *self._extra]
        flags = {"creationflags": subprocess.CREATE_NO_WINDOW} if os.name == "nt" else {}
        proc, pid, out, killed, error = None, None, b"", False, None
        spawned = self._clock()
        try:
            proc = self._popen(argv, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                               stderr=subprocess.DEVNULL, cwd=self._cwd, env=self._env, **flags)
            try:
                out, _ = proc.communicate(timeout=self.parent_wait_s)
            except subprocess.TimeoutExpired:
                killed = True
                proc.kill()
                out, _ = proc.communicate(timeout=self.dead_confirm_s)
        except subprocess.TimeoutExpired:
            error = "mort de l'enfant non obtenue après l'arrêt forcé"
        except Exception as e:                    # noqa: BLE001
            error = f"{type(e).__name__} pendant le lancement ou l'arrêt"
        result = None
        for line in (out or b"").decode("utf-8", "replace").splitlines():
            try:
                obj = json.loads(line)
            except ValueError:
                continue
            if isinstance(obj, dict) and isinstance(obj.get("pid"), int) and not isinstance(obj.get("pid"), bool):
                pid = obj["pid"]
            elif isinstance(obj, dict) and "phase" in obj:
                result = obj
        if proc is None and error:
            outcome, detail = (CERTAIN, "processus d'écriture non lancé") if "lancement" in error else (UNCERTAIN, error)
        elif killed:
            outcome, detail = UNCERTAIN, f"limite de {self.parent_wait_s} s atteinte, enfant tué"
        elif error:
            outcome, detail = UNCERTAIN, error
        elif result is None:
            outcome, detail = UNCERTAIN, "aucun résultat lisible de l'enfant"
        else:
            outcome, detail = classify_result(result)
        with self._lock:
            dead = self._confirm_dead(proc, pid, spawned)
            if dead:
                self._busy = False
                self._next_allowed = self._clock() + self.spacing_s
            else:
                self._blocked = (proc, pid, spawned)      # le verrou RESTE pris
        return WriteResult(outcome=outcome, detail=detail, dead_confirmed=dead, pid=pid, killed=killed)
