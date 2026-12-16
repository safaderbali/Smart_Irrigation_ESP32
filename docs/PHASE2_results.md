# Phase 2 : résultats de l'évaluation et options

Projet : Smart Irrigation System Based on Artificial Intelligence (tomate, simulation)
Date : 2026-11-20
Statut : évaluation terminée (étapes 2.1 et 2.2). **Aucun modèle final n'a été entraîné ni
sauvegardé. La décision sur le modèle à intégrer au système est en attente.**
Unité de la cible : unités du compteur (u.c.), jamais des litres (unité non résolue,
voir PHASE1_documentation.md, section 4).

## 1. Ce que ce document établit, et ce qu'il n'établit pas

- Il établit, sur 17 jours d'un seul site et d'une seule saison, comment un Random Forest se
  compare à deux références simples en validation leave-one-day-out.
- Il n'établit pas que le Random Forest est meilleur, ni qu'il est moins bon : les données ne
  permettent pas de distinguer ces cas (section 5).
- Il ne dit pas quelles variables comptent : l'importance des variables n'a pas été analysée.
- Il ne démontre rien sur d'autres saisons, d'autres sites ou une irrigation réelle.

## 2. Protocole appliqué (fixé et validé avant de voir les résultats)

- Données : `dataset/processed/training_table_line1.csv`, 17 jours (du 2023-07-12 au
  2023-08-25), un exemple par jour. Empreinte SHA-256 (16 premiers caractères) :
  c7df9b8ccf1e5bee.
- Cible : `volume_counter_units`, volume apporté à la ligne 1 (100 % de la recommandation
  Irriframe) par journée d'irrigation.
- Validation : leave-one-day-out. Chaque tour entraîne sur 16 jours et teste sur le jour
  restant. Les métriques sont calculées une seule fois sur les prédictions hors entraînement.
- Modèles comparés :
  - référence « moyenne » : moyenne des jours d'entraînement ;
  - référence « linéaire » : régression linéaire sur la température maximale de l'air
    sur 24 h ;
  - Random Forest A : 4 variables (humidité et température du sol, température et humidité
    de l'air, moyennes sur l'heure précédente) ;
  - Random Forest B : variables de A plus la température maximale et l'humidité moyenne de
    l'air sur 24 h.
- Hyperparamètres du Random Forest fixés d'avance, non réglés : 500 arbres,
  `min_samples_leaf=2`, `random_state=42`, autres paramètres par défaut de scikit-learn.
- Deux analyses : 17 jours, et 16 jours (le 21 juillet retiré de l'entraînement et du test).
- Incertitude : bootstrap des jours (10 000 tirages, graine 12345), intervalle à 95 %.
- Robustesse : 4 graines supplémentaires (1, 2, 3, 4) pour le Random Forest, uniquement pour
  mesurer la stabilité, jamais pour choisir.
- Règle de lecture, fixée d'avance : un jeu de variables réussit si la MAE du Random Forest
  est inférieure à celle des deux références sur les deux analyses (17 et 16 jours).
  - Si A et B réussissent : retenir A, sauf si B réduit la MAE d'au moins 10 % sur les deux
    analyses.
  - Si un seul réussit : retenir celui-là.
  - Si aucun ne réussit : présenter les résultats et les options avant toute décision.
- Traçabilité : `ml_model/evaluate.py` (commit 52e35b1), `notebooks/06_results.py` (commit
  438eeb7), contrôles d'intégrité de `loo_predictions.csv` (commit 48fed56, 18 contrôles
  réussis sur les 396 lignes). Versions et hyperparamètres complets :
  `ml_model/results/run_params.json`.

## 3. Résultats (graine 42, unités du compteur)

| Analyse | Modèle | MAE | IC 95 % de la MAE | RMSE | R² |
|---|---|---|---|---|---|
| 17 jours | Moyenne | 595,4 | 372,5 à 911,1 | 832,4 | -0,129 |
| 17 jours | Linéaire | 542,0 | 307,8 à 863,2 | 801,8 | -0,047 |
| 17 jours | Random Forest A | 584,0 | 354,6 à 884,5 | 815,5 | -0,084 |
| 17 jours | Random Forest B | 580,3 | 347,4 à 895,0 | 821,3 | -0,099 |
| 16 jours | Moyenne | 424,6 | 288,4 à 563,4 | 510,0 | -0,138 |
| 16 jours | Linéaire | 414,3 | 294,7 à 534,4 | 482,0 | -0,016 |
| 16 jours | Random Forest A | 405,6 | 300,0 à 525,7 | 466,1 | 0,049 |
| 16 jours | Random Forest B | 399,0 | 300,3 à 501,7 | 449,5 | 0,116 |

