"""Étape 5.3 (D43, D59, D62, D64) : une commande d'arrosage, de la préparation à l'accusé.

CommandFlow.send(seconds) :
  1. refuse sans rien écrire si : clé d'écriture absente, commande déjà en cours, écriture BLOQUÉE,
     fichier d'état illisible, ou espacement de 20 s trop long à attendre ;
  2. attend l'espacement (D64), puis écrit l'HEURE DE PRÉPARATION dans le fichier d'état avec le NOUVEL
     identifiant (max(état, dernier accusé lu) + 1, jamais réutilisé) : si cette écriture échoue, AUCUN envoi ;
  3. T0 = début de la première écriture ; jusqu'à 3 tentatives, MÊME identifiant, seulement après un échec
     CERTAIN (D62) ; jamais de réessai après un résultat incertain (déduplication ESP32 non vérifiée) ;
  4. succès confirmé : réécrit l'état avec l'heure de confirmation (si cela échoue, la préparation reste) ;
  5. attend l'accusé (champ 7 du canal A = identifiant) jusqu'à T0 + 120 s ;
  6. statut final : selon le CODE d'accusé du croquis ESP32 (champ 8 : 1 exécutée, 2 refusée, 3 inconnue) :
     ACQUITTÉE (1), REFUSÉE PAR L'ESP32 (2), COMMANDE INCONNUE DE L'ESP32 (3), ACCUSÉ INATTENDU (autre code
     ou code absent) ; sans accusé : SANS ACCUSÉ ou INCERTAINE SANS ACCUSÉ ; trois échecs certains : ÉCHEC
     D'ÉCRITURE CONFIRMÉ. Un accusé de code 2 ou 3 signifie que l'ESP32 n'a PAS démarré la pompe ;
     même un code 1 ne prouve pas que la pompe a tourné la durée demandée.
Refus supplémentaire (M2) : si l'accusé du canal A est illisible au moment de choisir l'identifiant, rien n'est
écrit : sans lui, un identifiant déjà utilisé par l'ESP32 serait pris pour un doublon et ignoré en silence.
Le délai de 600 s (D58) est conservé dans tous les cas, y compris après un échec confirmé (option A) :
il est contrôlé par decide() à partir de l'heure enregistrée. Un accusé ne prouve pas que la pompe a tourné
la durée demandée. Appel bloquant (jusqu'à environ 2 minutes) : à lancer hors de la requête web.
"""
import os
import re
import threading
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone

from . import send_worker as sw
from . import state as st
from .sender import CERTAIN, PARENT_WAIT_S, SUCCESS, UNCERTAIN

MAX_ATTEMPTS = 3
ACK_WAIT_S = 120
ACK_POLL_S = 10
MAX_PRE_WAIT_S = 25               # attente maximale de l'espacement avant de commencer

ACKED = "ACQUITTÉE"                                  # code d'accusé 1 : exécutée
REFUSED_BY_ESP = "REFUSÉE PAR L'ESP32"                # code 2 : la pompe n'a pas démarré
UNKNOWN_BY_ESP = "COMMANDE INCONNUE DE L'ESP32"       # code 3 : la pompe n'a pas démarré
ACK_UNEXPECTED = "ACCUSÉ INATTENDU"                   # autre code, ou code absent
PENDING = "EN ATTENTE D'ACCUSÉ"
NO_ACK = "SANS ACCUSÉ"
UNCERTAIN_NO_ACK = "INCERTAINE, SANS ACCUSÉ"
WRITE_FAILED = "ÉCHEC D'ÉCRITURE CONFIRMÉ"


ACK_STATUSES = (ACKED, REFUSED_BY_ESP, UNKNOWN_BY_ESP, ACK_UNEXPECTED)
_ACK_CODE = re.compile(r"[0-9]+(\.0+)?")


def status_for_ack(code):
    """Statut d'une commande acquittée, d'après le code du champ 8 du canal A (texte ou entier)."""
    n = None
    if isinstance(code, int) and not isinstance(code, bool):
        n = code
    elif isinstance(code, str) and _ACK_CODE.fullmatch(code.strip()):
        n = int(float(code.strip()))
    return {1: ACKED, 2: REFUSED_BY_ESP, 3: UNKNOWN_BY_ESP}.get(n, ACK_UNEXPECTED)


class SendRefused(Exception):
    """Commande refusée AVANT toute écriture de l'état et tout envoi."""


@dataclass
class CommandRecord:
    command_id: int
    seconds: int
    status: str = PENDING
    attempts: list = field(default_factory=list)       # [(classe, détail)]
    ack_code: object = None
    notes: list = field(default_factory=list)


