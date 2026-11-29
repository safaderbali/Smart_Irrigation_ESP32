"""Étape 5.2.1 : décision d'arrosage (fonction pure : aucun réseau, aucun fichier, aucune écriture).

decide(window, predictor, mode, now, last_sent_at=None, state_error=None) applique, dans l'ordre
de D60, les règles de docs/PHASE5_documentation.md et s'arrête au premier refus :

  1. fenêtre acceptée par l'étape 5.1 (compute_window) ;
  2. D45 : les quatre moyennes dans le domaine d'entraînement (bornes incluses), sinon refus, sans
     appeler le modèle et sans corriger aucune valeur (valable aussi en mode manuel). Le domaine
     lui-même est validé d'abord : les quatre variables, bornes finies avec min < max ;
  3. D55 : mode "auto" seulement, moyenne soil_hum_pre1h strictement inférieure au seuil, sinon
     "no_irrigation" (le mode "manual" ignore le seuil, D57) ;
  4. D58/D59 : délai depuis la dernière commande enregistrée (heure de confirmation de l'envoi si elle
     est connue, sinon heure de préparation ; automatique et manuel) ; un fichier d'état illisible
     (state_error) ou une heure enregistrée dans le futur au-delà de la tolérance : refus ;
  5. prédiction Predictor.predict(..., strict=True) ;
  6. D60/D47 : quantité en u.c. dans la plage de la fiche du modèle, sinon refus (pas de troncature),
     puis conversion en secondes. La quantité n'est JAMAIS des litres.

Le prédicteur est utilisé par duck-typing : attributs domain {variable: (min, max)}, target (nom de
la sortie), card["output"]["train_min"/"train_max"], et méthode predict(inputs, strict). Les erreurs
du modèle (PredictionError, OutOfDomainError) sont des ValueError : elles deviennent un refus. Toute
autre exception n'est pas masquée.
"""
import math
from dataclasses import dataclass
from datetime import datetime, timezone

from . import config


@dataclass(frozen=True)
class Decision:
    action: str                 # "send", "no_irrigation" ou "refuse"
    mode: str                   # "auto" ou "manual"
    reasons: tuple = ()         # raisons (refus ou absence d'arrosage) ; vide pour "send"
    seconds: int = None         # durée de pompe en secondes (seulement pour "send")
    quantity_uc: float = None   # quantité prédite en u.c. (jamais en litres)
    inputs: dict = None         # moyennes de la fenêtre utilisées (si on a pu les lire)
    out_of_domain: dict = None  # variables hors domaine (si refus D45)


def _is_number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def _is_aware(value):
    """Un datetime est « avec fuseau » seulement si tzinfo n'est pas None ET utcoffset() n'est pas None."""
    return isinstance(value, datetime) and value.tzinfo is not None and value.utcoffset() is not None


def _domain_problem(domain):
    """None si le domaine du modèle est exploitable, sinon la raison. Il doit contenir exactement les
    quatre variables du modèle, chacune avec deux bornes finies min < max : sinon D45 ne contrôlerait
    pas tout (une comparaison avec NaN est toujours fausse, donc une borne NaN laisserait tout passer)."""
    expected = set(config.FIELD_TO_FEATURE.values())
    if not isinstance(domain, dict):
        return "le domaine n'est pas un dictionnaire"
    if set(domain) != expected:
        return (f"variables du domaine {sorted(map(str, domain))} différentes de celles attendues "
                f"{sorted(expected)}")
    for name, bounds in domain.items():
        if not isinstance(bounds, (tuple, list)) or len(bounds) != 2:
            return f"{name} : bornes attendues sous forme de paire (min, max)"
        lo, hi = bounds
        if not (_is_number(lo) and _is_number(hi) and lo < hi):
            return f"{name} : bornes invalides {bounds!r} (nombres finis avec min < max attendus)"
    return None


def uc_to_seconds(uc, uc_min, uc_max):
    """D47 : secondes = round(DURATION_MIN_S + (DURATION_MAX_S - DURATION_MIN_S) * (uc - uc_min) / (uc_max - uc_min)).

    Avec la fiche actuelle : round(60 + 240 × (u.c. − 1036) / 3453). Lève ValueError si la plage est
    invalide ou si uc en sort : aucune troncature. round() de Python arrondit les .5 au pair.
    """
    for name, v in (("uc", uc), ("uc_min", uc_min), ("uc_max", uc_max)):
        if not _is_number(v):
            raise ValueError(f"{name} doit être un nombre fini (reçu {v!r}).")
    if not uc_min < uc_max:
        raise ValueError(f"plage invalide : uc_min={uc_min} doit être < uc_max={uc_max}.")
    if uc < uc_min or uc > uc_max:
        raise ValueError(f"quantité {uc} hors de la plage [{uc_min} ; {uc_max}].")
    span = config.DURATION_MAX_S - config.DURATION_MIN_S
    return round(config.DURATION_MIN_S + span * (uc - uc_min) / (uc_max - uc_min))


def _refuse(mode, reasons, **extra):
    return Decision(action="refuse", mode=mode, reasons=tuple(reasons), **extra)