Lecture du R² : la référence « moyenne » a un R² de -0,129 (17 jours) et -0,138 (16 jours),
et non 0. C'est une propriété de la validation leave-one-out (1 - (n/(n-1))²), qui ne dépend
pas des données. Les R² des autres modèles se comparent à ces valeurs, pas à 0.

### Différences appariées (jour par jour)

Différence relative de MAE, en % de la MAE du second modèle. Valeur négative : le premier
modèle fait moins d'erreur.

| Analyse | Comparaison | Différence | IC 95 % | Jours où le 1er est meilleur |
|---|---|---|---|---|
| 17 jours | RF A contre moyenne | -1,9 % | -27,4 à +34,1 | 10 sur 17 |
| 17 jours | RF A contre linéaire | +7,7 % | -17,4 à +51,5 | 9 sur 17 |
| 17 jours | RF B contre moyenne | -2,5 % | -28,9 à +35,0 | 12 sur 17 |
| 17 jours | RF B contre linéaire | +7,1 % | -13,9 à +40,7 | 10 sur 17 |
| 17 jours | RF B contre RF A | -0,6 % | -13,4 à +12,2 | 8 sur 17 |
| 16 jours | RF A contre moyenne | -4,5 % | -26,1 à +29,8 | 9 sur 16 |
| 16 jours | RF A contre linéaire | -2,1 % | -32,7 à +47,1 | 8 sur 16 |
| 16 jours | RF B contre moyenne | -6,0 % | -28,3 à +29,2 | 9 sur 16 |
| 16 jours | RF B contre linéaire | -3,7 % | -26,3 à +33,2 | 10 sur 16 |
| 16 jours | RF B contre RF A | -1,6 % | -15,8 à +17,0 | 10 sur 16 |

### Stabilité selon la graine (5 graines : 42, 1, 2, 3, 4)

| Analyse | Modèle | MAE minimale à maximale | Écart-type | Graines sous la moyenne | Graines sous la linéaire |
|---|---|---|---|---|---|
| 17 jours | RF A | 583,5 à 604,1 | 9,0 | 3 sur 5 | 0 sur 5 |
| 17 jours | RF B | 580,3 à 601,8 | 9,2 | 2 sur 5 | 0 sur 5 |
| 16 jours | RF A | 395,4 à 406,5 | 4,5 | 5 sur 5 | 5 sur 5 |
| 16 jours | RF B | 391,8 à 402,8 | 4,2 | 5 sur 5 | 5 sur 5 |

### Le 21 juillet (4 489 u.c.)

- Le Random Forest prédit environ 1 950 u.c. (1 958 pour A, 1 950 pour B), soit une erreur de
  2 531 et 2 539 u.c. La limite des arbres est connue : un Random Forest ne prédit jamais
  au-dessus de la plus grande cible vue à l'entraînement (2 585 u.c. parmi les 16 autres jours).
- Ce jour représente, dans l'analyse à 17 jours, 26,5 % de la somme des erreurs absolues de la
  moyenne, 28,4 % de la linéaire, 25,5 % du RF A et 25,7 % du RF B.
- Diagnostic (analyse à 17 jours) : MAE sur les 16 autres jours, le modèle ayant été entraîné
  avec le 21 juillet dans les autres tours : moyenne 464,9 ; linéaire 412,6 ; RF A 462,3 ;
  RF B 457,9.

## 4. Application de la règle de lecture

| Jeu | MAE RF < moyenne et < linéaire, 17 jours | idem, 16 jours | Verdict |
|---|---|---|---|
| A | Non : 584,0 est sous la moyenne (595,4) mais au-dessus de la linéaire (542,0) | Oui : 405,6 < 424,6 et < 414,3 | **ÉCHOUE** |
| B | Non : 580,3 est sous la moyenne (595,4) mais au-dessus de la linéaire (542,0) | Oui : 399,0 < 424,6 et < 414,3 | **ÉCHOUE** |

