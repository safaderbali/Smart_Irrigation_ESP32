# Phase 5 : liaison Flask, modèle et commande (documentation)

Projet : système d'irrigation intelligent basé sur l'intelligence artificielle (tomates), **entièrement simulé**.
Dernière mise à jour : 2026-11-29.

## Statut
- **Fait** : décisions D44 à D61 (cette section) ; valeurs initiales des capteurs configurées dans `esp32_wokwi/diagram.json` (commit `b67235b`) ; 5.1.2, calcul hors ligne de la fenêtre de mesures avec ses tests (commit `728f515`) ; 5.1.3, client de lecture ThingSpeak et script de diagnostic, testés hors ligne (commit `c27203d`), puis essai réel de lecture du canal A réussi sur le profil A (voir « Observé »). **L'étape 5.1 est terminée.** 5.2.1, fonction de décision `flask_app/decision.py` et ses 122 tests hors ligne avec un faux modèle (commit `f036157`). 5.2.2, fichier d'état `flask_app/state.py` (heure de préparation puis de confirmation, D59) et ses 82 tests hors ligne avec dossiers temporaires (commit `5378d61`).
- **En cours** : 5.2 (décision, conversion, prédiction) : décisions D55 à D61 fixées ; 5.2.1 et 5.2.2 faites ; restent 5.2.3 (sondage de la plage de sortie du vrai modèle) et 5.2.4 (essai réel à blanc).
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
| D48 | Paramètres : fenêtre de 15 publications ; au moins 10 valeurs valides par variable ; seuil d'humidité du sol de 20 % ; délai minimum de 10 min réelles entre deux irrigations, automatiques ou manuelles, compté depuis l'heure enregistrée de la commande précédente (D58) ; pompe de 60 à 300 s. |
| D49 | Fraîcheur : la dernière entrée de la fenêtre doit avoir moins de 120 s, sinon refus. |
| D50 | Profil de capteurs. **Configuré dans `diagram.json`** (valeurs initiales) : DHT22 à 33 °C et 47 %, DS18B20 à 23,5 °C. **Non configurable dans le fichier** : le potentiomètre (humidité du sol), réglé à la main ; **cible** de 18 % pour l'essai A. Les valeurs réellement observées sont dans la section « Observé » ; elles ne sont pas déduites des valeurs configurées. Le modèle et ses limites ne sont pas modifiés. |
| D51 | Écart maximal de 600 s entre la plus ancienne et la plus récente entrée de la fenêtre, sinon refus (évite de mélanger d'anciennes et de nouvelles mesures après un arrêt de la simulation). |
| D52 | Tolérance d'horloge : une dernière entrée datée jusqu'à 10 s dans le futur (décalage entre l'horloge de Flask et celle de ThingSpeak) est acceptée ; au-delà, la fenêtre est refusée. |
| D53 | Fenêtre complète exigée : 15 entrées exploitables (doublons et entrées illisibles exclus), conformément à D44. Les valeurs individuelles manquantes restent permises tant qu'il y a au moins 10 valeurs valides par variable (D48). Conséquence : aucune décision pendant environ 5 min après un démarrage ou une interruption. Le client de lecture demande plus de 15 entrées (20, voir D54) pour que les entrées écartées ne réduisent pas la fenêtre ; le calcul retient les 15 plus récentes entrées exploitables. |
| D54 | Lecture du canal A en HTTP (lecture seule) : 20 entrées demandées ; `results` doit être un entier de 1 à 8000 (limite ThingSpeak) et le délai un nombre fini strictement positif, vérifiés avant toute lecture de la clé et toute requête. Délai d'attente de 10 s (`HTTP_SOCKET_TIMEOUT_S`) qui s'applique à la connexion et à l'attente de données du serveur et **n'est pas une limite de durée totale** : une réponse très lente peut durer plus longtemps ; le cas de la résolution DNS n'a pas été vérifié. Clé dans la variable d'environnement `TS_READ_KEY_A`, jamais affichée ni écrite ; les erreurs de `requests` sont interceptées car elles contiennent l'URL, donc la clé. |
| D55 | Seuil d'arrosage automatique (précise D46). Le seuil de 20 % porte sur la **moyenne `soil_hum_pre1h` de la fenêtre** (la même donnée que celle du modèle et de D45), et non sur la dernière mesure. Arrosage possible si la moyenne est **strictement inférieure** à 20,0 % ; à 20,0 % ou au-dessus : pas d'arrosage. `latest_valid` reste une information de diagnostic, jamais un critère. Conséquence : un changement brusque de l'humidité met un certain temps à traverser la moyenne (de l'ordre de 7 publications sur 15 pour un saut net, à confirmer par essai). |
| D56 | Refus de fenêtre conservés. Les critères D49 (fraîcheur 120 s) et D51 (étalement 600 s) ne sont pas assouplis. Une fenêtre refusée par 5.1 ne produit ni prédiction ni commande ; la raison est conservée et un nouvel essai a lieu au cycle suivant. Conséquence calculée à partir des paramètres : en dessous d'environ 47 % de vitesse de simulation, les fenêtres sont refusées. |
| D57 | Bouton manuel. Il ignore le seuil de 20 % (D55) mais reste soumis à la fenêtre valide, à D45 (domaine strict, aucune correction des entrées) et au délai de D58. |
| D58 | Délai entre deux arrosages (précise D48). 10 minutes (600 s) minimum entre deux commandes, pour l'arrosage automatique et le manuel, comptées depuis l'**heure enregistrée** de la commande précédente (D59) : l'heure de confirmation de l'envoi si elle est connue, sinon l'heure de préparation. Ce délai règle seulement le **rythme des commandes**. Il ne garantit **pas** 600 s après la réception par l'ESP32 ni après le démarrage de la pompe (une réponse HTTP ne prouve ni l'un ni l'autre), et il ne garantit aucun intervalle minimal entre la fin d'un arrosage (300 s au maximum) et la commande suivante. |
| D59 | Persistance du délai. La dernière commande est conservée dans un fichier d'état JSON hors Git (`IRRIGATION_STATE_FILE`, par défaut `flask_app/state/irrigation_state.json` ; champs `version`, `last_command_id`, `last_command_at`, `last_command_seconds`), écrit de façon atomique. **Séquence (5.3)** : (1) écrire l'**heure de préparation** avant l'envoi ; si cette écriture échoue, **aucun envoi** ; (2) envoyer la commande ; (3) seulement si la réponse confirme le succès, réécrire le même identifiant avec l'**heure de confirmation de l'envoi** (postérieure) ; si cette seconde écriture échoue, l'heure de préparation **reste** (risque résiduel : le délai compté depuis la préparation peut être plus court que 600 s après l'envoi réel). Un envoi échoué consomme quand même le délai (choix prudent). **Succès (règle à implémenter et à vérifier en 5.3)** : statut HTTP 200 et corps composé uniquement de chiffres ASCII, valeur entière ≥ 1 (numéro d'entrée) ; sont des échecs : corps vide, `0`, texte, JSON, nombre négatif ou décimal, redirection (**non suivie automatiquement**), autre statut, erreur réseau, délai dépassé. La forme de la réponse de ThingSpeak à une écriture est supposée d'après sa documentation et D43, pas encore observée sur le canal B. Ce succès prouve que ThingSpeak a accepté l'écriture, pas que l'ESP32 a reçu la commande (seul l'accusé `field7` le prouve, D43) ni que la pompe a démarré. Fichier absent = premier démarrage autorisé ; fichier illisible ou invalide, ou heure enregistrée dans le futur de plus de 10 s : refus, sans écraser le fichier. Un réessai du même identifiant (D43) ne remet pas le délai à zéro. **Limites** : la suppression du fichier (à la main, `git clean -fdx`, nouveau clone) remet le délai à zéro ; un seul processus Flask doit tourner (pas de verrou de fichier). **Exigence 5.3** : la durée maximale d'une requête et le nombre maximal de réessais seront définis explicitement et testables, pour borner le risque résiduel de la seconde écriture. |
| D60 | Ordre de la décision et sortie du modèle. Ordre : (1) fenêtre acceptée par 5.1, (2) D45, (3) seuil D55 (automatique seulement), (4) délai D58 avec lecture du fichier D59, (5) prédiction `strict=True`, (6) conversion D47. Si la quantité prédite sort de la plage 1036 à 4489 u.c., la décision est un **refus** (pas de troncature). Cette plage est lue dans `model_card.json`, pas recopiée. La sortie du modèle n'est pas supposée rester dans la plage : elle est testée (voir 5.2.3) et le résultat sera consigné comme observé. |
| D61 | Garde-fous de `decide()` (5.2.1). **Testés hors ligne** (faux modèle, 122 tests de `tests/test_decision.py`) : le domaine du modèle est validé avant D45 (exactement les quatre variables, bornes finies avec min < max), sinon refus sans appel au modèle ; `now` et `last_sent_at` doivent avoir un `utcoffset()` non nul, sinon `ValueError` ; une fenêtre mal formée donne un refus ; une `ValueError` du modèle (dont `OutOfDomainError`) donne un refus, toute autre exception n'est pas masquée ; un fichier d'état illisible, signalé à `decide()` par son paramètre `state_error`, est contrôlé à l'étape du délai, donc après le seuil D55. **Non vérifié** : le comportement avec le vrai `Predictor` (accord entre le contrôle du domaine de `decide()` et `in_domain` de `predict`, sortie réelle dans la plage 1036 à 4489 u.c. : 5.2.3 et 5.2.4) ; la lecture et l'écriture réelles du fichier d'état (5.2.2, pas encore écrit). |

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
- **Tests hors ligne de 5.2.1** (poste de l'utilisatrice, 2026-11-29) : 237 tests réussis avec `python -m pytest tests` (dont 122 nouveaux, avec un faux modèle). Aucun appel au vrai modèle et aucune lecture réseau par ce code : le comportement avec le vrai modèle n'est pas encore observé.
- **Tests hors ligne de 5.2.2** (poste de l'utilisatrice, Windows, 2026-11-30) : 319 tests réussis avec `python -m pytest tests` (dont 82 nouveaux dans `tests/test_state.py`). Dossiers temporaires, aucun réseau, aucun appel au vrai modèle. Vérifié sous Windows par ces tests : écriture atomique, `os.replace`, `fsync`, dossier parent qui est un fichier. **Non vérifié** : écriture dans le vrai dossier `flask_app/state/`, séquence préparation puis confirmation avec un vrai envoi (5.3). Contrôle de mutations (espace de travail de l'assistant, Linux, pas sur le poste de l'utilisatrice) : 24 mutations sur 28 détectées ; 4 survivantes sans effet sur l'issue (contrôle de taille redondant, `fullmatch` contre `match`, test du BOM, `max(0.0, …)` dont seul le message change).

## Points ouverts
- **D46** : résolu par D55 (moyenne de la fenêtre). Reste à confirmer en réel le retard de la moyenne après un changement brusque d'humidité (de l'ordre de 7 publications sur 15, estimé et non mesuré).
- Persistance du délai (D59) : implémentée en 5.2.2 (`flask_app/state.py`, commit `5378d61`) et testée hors ligne ; la séquence préparation, envoi, confirmation reste à écrire et à tester en 5.3. Limites connues : suppression manuelle du fichier d'état, un seul processus Flask.
- Compteur d'identifiants de commande (règles D43) : à faire en 5.3, dans le fichier d'état de D59.
- 5.3 : définir explicitement et rendre testables la durée maximale d'une requête et le nombre maximal de réessais (bornes du risque résiduel de D59) ; vérifier en réel la forme de la réponse de ThingSpeak à une écriture sur le canal B (hypothèse : numéro d'entrée en texte brut) ; redirections non suivies.
- Plage de sortie du modèle (D60) : sondage sur le vrai modèle à faire en 5.2.3 (16 coins du domaine et 1 000 points tirés dans le domaine, graine fixe). Vérification logicielle de la plage, pas une validation du modèle.
- `.env.example` (noms de variables seulement) : à faire en 5.4.
- Correspondance entre la valeur brute du potentiomètre et l'humidité du sol de 18 % : à confirmer expérimentalement.
- Domaine d'entraînement : une seule saison, un seul site, 17 jours.
- `pytest` lancé sans argument à la racine importe `tools/phase4_chain_test.py` (nom en `_test.py`), qui quitte faute de variables `TS_MQTT_*` et fait planter la collecte ; si ces variables étaient définies, l'import pourrait se connecter au MQTT avec l'identifiant de l'appareil et déconnecter le simulateur. Lancer `python -m pytest tests`. Un fichier `pytest.ini` (`testpaths = tests`) est à décider.
- Profils B (25 %) et C (blocage D45) jamais lus en réel : à exercer en 5.2 ; le profil A (valeurs constantes) ne teste pas la moyenne de valeurs variables.
- `compute_window` (5.1) : un `now` dont `utcoffset()` est `None` n'est pas refusé par une erreur claire (réponse « aucune entrée exploitable »). Correction proposée dans un commit séparé, à décider.