def decide(window, predictor, mode, now, last_sent_at=None, state_error=None):
    if mode not in config.MODES:
        raise ValueError(f"mode invalide {mode!r} (attendu : {config.MODES}).")
    if not _is_aware(now):
        raise ValueError("now doit être un datetime avec fuseau horaire (utcoffset non nul : pas None).")
    if last_sent_at is not None and not _is_aware(last_sent_at):
        raise ValueError("last_sent_at doit être None ou un datetime avec fuseau horaire "
                         "(utcoffset non nul : pas None).")
    now = now.astimezone(timezone.utc)

    # 1. Fenêtre acceptée par 5.1.
    if not isinstance(window, dict) or window.get("ok") is not True:
        why = window.get("reasons") if isinstance(window, dict) else None
        if isinstance(why, str):
            why = [why]
        elif not isinstance(why, (list, tuple)):
            why = []
        reasons = ["fenêtre refusée par l'étape 5.1"] + [str(r) for r in why]
        return _refuse(mode, reasons)
    means = window.get("means")
    if not isinstance(means, dict):
        return _refuse(mode, ["fenêtre sans moyennes"])
    domain = predictor.domain                    # AttributeError si absent : erreur de programmation
    problem = _domain_problem(domain)
    if problem:
        return _refuse(mode, [f"D45 : domaine du modèle inutilisable : {problem}"])
    missing = [f for f in domain if not _is_number(means.get(f))]
    if missing:
        return _refuse(mode, [f"moyenne absente ou invalide pour : {', '.join(missing)}"])
    inputs = {f: float(means[f]) for f in domain}

    # 2. D45 : domaine d'entraînement strict, bornes incluses, aucune correction.
    out = {}
    for f, v in inputs.items():
        lo, hi = domain[f]
        if v < lo or v > hi:
            out[f] = {"value": v, "train_min": lo, "train_max": hi}
    if out:
        reasons = [f"D45 : {f} = {d['value']:.2f} hors du domaine d'entraînement "
                   f"[{d['train_min']:.2f} ; {d['train_max']:.2f}]" for f, d in out.items()]
        return _refuse(mode, reasons, inputs=inputs, out_of_domain=out)

    # 3. D55 : seuil sur la moyenne (mode auto seulement).
    if mode == "auto":
        soil = inputs.get("soil_hum_pre1h")
        if soil is None:
            return _refuse(mode, ["D55 : soil_hum_pre1h n'est pas une entrée du modèle"], inputs=inputs)
        if not soil < config.SOIL_HUM_THRESHOLD:
            return Decision(action="no_irrigation", mode=mode, inputs=inputs, reasons=(
                f"D55 : humidité moyenne du sol {soil:.2f} % (seuil {config.SOIL_HUM_THRESHOLD:.1f} %) : "
                "pas d'arrosage",))

    # 4. D58/D59 : délai depuis la dernière commande enregistrée (last_sent_at : heure enregistrée dans l'état).
    if state_error:
        return _refuse(mode, [f"D59 : fichier d'état inutilisable : {state_error}"], inputs=inputs)
    if last_sent_at is not None:
        elapsed = (now - last_sent_at.astimezone(timezone.utc)).total_seconds()
        if elapsed < -config.CLOCK_SKEW_TOLERANCE_S:
            return _refuse(mode, [f"D59 : dernière commande enregistrée datée dans le futur de {-elapsed:.0f} s "
                                  f"(tolérance {config.CLOCK_SKEW_TOLERANCE_S} s) : horloge incohérente"],
                           inputs=inputs)
        elapsed = max(0.0, elapsed)
        if elapsed < config.COOLDOWN_S:
            return _refuse(mode, [f"D58 : dernière commande enregistrée il y a {elapsed:.0f} s, délai minimal "
                                  f"{config.COOLDOWN_S} s"], inputs=inputs)

    # 5. Prédiction, mode strict.
    try:
        result = predictor.predict(dict(inputs), strict=True)
    except ValueError as e:                      # PredictionError et OutOfDomainError
        return _refuse(mode, [f"modèle : {type(e).__name__} : {e}"], inputs=inputs)
    if not isinstance(result, dict) or result.get("in_domain") is not True:
        return _refuse(mode, ["modèle : réponse inattendue ou entrée jugée hors domaine par le modèle"],
                       inputs=inputs)
    uc = result.get(predictor.target)
    if not _is_number(uc):
        return _refuse(mode, [f"modèle : sortie {predictor.target} absente ou non numérique"], inputs=inputs)

    # 6. D60 : plage de sortie de la fiche, puis D47.
    try:
        out_card = predictor.card["output"]
        uc_min, uc_max = out_card["train_min"], out_card["train_max"]
    except (KeyError, TypeError):
        return _refuse(mode, ["fiche du modèle sans plage de sortie"], inputs=inputs, quantity_uc=float(uc))
    if not (_is_number(uc_min) and _is_number(uc_max) and uc_min < uc_max):
        return _refuse(mode, ["plage de sortie invalide dans la fiche du modèle"], inputs=inputs,
                       quantity_uc=float(uc))
    if uc < uc_min or uc > uc_max:
        return _refuse(mode, [f"D60 : quantité prédite {uc:.1f} u.c. hors de la plage apprise "
                              f"[{uc_min:.0f} ; {uc_max:.0f}] : refus, pas de troncature"],
                       inputs=inputs, quantity_uc=float(uc))
    seconds = uc_to_seconds(uc, uc_min, uc_max)
    if not config.DURATION_MIN_S <= seconds <= config.DURATION_MAX_S:      # ne devrait pas arriver
        return _refuse(mode, [f"durée calculée {seconds} s hors de [{config.DURATION_MIN_S} ; "
                              f"{config.DURATION_MAX_S}]"], inputs=inputs, quantity_uc=float(uc))
    return Decision(action="send", mode=mode, seconds=seconds, quantity_uc=float(uc), inputs=inputs)
