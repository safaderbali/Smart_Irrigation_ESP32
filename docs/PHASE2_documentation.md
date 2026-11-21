# Phase 2 : modèle de prédiction, documentation

Projet : système d'irrigation intelligent basé sur l'intelligence artificielle (tomate), **entièrement simulé**.
Dernière mise à jour : 2026-11-21.

## 1. Statut et portée

- Cette phase produit un modèle Random Forest qui estime, à partir de quatre mesures, un volume d'eau par journée d'irrigation.
- **La quantité prédite est une démonstration du pipeline** (capteurs simulés, ThingSpeak, Flask, tableau de bord). Elle ne reçoit **aucune interprétation agronomique**.
- Les résultats sont des résultats de **simulation** : aucune validation sur matériel réel ni sur culture réelle.
- La cible est la recommandation Irriframe appliquée à la ligne 1 (100 %), pas un besoin mesuré de la plante. Il n'y a pas de données de rendement.
- L'unité de la cible est celle du compteur (**u.c.**), non résolue : jamais présentée comme des litres.

## 2. Déroulement de la phase

| Étape | Contenu | Fichiers | Commit |
|---|---|---|---|
| 2.1 | Validation leave-one-day-out | `ml_model/evaluate.py` | a93d7b7 |
| 2.2 | Métriques, intervalles, 18 contrôles d'intégrité | `notebooks/06_results.py` | 8ff718b, a166d02 |
| 2.3 | Rapport de résultats et décisions D10 à D14 | `docs/PHASE2_results.md` | |
| 2.4a | Entraînement final, sauvegarde, fiche du modèle, décision D15 | `ml_model/train_final.py`, `ml_model/artifacts/` | fec6c90 |
| 2.4b | Prédiction avec contrôle du domaine, tests | `ml_model/predict.py`, `tests/test_predict.py` | 2d171d8 |
| 2.4c | Diagnostic de sensibilité | `ml_model/sensitivity.py`, `ml_model/diagnostics/`, `docs/07_sensibilite.png` | f39a8a5 |
| 2.4d | Cette documentation | `docs/PHASE2_documentation.md` | |

## 3. Données et protocole d'évaluation (rappel)