class CommandFlow:
    def __init__(self, runner, ack_reader, state_path=None, clock=time.monotonic, sleep=time.sleep,
                 wall=lambda: datetime.now(timezone.utc), env=None):
        self.runner, self.ack_reader = runner, ack_reader
        self._state_path, self._clock, self._sleep, self._wall = state_path, clock, sleep, wall
        self._env = env
        self._lock = threading.Lock()
        self.last_record = None

    def _read_ack(self):
        try:
            a = self.ack_reader()
        except Exception:                      # noqa: BLE001 : pas d'information, pas de plantage
            return None
        if (isinstance(a, tuple) and len(a) == 2 and isinstance(a[0], int) and not isinstance(a[0], bool)):
            return a
        return None

    def refresh_late_ack(self):
        """Un accusé tardif est enregistré (sans effet sur les décisions)."""
        rec = self.last_record
        if rec is not None and rec.status in (NO_ACK, UNCERTAIN_NO_ACK):
            a = self._read_ack()
            if a and a[0] == rec.command_id:
                rec.ack_code, rec.status = a[1], status_for_ack(a[1])
                rec.notes.append("accusé tardif")
        return rec

    def send(self, seconds):
        env = os.environ if self._env is None else self._env
        if not (env.get(sw.ENV_WRITE_KEY) or "").strip():
            raise SendRefused(f"clé d'écriture absente (variable {sw.ENV_WRITE_KEY}) : rien n'a été écrit")
        if not self._lock.acquire(blocking=False):
            raise SendRefused("une commande est déjà en cours")
        try:
            return self._send_locked(seconds)
        finally:
            self._lock.release()

    def _send_locked(self, seconds):
        if self.runner.status() == "BLOQUÉ":
            raise SendRefused("écriture BLOQUÉE : un processus d'écriture n'est pas confirmé mort")
        if self.runner.remaining_wait() > MAX_PRE_WAIT_S:
            raise SendRefused(f"espacement trop long à attendre ({self.runner.remaining_wait():.0f} s)")
        try:
            last = st.load_state(self._state_path)
        except st.StateError as e:
            raise SendRefused(f"fichier d'état inutilisable : {e}")
        ack = self._read_ack()
        if ack is None:                                        # M2 : identifiant non sûr sans le dernier accusé
            raise SendRefused("accusé du canal A illisible : identifiant non sûr, rien n'a été écrit")
        command_id = max(last.command_id if last else 0, ack[0]) + 1
        sw.build_command(command_id, seconds)                  # ValueError si la durée est invalide
        while self.runner.remaining_wait() > 0:                # espacement de D64
            self._sleep(min(self.runner.remaining_wait(), 1.0))
        try:
            st.save_state(command_id, self._wall(), seconds, self._state_path)    # (1) préparation
        except st.StateError as e:
            raise SendRefused(f"écriture de l'état impossible : aucun envoi ({e})")
        rec = CommandRecord(command_id, seconds)
        self.last_record = rec
        t0 = self._clock()
        deadline = t0 + ACK_WAIT_S
        written = False
        for attempt in range(1, MAX_ATTEMPTS + 1):
            if attempt > 1:
                while self.runner.remaining_wait() > 0:
                    if self._clock() + self.runner.remaining_wait() + PARENT_WAIT_S > deadline:
                        break      # une tentative doit pouvoir finir avant T0 + 120 s
                    self._sleep(min(self.runner.remaining_wait(), 1.0))
                if self._clock() + self.runner.remaining_wait() + PARENT_WAIT_S > deadline:
                    rec.notes.append("échéance de 120 s : pas de nouvelle tentative")
                    break
            res = self.runner.run_write(command_id, seconds)
            if res.refused:
                rec.attempts.append((CERTAIN, f"écriture non lancée : {res.reason}"))
                break
            rec.attempts.append((res.outcome, res.detail))
            if not res.dead_confirmed:
                rec.notes.append("enfant non confirmé mort : écritures BLOQUÉES")
            if res.outcome == SUCCESS:
                written = True
                try:
                    st.save_state(command_id, self._wall(), seconds, self._state_path)     # (3) confirmation
                except st.StateError:
                    rec.notes.append("heure de confirmation non écrite : l'heure de préparation reste")
                break
            if res.outcome == UNCERTAIN:
                break                                          # jamais de réessai après un résultat incertain
        outcomes = [o for o, _ in rec.attempts]
        if outcomes and all(o == CERTAIN for o in outcomes):
            rec.status = WRITE_FAILED
            return rec
        ack_code = self._wait_ack(command_id, deadline)
        if ack_code is not None:
            rec.ack_code, rec.status = ack_code[1], status_for_ack(ack_code[1])
        else:
            rec.status = NO_ACK if written else UNCERTAIN_NO_ACK
        return rec

    def _wait_ack(self, command_id, deadline):
        while True:
            a = self._read_ack()
            if a and a[0] == command_id:
                return a
            now = self._clock()
            if now >= deadline:
                return None
            self._sleep(min(ACK_POLL_S, deadline - now))
