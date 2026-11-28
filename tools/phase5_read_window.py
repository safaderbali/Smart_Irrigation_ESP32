"""Étape 5.1.3 : lecture réelle du canal A et calcul de la fenêtre (DIAGNOSTIC).

Ce script lit les 20 dernières entrées du canal A, calcule la fenêtre de 15 publications (D44)
et compare les moyennes au domaine d'entraînement de la fiche du modèle.
Il n'appelle PAS le modèle et n'envoie AUCUNE commande. Il n'écrit rien dans ThingSpeak.

Préparation (PowerShell ; la clé ne s'affiche pas et reste dans cette session) :
    $s = Read-Host "Cle de lecture du canal A" -AsSecureString
    $env:TS_READ_KEY_A = [System.Net.NetworkCredential]::new("", $s).Password
Utilisation (depuis la racine du projet) :
    python tools\\phase5_read_window.py
Codes de sortie : 0 fenêtre exploitable ; 2 fenêtre refusée ; 1 lecture impossible.
Délai d'attente : 10 s pour la connexion et 10 s sans donnée reçue, PAS une durée totale
(voir flask_app/thingspeak_client.py) ; une réponse très lente peut durer plus longtemps.
"""
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from flask_app.thingspeak_client import ThingSpeakError, fetch_channel_a  # noqa: E402
from flask_app.window import compute_window  # noqa: E402

CARD_FILE = ROOT / "ml_model" / "artifacts" / "model_card.json"


def domain_report(means, card):
    """Compare chaque moyenne au domaine d'entraînement de la fiche.

    Renvoie [(nom, moyenne, train_min, train_max, dans_le_domaine)] dans l'ordre de la fiche.
    """
    rows = []
    for item in card["inputs"]:
        name, lo, hi = item["name"], item["train_min"], item["train_max"]
        m = means.get(name) if means else None
        rows.append((name, m, lo, hi, m is not None and lo <= m <= hi))
    return rows


def newest_raw(feeds):
    """Entrée brute la plus récente (par entry_id), à titre d'information seulement."""
    ok = [e for e in feeds if isinstance(e, dict) and str(e.get("entry_id", "")).isdigit()]
    return max(ok, key=lambda e: int(e["entry_id"])) if ok else None


def format_report(result, card, raw=None):
    lines = ["=== Fenêtre du canal A (diagnostic, aucun modèle appelé, aucune commande) ==="]
    if "newest_entry_id" in result:
        lines.append(f"Entrées retenues : {result['n_entries']} (ignorées : {result['n_ignored']}) ; "
                     f"dernière entrée n° {result['newest_entry_id']}, "
                     f"âge {result['newest_age_s']:.0f} s, étalement {result['span_s']:.0f} s")
        lines.append("Valeurs valides par variable : " +
                     ", ".join(f"{k}={v}" for k, v in result["counts"].items()))
    if result["ok"]:
        lines.append("FENÊTRE EXPLOITABLE")
        lines.append("Moyennes comparées au domaine d'entraînement (D45 bloquerait en cas de dépassement) :")
        for name, m, lo, hi, ok in domain_report(result["means"], card):
            state = "dans le domaine" if ok else "HORS DOMAINE"
            lines.append(f"  {name} = {m:.2f}  (domaine {lo:.2f} à {hi:.2f}) : {state}")
        lines.append("Dernière valeur valide (information pour la décision D46) :")
        for name, v in result["latest_valid"].items():
            lines.append(f"  {name} = {v:.2f}")
    else:
        lines.append("FENÊTRE REFUSÉE :")
        for reason in result["reasons"]:
            lines.append(f"  - {reason}")
    if raw:
        lines.append("Dernière entrée brute (information, non utilisée pour la décision) : "
                     f"n° {raw.get('entry_id')} à {raw.get('created_at')} : "
                     f"field1={raw.get('field1')} field2={raw.get('field2')} "
                     f"field3={raw.get('field3')} field4={raw.get('field4')}")
    return "\n".join(lines)


def main():
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="replace")      # pas de plantage sur un accent mal géré
    card = json.loads(CARD_FILE.read_text(encoding="utf-8"))
    try:
        feeds = fetch_channel_a()
    except ThingSpeakError as e:
        print("LECTURE IMPOSSIBLE :", e)
        return 1
    result = compute_window(feeds, datetime.now(timezone.utc))
    print(format_report(result, card, newest_raw(feeds)))
    return 0 if result["ok"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