## Addendum du 1er décembre 2026 : étapes 5.2.3, 5.2.4 et 5.3

Cet addendum complète et, là où c'est dit, remplace les sections « Statut », « Observé » et « Points ouverts » ci-dessus. Il remplace en partie D43 (voir D62).

### Décisions D62 à D64 (validées par l'étudiante le 1er décembre 2026, option A pour D58)

- **D62 : classes de résultat d'une écriture sur le canal B.**
  - Succès : HTTP 200 et corps composé uniquement de chiffres ASCII, entier supérieur ou égal à 1.
  - Échec certain : la requête n'a prouvablement jamais été transmise (erreur DNS, connexion refusée, délai de connexion) ou ThingSpeak l'a explicitement rejetée (HTTP 200 avec corps `0`, HTTP 400, 401, 403, 404, 429).
  - Incertain : tout le reste (délai de lecture, réponse perdue après envoi, limite de 15 s, processus tué, HTTP 5xx, redirection non suivie, autre statut, corps invalide, sortie illisible, ConnectionError générique, erreur TLS, exception inconnue).
  - Réessai automatique (même identifiant, 3 tentatives au plus, dans les 120 s depuis T0) seulement après un échec certain. Après un résultat incertain : aucun réessai, car la déduplication par identifiant côté ESP32 n'est pas vérifiée ; on attend l'accusé jusqu'à T0 + 120 s.
