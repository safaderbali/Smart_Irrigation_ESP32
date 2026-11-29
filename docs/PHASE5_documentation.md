# Phase 5 : liaison Flask, modèle et commande (documentation)

Projet : système d'irrigation intelligent basé sur l'intelligence artificielle (tomates), **entièrement simulé**.
Dernière mise à jour : 2026-11-29.

## Statut
- **Fait** : décisions D44 à D60 (cette section) ; valeurs initiales des capteurs configurées dans `esp32_wokwi/diagram.json` (commit `b67235b`) ; 5.1.2, calcul hors ligne de la fenêtre de mesures avec ses tests (commit `728f515`) ; 5.1.3, client de lecture ThingSpeak et script de diagnostic, testés hors ligne (commit `c27203d`), puis essai réel de lecture du canal A réussi sur le profil A (voir « Observé »). **L'étape 5.1 est terminée.**
- **En cours** : 5.2 (décision, conversion, prédiction) : décisions D55 à D60 fixées, code pas encore écrit.
- **Pas encore fait** : 5.3 (envoi des commandes), 5.4 (points d'accès Flask, `.env.example`), tableau de bord (Phase 6).

## Rappels (à ne pas perdre de vue)
- Tout est simulé : aucune validation expérimentale. Les secondes de pompe sont une convention de simulation, **pas des litres**.
- Le modèle (Random Forest, jeu A, 17 jours) n'est **pas démontré meilleur** que les références simples : MAE de 584 contre 595,4 (moyenne) et 542,0 (régression linéaire) sur 17 jours ; R² de −0,084 ; règle de lecture non satisfaite (`ml_model/artifacts/model_card.json`, `docs/PHASE2_results.md`).
- Le modèle estime une quantité *sachant qu'on irrigue* ; il ne décide pas quand irriguer.
- Sortie du modèle : unités du compteur (u.c.), de 1036 à 4489 à l'entraînement, unité **non résolue**.
- Entrées du modèle : 4 moyennes sur l'heure précédente, dans l'ordre `soil_hum_pre1h`, `soil_temp_pre1h`, `air_temp_pre1h`, `air_rh_pre1h`.

## Décisions

| N° | Décision |
|---|---|
| D44 | Fenêtre accélérée : la moyenne des 15 dernières publications (environ 5 min réelles) est traitée comme « 1 heure simulée ». Convention de simulation, pas une validation. |
| D45 | Toute moyenne hors du domaine d'entraînement **bloque** la prédiction et l'envoi d'une commande (`predict(..., strict=True)`). Aucune correction artificielle des entrées. L'événement est journalisé. Vaut aussi pour le bouton manuel. |
| D46 | Déclenchement : seuil d'humidité du sol de 20 % (automatique) **et** bouton manuel. Le seuil est une règle de simulation, pas une valeur agronomique, et n'est pas validé par le modèle (aucun signal de l'humidité du sol à l'exploration). Comparaison fixée par D55 (moyenne de la fenêtre). |
| D47 | Conversion linéaire bornée : `secondes = round(60 + 240 × (u.c. − 1036) / 3453)`, donc 60 s pour 1036 u.c. et 300 s pour 4489 u.c. Convention de simulation. |
| D48 | Paramètres : fenêtre de 15 publications ; au moins 10 valeurs valides par variable ; seuil d'humidité du sol de 20 % ; délai minimum de 10 min réelles entre deux irrigations, automatiques ou manuelles, compté depuis l'envoi de la commande (D58) ; pompe de 60 à 300 s. |
| D49 | Fraîcheur : la dernière entrée de la fenêtre doit avoir moins de 120 s, sinon refus. |
| D50 | Profil de capteurs. **Configuré dans `diagram.json`** (valeurs initiales) : DHT22 à 33 °C et 47 %, DS18B20 à 23,5 °C. **Non configurable dans le fichier** : le potentiomètre (humidité du sol), réglé à la main ; **cible** de 18 % pour l'essai A. Les valeurs réellement observées sont dans la section « Observé » ; elles ne sont pas déduites des valeurs configurées. Le modèle et ses limites ne sont pas modifiés. |
| D51 | Écart maximal de 600 s entre la plus ancienne et la plus récente entrée de la fenêtre, sinon refus (évite de mélanger d'anciennes et de nouvelles mesures après un arrêt de la simulation). |
| D52 | Tolérance d'horloge : une dernière entrée datée jusqu'à 10 s dans le futur (décalage entre l'horloge de Flask et celle de ThingSpeak) est acceptée ; au-delà, la fenêtre est refusée. |
| D53 | Fenêtre complète exigée : 15 entrées exploitables (doublons et entrées illisibles exclus), conformément à D44. Les valeurs individuelles manquantes restent permises tant qu'il y a au moins 10 valeurs valides par variable (D48). Conséquence : aucune décision pendant environ 5 min après un démarrage ou une interruption. Le client de lecture demande plus de 15 entrées (20, voir D54) pour que les entrées écartées ne réduisent pas la fenêtre ; le calcul retient les 15 plus récentes entrées exploitables. |
| D54 | Lecture du canal A en HTTP (lecture seule) : 20 entrées demandées ; `results` doit être un entier de 1 à 8000 (limite ThingSpeak) et le délai un nombre fini strictement positif, vérifiés avant toute lecture de la clé et toute requête. Délai d'attente de 10 s (`HTTP_SOCKET_TIMEOUT_S`) qui s'applique à la connexion et à l'attente de données du serveur et **n'est pas une limite de durée totale** : une réponse très lente peut durer plus longtemps ; le cas de la résolution DNS n'a pas été vérifié. Clé dans la variable d'environnement `TS_READ_KEY_A`, jamais affichée ni écrite ; les erreurs de `requests` sont interceptées car elles contiennent l'URL, donc la clé. |
| D55 | Seuil d'arrosage automatique (précise D46). Le seuil de 20 % porte sur la **moyenne `soil_hum_pre1h` de la fenêtre** (la même donnée que celle du modèle et de D45), et non sur la dernière mesure. Arrosage possible si la moyenne est **strictement inférieure** à 20,0 % ; à 20,0 % ou au-dessus : pas d'arrosage. `latest_valid` reste une information de diagnostic, jamais un critère. Conséquence : un changement brusque de l'humidité met un certain temps à traverser la moyenne (de l'ordre de 7 publications sur 15 pour un saut net, à confirmer par essai). |
| D56 | Refus de fenêtre conservés. Les critères D49 (fraîcheur 120 s) et D51 (étalement 600 s) ne sont pas assouplis. Une fenêtre refusée par 5.1 ne produit ni prédiction ni commande ; la raison est conservée et un nouvel essai a lieu au cycle suivant. Conséquence calculée à partir des paramètres : en dessous d'environ 47 % de vitesse de simulation, les fenêtres sont refusées. |
| D57 | Bouton manuel. Il ignore le seuil de 20 % (D55) mais reste soumis à la fenêtre valide, à D45 (domaine strict, aucune correction des entrées) et au délai de D58. |
| D58 | Délai entre deux arrosages (précise D48). 10 minutes (600 s), comptées à partir de l'**envoi** de la commande précédente, pour l'arrosage automatique et le manuel. Un arrosage de 300 s au maximum laisse donc au moins 5 min avant le suivant (calcul à partir des paramètres). |
| D59 | Persistance du délai. L'heure du dernier envoi est conservée dans un fichier d'état JSON hors Git (`IRRIGATION_STATE_FILE`, par défaut `flask_app/state/irrigation_state.json`), écrit de façon atomique **avant** l'envoi de la commande : un redémarrage de Flask ne remet pas le délai à zéro, et un envoi échoué consomme quand même le délai (choix prudent). Fichier absent = premier démarrage autorisé ; fichier illisible ou invalide, ou heure enregistrée dans le futur de plus de 10 s : refus, sans écraser le fichier. Un réessai du même identifiant (D43) ne remet pas le délai à zéro. **Limites** : la suppression manuelle du fichier contourne la protection ; un seul processus Flask doit tourner (pas de verrou de fichier prévu). |
| D60 | Ordre de la décision et sortie du modèle. Ordre : (1) fenêtre acceptée par 5.1, (2) D45, (3) seuil D55 (automatique seulement), (4) délai D58 avec lecture du fichier D59, (5) prédiction `strict=True`, (6) conversion D47. Si la quantité prédite sort de la plage 1036 à 4489 u.c., la décision est un **refus** (pas de troncature). Cette plage est lue dans `model_card.json`, pas recopiée. La sortie du modèle n'est pas supposée rester dans la plage : elle est testée (voir 5.2.1) et le résultat sera consigné comme observé. |

## Profils d'essai (Wokwi)

**Important : le modèle et le contrôle du domaine (D45) utilisent les moyennes des 15 dernières publications (D44), pas les valeurs instantanées.** Les tableaux ci-dessous donnent les **réglages** des capteurs. Le résultat dépend des moyennes calculées sur la fenêtre : un nouveau réglage n'est pleinement pris en compte qu'après renouvellement de la fenêtre (environ 5 min réelles).

Valeurs **configurées ou réglées pour l'essai** (ce ne sont pas des valeurs observées) :

| Cas | Air (`diagram.json`) | Humidité de l'air (`diagram.json`) | Sol (`diagram.json`) | Humidité du sol (réglage manuel, cible) | Résultat attendu |
|---|---|---|---|---|---|
| A | 33 °C | 47 % | 23,5 °C | 18 % (valeur brute à ajuster expérimentalement jusqu'à obtenir environ 18 %) | dans le domaine et sous le seuil : déclenchement automatique possible si toutes les autres conditions de validation sont satisfaites (fraîcheur, fenêtre de mesures, délai entre irrigations, etc.), **évaluées sur les données réellement utilisées par l'algorithme** (moyennes de la fenêtre pour le domaine ; valeur retenue pour le seuil : voir D46) |
| B | 33 °C | 47 % | 23,5 °C | 25 % | dans le domaine et au-dessus du seuil : pas de déclenchement automatique (le bouton manuel reste soumis à D45) |
| C | 33 °C | 47 % | **33 °C (curseur du DS18B20 réglé à la main pour l'essai)** | 18 % | **hors domaine, mais bloqué seulement lorsque la moyenne de la température du sol sur la fenêtre dépasse 27,32 °C** : prédiction et commande bloquées (D45) à partir de ce moment |

Exemple de calcul pour le cas C (hypothèse : mesures constantes, aucune mesure manquante) : avec des mesures à 23,5 °C puis à 33 °C, la moyenne de 15 publications dépasse 27,32 °C à partir de 7 mesures à 33 °C (27,93 °C) ; avec 6 mesures, elle vaut 27,30 °C, encore dans le domaine.

Domaine d'entraînement : air 24,5 à 37,48 °C ; humidité de l'air 36,08 à 66,08 % ; sol 19,70 à 27,32 °C ; humidité du sol 13,89 à 29,84 %.

## Observé (journaux de la simulation Wokwi)
- **Profil actuel, journaux du 2026-11-28 à 09:27 et 16:13** : la simulation affiche `air_T=33.0`, `air_RH=47.0`, `soil_T=23.50` et publie `field1=33.00&field2=47.0&field3=23.50`. L'humidité du sol observée est de **19,7 %** (brut 1457), pas de 18 % : la cible de 18 % n'est pas encore atteinte et reste à régler manuellement pour l'essai A. Situation à ces horaires ; voir la lecture réelle plus bas.
- **Dans un journal antérieur** : la simulation démarrait avec 18,2 °C (air), 52,0 % (humidité de l'air), 33,88 °C (sol) et 14,0 % (humidité du sol, brut 0). **Deux entrées sur quatre étaient hors domaine** : l'air à 18,2 °C (minimum d'entraînement 24,5 °C) et le sol à 33,88 °C (maximum 27,32 °C). L'humidité du sol à 14,0 % était encore dans le domaine, mais proche de sa limite basse de 13,89 %. L'origine de ces valeurs et de leur changement n'est pas établie.
- **Non testé** : que les valeurs de `diagram.json` s'appliquent indépendamment des curseurs (arrêt et relance après modification d'un curseur).
- **Tests hors ligne de 5.1.2** (poste de l'utilisatrice, Python 3.12.10) : 23 tests de `tests/test_window.py` réussis ; 43 tests réussis avec `python -m pytest tests` (dont ceux de `tests/test_predict.py`). Ce sont des tests sur de fausses données : aucune lecture réelle du canal A n'a encore été faite.
- **Tests hors ligne de 5.1.3** (poste de l'utilisatrice, 2026-11-28) : 115 tests réussis avec `python -m pytest tests`. Fausse session HTTP, fausse clé de test : aucun appel réseau réel n'a été fait. La lecture réelle est décrite dans l'entrée suivante.
- **Lecture réelle du canal A, profil A** (poste de l'utilisatrice, `python tools\phase5_read_window.py`, lancé pendant que le simulateur publiait ; clé saisie par `Read-Host -AsSecureString`, jamais affichée) : 15 entrées retenues, 0 ignorée, dernière entrée n° 183 créée à 2026-11-28T22:56:35Z, âge 5 s, étalement 293 s, 15 valeurs valides pour chacune des quatre variables. Moyennes : soil_hum 18,40 %, soil_temp 23,50 °C, air_temp 33,00 °C, air_rh 47,00 %, toutes dans le domaine de `model_card.json`. Résultat « FENÊTRE EXPLOITABLE », code de sortie 0. Dernière entrée brute `field1=33.00 field2=47.0 field3=23.50 field4=18.4`, identique au moniteur série (18,4 %, brut 1137). Une lecture précédente (dernière entrée n° 167, âge 210 s) avait été refusée pour fraîcheur seulement (D49) : la simulation ne publiait plus (cause non établie). **Limites** : profil A seul, valeurs constantes (la moyenne de valeurs variables n'est couverte que par les tests hors ligne) ; profils B et C non lus en réel ; aucun modèle appelé, aucune commande envoyée ; vitesse de simulation d'environ 96 % (293 s réelles pour 280 s simulées).

## Points ouverts
- **D46** : résolu par D55 (moyenne de la fenêtre). Reste à confirmer en réel le retard de la moyenne après un changement brusque d'humidité (de l'ordre de 7 publications sur 15, estimé et non mesuré).
- Persistance du délai (D59) : implémentation et tests à faire en 5.2. Limites connues : suppression manuelle du fichier d'état, un seul processus Flask.
- Compteur d'identifiants de commande (règles D43) : à faire en 5.3, dans le fichier d'état de D59.
- Plage de sortie du modèle (D60) : sondage sur le vrai modèle à faire en 5.2.1 (16 coins du domaine et 1 000 points tirés dans le domaine, graine fixe). Vérification logicielle de la plage, pas une validation du modèle.
- `.env.example` (noms de variables seulement) : à faire en 5.4.
- Correspondance entre la valeur brute du potentiomètre et l'humidité du sol de 18 % : à confirmer expérimentalement.
- Domaine d'entraînement : une seule saison, un seul site, 17 jours.
- `pytest` lancé sans argument à la racine importe `tools/phase4_chain_test.py` (nom en `_test.py`), qui quitte faute de variables `TS_MQTT_*` et fait planter la collecte ; si ces variables étaient définies, l'import pourrait se connecter au MQTT avec l'identifiant de l'appareil et déconnecter le simulateur. Lancer `python -m pytest tests`. Un fichier `pytest.ini` (`testpaths = tests`) est à décider.
- Profils B (25 %) et C (blocage D45) jamais lus en réel : à exercer en 5.2 ; le profil A (valeurs constantes) ne teste pas la moyenne de valeurs variables.