Aucun jeu ne réussit : c'est le troisième cas de la règle. **Aucune décision n'est prise
dans ce document.** Les résultats et les options sont présentés avant tout choix (section 7).

Complément : B réduit la MAE de A de 0,6 % (17 jours) et 1,6 % (16 jours), très loin des 10 %
exigés. La règle « A sauf si B gagne 10 % » n'a toutefois été validée que pour le cas où au
moins un jeu réussit : si le Random Forest est conservé, le choix entre A et B reste à valider.

## 5. Lecture des résultats

1. **Aucune différence entre le Random Forest et une référence n'est distinguable de zéro.**
   Les intervalles à 95 % des 8 comparaisons du Random Forest avec les références contiennent
   tous 0. Une différence de 2 à 8 % entre modèles est du même ordre que la variation due à la
   graine aléatoire (écart-type de 4 à 9 u.c. sur des MAE de 400 à 600).
2. **Le classement dépend d'un seul jour.** À 17 jours, la régression linéaire a la plus petite
   MAE (542,0). À 16 jours, les deux Random Forest passent sous les deux références, avec
   5 graines sur 5. Retirer le 21 juillet suffit à inverser le classement.
3. **Le 21 juillet n'est prédit par aucun modèle** (environ 26 % de l'erreur totale, pour
   chaque modèle, y compris la moyenne).
4. **Les R² du Random Forest sont négatifs à 17 jours** (-0,084 et -0,099), contre -0,129
   pour la moyenne, et à peine positifs à 16 jours (0,049 et 0,116), contre -0,138 pour la
   moyenne : le modèle explique peu de la variation des volumes.
5. **Le jeu B n'apporte rien par rapport au jeu A.**
6. **Fragilité :** à 17 jours, le RF A passe sous la moyenne pour 3 graines sur 5 et le RF B
   pour 2 sur 5, et aucun ne passe sous la linéaire pour aucune graine.

Ces résultats sont cohérents avec l'exploration de la Phase 1 (corrélations faibles, pas de
signal visible de l'humidité du sol sur 18 jours), sans la démontrer.

## 6. Limites de cette évaluation

1. 17 jours : toute métrique est très incertaine, comme le montrent les intervalles.
2. Une saison, un site, une variété : aucune généralisation démontrée.
3. La cible est la sortie d'un modèle (Irriframe), pas un besoin mesuré de la plante ; le
   Random Forest en approxime la valeur, il ne l'optimise pas.