- **D63 : l'écriture s'exécute dans un processus enfant** (`python -m flask_app.send_worker`).
  - L'enfant se limite à 15 s (minuteur interne, `os._exit(124)`) ; le parent attend au plus 17 s, tue l'enfant et confirme sa mort (5 s).
  - Le verrou n'est libéré qu'après la mort confirmée de l'enfant et de son PID réel ; sinon l'état est BLOQUÉ et aucun nouveau processus n'est lancé tant qu'une vérification n'a pas confirmé la mort.
  - La clé d'écriture est lue dans la variable d'environnement `TS_WRITE_KEY_B` : jamais en argument, jamais dans l'URL (corps d'un POST). Erreur standard de l'enfant écartée. Redirections désactivées, aucun réessai caché. Flask s'exécute en un seul processus, sans rechargeur.
  - Limite connue : tuer l'enfant ne peut pas annuler une écriture déjà transmise.
- **D64 : espacement et accusé.** 20 s au moins entre la mort confirmée d'une écriture et le début de la suivante (horloge monotone, y compris entre commandes différentes), et aucune écriture dans les 20 s après le démarrage de Flask. T0 = début de la première écriture d'un identifiant ; accusé attendu (canal A, champ 7 = identifiant) jusqu'à T0 + 120 s. Pire cas : 3 × 17 + 2 × 20 = 91 s, inférieur à 120 s.
- **D58 (option A)** : le délai de 600 s est conservé même après un échec d'écriture confirmé (l'identifiant est consommé, l'heure de préparation est enregistrée). Une nouvelle commande exige 120 s ET 600 s. Un accusé tardif est enregistré sans effet sur les décisions.

