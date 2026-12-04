"""Étape 5.1 : fenêtre de mesures du canal A et moyennes (fonction pure, sans réseau).

compute_window(entries, now) prend les entrées du canal A (liste de dictionnaires au format
ThingSpeak : entry_id, created_at, field1..field8) et renvoie les moyennes des 4 variables du
modèle sur les WINDOW_SIZE dernières entrées, ou un refus avec les raisons.

Règles (docs/PHASE5_documentation.md) :
  * entrées triées par entry_id, doublons supprimés, WINDOW_SIZE dernières retenues (D44) ;
  * refus si la fenêtre compte moins de WINDOW_SIZE entrées exploitables (D44) ;
  * une valeur vide, absente, non numérique, NaN ou infinie ne compte pas dans la moyenne ;
  * refus si une variable a moins de MIN_VALID_PER_VARIABLE valeurs valides (D48) ;
  * refus si la dernière entrée a plus de MAX_AGE_NEWEST_S secondes (D49) ;
  * refus si l'écart entre la plus ancienne et la plus récente entrée dépasse MAX_SPAN_S (D51) ;
  * aucune correction : une valeur n'est jamais remplacée ni inventée.

Cette fonction ne vérifie PAS le domaine d'entraînement du modèle (D45) : c'est le rôle de
Predictor.predict(..., strict=True) à l'étape 5.2.
"""
import math
from datetime import datetime, timezone

from . import config


def _is_aware(value):
    """Un datetime est « avec fuseau » seulement si tzinfo n'est pas None ET utcoffset() n'est pas None
    (même règle que flask_app/decision.py : un tzinfo dont utcoffset() renvoie None est traité comme sans fuseau)."""
    return isinstance(value, datetime) and value.tzinfo is not None and value.utcoffset() is not None


def _parse_time(value):
    """created_at ThingSpeak ("2026-11-27T20:47:38Z") -> datetime UTC, ou None si illisible."""
    if not isinstance(value, str):
        return None
    try:
        t = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    if t.tzinfo is None:
        return None
    return t.astimezone(timezone.utc)


def _parse_entry_id(value):
    if isinstance(value, bool) or (isinstance(value, float) and not value.is_integer()):
        return None
    try:
        i = int(value)
    except (TypeError, ValueError):
        return None
    return i if i >= 0 else None


def _to_float(value):
    """Valeur d'un champ -> float fini, ou None (vide, absente, texte, NaN, infinie)."""
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, str):
        value = value.strip()
        if value == "":
            return None
    try:
        v = float(value)
    except (TypeError, ValueError):
        return None
    return v if math.isfinite(v) else None


def _refuse(reasons, **info):
    result = {"ok": False, "reasons": reasons, "means": None, "latest_valid": None}
    result.update(info)
    return result


def compute_window(entries, now):
    """Renvoie un dictionnaire :

    ok            : True si la fenêtre est exploitable
    reasons       : liste de raisons de refus (vide si ok)
    means         : {nom_de_variable_du_modèle: moyenne} (None si refus)
    latest_valid  : {nom_de_variable: valeur la plus récente valide de la fenêtre} (None si refus)
    counts        : {nom_de_variable: nombre de valeurs valides} (si des entrées sont exploitables)
    n_entries, n_ignored, newest_entry_id, newest_age_s, span_s
    """
    if not _is_aware(now):
        raise ValueError("now doit être un datetime avec fuseau horaire (utcoffset non nul : pas None).")
    now = now.astimezone(timezone.utc)

    if not isinstance(entries, (list, tuple)):
        return _refuse(["les entrées doivent être une liste"], n_entries=0, n_ignored=0)

    # 1. Entrées exploitables : dictionnaire, entry_id entier, created_at lisible.
    by_id = {}
    n_ignored = 0
    for e in entries:
        if not isinstance(e, dict):
            n_ignored += 1
            continue
        eid = _parse_entry_id(e.get("entry_id"))
        t = _parse_time(e.get("created_at"))
        if eid is None or t is None:
            n_ignored += 1
            continue
        if eid in by_id:          # doublon : la première occurrence est conservée
            n_ignored += 1
            continue
        by_id[eid] = (t, e)

    if not by_id:
        return _refuse(["aucune entrée exploitable"], n_entries=0, n_ignored=n_ignored)

    # 2. Les WINDOW_SIZE dernières entrées, par entry_id croissant.
    ids = sorted(by_id)[-config.WINDOW_SIZE:]
    window = [by_id[i] for i in ids]
    times = [t for t, _ in window]
    newest_time = by_id[ids[-1]][0]

    reasons = []
    age_s = (now - newest_time).total_seconds()
    span_s = (max(times) - min(times)).total_seconds()

    # 3. Fenêtre complète exigée (D44) : WINDOW_SIZE entrées exploitables.
    if len(window) < config.WINDOW_SIZE:
        reasons.append(f"fenêtre incomplète : {len(window)} entrée(s) exploitable(s) sur "
                       f"{config.WINDOW_SIZE} exigées")

    # 4. Fraîcheur (D49) et horodatage dans le futur.
    if age_s > config.MAX_AGE_NEWEST_S:
        reasons.append(f"données périmées : dernière entrée vieille de {age_s:.0f} s "
                       f"(maximum {config.MAX_AGE_NEWEST_S} s)")
    elif age_s < -config.CLOCK_SKEW_TOLERANCE_S:
        reasons.append(f"dernière entrée datée dans le futur de {-age_s:.0f} s "
                       f"(tolérance {config.CLOCK_SKEW_TOLERANCE_S} s)")

    # 5. Étalement de la fenêtre (D51).
    if span_s > config.MAX_SPAN_S:
        reasons.append(f"fenêtre trop étalée : {span_s:.0f} s entre la plus ancienne et la plus "
                       f"récente entrée (maximum {config.MAX_SPAN_S} s)")

    # 6. Valeurs valides par variable (D48).
    values = {name: [] for name in config.FIELD_TO_FEATURE.values()}
    latest_valid = {name: None for name in config.FIELD_TO_FEATURE.values()}
    for _, e in window:                      # ordre croissant : la dernière valeur lue est la plus récente
        for field, name in config.FIELD_TO_FEATURE.items():
            v = _to_float(e.get(field))
            if v is not None:
                values[name].append(v)
                latest_valid[name] = v
    counts = {name: len(v) for name, v in values.items()}
    for name, n in counts.items():
        if n < config.MIN_VALID_PER_VARIABLE:
            reasons.append(f"{name} : {n} valeur(s) valide(s) sur {len(window)} entrée(s) "
                           f"(minimum {config.MIN_VALID_PER_VARIABLE})")

    info = {"counts": counts, "n_entries": len(window), "n_ignored": n_ignored,
            "newest_entry_id": ids[-1], "newest_age_s": age_s, "span_s": span_s}
    if reasons:
        return _refuse(reasons, **info)

    means = {name: math.fsum(v) / len(v) for name, v in values.items()}
    return {"ok": True, "reasons": [], "means": means, "latest_valid": latest_valid, **info}