4. **La variable de la référence linéaire (température maximale de l'air sur 24 h) a été
   choisie à partir des corrélations observées en exploration, sur ces mêmes jours.** La MAE de
   cette référence est donc légèrement optimiste. Cela joue contre le Random Forest et renforce
   le constat d'échec à 17 jours.
5. Comparaisons multiples : 8 comparaisons du Random Forest avec les références et 2 de B
   contre A. Les intervalles ne sont pas corrigés pour cela.
6. Les hyperparamètres du Random Forest n'ont pas été réglés (choix volontaire : régler sur
   17 jours évalués aurait faussé l'évaluation). Un autre réglage pourrait changer les
   résultats ; ce n'est pas testé ici.
7. Le modèle estime une quantité sachant qu'on irrigue : il ne décide pas quand irriguer.
8. Domaine de validité du Random Forest : cibles entre 1 036 et 4 489 u.c., variables dans
   les plages de PHASE1_documentation.md, limite 13.
9. Un Random Forest ne peut pas extrapoler hors de la plage des cibles d'entraînement.

## 7. Options (aucune n'est choisie)

Les options 1 à 3 ne sont pas exclusives de l'option 4.

**Option 1 : conserver le Random Forest comme modèle du projet.**
Respecte l'architecture imposée. Le rapport indiquerait que le modèle approxime la
recommandation Irriframe sans qu'il soit démontré meilleur que des références simples, avec
les références présentées à côté. Toute prédiction resterait entre 1 036 et 4 489 u.c. Si cette
option est retenue : choisir entre A et B (voir section 4) ; le capteur DS18B20 simulé n'est
nécessaire que pour ces jeux (température du sol).

**Option 2 : utiliser la régression linéaire sur la température maximale de l'air (24 h).**
Plus petite MAE à 17 jours (542,0). Mais son R² est de -0,047, son intervalle contient 0, et
sa variable a été choisie sur les mêmes jours (limite 4). Elle peut extrapoler hors de la plage
vue et demanderait des bornes de sécurité. Elle sort du modèle imposé : le changement doit
être justifié par écrit.

**Option 3 : utiliser une dose constante (moyenne ou médiane des volumes).**
La plus prudente (MAE de 595,4 à 17 jours pour la moyenne). Aucun capteur n'est nécessaire.
Le rôle de l'intelligence artificielle dans le projet serait réduit.

**Option 4 : élargir les données avant de décider.**
Un second jeu de données des mêmes auteurs couvre trois saisons (2023, 2024, 2025) avec
plusieurs régimes d'irrigation : « IoT Dataset from an Evolving Tomato Cultivation Testbed »,
doi:10.17632/h8sfcf9487.1 (https://data.mendeley.com/datasets/h8sfcf9487). **Il n'a pas été
examiné dans ce projet** : sa structure, ses unités et son compteur d'eau sont à étudier. Cela
rouvrirait la Phase 1 (cycle, cible, unité) et demanderait un nouveau protocole fixé avant de
voir les résultats. Il n'est pas garanti que davantage de données change le constat.

**Dans tous les cas :** modifier le Random Forest, les variables ou les hyperparamètres après
avoir vu ces résultats serait une analyse exploratoire, à présenter comme telle. Avec
17 jours, régler le modèle sur les jours évalués conduirait à un surapprentissage de
l'évaluation.

## 8. Journal des décisions

| N° | Décision |
|---|---|
| D10 | Température du sol : un capteur DS18B20 est ajouté dans Wokwi pour conserver les jeux A et B. La mesure sera présentée comme simulée. À vérifier en Phase 3 : disponibilité du composant. |
| D11 | Règle de choix du jeu final : si A et B réussissent, retenir A sauf si B réduit la MAE d'au moins 10 % sur les deux analyses ; si un seul réussit, le retenir ; si aucun ne réussit, présenter résultats et options avant toute décision. |
| D12 | Analyses de robustesse (bootstrap de la différence de MAE, 5 graines) : uniquement pour mesurer la stabilité, jamais pour choisir un modèle. |
| D13 | `irrigation_events.csv` conservé, renommé `irrigation_events_PRELIMINARY_do_not_use.csv` ; le script 02 l'écrit sous ce nom. |
| D14 | Protocole d'évaluation validé avant les résultats : Random Forest (500 arbres, `min_samples_leaf=2`, `random_state=42`), références moyenne et linéaire, règle sur 17 et 16 jours, jeux A et B tous deux rapportés. |

## 9. Points ouverts

- [x] Décision sur le modèle (options 1 à 4).
- [x] Si le Random Forest est conservé : choix entre le jeu A et le jeu B.
- [ ] Confirmation de l'unité du compteur par les auteurs (inchangé).
- [ ] Analyse de sensibilité sur les lignes 2 et 3 : à définir après la décision, avec
      validation préalable.
- [x] Vérifier en Phase 3 que le DS18B20 existe dans Wokwi, si le jeu A ou B est conservé. Confirmé le 2026-11-21 : pièce wokwi-ds18b20 disponible.



## 10. Décision du 2026-11-21

| N° | Décision |
|---|---|
| D15 | Option 1 retenue : Random Forest avec le jeu de variables A (humidité et température du sol, température et humidité de l'air, moyennes sur l'heure précédente). Raisons : respect de l'architecture imposée ; le jeu B n'améliore A que de 0,6 % (17 jours) et 1,6 % (16 jours), très loin des 10 % de la règle D11 ; B exigerait 24 h d'historique de l'air, difficile à fournir en simulation. Ce choix ne repose PAS sur une supériorité démontrée du Random Forest (sections 4 et 5). |

Points de conception à valider plus tard, conséquences de D15 : sensibilité possiblement faible de la quantité prédite à l'humidité du sol ; règle de déclenchement de l'irrigation distincte du modèle (Phase 5) ; durées d'arrosage de plusieurs heures, donc facteur d'accélération du temps explicite en simulation ; calibrage du potentiomètre sur le domaine d'entraînement du sol, environ 14 à 30 %.

Les points ouverts « Décision sur le modèle » et « choix entre le jeu A et le jeu B » (section 9) sont résolus par D15. Leurs cases seront cochées lors de la consolidation de l'étape 2.6.