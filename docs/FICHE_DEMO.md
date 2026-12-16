# Fiche de démonstration (préparée pour la présentation du jeudi 3 décembre 2026)

Système entièrement simulé : capteurs Wokwi, ThingSpeak, modèle Random Forest, pompe simulée. Ce n'est pas une validation expérimentale.

## 1. Avant de commencer (15 min avant)

1. Ouvrir Wokwi, lancer la simulation en profil A, garder son onglet au premier plan.
2. Dans le moniteur série : `MQTT connecte`, puis `MQTT abonne aux commandes (canal B, champ 1)`.
3. Attendre **15 publications** : la ligne `MQTT publie ... up286` (ou plus tard). Avant, la décision peut être refusée (fenêtre incomplète ou étalée).
4. Ne pas toucher au code ce matin.

## 2. Démarrer Flask (PowerShell, dans le dossier du projet, un bloc à la fois)

```powershell
$s = Read-Host "Cle de lecture du canal A" -AsSecureString
$env:TS_READ_KEY_A = [System.Net.NetworkCredential]::new("", $s).Password
```
Envoi réel (plan nominal) :
```powershell
$w = Read-Host "Cle d'ecriture du canal B" -AsSecureString
$env:TS_WRITE_KEY_B = [System.Net.NetworkCredential]::new("", $w).Password
$env:IRRIGATION_ALLOW_REAL_SEND = "1"
```
Plan B (si la simulation ne publie plus), avant de démarrer :
```powershell
$env:IRRIGATION_DEMO_MODE = "1"
```
Mode automatique (seulement si on veut le montrer : des commandes réelles partent sans clic, dès que la décision dit « envoyer » et que le délai de 600 s est passé) :
```powershell
$env:IRRIGATION_AUTO = "1"
```
Démarrage, puis ouvrir `http://127.0.0.1:5000/` :
```powershell
python -m flask_app.app
```
Vérifier la ligne de démarrage (`envoi réel autorisé : True`, `modèle : OK`) et la carte « État du système ».
Ne jamais coller une clé ni une URL ThingSpeak dans un message.

## 3. Déroulé (environ 5 min)

1. Présenter la chaîne : Wokwi → MQTT → ThingSpeak → Flask → modèle → commande → ESP32.
2. Carte Mesures : moyennes de la fenêtre (15 entrées, âge, étalement).
3. Carte Décision : quantité en u.c. (jamais des litres) et durée de pompe (144 s en profil A).
4. Cliquer « Évaluer maintenant », puis « Arroser (manuel) : ENVOI RÉEL » et confirmer **une seule fois**.
5. Suivre le statut (jusqu'à environ 2 minutes) : « Envoi en cours… » puis « ACQUITTÉE ».
6. Montrer le moniteur série : `MQTT commande N : on 144 -> accuse 1`, `POMPE ON`, `POMPE OFF`.
7. Recliquer sur « Arroser » : refus D58 (délai minimal de 10 minutes), rien n'est envoyé.

## 4. À dire

- Tout est simulé ; aucune validation expérimentale.
- Quantité en u.c., jamais en litres.
- Un accusé de code 1 confirme que l'ESP32 a reçu et pris en compte la commande ; il ne garantit pas que la pompe a fonctionné pendant toute la durée demandée.
- Profil A : les capteurs simulés sont constants, donc la décision l'est aussi (2245,6 u.c., 144 s).
- Sans autorisation d'envoi réel, tout reste « à blanc » (dry-run).

## 5. Si quelque chose ne va pas

| Symptôme | Action |
|---|---|
| Refus « données périmées » (âge > 120 s) | Simulation lente ou arrêtée : la relancer et attendre. Sinon plan B. |
| Refus « fenêtre incomplète » ou « trop étalée » | Attendre 15 publications. |
| « Clé d'écriture absente » | Refaire le bloc `TS_WRITE_KEY_B`, relancer Flask. |
| Statut « SANS ACCUSÉ » ou « INCERTAINE » | Ne pas recliquer. Lire le moniteur série. |
| « REFUSÉE » ou « COMMANDE INCONNUE DE L'ESP32 » | La pompe n'a pas démarré : lire les lignes `MQTT commande` du moniteur. |
| Écriture « BLOQUÉ » | Redémarrer Flask. |
| Étalement proche de 600 s | La simulation ralentit : onglet Wokwi au premier plan, fermer les autres onglets lourds. Au-delà de 600 s, la décision est refusée. |
| Refus D58 alors qu'on veut envoyer | Une commande de moins de 10 minutes existe : attendre. |
| Simulation Wokwi à redémarrer | Possible (pas de rejeu observé en test), mais éviter après un envoi. |
| Plan B (démo fixe) | Choisir « DÉMO FIXE » : bandeau violet, valeurs du profil A, **pas des mesures** : le dire. |

## 6. Après la démonstration

`Ctrl+C` dans la fenêtre Flask d'abord : retirer une variable dans PowerShell ne change rien pour un Flask déjà lancé, qui garde ses propres copies. Puis :
```powershell
Remove-Item Env:TS_READ_KEY_A, Env:TS_WRITE_KEY_B, Env:IRRIGATION_ALLOW_REAL_SEND, Env:IRRIGATION_AUTO, Env:IRRIGATION_DEMO_MODE -ErrorAction SilentlyContinue
```
Vérifier l'absence des variables (`False` attendu pour chacune) :
```powershell
"READ KEY A : " + [bool]$env:TS_READ_KEY_A
"WRITE KEY B : " + [bool]$env:TS_WRITE_KEY_B
"REAL SEND : " + [bool]$env:IRRIGATION_ALLOW_REAL_SEND
```
