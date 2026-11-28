# Phase 3 : circuit ESP32 simulé (Wokwi)

Projet : système d'irrigation intelligent basé sur l'intelligence artificielle (tomate), **entièrement simulé**.
Dernière mise à jour : 2026-11-25.

## 1. Statut et portée

- Cette phase construit l'ESP32 virtuel : lecture de 5 capteurs, affichage sur un écran LCD et commande d'une pompe (relais et LED). **Aucun réseau** n'est utilisé (Phase 4).
- Tout est **simulé** : aucune validation sur matériel réel.
- Les valeurs lues sont des réglages manuels des curseurs de Wokwi, pas des mesures physiques.
- La quantité d'eau n'est pas calculée ici : l'ESP32 exécute une commande de durée (section 3).

## 2. Circuit

Carte `board-esp32-devkit-c-v4`, projet Wokwi de type **Arduino** (un premier projet créé en ESP-IDF a été remplacé, car les bibliothèques prévues sont des bibliothèques Arduino). Le fichier `esp32_wokwi/diagram.json` contient le circuit : 10 pièces et 26 connexions.

| Pièce | Broche de la pièce | Broche de l'ESP32 | Rôle |
|---|---|---|---|
| DHT22 | SDA | GPIO 4 | température et humidité de l'air |
| DS18B20 (`wokwi-ds18b20`) | DQ | GPIO 16 | température du sol (simulée) |
| Résistance 4,7 kΩ | entre DQ et VCC | | résistance de rappel (usage standard du 1-Wire) |
| Potentiomètre | SIG | GPIO 34 | humidité du sol simulée |
| LDR (`wokwi-photoresistor-sensor`) | AO | GPIO 35 | luminosité (informative) |
| Module relais | IN | GPIO 26 | commande de la pompe |
| LED verte + résistance 220 Ω | anode via la résistance | GPIO 27 | témoin de la pompe |
| Écran LCD 20x4 I2C (`wokwi-lcd2004`) | SDA / SCL | GPIO 21 / GPIO 22 | affichage |

Alimentations : 3V3 pour DHT22, DS18B20, potentiomètre et LDR ; 5V pour le relais et l'écran ; une masse commune.

Choix de broches : GPIO 34 et 35 sont sur l'ADC1 (l'ADC2 est inutilisable quand le Wi-Fi est actif, ce qui compterait en Phase 4) ; les broches de démarrage (0, 2, 5, 12, 15) sont évitées.

## 3. Programme (`esp32_wokwi/sketch.ino`)

- Lecture des capteurs toutes les 2 s environ (le DHT22 ne se lit pas plus vite). Une ligne par lecture sur le moniteur série (115200 bauds).
- Conversions :
  - humidité du sol : ADC 0 à 4095 mappé linéairement sur **14 à 30 %** ;
  - lux : formule de la documentation Wokwi, avec résistance fixe de 10 kΩ, tension de référence 3,3 V, 12 bits (la formule de la documentation est écrite pour un Arduino 5 V et 10 bits ; sa première adaptation était erronée et a été corrigée, voir section 5) ;
  - température du sol : bibliothèque DallasTemperature, valeur invalide signalée comme erreur.
- Écran 20x4 en ASCII (pas d'accents) : ligne 1 air, ligne 2 sol, ligne 3 lumière, ligne 4 état ou action (`Pompe OFF | Capt. OK`, `POMPE ON  reste Ns`, `ERR capt`).
- Pompe : commandes tapées dans le moniteur série.
  - `on <secondes>` : allume le relais et la LED pour la durée donnée (1 à 600 s, limite de sécurité de la simulation), arrêt automatique à la fin ;
  - `off` : arrête la pompe ;
  - `status` : affiche l'état.
  Le relais est mis au niveau « arrêt » avant d'être configuré en sortie. Le niveau qui active le relais est la constante `RELAY_ON_LEVEL` du programme, déterminée par test (la LED du module relais s'allume quand la pompe est active).
- Le programme n'est pas bloquant : les commandes répondent immédiatement et le décompte s'affiche en continu.

## 4. Décisions de la phase