- Tableau d'entraînement : `dataset/processed/training_table_line1.csv`, 17 jours d'irrigation (2023-07-12 à 2023-08-25), empreinte SHA-256 commençant par `c7df9b8ccf1e5bee`.
- Variables du jeu A (moyennes sur l'heure précédente) : `soil_hum_pre1h`, `soil_temp_pre1h`, `air_temp_pre1h`, `air_rh_pre1h`.
- Modèle : Random Forest, 500 arbres, `min_samples_leaf=2`, `random_state=42`, fixés d'avance et non réglés.
- Évaluation : leave-one-day-out (un jour testé n'est jamais vu à l'entraînement), analyses à 17 jours et à 16 jours (sans le 21/07, jour à fort effet de levier).
- Références : prédiction moyenne et régression linéaire sur `air_temp_max_24h`.
- Règle de lecture : la MAE du Random Forest doit être inférieure aux deux références sur les deux analyses.

## 4. Résultat de l'évaluation

- **La règle de lecture n'est pas satisfaite** (jeux A et B). Exemple à 17 jours : MAE du Random Forest A = 584,0 u.c. contre 542,0 u.c. pour la régression linéaire.
- Le Random Forest n'est donc **pas démontré meilleur** que les références simples. Les détails (références, 16 jours, intervalles, stabilité des graines) sont dans `ml_model/results/metrics.csv` et `docs/PHASE2_results.md`, sections 4 et 5.
- Décision D15 : Random Forest avec le jeu A. Ce choix repose sur l'architecture imposée, sur le fait que le jeu B n'améliore A que de 0,6 % (17 jours) et 1,6 % (16 jours), très en dessous des 10 % de la règle D11, et sur le fait que B exigerait 24 h d'historique. **Il ne repose pas sur une supériorité démontrée.**

## 5. Modèle final

- `python -m ml_model.train_final` refait d'abord les 17 tours de validation et les compare à `loo_predictions.csv` : écart maximal obtenu **0,00e+00 u.c.** (tolérance 1e-6). Le pipeline final est donc identique à celui évalué.
- Entraînement sur les 17 jours (21/07 inclus), vérification du déterminisme, sauvegarde `ml_model/artifacts/rf_model_A.joblib` (environ 70 Ko), rechargement et comparaison des prédictions.
- Fiche `ml_model/artifacts/model_card.json` : paramètres, ordre des variables, domaine de validité, empreintes SHA-256, versions, usage prévu, 9 limites. Les métriques y sont lues dans `metrics.csv`, pas saisies à la main.
- L'erreur sur les jours d'entraînement (312 u.c.) n'est **pas** une mesure de performance. La performance est celle du leave-one-day-out.
- Environnement : Python 3.12.10, scikit-learn 1.9.1. Un fichier joblib dépend de la version de scikit-learn : Flask devra utiliser le même environnement.

Domaine de validité (min à max sur les 17 jours) :

| Variable | Domaine |
|---|---|
| `soil_hum_pre1h` (%RH) | 13,89 à 29,84 |
| `soil_temp_pre1h` (°C) | 19,70 à 27,32 |
| `air_temp_pre1h` (°C) | 24,50 à 37,48 |
| `air_rh_pre1h` (%RH) | 36,08 à 66,08 |
| Cible (u.c.) | 1036 à 4489 |

## 6. Prédiction et contrôle du domaine

`ml_model/predict.py` (classe `Predictor`, ou ligne de commande) :

- vérifie à l'ouverture que l'empreinte du modèle correspond à la fiche ;
- refuse les variables manquantes ou en trop, les valeurs non numériques ou non finies ;
- **signale** les entrées hors du domaine d'entraînement (`in_domain=False`, variables concernées) sans jamais les corriger ; en mode `strict=True`, il les refuse ;
- renvoie la quantité en u.c.

Point important : une entrée hors domaine donne quand même un volume plausible, car un Random Forest ne sort pas de la plage des cibles vues (1036 à 4489 u.c.). Le signalement est donc indispensable. Exemple vérifié : humidité du sol 5 et température de l'air 45 donnent un volume affiché, accompagné d'une alerte sur les deux variables.

Tests : `python -m pytest tests -v`, 20 tests réussis (ordre des variables, bornes, hors domaine, mode strict, valeurs invalides, cohérence de la fiche avec le tableau, refus d'un modèle modifié).

## 7. Diagnostic de sensibilité

Méthode : pour chaque variable, 25 valeurs sur son domaine ; les trois autres prennent tour à tour les valeurs des 17 jours ; courbe moyenne et amplitude (max moins min). Robustesse avec 4 autres graines. Échelle de lecture : MAE du Random Forest A à 17 jours (584 u.c.). **C'est un diagnostic du comportement du modèle, pas un effet agronomique ni causal.**

| Variable | Amplitude (u.c.) | Rapport à la MAE | Graines 1 à 4 |
|---|---|---|---|
| `soil_temp_pre1h` | 1024 | 1,75 | 1015 à 1065 |
| `air_rh_pre1h` | 230 | 0,39 | 220 à 265 |
| `soil_hum_pre1h` | 108 | 0,19 | 66 à 80 |
| `air_temp_pre1h` | 47 | 0,08 | 46 à 54 |

Lecture validée :

- La prédiction dépend surtout de la température du sol. L'humidité du sol et la température de l'air ont un effet quasi nul (cohérent avec le rho de Spearman d'environ -0,1 de la Phase 1 pour l'humidité du sol). Pour l'humidité du sol, l'amplitude du modèle principal (108) dépasse celle des autres graines : elle se lit comme « de l'ordre de 100 u.c., indiscernable du bruit de la forêt ».
- **Cette dépendance repose sur très peu de jours.** Moyennes des volumes réels par tranche de température du sol : moins de 22,5 °C, 4 jours, 1373 u.c. ; de 22,5 à 25,5 °C, 10 jours, 1924 u.c. ; 25,5 °C et plus, 3 jours, 2883 u.c., ou 2080 u.c. sans le 21/07 (2 jours).
- La seconde marche de la courbe (vers 25,5 °C) est portée par le 21/07. Le jour le plus chaud (12/07, 27,3 °C) a un volume de 1706 u.c., et les jours à 24,7 et 25,0 °C sont bas (1496 et 1661 u.c.) : la relation n'est pas monotone. Spearman entre température du sol et volume : 0,50 à 17 jours, 0,43 sans le 21/07.
- La température du sol ne suit pas une tendance saisonnière simple (27,3 °C le 12/07, 19,7 °C le 8/08, 23,4 °C le 25/08). L'hypothèse d'un substitut du temps n'est pas soutenue par ces données, et rien ne permet d'affirmer que la température du sol détermine la quantité.
- Les marches de la courbe sont probablement un artefact d'un petit échantillon. Les variables étant corrélées, faire varier l'une en gardant les autres crée des combinaisons peut-être jamais observées.

## 8. Limites (consolidées)

1. 17 jours, une saison (2023), un site, une variété.
2. Cible = recommandation Irriframe, non un optimum mesuré ; pas de rendement.
3. Règle de lecture non satisfaite : modèle non démontré meilleur que les références simples.
4. Le 21/07 (4489 u.c.) pèse fortement ; les conclusions changent selon qu'on le retire ou non.
5. Une prédiction reste dans [1036 ; 4489] u.c., même hors domaine.
6. Les entrées sont des moyennes sur l'heure précédente, pas des lectures instantanées.
7. Le modèle estime une quantité, il ne décide pas quand irriguer.
8. Unité du compteur non résolue (u.c., jamais des litres).
9. Simulation uniquement, aucune validation expérimentale.

## 9. Conséquences pour les phases suivantes

- **Phase 3 (Wokwi)** : faire varier le potentiomètre (humidité du sol) ne changera presque pas la quantité prédite. Calibrer le potentiomètre sur environ 14 à 30 %. La disponibilité du DS18B20 simulé reste à confirmer ; en cas d'indisponibilité, utiliser un capteur de substitution et le documenter.
- **Phase 5 (Flask)** : définir une règle de déclenchement distincte du modèle (l'humidité du sol peut servir à décider quand irriguer, pas à moduler la quantité) ; choisir le comportement en cas d'entrée hors domaine (proposition : alerte sur le tableau de bord) ; recalculer le débit de pompe en u.c./min sur les 17 épisodes ; fixer un facteur d'accélération du temps explicite, car les durées d'arrosage sont de plusieurs heures.
- **Phase 6 (tableau de bord)** : afficher l'unité u.c., l'alerte hors domaine et la mention « démonstration du pipeline ». Ne pas laisser croire à une précision que le modèle n'a pas : la quantité évolue par paliers.

## 10. Reproduction

Depuis la racine du projet, environnement virtuel actif :

```
python -m ml_model.build_training_table
python -m ml_model.evaluate                # environ 2 min
$env:MPLBACKEND="Agg"; python notebooks\06_results.py
python -m ml_model.train_final
python -m pytest tests -v
python -m ml_model.sensitivity
```

## 11. Points ouverts

- [ ] Confirmation de l'unité du compteur (échange éventuel avec les auteurs du jeu de données).
- [ ] Vérification de la licence du jeu de données sur Mendeley.
- [ ] Analyse de sensibilité sur les lignes 2 et 3 (à définir et à valider avant exécution).
- [x] Disponibilité du DS18B20 dans Wokwi (Phase 3). Confirmé le 2026-11-21 : pièce wokwi-ds18b20 disponible.
- [ ] Règle de déclenchement, débit de pompe en u.c./min, facteur d'accélération du temps (Phases 3 à 5).
- [ ] Option 4 (second jeu de données), non examinée.

## 12. Fichiers de la phase

| Fichier | Rôle |
|---|---|
| `ml_model/evaluate.py` | Validation leave-one-day-out |
| `ml_model/results/` | Prédictions hors entraînement, métriques, paramètres (non modifiés après 2.2) |
| `ml_model/train_final.py` | Entraînement final et fiche |
| `ml_model/artifacts/` | Modèle `.joblib` et `model_card.json` |
| `ml_model/predict.py` | Prédiction avec contrôle du domaine |
| `tests/test_predict.py` | 20 tests pytest |
| `ml_model/sensitivity.py`, `ml_model/diagnostics/` | Diagnostic de sensibilité |
| `docs/06a` à `06c`, `docs/07_sensibilite.png` | Figures |
| `docs/PHASE2_results.md` | Rapport de résultats et décisions D10 à D15 |