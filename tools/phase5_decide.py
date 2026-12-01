"""Étape 5.2.4 : essai réel À BLANC de la décision (lecture seule).

Lit les 20 dernières entrées du canal A, calcule la fenêtre (5.1), lit le fichier d'état SANS le modifier
(5.2.2), appelle le vrai modèle et affiche la décision de decide() (5.2.1). Il n'envoie AUCUNE commande,
n'écrit RIEN dans ThingSpeak, n'utilise PAS MQTT et n'écrit PAS le fichier d'état.

Préparation (PowerShell ; la clé ne s'affiche pas et reste dans cette session) :
    $s = Read-Host "Cle de lecture du canal A" -AsSecureString
    $env:TS_READ_KEY_A = [System.Net.NetworkCredential]::new("", $s).Password
Utilisation (depuis la racine du projet) :
    python tools\\phase5_decide.py            (mode auto : seuil D55 appliqué)
    python tools\\phase5_decide.py --mode manual   (le bouton manuel ignore le seuil, pas D45 ni D58)
Codes de sortie : 0 la commande serait envoyée ; 3 pas d'arrosage (seuil) ; 2 refus ; 1 lecture ou
modèle impossible. La quantité est en u.c. (unités de compteur), JAMAIS en litres.
Ne collez jamais l'URL d'une requête ni une trace contenant une clé dans une conversation.
"""
import argparse
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from flask_app import config  # noqa: E402
from flask_app.decision import decide  # noqa: E402
from flask_app.state import StateError, load_state  # noqa: E402
from flask_app.thingspeak_client import ThingSpeakError, fetch_channel_a  # noqa: E402
from flask_app.window import compute_window  # noqa: E402

CARD_FILE = ROOT / "ml_model" / "artifacts" / "model_card.json"


def read_state():
    """(dernière commande ou None, message d'erreur ou None). Lecture seule."""
    try:
        return load_state(), None
    except StateError as e:
        return None, str(e)


def format_report(window, decision, last, state_error, mode, now):
    out = [f"=== Essai à blanc de la décision, mode {mode} (aucune commande envoyée, aucune écriture) ==="]
    if "newest_entry_id" in window:
        out.append(f"Fenêtre : {window['n_entries']} entrées, dernière n° {window['newest_entry_id']}, "
                   f"âge {window['newest_age_s']:.0f} s, étalement {window['span_s']:.0f} s")
    if state_error:
        out.append(f"Fichier d'état : ILLISIBLE ({state_error})")
    elif last is None:
        out.append("Fichier d'état : absent (premier démarrage)")
    else:
        age = (now - last.recorded_at).total_seconds()
        out.append(f"Fichier d'état : dernière commande n° {last.command_id}, {last.seconds} s, "
                   f"enregistrée il y a {age:.0f} s (délai minimal {config.COOLDOWN_S} s)")
    if decision.inputs:
        out.append("Moyennes utilisées : " + " ; ".join(f"{k} = {v:.2f}" for k, v in decision.inputs.items()))
    if decision.action == "send":
        out.append(f"DÉCISION : ENVOI (à blanc) : quantité prédite {decision.quantity_uc:.1f} u.c. "
                   f"(jamais des litres), pompe {decision.seconds} s, commande « <id>:on {decision.seconds} » "
                   "(l'identifiant sera attribué en 5.3). RIEN N'A ÉTÉ ENVOYÉ.")
    elif decision.action == "no_irrigation":
        out.append("DÉCISION : PAS D'ARROSAGE")
        out.extend(f"  - {r}" for r in decision.reasons)
    else:
        out.append("DÉCISION : REFUS")
        out.extend(f"  - {r}" for r in decision.reasons)
        if decision.quantity_uc is not None:
            out.append(f"  (quantité prédite, non utilisée : {decision.quantity_uc:.1f} u.c.)")
    return "\n".join(out)


def exit_code(decision):
    return {"send": 0, "no_irrigation": 3}.get(decision.action, 2)


def load_predictor():
    from ml_model.predict import Predictor
    return Predictor(CARD_FILE)


def main(argv=None):
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="replace")
    ap = argparse.ArgumentParser(description="Essai à blanc de la décision d'arrosage (lecture seule).")
    ap.add_argument("--mode", choices=config.MODES, default="auto")
    args = ap.parse_args(argv)
    try:
        feeds = fetch_channel_a()
    except ThingSpeakError as e:
        print("LECTURE IMPOSSIBLE :", e)
        return 1
    try:
        predictor = load_predictor()
    except Exception as e:                      # noqa: BLE001
        print(f"MODÈLE IMPOSSIBLE À CHARGER : {type(e).__name__} : {e}")
        return 1
    now = datetime.now(timezone.utc)
    window = compute_window(feeds, now)
    last, state_error = read_state()
    decision = decide(window, predictor, args.mode, now,
                      last_sent_at=None if last is None else last.recorded_at, state_error=state_error)
    print(format_report(window, decision, last, state_error, args.mode, now))
    return exit_code(decision)


if __name__ == "__main__":
    raise SystemExit(main())