| N° | Décision | État |
|---|---|---|
| D16 | Communication en **HTTP** (architecture du cahier des charges), pas MQTT. Conséquence : l'ESP32 interroge régulièrement pour la commande de retour. | Remplacée par D22 (Phase 4, architecture mixte : MQTT côté ESP32, HTTP côté Flask) |
| D17 | Ajout d'un écran LCD 20x4 en I2C (demande de l'utilisatrice) pour afficher les mesures et des messages d'état ou d'action. | Validée |
| D18 | Le LDR est une mesure de **contexte** (envoyée et affichée) ; il n'est pas une entrée du modèle et ne commande rien. | Retenue par défaut, à confirmer |
| D19 | Humidité du sol simulée : ADC mappé sur 14 à 30 %. | Validée (voir point ouvert sur le domaine) |
| D20 | Pompe commandée par `on <secondes>` / `off` / `status`, limite de 600 s. Même protocole prévu pour la commande venant de Flask. | Retenue |
| D21 | Température du sol : DS18B20 simulé, avec résistance de rappel de 4,7 kΩ. | Validée |

## 5. Tests et résultats

« Journal » = observé dans les sorties transmises. « Rapporté » = affirmé par l'utilisatrice, non vu dans les sorties.

| Test | Résultat | Source |
|---|---|---|
| Détection du DS18B20 | 1 capteur détecté | Journal |
| Valeurs par défaut | air 24,0 °C et 40 %, sol 22,00 °C | Journal |
| DHT22 et DS18B20 suivent les curseurs | valeurs conformes aux réglages (air jusqu'à 60,7 °C, sol 10,00 et 25,88 °C) | Journal |
| Potentiomètre | brut 0 donne 14,0 % ; brut 4095 donne 30,0 % ; brut 4003 donne 29,6 % | Journal |
| Milieu du potentiomètre | non testé séparément | |
| Lux | brut 1001 donne 500 lux ; brut 2468 donne 55 lux | Journal |
| Écran | 4 lignes identiques au moniteur série | Capture |
| Pompe : démarrage et arrêt manuel | `on 20` puis `off` ; `on 10` puis `off` | Journal |
| Pompe : arrêt automatique | `on 3` : arrêt à 19 s | Journal |
| Refus de commandes invalides | 3 refus observés (`on 0`, `on abc`, `on 9999`) | Journal |
| Commande inconnue (`bonjour`), `status` | observés avec la version 3.4 (« Commande inconnue… », « Pompe OFF », « Pompe ON, reste 18 s ») | Journal |
| LED du relais | allumée quand la pompe est active, éteinte sinon | Rapporté |
| Décompte à l'écran, LED verte pendant l'arrosage | conformes | Rapporté |

**Correction du lux.** Une première version du calcul affichait 905 lux pour la valeur par défaut de 500 lux. La cause : la formule de la documentation, `2000 * V / (1 - V/5)`, équivaut à une résistance fixe de 10 kΩ (2000 × 5), et l'adaptation à 3,3 V avait conservé 2000. Après correction, la valeur par défaut donne 500 lux.

## 6. Limites

1. Tout est simulé ; les curseurs ne reproduisent pas la variabilité de vrais capteurs.
2. Le modèle attend des **moyennes sur l'heure précédente**, alors que l'ESP32 envoie des valeurs instantanées : à traiter en Phase 5 (moyenne glissante, facteur d'accélération, ou approximation documentée).
3. Les bibliothèques ne sont **pas figées** (`libraries.txt` sans numéros de version) : Wokwi installe la dernière version à chaque compilation. Dernier test réussi : 2026-11-21.
4. La simulation Wokwi tourne plus lentement que le temps réel (affichage de 24 % lors d'un test de l'ancienne version ; mesures plus récentes dans l'étape 3.4 plus bas). Les durées de la pompe sont mesurées par l'horloge de l'ESP32 simulé et restent cohérentes avec les mesures.
5. La documentation Wokwi du module relais (modes `npn` et `pnp`) est ambiguë sur le sens d'activation : le sens a été déterminé par test et non déduit de la documentation.
6. La formule du lux vient de la documentation Wokwi ; le LDR est informatif.
7. La nécessité de la résistance de rappel du DS18B20 en simulation n'a pas été vérifiée dans la documentation.

## 7. Conséquences pour les phases suivantes

- **Domaine d'entraînement** : l'humidité du sol du modèle va de 13,89 à 29,84 %. À fond de course, le potentiomètre donne 30,0 %, soit 0,16 point au-dessus : `predict.py` le signalera hors domaine. Choix à faire : mapper sur 14 à 29,8 %, ou accepter l'alerte à cette position.
- **Curseurs du DHT22** : ils permettent des valeurs très éloignées du domaine d'entraînement ; l'alerte hors domaine sera donc fréquente en démonstration, ce qui est voulu.
- **Phase 4** : l'ESP32 enverra ses mesures en HTTP à ThingSpeak. La fréquence maximale de mise à jour sera vérifiée dans la documentation de ThingSpeak.
- **Phase 5** : Flask calculera la durée à partir de la quantité prédite, du débit de la pompe (à recalculer en u.c./min sur les 17 épisodes) et du facteur d'accélération, puis enverra `on <secondes>`. La règle de déclenchement (quand irriguer) reste à définir.

## 8. Fichiers et reproduction

| Fichier | Rôle |
|---|---|
| `esp32_wokwi/sketch.ino` | programme de l'ESP32 |
| `esp32_wokwi/diagram.json` | circuit Wokwi |
| `esp32_wokwi/libraries.txt` | bibliothèques (sans versions) |

Pour recharger le projet : créer un projet Wokwi **ESP32 (Arduino)** et remplacer le contenu de `sketch.ino`, `diagram.json` et `libraries.txt` par ceux du dépôt.

## 9. Points ouverts

- [ ] Mapping de l'humidité du sol : 14 à 30 % ou 14 à 29,8 % (domaine d'entraînement).
- [ ] Confirmation du rôle du LDR (D18).
- [x] Observation de la commande `status` et d'une commande inconnue dans Wokwi (journal de la version 3.4).
- [ ] Test du potentiomètre au milieu.
- [ ] Versions exactes des bibliothèques.
- [ ] Moyennes sur l'heure, règle de déclenchement, débit de pompe et facteur d'accélération (Phase 5).

---

## Étape 3.4 : version « performances » du sketch (clôture de la Phase 3)

`esp32_wokwi/sketch.ino` est remplacé par la version 3.4. Elle conserve toutes les fonctions de l'étape 3.3
(capteurs, LCD, commande de la pompe, sans Wi-Fi) et modifie la structure pour améliorer la vitesse de simulation.
Le circuit (`diagram.json`) et les bibliothèques (`libraries.txt`) ne changent pas.

### Pourquoi cette version

Wokwi exécute le microcontrôleur instruction par instruction. Une boucle qui tourne à vide, des écritures I2C
inutiles ou une lecture bloquante du DS18B20 font baisser l'indicateur de vitesse de simulation. Les mesures initiales
étaient de 8 à 9 % (sans `delay(10)`).

### Modifications

| Changement | Effet |
|---|---|
| `delay(10)` au début de `loop()` | Laisse du temps à l'émulation (recommandation de la FAQ Wokwi). Latence des commandes et précision de la pompe : environ 10 ms. |
| DS18B20 non bloquant | `setWaitForConversion(false)` : la conversion (750 ms, 12 bits) est lancée puis lue plus tard, sans bloquer la boucle. Une mesure toutes les 2 s. |
| Redétection du DS18B20 | Recherche au démarrage, puis toutes les 5 s s'il est absent ou s'il cesse de répondre. |
| Cache LCD | Une ligne n'est réécrite que si son contenu change. La fréquence de contrôle reste de 500 ms. |
| Pas de valeur périmée | Une mesure invalide vaut `NAN` : `ERREUR` dans le Serial et sur la LCD. Aucune ancienne valeur n'est réaffichée comme actuelle. |
| JOUR / NUIT | Plus la valeur brute de la LDR est élevée, plus il fait sombre (mesures Wokwi : 500 lux ↔ brut 1001, 55 lux ↔ brut 2468). NUIT si brut > 2100, JOUR si brut < 1900 (hystérésis ; seuil central 2000, environ 107 lux). |
| `executeCommand(texte)` | Point d'entrée unique des commandes `on <secondes>`, `off`, `status` (insensible à la casse). Le moniteur série l'utilise déjà ; les commandes reçues par le réseau en Phase 4 (MQTT ou HTTP, choix à faire) pourront l'appeler avec une chaîne terminée par `\0`. Retourne `CMD_OK`, `CMD_EMPTY`, `CMD_BAD_ARG` ou `CMD_UNKNOWN`. |
| Durée supérieure à 600 s | Refusée explicitement (comme avant), avec le message d'usage. |
| Ligne série trop longue | Ignorée en entier (message « Commande trop longue : ignorée »). |

### Fonctions conservées (étape 3.3)

Lecture DHT22, DS18B20 et potentiomètre (14 à 30 %), conversion LDR en lux (indicatif), pompe non bloquante
(relais actif à HIGH, LED, limite de 600 s), compte à rebours « POMPE ON reste Ns » sur la LCD, messages
« La pompe est deja arretee. » et « Commande inconnue », marqueurs `ERREUR`, nombre de DS18B20 détectés au démarrage.

### Vérifications

**Dans Wokwi :**

- Observé dans le journal série : messages de démarrage et détection du DS18B20 ; lignes de mesures toutes les 2 s ;
  durées de pompe exactes ; arrêt par `off` ; `status` ; refus d'une commande ; « La pompe est deja arretee. » ;
  « Commande inconnue » ; JOUR/NUIT avec les lux (brut 3140 : 18 lux, NUIT ; brut 365 : 2758 lux, JOUR).
- Rapporté par l'utilisatrice, non vu dans les sorties : les 4 lignes de la LCD et JOUR/NUIT à l'écran ; relais et LED
  actifs ensemble ; compte à rebours sur la LCD ; `ON 3` en majuscules ; refus de `on 601` ; DS18B20 redétecté après
  avoir été absent au démarrage puis rebranché.

**Sur un banc logiciel hors Wokwi (bibliothèques simulées, 8000 itérations) :** compilation sans avertissement
(`-Wall -Wextra`) ; scénario de commandes ; état relais/LED toujours égal à l'état de la pompe ; hystérésis de la LDR ;
panne et retour du DHT22 ; DS18B20 débranché/rebranché et absent au démarrage ; écran identique avec et sans cache sur
34 changements d'écran ; aucun `delay` supérieur à 10 ms dans la boucle.

### Vitesse de simulation

Valeurs rapportées par l'utilisatrice (indicateur de vitesse de Wokwi, non enregistrées), sur la même machine :

- ancienne version : jusqu'à environ 65 % ;
- version 3.4 : le plus souvent entre 80 et 103 %, avec des creux vers 75 %.

L'indicateur est bruité (valeurs au-dessus de 100 %, écarts selon l'alimentation et la charge de la machine).
Conclusion retenue : pas de dégradation visible par rapport à l'ancienne version. Aucune valeur de vitesse n'est garantie.
Le Wi-Fi et le protocole réseau de la Phase 4 ajouteront de la charge : la vitesse sera mesurée de nouveau à ce moment.

### Points non vérifiés ou limites

- Passage de `millis()` après environ 49 jours : non testé (le code utilise des comparaisons par différence).
- Seuil JOUR → NUIT à 2100 : transition observée à partir de 3875 (NUIT) et 365 (JOUR) ; l'hystérésis n'a pas été
  observée dans Wokwi (seulement sur le banc logiciel).
- Écran LCD réel : seul l'état logique des lignes et l'affichage Wokwi ont été vérifiés.
- Le banc de test logiciel (bibliothèques simulées) n'est pas archivé dans le dépôt : ses résultats ne sont pas rejouables.
- Versions des bibliothèques : non figées dans `libraries.txt`.
- La température du sol utilisée dans les essais (33,88 °C) est hors du domaine d'entraînement du modèle
  (19,70 à 27,32 °C) : à régler dans ce domaine pour les essais de la Phase 5.
- Optimisations possibles, non appliquées : écriture LCD limitée aux caractères modifiés, reconstruction des textes
  seulement si les données changent, calculs en simple précision. À reconsidérer après mesure avec le Wi-Fi.