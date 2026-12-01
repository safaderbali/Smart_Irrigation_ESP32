"""Étape 5.2.3 : sondage du VRAI modèle (D60). Vérification logicielle, pas une validation du modèle.

Ce script appelle Predictor.predict() sur des points choisis du domaine d'entraînement et un peu au-delà :
  * les 16 coins du domaine, bornes incluses ;
  * le centre du domaine ;
  * 1 000 points tirés au hasard dans le domaine (graine fixe, donc répétable) ;
  * 8 points juste en dehors du domaine (une variable dépasse sa borne de 0,0001 % de l'étendue).
Il relève la plage des sorties, combien sortent de la plage apprise de la fiche (D60), et vérifie que le
contrôle de domaine de decide() (D45) est d'accord avec celui de Predictor.predict().
Il n'utilise ni réseau ni clé, n'écrit aucun fichier, n'envoie aucune commande.

Utilisation (depuis la racine du projet) :
    python tools\\phase5_probe_range.py
Codes de sortie : 0 rien à signaler ; 2 au moins un point à examiner ; 1 modèle impossible à charger.
La quantité est en unités de compteur (u.c.), JAMAIS en litres.
"""
import itertools
import json
import random
import statistics
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from flask_app.decision import decide, uc_to_seconds  # noqa: E402

CARD_FILE = ROOT / "ml_model" / "artifacts" / "model_card.json"
SEED = 20261130
N_RANDOM = 1000
OUTSIDE_FRACTION = 1e-6          # dépassement de la borne, en fraction de l'étendue du domaine


def build_points(domain, n_random=N_RANDOM, seed=SEED):
    """Renvoie [(étiquette, genre, {variable: valeur})] ; genre : 'in' (dans le domaine) ou 'out'."""
    names = list(domain)
    points = []
    for i, combo in enumerate(itertools.product(*[domain[n] for n in names])):
        points.append((f"coin {i}", "in", dict(zip(names, combo))))
    points.append(("centre", "in", {n: (domain[n][0] + domain[n][1]) / 2 for n in names}))
    rng = random.Random(seed)
    for i in range(n_random):
        points.append((f"aléatoire {i}", "in", {n: rng.uniform(*domain[n]) for n in names}))
    for n in names:
        lo, hi = domain[n]
        eps = (hi - lo) * OUTSIDE_FRACTION
        base = {m: (domain[m][0] + domain[m][1]) / 2 for m in names}
        points.append((f"{n} sous le minimum", "out", dict(base, **{n: lo - eps})))
        points.append((f"{n} au-dessus du maximum", "out", dict(base, **{n: hi + eps})))
    return points


def run_probe(predictor, points, now):
    """Appelle le modèle sur chaque point et renvoie un dictionnaire de constats (sans rien afficher)."""
    card_out = predictor.card["output"]
    uc_min, uc_max = card_out["train_min"], card_out["train_max"]
    window_of = lambda p: {"ok": True, "reasons": [], "means": dict(p)}     # noqa: E731
    r = {"n_in": 0, "n_out": 0, "outputs": [], "below": [], "above": [], "non_finite": [],
         "disagree": [], "out_not_refused": [], "out_strict_no_error": [], "in_refused": [],
         "errors": [], "seconds": [], "uc_min": uc_min, "uc_max": uc_max}
    for label, kind, p in points:
        r["n_in" if kind == "in" else "n_out"] += 1
        # 1. Contrôle de domaine du modèle (mode non strict : renvoie in_domain) et de decide() (D45).
        try:
            res = predictor.predict(dict(p), strict=False)
            model_in = res.get("in_domain")
        except ValueError as e:
            r["errors"].append((label, f"{type(e).__name__}: {e}"))
            continue
        d = decide(window_of(p), predictor, "manual", now)
        decide_in = not (d.action == "refuse" and d.out_of_domain)
        if model_in is not decide_in or decide_in != (kind == "in"):
            r["disagree"].append((label, kind, model_in, decide_in))
        if kind == "out":
            if d.action != "refuse":
                r["out_not_refused"].append(label)
            try:
                predictor.predict(dict(p), strict=True)
                r["out_strict_no_error"].append(label)
            except ValueError:
                pass
            continue
        # 2. Point dans le domaine : sortie du modèle et plage apprise (D60).
        uc = res.get(predictor.target)
        if not isinstance(uc, (int, float)) or uc != uc or uc in (float("inf"), float("-inf")):
            r["non_finite"].append((label, uc))
            continue
        r["outputs"].append(float(uc))
        if uc < uc_min:
            r["below"].append((label, float(uc)))
        elif uc > uc_max:
            r["above"].append((label, float(uc)))
        else:
            r["seconds"].append(uc_to_seconds(uc, uc_min, uc_max))
        if d.action == "refuse":
            r["in_refused"].append((label, "; ".join(d.reasons)))
    return r


