# Smart Irrigation System Based on Artificial Intelligence

Mini-projet IoT (Master TIC) : système d'irrigation intelligent pour une culture de tomates,
réalisé **entièrement en simulation** : ESP32 sous Wokwi, ThingSpeak réel, serveur Flask, modèle
Random Forest et tableau de bord web. Aucun matériel réel n'a été utilisé : les résultats ne
constituent **pas une validation expérimentale**.

## Principe

```
ESP32 (Wokwi) --MQTT--> ThingSpeak, canal A --HTTP (lecture)--> Flask --> Random Forest --> durée de pompe
     ^                                                                                         |
     +--MQTT-- ThingSpeak, canal B <--HTTP (écriture, champ 1)---------- commande « <id>:on <s> » <-+
```

- **ESP32 simulé** : DHT22 (température et humidité de l'air), DS18B20 (température du sol),
  potentiomètre (humidité du sol), LDR (lumière), écran LCD 20x4, relais et LED (pompe). Il publie
  ses mesures sur le canal A toutes les 20 s simulées et écoute les commandes du canal B.
- **Décision (Flask)** : fenêtre formée des 15 entrées exploitables les plus récentes du canal A
  (identifiant et horodatage lisibles). Elle est refusée si la dernière entrée a plus de 120 s, si
  l'écart entre la plus ancienne et la plus récente dépasse 600 s, ou si l'une des 4 variables a
  moins de 10 valeurs valides sur les 15. Les moyennes ne portent que sur les valeurs valides.
  Mode automatique : seuil d'humidité du sol de 20 % sur la moyenne de la fenêtre. Puis prédiction
  d'une quantité en **unités du compteur (u.c., jamais des litres)** par le Random Forest.
- **Durée de pompe** : de 60 à 300 s, par interpolation linéaire sur la plage d'entraînement
  (1036 à 4489 u.c.). Une sortie hors de cette plage est refusée.
- **Garde-fous** : fenêtre de 15 entrées exploitables, dernière entrée âgée de 120 s au plus,
  étalement de 600 s au plus, au moins 10 valeurs valides par variable, 600 s au minimum entre deux
  commandes, accusé de l'ESP32 (champs 7 et 8 du canal A), et envoi réel soumis à des conditions
  explicites (voir « Lancer le tableau de bord »).

## Structure du dépôt

| Dossier ou fichier | Contenu |
|---|---|
| `dataset/processed/` | Tables dérivées du jeu de données (voir « Données et licences ») |
| `ml_model/` | Construction des tables, entraînement, évaluation, prédiction avec contrôle du domaine |
| `ml_model/artifacts/` | Modèle `rf_model_A.joblib` et sa fiche `model_card.json` |
| `esp32_wokwi/` | Croquis `sketch.ino`, `diagram.json`, `libraries.txt`, `secrets.h.example` |
| `flask_app/` | Service Flask : lecture du canal A, décision, envoi de commande, boucle automatique |
| `flask_app/web/` | Tableau de bord (HTML, CSS, JavaScript) |
| `tools/` | Outils d'essai à blanc en lecture seule (phase 5) |
| `tests/` | Tests automatiques (pytest) |
| `notebooks/` | Notebooks d'analyse |
| `docs/` | Documentation par phase, fiche de démonstration, figures |

## Installation (Windows PowerShell)

Python 3.12.10 a été utilisé. Les versions de `requirements.txt` sont celles installées sur la
machine de l'auteure ; aucune autre version de Python n'a été essayée.

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
```

Si PowerShell refuse d'exécuter `Activate.ps1`, autoriser les scripts pour la session en cours
seulement, puis relancer l'activation :

```powershell
Set-ExecutionPolicy -Scope Process -ExecutionPolicy RemoteSigned
```

Pour refaire les analyses (notebooks, sensibilité) et lancer les tests :

```powershell
python -m pip install -r requirements-analysis.txt
```

Le modèle est un fichier joblib : il dépend de la version de scikit-learn (1.9.1, enregistrée dans
`ml_model/artifacts/model_card.json`). Ne pas la changer sans vérifier que le modèle se charge.

## Tests

```powershell
python -m pytest tests -v
```

526 tests réussis sur la machine de l'auteure (4 décembre 2026). Les tests d'envoi utilisent un
faux serveur local : ils n'écrivent jamais sur ThingSpeak.

## Lancer le tableau de bord

Les variables d'environnement se définissent dans la session PowerShell (le fichier `.env.example`
ne liste que leurs noms et n'est pas lu automatiquement). **Ne jamais mettre une clé dans un
fichier suivi par Git, ni la coller dans un message.**

Lecture seule (essai à blanc : rien n'est écrit sur ThingSpeak) :

```powershell
$s = Read-Host "Cle de lecture du canal A" -AsSecureString
$env:TS_READ_KEY_A = [System.Net.NetworkCredential]::new("", $s).Password
python -m flask_app.app
```

Puis ouvrir http://127.0.0.1:5000/ (accès local uniquement).

Pour autoriser l'envoi réel de commandes, ajouter **avant** le démarrage :

```powershell
$w = Read-Host "Cle d'ecriture du canal B" -AsSecureString
$env:TS_WRITE_KEY_B = [System.Net.NetworkCredential]::new("", $w).Password
$env:IRRIGATION_ALLOW_REAL_SEND = "1"
```

Pour activer la boucle automatique, ajouter aussi avant le démarrage :

```powershell
$env:IRRIGATION_AUTO = "1"
```

**Conditions d'un envoi réel**

- **Mode manuel** (bouton du tableau de bord) : `IRRIGATION_ALLOW_REAL_SEND=1` au démarrage de
  Flask, clé `TS_WRITE_KEY_B`, et confirmation explicite dans la boîte de dialogue.
- **Mode automatique** : `IRRIGATION_AUTO=1` **et** `IRRIGATION_ALLOW_REAL_SEND=1` au démarrage, et
  clé `TS_WRITE_KEY_B`. **Aucune confirmation par clic** : la boucle évalue une fois par minute sur
  les mesures réelles du canal A et envoie seule si la décision est positive. Les garde-fous
  restent actifs (fenêtre, seuil de 20 %, 600 s entre commandes).
- Sans `IRRIGATION_ALLOW_REAL_SEND=1`, tout reste à blanc, dans les deux modes.
- **Mode démonstration** : avec `IRRIGATION_DEMO_MODE=1`, un envoi réel manuel reste
  techniquement possible à partir de la fenêtre fixe de démonstration, dont les valeurs ne sont
  pas des mesures. À n'utiliser que sciemment. La boucle automatique n'utilise jamais cette source.

| Variable | Rôle |
|---|---|
| `TS_READ_KEY_A` | Clé de lecture du canal A (secrète) |
| `TS_WRITE_KEY_B` | Clé d'écriture du canal B (secrète) |
| `IRRIGATION_ALLOW_REAL_SEND` | `1` : autorise l'envoi réel |
| `IRRIGATION_AUTO` | `1` : active la boucle automatique (un cycle par minute) ; avec l'envoi réel autorisé, elle envoie **sans confirmation** |
| `IRRIGATION_DEMO_MODE` | `1` : autorise la fenêtre fixe de démonstration (étiquetée DÉMO FIXE, **pas des mesures**) |
| `IRRIGATION_PORT` | Port local, 5000 par défaut |

Arrêt : `Ctrl+C` dans la fenêtre de Flask. **Retirer les variables d'environnement ne désactive pas
un Flask déjà démarré.** Ensuite :

```powershell
Remove-Item Env:TS_READ_KEY_A, Env:TS_WRITE_KEY_B, Env:IRRIGATION_ALLOW_REAL_SEND, Env:IRRIGATION_AUTO, Env:IRRIGATION_DEMO_MODE -ErrorAction SilentlyContinue
```

La procédure de démonstration pas à pas est dans `docs/FICHE_DEMO.md`.

## Simulation ESP32 (Wokwi)

Les fichiers de `esp32_wokwi/` se copient dans un projet Wokwi. Les identifiants Wi-Fi, MQTT et
ThingSpeak se placent dans `secrets.h`, créé à partir de `secrets.h.example`. Le fichier
`secrets.h` est ignoré par Git : ne jamais le versionner. Voir `docs/PHASE3_documentation.md` et
`docs/PHASE4_documentation.md`.

Commandes série du croquis : `on <secondes>`, `off`, `status`.

## Données et modèle

Les données brutes ne sont pas dans Git. Télécharger le jeu de données
(https://doi.org/10.17632/35wh56287y.2), extraire son contenu dans `dataset/raw/tomato/`, puis,
depuis la racine du projet :

```powershell
python -m ml_model.build_training_table
```

Modèle : Random Forest (jeu A : humidité et température du sol, température et humidité de l'air,
moyennes sur l'heure précédente), entraîné sur 17 jours d'irrigation. Prédiction avec contrôle du
domaine d'entraînement :

```powershell
python -m ml_model.predict --soil-hum 20 --soil-temp 24 --air-temp 30 --air-rh 50
```

Documentation du modèle : `docs/PHASE2_documentation.md` ; résultats et décisions :
`docs/PHASE2_results.md`.

Le fichier `dataset/processed/irrigation_events_PRELIMINARY_do_not_use.csv` est une table
préliminaire conservée pour la traçabilité : **ne pas l'utiliser**. Les tables à utiliser sont
les autres fichiers de `dataset/processed/`.

## Limites à connaître

- Tout est simulé (capteurs Wokwi, pompe simulée) : pas de validation expérimentale.
- **L'unité du compteur d'eau n'est pas vérifiée** (m3 annoncés, valeurs incompatibles) : les
  volumes sont en unités du compteur. Voir `docs/PHASE1_documentation.md`, section 4.
- Seulement 17 exemples d'entraînement : toute métrique est très incertaine.
- En validation leave-one-day-out, le Random Forest n'est pas démontré meilleur que des références
  simples (voir `docs/PHASE2_results.md`).
- La cible est la recommandation d'un service (Irriframe), pas un besoin mesuré de la plante.
- Un accusé de code 1 (champs 7 et 8 du canal A) confirme que l'ESP32 a reçu la commande et l'a
  prise en compte. Il ne garantit pas que la pompe a fonctionné pendant toute la durée demandée.
  Les codes 2 et 3 signalent une commande refusée ou inconnue de l'ESP32 : la pompe n'a alors pas
  démarré.
- Non vérifié : latence de bout en bout (écriture HTTP jusqu'à la réception MQTT), boucle
  automatique sur plusieurs cycles de suite, comportement après plusieurs redémarrages de l'ESP32.
  Détails dans `docs/PHASE5_documentation.md`.
- Pistes d'amélioration : utiliser MQTT seul, mesurer la latence, alimenter les champs 2 à 4 du
  canal B.

## Documentation

`docs/` contient un document par phase (`PHASE1_documentation.md` à `PHASE5_documentation.md`),
`PHASE2_results.md` (résultats et décisions du modèle), `FICHE_DEMO.md` (démonstration) et les
figures.

## Données et licences

- **Code** : licence MIT (fichier `LICENSE`), Copyright (c) 2026 Safa DERBALI. Elle couvre le code
  et les documents écrits par l'auteure, pas les données.
- **Jeu de données** : Belli, L., Davoli, L., Oddi, G., Preite, L., Galaverni, M., Ganino, T., &
  Ferrari, G. (2024). *IoT-based Dataset of a Tomato Cultivation Under Different Irrigation
  Regimes* (Version 2). Mendeley Data. https://doi.org/10.17632/35wh56287y.2 , licence
  [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/).
- **Tables dérivées** (`dataset/processed/`) : construites à partir de ce jeu de données par les
  scripts de `ml_model/` (épisodes d'irrigation, moyennes sur l'heure précédente). Elles restent
  soumises à la licence CC BY 4.0 : attribution aux auteurs ci-dessus, modifications signalées.
- **Modèle entraîné** (`ml_model/artifacts/rf_model_A.joblib`) : entraîné sur ces tables, dont la
  source est citée ci-dessus. Ce dépôt ne tranche pas son statut juridique au regard de CC BY 4.0,
  et la licence du jeu de données n'est pas présentée comme s'y appliquant automatiquement. En cas
  de réutilisation hors de ce projet, vérifier les conditions de la licence.
- **Article associé** : Belli, L., et al. (2025). Data in Brief, 60, 111521.
  https://doi.org/10.1016/j.dib.2025.111521