Statuts d'une commande : ACQUITTÉE, EN ATTENTE D'ACCUSÉ, SANS ACCUSÉ (écriture réussie, pas d'accusé), INCERTAINE SANS ACCUSÉ, ÉCHEC D'ÉCRITURE CONFIRMÉ (trois échecs certains). Un accusé ne prouve pas que la pompe a tourné la durée demandée.

### Résultats observés

- **5.2.3 (sondage du vrai modèle, machine de l'étudiante)** : aucun écart entre la décision D45 et `predict()` ; sorties du modèle comprises entre 1279 et 2743 u.c., soit des durées de 77 à 179 s. Les sorties sont donc plus resserrées que la plage d'entraînement (1036 à 4489 u.c.) ; la cause est une hypothèse non testée.
- **5.2.4 (essai à blanc sur le vrai canal A, machine de l'étudiante)** : 15 entrées, étalement d'environ 294 s ; moyennes 18,40 / 23,50 / 33,00 / 47,00 ; mode auto et mode manuel : ENVOI à blanc, 2245,6 u.c., pompe 144 s (recalcul D47 : 144,07 s). Un premier essai manuel a été refusé (données de 124 s, maximum 120 s) : la règle de péremption a été observée. Aucune écriture, fichier d'état resté absent.
- **5.3 (tests)** : 426 tests passent sur la machine Windows de l'étudiante (337 + 89 nouveaux), y compris les tests de processus enfant réels, d'arrêt forcé et de maintien du verrou. Bac à sable Linux : 27 mutations, 25 détectées, 1 équivalente, 1 survivante corrigée par un test ajouté. Constat Windows : un refus de connexion locale prend environ 2 s ; un test réglé pour 1 s a été corrigé (le code n'a pas changé). Les tests utilisent un faux serveur local : aucun envoi réel n'a été fait.

### Non vérifié

- Écriture réelle sur le canal B (forme de la réponse de ThingSpeak) ; blocage DNS sous Windows.
- Déduplication des identifiants par l'ESP32 (croquis 4.4.3 non relu à ce sujet) ; sens de `ack_code` (stocké brut, non interprété).
- Écriture du fichier d'état dans le dossier réel lors d'un envoi réel.
- Comportement d'un enfant bloqué en conditions réelles (le chemin BLOQUÉ n'est exercé que par des tests simulés).

### Points ouverts mis à jour

5.4 (points d'accès Flask, boucle automatique, bouton manuel, `.env.example`, mode démonstration) ; phase 6 (tableau de bord) ; correctif `compute_window` (décalage horaire) ; Wi-Fi au démarrage de l'ESP32 ; essai de 10 minutes ; TLS ; licences.

## Addendum 2 du 1er au 4 décembre 2026 : accusés (M1, M2), répétition réelle et mode automatique

Cet addendum complète le précédent. Il ajoute D65 et D66 et consigne les répétitions réelles faites les 1er et 2 décembre. Rien n'y est une validation expérimentale : tout le système est simulé (Wokwi, ThingSpeak réel, modèle Random Forest).

Il complète la liste des statuts de commande de l'addendum précédent (D65 précise ACQUITTÉE selon le code d'accusé), remplace en partie ses rubriques « Non vérifié » (écriture réelle sur le canal B et déduplication par l'ESP32 : voir ci-dessous) et remplace sa rubrique « Points ouverts mis à jour » (voir la dernière section).

### Décisions D65 et D66 (validées par l'étudiante, 1er décembre 2026)

- **D65 : le statut d'une commande acquittée suit le code d'accusé du croquis ESP32 (champ 8 du canal A).** Code 1 : ACQUITTÉE (exécutée). Code 2 : REFUSÉE PAR L'ESP32. Code 3 : COMMANDE INCONNUE DE L'ESP32. Autre code ou code absent : ACCUSÉ INATTENDU. Les codes 2 et 3 signifient que la pompe n'a pas démarré. Même un code 1 ne prouve pas que la pompe a tourné la durée demandée. Le délai D58 de 600 s est inchangé et s'applique dans tous les cas.
- **D66 : accusé illisible = aucun envoi.** Si le dernier accusé du canal A est illisible au moment de choisir l'identifiant, rien n'est écrit (ni état, ni canal B) : sans lui, un identifiant déjà utilisé par l'ESP32 pourrait être pris pour un doublon et ignoré en silence. `field7 = 0` (ESP32 qui vient de démarrer) reste lisible. L'identifiant reste `max(état, dernier accusé) + 1`.
- Hypothèse de l'analyse, confirmée par le croquis 4.4.3 fourni par l'étudiante : l'ESP32 ignore un message dont l'identifiant est celui de la dernière commande (`lastCmdId`, en mémoire vive, remis à 0 au redémarrage) ; il publie `field7` (dernier identifiant) et `field8` (code) à chaque publication.

### Résultats observés le 1er décembre (mode manuel, machine de l'étudiante, simulation Wokwi)

- Deux commandes réelles ont été envoyées depuis le tableau de bord, chacune après une confirmation manuelle : n° 1 puis n° 2, 144 s chacune. Le fichier d'état affiche ensuite `last_command_id` 2, 144 s.
- Écriture sur le canal B : le flux de commande a classé les deux envois « succès » (règle D62 appliquée à la vraie réponse de ThingSpeak). Le corps exact de la réponse n'a pas été consigné.
- Commande n° 1, moniteur série : `POMPE ON pour 144 s` à 1071 s, `MQTT commande 1 : on 144 -> accuse 1`, accusé publié à 1086 s (`field7=1&field8=1`, 15 s plus tard), `field6=1` pendant la marche, `POMPE OFF (duree ecoulee)` à 1215 s (1071 + 144). L'ESP32 a donc bien reçu par MQTT une écriture faite en HTTP sur le canal B.
- Tableau de bord : « Commande n° 1 : ACQUITTÉE, code d'accusé reçu : 1 » ; même statut pour la n° 2. Les lignes du moniteur série de la n° 2 n'ont pas été consignées.
- Délai D58 : deux refus observés, « dernière commande enregistrée il y a 342 s » après la n° 1, puis « il y a 322 s » après la n° 2 ; le second a été obtenu aussi par un clic sur le bouton (réponse `no_send`). L'heure exacte des deux envois n'est pas consignée : l'intervalle entre les commandes n° 1 et n° 2 n'est pas recalculé ici.
- Redémarrage de l'ESP32 après la commande n° 2 : reconnexion et abonnement à 15 s, `field7=0&field8=0`, aucune ligne `MQTT commande` ni `POMPE ON` pendant environ 60 s après l'abonnement. Dans ce test, ThingSpeak n'a pas rejoué la dernière commande. Le test n'a été fait qu'une fois, sur environ une minute. Le prochain identifiant est 3 (l'état garde 2).

### Résultats observés le 2 décembre (mode automatique)

- Boucle automatique (`IRRIGATION_AUTO=1`) d'abord sans envoi réel : le tableau de bord affiche « Boucle automatique activée » et un dernier cycle `dry_run` (aucune écriture).
- Boucle automatique avec envoi réel autorisé : la commande n° 5 a été envoyée par la boucle, sans clic. Tableau de bord : « Commande n° 5 : ACQUITTÉE », 144 s, tentatives « success », code d'accusé 1 ; écran LCD simulé « Pompe ON reste 104s ».
- Le journal Flask ne contient alors que des `GET` (`/api/status` toutes les 3 s environ, `/api/decision` toutes les 15 s environ, requêtes de rafraîchissement de la page). Il n'y a aucun `POST /api/send` : en mode automatique la boucle appelle le service en interne, et l'écriture vers ThingSpeak est faite par le processus enfant, dont les requêtes sortantes n'apparaissent pas dans le journal de Flask.
- Moniteur série, commande n° 5 : `POMPE ON pour 144 s` et `MQTT commande 5 : on 144 -> accuse 1` à 407 s ; accusés publiés avec `field7=5&field8=1` (par exemple à 416 s, 436 s, 456 s et 536 s), `field6=1` pendant la marche.
- Arrêt anticipé de la pompe : la ligne `POMPE OFF (commande off)` apparaît à 537 s, soit 130 s après le démarrage et non 144 s. Elle ne porte pas la mention `duree ecoulee` de la commande n° 1. D'après l'étudiante, elle a tapé `off` à ce moment-là (arrêt manuel, non vérifié par ce dépôt ; le moniteur série ne montre pas de ligne `MQTT commande` pour cet arrêt). La durée de 144 s n'a donc pas été menée à son terme pour la n° 5.
- Étalement de la fenêtre : 558 s observé le 2 décembre (limite D49/D51 : 600 s), puis 401 s plus tard le même jour, contre 294 à 302 s le 1er décembre. Interprétation (hypothèse, non mesurée) : la simulation a ralenti ; avec 14 intervalles de 20 s simulées, 401 s correspondent à environ 70 % de la vitesse réelle.
- Canal B : seul le champ 1 est écrit (`<id>:on <secondes>`). Les graphiques des champs 2 à 4 sont vides par conception ; ce n'est pas une panne. Alimenter ces champs (quantité en u.c., durée, identifiant) est une amélioration possible, non faite : l'effet d'une écriture sur plusieurs champs sur la réception MQTT de l'ESP32 n'a pas été testé.

### Retours de présentation (rapportés par l'étudiante, 3 décembre 2026)

La présentation orale a eu lieu le 3 décembre. L'enseignante a relevé, d'après l'étudiante : la chaîne d'information est couverte de bout en bout ; pistes d'amélioration : utiliser MQTT seul, démontrer les contraintes temps réel ; corrections de diapositives demandées (configuration MQTT et HTTP, justification de LoRaWAN avec des paramètres numériques, justification du potentiomètre). Ces points ne sont pas vérifiés par ce dépôt.

### Non vérifié

- Rejeu éventuel d'une commande au redémarrage dans d'autres conditions (plusieurs redémarrages, délais plus longs).
- Boucle automatique sur plusieurs cycles de suite : une seule commande automatique a été vue en réel (n° 5) ; les cycles suivants ne sont attestés que par le refus D58 affiché.
- Durée de marche complète de la pompe en mode automatique : la n° 5 a été arrêtée à la main à 537 s.
- Source de démonstration (jamais utilisée pour un envoi réel : tests simulés seulement).
- Comportement d'un envoi réel avec un état supprimé, avec un accusé illisible, ou après un échec d'écriture réel : tests simulés seulement.
- Sens complet de `ack_code` au-delà de 1 : repris du croquis, non provoqué en réel.
- Latence de bout en bout (écriture HTTP sur le canal B jusqu'à la réception MQTT par l'ESP32) : non mesurée.
- Durée de marche réelle de la pompe : la pompe est simulée, seul son niveau (`field6`) et ses lignes série ont été vus.

### Points ouverts mis à jour (4 décembre 2026)

Remplace la rubrique du même nom de l'addendum précédent.

- Faits : 5.4 (points d'accès Flask, boucle automatique, bouton manuel, `.env.example`, mode démonstration) et le tableau de bord (commits `41f5fe2` puis `490c0ff` pour M1 et M2). Tests : 524 réussis sur la machine de l'étudiante (déclaré par elle après M1 et M2).
- Restent ouverts, repris de l'addendum précédent sans changement connu : correctif `compute_window` (décalage horaire), Wi-Fi au démarrage de l'ESP32, essai de 10 minutes, TLS, licences, commentaire obsolète sur `COOLDOWN_S` dans `config.py`.
- Nouveaux : mesure de la latence de bout en bout (contrainte temps réel), utilisation de MQTT seul au lieu de MQTT et HTTP, alimentation éventuelle des champs 2 à 4 du canal B, examen du fichier non suivi `esp32_wokwi/sketch_441_candidate.ino` (non validé, non destiné à être supprimé à ce stade).