def findings(r):
    """Liste des points à examiner (vide = rien à signaler)."""
    f = []
    if r["errors"]:
        f.append(f"{len(r['errors'])} appel(s) du modèle en erreur")
    if r["non_finite"]:
        f.append(f"{len(r['non_finite'])} sortie(s) absente(s) ou non finie(s)")
    if r["below"] or r["above"]:
        f.append(f"{len(r['below'])} sortie(s) sous et {len(r['above'])} au-dessus de la plage apprise "
                 f"[{r['uc_min']:.0f} ; {r['uc_max']:.0f}] : D60 les refuserait")
    if r["disagree"]:
        f.append(f"{len(r['disagree'])} désaccord(s) entre le domaine du modèle et celui de decide()")
    if r["out_not_refused"]:
        f.append(f"{len(r['out_not_refused'])} point(s) hors domaine NON refusés par decide()")
    if r["out_strict_no_error"]:
        f.append(f"{len(r['out_strict_no_error'])} point(s) hors domaine acceptés par predict(strict=True)")
    if r["in_refused"]:
        f.append(f"{len(r['in_refused'])} point(s) du domaine refusés par decide() pour une autre raison")
    return f


def format_report(r):
    out = ["=== Sondage du vrai modèle (D60) : vérification logicielle, PAS une validation du modèle ===",
           f"Points : {r['n_in']} dans le domaine (16 coins, 1 centre, {r['n_in'] - 17} aléatoires, graine {SEED}) ; "
           f"{r['n_out']} juste en dehors."]
    o = r["outputs"]
    if o:
        q = statistics.quantiles(o, n=20)
        out.append(f"Sorties (u.c., jamais des litres) : min {min(o):.1f} ; 5 % {q[0]:.1f} ; médiane "
                   f"{statistics.median(o):.1f} ; 95 % {q[-1]:.1f} ; max {max(o):.1f} (n = {len(o)}).")
    out.append(f"Plage apprise de la fiche : [{r['uc_min']:.0f} ; {r['uc_max']:.0f}] u.c.")
    if r["seconds"]:
        out.append(f"Durées D47 des sorties dans la plage : de {min(r['seconds'])} à {max(r['seconds'])} s "
                   f"({len(r['seconds'])} points).")
    out.append(f"Hors domaine : {r['n_out'] - len(r['out_not_refused'])} sur {r['n_out']} refusés par decide() ; "
               f"{r['n_out'] - len(r['out_strict_no_error'])} sur {r['n_out']} refusés par predict(strict=True).")
    for title, items in (("Sous la plage", r["below"]), ("Au-dessus de la plage", r["above"]),
                         ("Désaccords", r["disagree"]), ("Erreurs", r["errors"]),
                         ("Sorties non finies", r["non_finite"]), ("Refus dans le domaine", r["in_refused"])):
        for item in items[:5]:
            out.append(f"  {title} : {item}")
        if len(items) > 5:
            out.append(f"  {title} : … et {len(items) - 5} autre(s)")
    f = findings(r)
    out.append("À EXAMINER :" if f else "RIEN À SIGNALER (sur ces points seulement).")
    out.extend(f"  - {x}" for x in f)
    return "\n".join(out)


def load_predictor():
    from ml_model.predict import Predictor
    return Predictor(CARD_FILE)


def main():
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="replace")
    try:
        predictor = load_predictor()
    except Exception as e:                      # noqa: BLE001 : message sans trace, sans chemin de clé
        print(f"MODÈLE IMPOSSIBLE À CHARGER : {type(e).__name__} : {e}")
        return 1
    points = build_points(predictor.domain)
    report = run_probe(predictor, points, datetime.now(timezone.utc))
    print(format_report(report))
    return 2 if findings(report) else 0


if __name__ == "__main__":
    raise SystemExit(main())
