# Smart Irrigation System Based on Artificial Intelligence

Mini-projet IoT (Master TIC) : système d'irrigation intelligent pour une culture de tomates,
réalisé **entièrement en simulation** (ESP32 sous Wokwi, ThingSpeak, Flask, dashboard web).

## État d'avancement

| Phase | Contenu | État |
|---|---|---|
| 0 | Environnement | Terminée |
| 1 | Dataset et cible | Terminée (validée le 2026-11-20) |
| 2 | Modèle Random Forest | En cours : évaluation terminée (2.1 à 2.3), choix du modèle à décider |
| 3 à 8 | Wokwi, ThingSpeak, Flask, dashboard, intégration, tests | Non commencées |

## Mise en place

```
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
```

## Données

Les données brutes ne sont pas dans Git. Télécharger le dataset
https://data.mendeley.com/datasets/35wh56287y/2 (doi:10.17632/35wh56287y.2) et extraire son
contenu dans `dataset/raw/tomato/`. Puis, depuis la racine du projet :

```
python -m ml_model.build_training_table
```

## Limites à connaître

- **L'unité du compteur d'eau n'est pas vérifiée** (m3 annoncés, valeurs incompatibles) : les
  volumes sont exprimés en unités du compteur. Voir `docs/PHASE1_documentation.md`, section 4.
- Seulement 17 exemples d'entraînement : toute métrique est très incertaine.
- En validation leave-one-day-out, le Random Forest n'est pas démontré meilleur que des références simples (voir `docs/PHASE2_results.md`).
- La cible est la recommandation d'un service (Irriframe), pas un besoin mesuré de la plante.
- Résultats obtenus en simulation : ils ne constituent pas une validation sur du matériel réel.

## Références

- Belli et al., Mendeley Data V2, doi:10.17632/35wh56287y.2
- Belli et al., Data in Brief 60 (2025) 111521, doi:10.1016/j.dib.2025.111521


## Phase 2 : modèle de prédiction (terminée)

Random Forest (jeu A : humidité et température du sol, température et humidité de l'air, moyennes sur l'heure précédente), entraîné sur 17 jours d'irrigation. Le modèle n'est **pas démontré meilleur** que les références simples ; la quantité prédite (en unités du compteur, jamais en litres) sert de **démonstration du pipeline** simulé, sans interprétation agronomique.

- Modèle et fiche : `ml_model/artifacts/`
- Prédiction avec contrôle du domaine : `python -m ml_model.predict --soil-hum 20 --soil-temp 24 --air-temp 30 --air-rh 50`
- Tests : `python -m pytest tests -v`
- Documentation complète : `docs/PHASE2_documentation.md` ; résultats et décisions : `docs/PHASE2_results.md`


## Phase 3 : circuit ESP32 simulé (Wokwi)

ESP32 virtuel avec DHT22, DS18B20 (température du sol), potentiomètre (humidité du sol), LDR, écran LCD 20x4, relais et LED (pompe). La pompe se commande par `on <secondes>` / `off` / `status` dans le moniteur série. Aucun réseau pour l'instant (Phase 4). Résultats de simulation uniquement.

- Projet Wokwi : `esp32_wokwi/` (`sketch.ino`, `diagram.json`, `libraries.txt`)
- Documentation : `docs/PHASE3_documentation.md`