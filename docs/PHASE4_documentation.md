# Phase 4 : liaison ThingSpeak (MQTT et HTTP), conception et premiers tests

Projet : système d'irrigation intelligent basé sur l'intelligence artificielle (tomate), **entièrement simulé**.
Dernière mise à jour : 2026-11-28.

## 1. Statut et portée

- Étapes faites : 4.1 (choix du protocole), 4.2 (conception des canaux), 4.3 (création des canaux et de l'appareil MQTT, tests de la chaîne depuis un PC), 4.4.1 à 4.4.4 (sketch Wi-Fi puis MQTT dans Wokwi : publication, commandes, accusés, essais de robustesse).
- **Pas encore faits** : liaison avec Flask et le modèle (Phase 5), tableau de bord (Phase 6).
- ThingSpeak est un vrai service en ligne ; les données envoyées sont **fictives** (simulation).
- Aucun secret (clé d'API, identifiant ou mot de passe MQTT) dans ce document ni dans le dépôt.

## 2. Décisions de la phase

| N° | Décision | État |
|---|---|---|
| D22 | Architecture **mixte** : l'ESP32 utilise MQTT (publication des mesures, abonnement aux commandes) ; Flask utilise HTTP. Ce choix remplace D16 (« HTTP ») de la Phase 3, décision de l'utilisatrice du 2026-11-26. | Retenue |
| D23 | **Deux canaux** ThingSpeak : A « mesures » (écrit par l'ESP32) et B « commandes » (écrit par Flask). Un seul rédacteur par canal. | Retenue |
| D24 | Publication des mesures **toutes les 20 s** (marge de sécurité sur la limite de 15 s de la version gratuite, la simulation Wokwi pouvant tourner à environ 100 % du temps réel). | Retenue |
| D25 | Commande dans **un seul champ texte** : `<id>:on <secondes>` ou `<id>:off` (exemple : `17:on 30`). | Retenue, validée par test (section 7) |
| D26 | **Accusé de réception** dans le canal A, avec les mesures (champs `ack_id` et `ack_code`). | Retenue |
| D27 | Compte MathWorks existant de l'utilisatrice ; **appareil MQTT dédié** au projet ; port **1883 sans TLS** pour la simulation (TLS éventuel en amélioration ultérieure). | Retenue |
| D28 | Le LDR est publié en **valeur brute** (`light_raw`, 0 à 4095, plus élevé = plus sombre), sans conversion en lux, faute de calibration. JOUR/NUIT reste calculé sur l'ESP32. | Retenue |

## 3. Architecture

```
                   mqtt3.thingspeak.com:1883
ESP32 (Wokwi) ──── publie ──────────────► Canal A « Irrigation mesures »   ◄── lit (HTTP) ── Flask
     ▲                                     (écrit par l'ESP32 seul)                           │
     │                                                                                        │ modèle
     └──── reçoit (abonné, champ 1) ◄────── Canal B « Irrigation commandes » ◄── écrit (HTTP) ┘
```

## 4. Canal A « Irrigation mesures » (identifiant 3599077)

| Champ | Nom | Contenu | Unité |
|---|---|---|---|
| field1 | `air_temp` | température de l'air | °C |
| field2 | `air_rh` | humidité de l'air | % |
| field3 | `soil_temp` | température du sol (DS18B20) | °C |
| field4 | `soil_hum` | humidité du sol simulée (14 à 30) | % |
| field5 | `light_raw` | LDR, valeur brute ADC 12 bits | 0 à 4095, plus élevé = plus sombre |
| field6 | `pump_on` | état de la pompe | 0 / 1 |
| field7 | `ack_id` | identifiant de la dernière commande reçue | entier (0 = aucune depuis le démarrage) |
| field8 | `ack_code` | résultat de cette commande | 0 aucune, 1 exécutée, 2 refusée (argument invalide ou hors 1 à 600), 3 inconnue ou mal formée |

- Champ `status` du canal (« Show Status » coché) : état des capteurs, de la forme `dhtOK_dsOK_up1234` ou `dhtERR_dsOK_up1234` (`up` = secondes du `millis()` simulé ; caractères choisis pour ne pas exiger d'encodage dans l'URL).
- Mesure invalide : le champ est **omis** du message (il apparaît vide dans ThingSpeak), jamais `nan`.
- Un doublon (même identifiant que la dernière commande) est ignoré sans modifier l'accusé.
- Message publié sur `channels/3599077/publish`, par exemple :
  `field1=24.00&field2=40.0&field3=22.06&field4=17.4&field5=1001&field6=0&field7=17&field8=1&status=dhtOK_dsOK_up1234`
- Canal **privé**.

## 5. Canal B « Irrigation commandes » (identifiant 3599084)

| Champ | Nom | Contenu |
|---|---|---|
| field1 | `command` | texte `<id>:on <secondes>` ou `<id>:off` ; **seul champ lu par l'ESP32** |
| field2 | `pred_quantity` | quantité prédite par le modèle (u.c.), traçabilité |
| field3 | `duration_s` | durée calculée (secondes), traçabilité |
| field4 | `cmd_id` | identifiant (copie numérique) |
| field5 à 8 | libres | réservés |

- `<id>` : entier croissant de 1 à 9 chiffres, attribué par Flask.
- Commandes acceptées par MQTT : `on <1 à 600>` et `off` (traitées par `executeCommand()` du sketch). `status` reste réservé au moniteur série.
- Chaque écriture de Flask dans ce canal contient **toujours** `field1` : une écriture = une commande.
- L'ESP32 s'abonne **uniquement** à `channels/3599084/subscribe/fields/field1` : il reçoit directement le texte de la commande.
- Canal **privé**.

## 6. Autorisations et secrets

| Élément | Réglage |
|---|---|
| Appareil MQTT `esp32-irrigation` (dédié) | canal A : publication seule ; canal B : abonnement seul |
| Flask, écriture du canal B | clé d'écriture (Write API Key) du canal B, en HTTPS |
| Flask, lecture du canal A | clé de lecture (Read API Key) du canal A, en HTTPS |
| Clé d'écriture du canal A | non utilisée, à garder secrète |

- Les secrets sont conservés **hors du dépôt** (dossier personnel hors du projet) et chargés dans des variables d'environnement de la session : `TS_MQTT_CLIENT`, `TS_MQTT_USER`, `TS_MQTT_PASSWORD`, `TS_WRITE_KEY_B`, `TS_READ_KEY_A`.
- `.gitignore` protège `.env`, `.env.*` (sauf `.env.example`), `secrets.h`, `mqtt_credentials*` et `*.secret`. Les fichiers modèles sans secret (`.env.example`, `secrets.h.example`) pourront être suivis.
- Le port 1883 n'est pas chiffré : l'identifiant et le mot de passe **de l'appareil MQTT** circuleraient en clair (le mot de passe du compte MathWorks n'est pas utilisé par l'ESP32). La documentation de Wokwi indique que le trafic de sa passerelle publique est surveillé et déconseille d'y faire passer des données privées. Mesure retenue : appareil MQTT dédié au projet, sans réutilisation d'identifiants ailleurs.

## 7. Tests de la chaîne (étape 4.3)

Scripts : `tools/phase4_chain_test.py` et `tools/phase4_limits_test.py` (paho-mqtt 2.2.0, requests 2.34.2). Ils lisent les secrets dans l'environnement et n'affichent aucune valeur secrète. Tests exécutés les 2026-11-26 et 2026-11-27 depuis un PC (pas depuis Wokwi). Source : sorties des scripts transmises.

| Test | Résultat |
|---|---|
| Connexion MQTT, port 1883, identifiants de l'appareil | `Success` |
| Abonnements (champ 1 du canal B, puis flux complet) | `Granted QoS 0` |
| Publication MQTT dans le canal A puis relecture HTTP | les 8 champs relus sont identiques à ceux publiés |
| Champ `status` publié en MQTT | enregistré (`dhtOK_dsOK_up1234`) ; relu avec le paramètre `status=true` (sans lui, `last.json` ne l'inclut pas) |
| Écriture HTTP dans le canal B avec `field1` | message reçu en MQTT, environ 1,5 s après l'envoi de la requête |
| Texte `1:on 30` dans un champ | stocké tel quel |
| Message reçu sur l'abonnement au champ 1 | **texte brut** de la commande (par exemple `1:on 30`) ; sur l'abonnement au flux complet : un JSON |
| Écriture HTTP sans `field1` | aucun message sur l'abonnement au champ 1 |
| Deux écritures HTTP à 6 s d'intervalle dans le canal B | la seconde est **refusée** : HTTP 200 avec le corps `0`, aucun message MQTT |
| Écriture HTTP 16 s après la précédente | acceptée et reçue en MQTT |
| Trois publications MQTT à 4 s d'intervalle dans le canal A | **les trois sont enregistrées** |

Les entrées de test ont été effacées des deux canaux après les essais.

## 8. Contraintes pour la suite

1. **Flask doit traiter la réponse `0` comme un échec** : ThingSpeak refuse une écriture trop rapprochée sans erreur HTTP. Espacement minimal de 15 s entre deux écritures dans le canal B (20 s retenus) ; vérifier l'`entry_id` de la réponse et réessayer après le délai.
2. **Un `off` écrit à moins de 15 s d'une autre commande dans le canal B est refusé.** Atténuations : durée maximale de 600 s, arrêt automatique de la pompe à la fin de la durée, `off` local sur le moniteur série.
3. **QoS 0 uniquement** (aucun acquittement) : une commande peut se perdre. D'où l'identifiant de commande, l'accusé de réception dans le canal A (au plus 20 s de latence) et la réémission limitée côté Flask. Flask ne considère une commande exécutée qu'à réception de l'accusé.
4. **L'identifiant de la dernière commande n'est pas conservé** entre deux démarrages de l'ESP32 : `ack_id` repasse à 0, que Flask interprète comme « aucune commande depuis le démarrage ».
5. **Horodatage serveur en temps réel** : les dates des entrées sont celles de ThingSpeak, pas celles de l'horloge simulée de l'ESP32. Une heure représente 180 entrées à 20 s. Le facteur d'accélération du temps reste à décider (Phase 5) ; `up` dans `status` aide à comparer temps simulé et temps réel.
6. **Champs vides** : Flask doit gérer les valeurs absentes (`null`) dans `last.json` et dans l'historique ; un enregistrement incomplet n'est pas donné au modèle.
7. **Lecture du `status`** : ajouter `status=true` aux requêtes de lecture.
8. **Sketch** : le message reçu n'est pas terminé par `\0` ; il faut le copier dans un tampon avec contrôle de longueur avant d'appeler `executeCommand()` (tampon de 32 octets). Vérifier l'arrêt de la pompe avant tout appel réseau, et espacer les tentatives de reconnexion, pour ne pas retarder l'arrêt de la pompe.
9. **Quota** : en version gratuite, 3 millions de messages par an ; une publication toutes les 20 s en consomme environ 1,58 million par an. Chaque écriture (ESP32 ou Flask) compte.

## 9. Limites et points non vérifiés

- La **licence ThingSpeak** du compte n'a pas été lue : l'intervalle de 15 s est celui de la version gratuite.
- **Différence MQTT / HTTP non expliquée** : le MQTT a accepté des publications à 4 s d'intervalle alors que l'HTTP a refusé une écriture à 6 s. La conception ne s'appuie pas sur cette tolérance (publication toutes les 20 s).
- **Commande écrite pendant que l'ESP32 est déconnecté** : non testée (la documentation laisse penser qu'elle est perdue : QoS 0, pas de rétention documentée, abonnement terminé à la déconnexion).
- **Connexion depuis Wokwi** (passerelle publique) : non testée. La documentation de Wokwi indique que les connexions sortantes sont prises en charge, que le MQTT est cité comme usage, et que la passerelle publique est plus lente et de stabilité moyenne.
- **Effet du Wi-Fi et du MQTT sur la vitesse de simulation** : non mesuré.
- Les limites de lecture, le nombre d'abonnements autorisés et leur comptage ne sont pas documentés pour la version gratuite dans les pages consultées.

## 10. Sources

- ThingSpeak, MQTT Basics : <https://www.mathworks.com/help/thingspeak/mqtt-basics.html>
- ThingSpeak, Publish to a Channel Feed : <https://www.mathworks.com/help/thingspeak/publishtoachannelfeed.html>
- ThingSpeak, Subscribe to a Channel Feed : <https://au.mathworks.com/help/thingspeak/subscribetoachannelfeed.html>
- ThingSpeak, Subscribe to a Channel Field Feed : <https://au.mathworks.com/help/thingspeak/subscribetoachannelfieldfeed.html>
- ThingSpeak, Troubleshoot MQTT Subscribe : <https://ch.mathworks.com/help/thingspeak/troubleshoot-MQTT-subscribe.html>
- ThingSpeak, Licensing FAQ : <https://thingspeak.mathworks.com/pages/license_faq>
- MATLAB Answers, Message update interval limit / MQTT subscriptions : <https://ch.mathworks.com/matlabcentral/answers/504006-message-update-interval-limit-mqtt-subscriptions>
- Wokwi, ESP32 Wi-Fi : <https://docs.wokwi.com/guides/esp32-wifi>

## 11. Points ouverts

- [x] Lire les conditions de la licence gratuite ThingSpeak et expliquer la différence MQTT / HTTP (section 16 : aucune différence documentée). Licence du compte de l'utilisatrice non vérifiée.
- [x] Tester la perte d'une commande écrite pendant que l'ESP32 est déconnecté (section 15 : perdue lors d'un essai).
- [x] Sketch Wi-Fi et MQTT dans Wokwi (étapes 4.4.1 à 4.4.4). Vitesse de simulation : valeurs rapportées seulement (section 15).
- [ ] Fichiers modèles : `secrets.h.example` fait, `.env.example` à faire.
- [x] Mettre à jour la décision D16 dans `docs/PHASE3_documentation.md` (remplacée par D22, commit `431c690`).
- [ ] Étudier TLS (port 8883) si la vitesse de simulation le permet.
- [ ] Phase 5 : Flask, moyennes sur l'heure, règle de déclenchement, facteur d'accélération.

## 12. Étape 4.4.1 : Wi-Fi seul (sketch)

`esp32_wokwi/sketch.ino` passe de la version 3.4 à la version 4.4.1 : même fonctionnement, plus une connexion Wi-Fi
**sans MQTT**. Le circuit (`diagram.json`) et les bibliothèques (`libraries.txt`) ne changent pas. La bibliothèque `WiFi.h`
est fournie avec le noyau ESP32 d'Arduino.

### Décisions

| N° | Décision |
|---|---|
| D29 | **Option A** : le réseau est traité dans la boucle principale. L'arrêt automatique de la pompe est vérifié **avant** toute opération réseau (`netUpdate()` est appelé en dernier dans `loop()`). |
| D30 | Commandes série de test `net off` et `net on` (insensibles à la casse). Elles sont traitées avant `executeCommand()`, qui ne les voit jamais. `net on` est ignoré si le réseau est déjà actif. |
| D31 | **L'écran LCD ne montre que les quatre mesures (air et sol) et l'état de la pompe.** Ni la luminosité, ni JOUR/NUIT, ni l'état Wi-Fi ou MQTT. Les informations réseau et techniques restent dans le moniteur série. Cette décision remplace l'idée initiale d'un indicateur `W+ M+`. |
| D32 | La commande `status` reste réservée au moniteur série et sera refusée via MQTT (à réaliser en 4.4.3). |
| D33 | Bibliothèque MQTT retenue pour 4.4.2 : PubSubClient. Sa version sera notée dans cette documentation au moment de l'installation. |

### Modifications par rapport à la 3.4

- Connexion à `Wokwi-GUEST` (réseau ouvert, canal 6 pour éviter le balayage). La demande ne bloque pas la boucle.
- Nouvelle demande de connexion toutes les 20 s si le Wi-Fi reste absent. Journal série : connexion, déconnexion, relance.
- Alerte série `ATTENTION : tour de boucle de N ms` si un tour dépasse 250 ms.
- LCD : ligne 3 = état de la pompe (`Pompe OFF` ou `Pompe ON  reste Ns`), ligne 4 = `Capteurs : OK` ou `Capteurs : ERREUR`. Les lignes 1 et 2 (air, sol) sont inchangées. La luminosité et JOUR/NUIT restent calculés et affichés dans le moniteur série.
- Inchangés : lecture des capteurs, pompe, `executeCommand()`.

### Vérifications

**Dans Wokwi, observé dans le journal série (essais de l'étudiante) :** connexion Wi-Fi (IP 10.10.0.2) ; `net off` puis `net on` ; `net on` ignoré quand le réseau est déjà actif (le Wi-Fi ne se coupe plus) ; pompe `on 5` arrêtée à 5 s avec le réseau coupé et avec le réseau actif ; aucune alerte `ATTENTION : tour de boucle`.

Délai de connexion observé : 11 s à la première demande lors d'un essai, 2 s lors d'un autre, environ 1 s pour les reconnexions.

**Dans Wokwi, rapporté par l'étudiante (non journalisé) :** affichage de la LCD conforme à la disposition ci-dessus. Vitesse de simulation le plus souvent entre 93 et 103 %, avec des creux ponctuels à environ 76 % qui remontent vite.

**Sur un banc logiciel hors Wokwi (bibliothèques et Wi-Fi simulés) :** compilation sans avertissement ; sorties série, relais et pompe identiques à la 3.4 sur deux scénarios de commandes ; écrans de 20 caractères au maximum, sans luminosité ni état réseau ; capteur DS18B20 absent (`Sol ERR`, `Capteurs : ERREUR`), puis rebranché ; `net on` répété ignoré.

Empreinte SHA-256 du fichier (fins de ligne LF, sans BOM) : `04a1dd10e0d49f8f0db55fccc3202718086fd9db1d32b1ac9b96c7af4295c1ab`.

### Non vérifié ou limites

- DS18B20 absent avec la nouvelle disposition de la LCD : **non testé dans Wokwi** (banc logiciel seulement).
- Temps réel de blocage du Wi-Fi : mesuré seulement par l'alerte à 250 ms, qui est restée silencieuse.
- Vitesse de simulation : indicateur bruité, valeurs rapportées et non garanties. À mesurer de nouveau avec le MQTT (4.4.2).
- Comportement hors du réseau `Wokwi-GUEST` (passerelle publique de Wokwi, trafic sortant uniquement) : non testé.

## 13. Étape 4.4.2 : MQTT, connexion et publication

`esp32_wokwi/sketch.ino` passe de la version 4.4.1 à la version 4.4.2 : même fonctionnement, plus une connexion MQTT à
ThingSpeak et la **publication** des mesures dans le canal A. L'abonnement et la réception des commandes sont l'objet de
l'étape 4.4.3 ; `field7` (`ack_id`) et `field8` (`ack_code`) valent donc 0 pour l'instant.

### Décisions

| N° | Décision |
|---|---|
| D34 | Les identifiants MQTT (client, utilisateur, mot de passe) sont dans `secrets.h`, **ignoré par Git**. Le modèle `esp32_wokwi/secrets.h.example` ne contient aucune valeur. Le mot de passe n'est jamais affiché dans le moniteur série. Dans Wokwi, `secrets.h` est un fichier du projet : ne pas partager le lien du projet. |
| D35 | Publication sur `channels/3599077/publish` **dès la connexion**, puis **toutes les 20 s**. Une mesure invalide est omise du message. |
| D36 | Tentatives de connexion MQTT **espacées** : 10 s, 20 s, 40 s, puis 60 s. Aucune tentative si la pompe doit s'arrêter dans moins de 5 s. Sans Wi-Fi, le compteur repart de zéro. |
| D37 | Un seul client à la fois avec les mêmes identifiants : un second client de même identifiant déconnecte le premier. Ne pas lancer deux simulations (ni un script MQTT) simultanément. |

### Bibliothèque MQTT

PubSubClient, **non épinglée** : Wokwi a refusé `PubSubClient@2.8.0` et `PubSubClient@2.8`. Le numéro exact installé n'est pas
affiché. Version installée **supérieure ou égale à 2.8**, déduite du fait que le sketch compile avec `setBufferSize()` et
`setSocketTimeout()`, ajoutées dans la version 2.8 d'après le `CHANGES.txt` de la bibliothèque. Pour reproduire, n'utiliser
que le paquet nommé exactement `PubSubClient` dans le gestionnaire de bibliothèques de Wokwi (il en existe des variantes :
`PubSubClient3`, `PubSubClient_iiot`, etc.). La ligne a été ajoutée à `esp32_wokwi/libraries.txt`.

### Vérifications

**Dans Wokwi, observé dans le journal série (essais de l'étudiante) :** connexion Wi-Fi puis `MQTT connecte` ; publications à
17 s, 37 s et 57 s (toutes les 20 s) au format du canal A ; `net off` suivi de `MQTT deconnecte`, sans publication pendant la
coupure ; `net on` suivi de la reconnexion et d'une publication immédiate, puis de la suivante 20 s plus tard ; pompe `on 10`
arrêtée à 10 s exactes avec le MQTT connecté. Aucun mot de passe affiché.

Durées de blocage de la boucle observées (alerte `ATTENTION`, seuil 250 ms), uniquement pendant une tentative de connexion :
1536 ms, 1420 ms et 1339 ms. Aucune alerte pendant les publications. Ces valeurs sont inférieures à la marge de 5 s de D36.

**Lecture HTTP du canal A (observé, essai de l'étudiante) :** 3 entrées (`entry_id` 1 à 3, heures serveur 11:29:40, 11:30:03 et
11:30:23 UTC) avec `field1` 18.20, `field2` 52.0, `field3` 33.88, `field4` 14.0, `field5` 1001, `field6` à `field8` 0 et le
`status` `dhtOK_dsOK_up17`, `up37`, `up57`. Les messages publiés ont donc bien été reçus et stockés par ThingSpeak. L'écart de
23 s entre les deux premières entrées pour 20 s de temps simulé est compatible avec une simulation un peu plus lente que le
temps réel, sans que cela soit confirmé.

**Sur un banc logiciel hors Wokwi (bibliothèques, Wi-Fi et MQTT simulés) :** compilation sans avertissement ; format du message ;
champs omis quand le DHT22 ou le DS18B20 est invalide (`dhtERR`, `dsERR`) ; espacement des tentatives (10, 20, 40, 60 s) quand
le serveur est injoignable ; échec d'authentification (état 5) puis connexion après correction ; arrêt de la pompe exact avec un
blocage simulé de 3 s lors des tentatives.

Empreinte SHA-256 de `esp32_wokwi/sketch.ino` (fins de ligne LF, sans BOM) :
`b789cfce3797a4a27d61dbf6cc24f0fb3c34cbba04cb3d736290c4c7fa5596e7`.

### Non vérifié ou limites

- `field6` à 1 pendant l'arrosage n'a pas été observé dans Wokwi (l'arrosage de 10 s s'est terminé avant la publication
  suivante) ; il n'a été vérifié que sur le banc logiciel.
- La publication de reconnexion (après `net on`) n'a pas été relue dans ThingSpeak.
- Serveur MQTT injoignable avec Wi-Fi actif, ou identifiants refusés : vus **seulement sur le banc logiciel**, pas dans Wokwi.
- Une tentative de connexion peut bloquer la boucle : 1,3 à 1,5 s observés ; une durée supérieure à 5 s retarderait l'arrêt de la
  pompe d'autant (non observé, non mesurable sur le banc logiciel).
- Vitesse de simulation avec le MQTT : non mesurée.
- Numéro exact de PubSubClient : voir ci-dessus.
- Pas de TLS (port 1883, décision D27).

## 14. Étape 4.4.3 : MQTT, réception des commandes et accusés

`esp32_wokwi/sketch.ino` passe de la version 4.4.2 à la version 4.4.3 : même fonctionnement, plus l'**abonnement** au canal B
et l'exécution des commandes reçues, avec accusé de réception dans le canal A. `executeCommand()` et la logique de la pompe ne
sont pas modifiées.

### Décisions

| N° | Décision |
|---|---|
| D38 | Abonnement à `channels/3599084/subscribe/fields/field1` (un seul abonnement, le champ 1 du canal B), refait à chaque connexion. Si l'abonnement échoue, la connexion est fermée et relancée avec l'espacement de D36. |
| D39 | Format accepté : `<id>:on <secondes>` ou `<id>:off`, identifiant de 1 à 9 chiffres, casse ignorée. L'identifiant 0 est réservé. Le message (texte brut, non terminé par `\0`) est copié dans un tampon de 32 octets avec contrôle de longueur, les espaces et fins de ligne aux extrémités sont retirés, tout caractère non imprimable fait ignorer le message. Les messages ignorés (sans identifiant valide, identifiant 0, vide, de 32 octets et plus, caractère non imprimable) ne sont **pas acquittés** et sont seulement journalisés. |
| D40 | Codes d'accusé (`field8`) : **1** exécutée (`on` de 1 à 600, `off`, y compris pompe déjà arrêtée) ; **2** refusée (argument invalide, hors de 1 à 600, ou `status` demandé par MQTT, qui reste réservé au moniteur série) ; **3** inconnue. `field7` contient l'identifiant de la dernière commande. |
| D41 | Un message dont l'identifiant est celui de la dernière commande est un **doublon** : ignoré, sans changer l'accusé. L'accusé est publié avec la **prochaine** mesure (au plus 20 s de latence) ; si deux commandes arrivent entre deux publications, **seul l'accusé de la dernière est publié**. Flask doit donc attendre l'accusé de la commande en cours avant d'en envoyer une autre. |
| D42 | `setKeepAlive(60)` : délai de maintien de la connexion MQTT porté à 60 s. Hypothèse (non prouvée) : quand la simulation est lente, le serveur mesure les silences en temps réel alors que l'ESP32 compte en temps simulé, et coupe la connexion. |

### Vérifications

**Dans Wokwi, observé dans le journal série et dans ThingSpeak (essais de l'étudiante) :**

- Abonnement : `MQTT abonne aux commandes (canal B, champ 1)` après la connexion.
- Écritures dans le canal B par HTTP (clé d'écriture saisie dans un champ masqué, jamais affichée), reçues par l'ESP32 et exécutées : `2:on 5` (pompe 5 s, accusé 1), puis un doublon `2:on 5` ignoré.
- Cas refusés ou inconnus : `3:status` (accusé 2), `4:on 601` (accusé 2), `5:foo` (accusé 3), `6:off` pompe arrêtée (accusé 1), `7:on 30` (pompe 30 s exactes), `9:on 60` puis `10:off` (arrêt par commande).
- Essai de 3 minutes (chargeur branché) : 6 commandes envoyées (`11:on 20`, `12:off`, `13:on 15`, `14:foo`, `15:on 10`, `16:off`), **6 reçues et exécutées**, **6 accusés publiés**, aucune coupure MQTT sur 186 s. Les entrées 64 à 66 du canal A relues en HTTP montrent `field7=15` puis `16` et `field8=1`, conformes au journal.
- Alertes `ATTENTION : tour de boucle` uniquement lors des connexions : entre 327 et 1307 ms sur l'ensemble des essais, 909 ms dans l'essai de 3 minutes.
- Délai de connexion Wi-Fi observé : de 2 s à 17 s selon les essais.

**Sur un banc logiciel hors Wokwi (bibliothèques, Wi-Fi et MQTT simulés) :** compilation sans avertissement ; environ 30 messages variés (casse, espaces, identifiants de 9 et 10 chiffres, `on 601`, `on 0`, `on abc`, `on -5`, doublon, message vide ou trop long, caractère non imprimable, `status`) avec le code attendu et un relais toujours égal à l'état de la pompe ; abonnement refait après coupure ; échec d'abonnement suivi de reconnexions espacées.

Empreinte SHA-256 de `esp32_wokwi/sketch.ino` (fins de ligne LF, sans BOM) :
`c4bfcd08c0bfa01b66d36343f5e96a361dd28ad1f29d2fd6fa4db5b8307af357`.

### Observations pendant la mise au point (version sans D42, PC sur batterie, simulation lente)

- Vitesse de simulation rapportée de 12 à 60 % sur batterie, et de 80 à 103 % avec le chargeur branché (observation de l'étudiante, non mesurée par moi). Cause exacte non établie : plusieurs réglages d'alimentation peuvent jouer.
- Coupures MQTT (`etat -3`) à plusieurs reprises (six sur 166 s dans un essai), puis reconnexion immédiate. L'hypothèse retenue est celle de D42.
- Une commande (`8:off`) n'a pas été reçue : elle est probablement tombée pendant une coupure, sans preuve. La pompe s'est arrêtée à la fin de sa durée.
- Une commande (`1:on 5`), écrite pendant une période de coupures, n'a pas été reçue.
- Un accusé (celui de `5:foo`) a été écrasé par celui de la commande suivante avant publication (D41).
- Après l'ajout de D42, un essai à environ 40 % de vitesse n'a montré aucune coupure sur la durée observée (41 s dans le journal, 71 s selon l'étudiante).

### Non vérifié ou limites

- Une commande écrite pendant que l'ESP32 est déconnecté est **perdue** ou non : non testé volontairement. Les cas vus ci-dessus sont compatibles avec une perte, sans preuve.
- Robustesse de D42 : essai court à vitesse lente, essai de 3 minutes à vitesse normale. Pas d'essai long à très basse vitesse.
- La documentation de ThingSpeak consultée ne précise pas de limite pour le délai de maintien (seulement une coupure après une heure d'inactivité).
- L'identifiant de la dernière commande n'est pas conservé après redémarrage : `ack_id` repasse à 0.
- Les accusés `2` et `3` ne sont pas tous visibles dans ThingSpeak (seulement dans le journal série) : la relecture HTTP ne portait que sur les dernières entrées.
- Écritures du canal B limitées à une toutes les 15 s au minimum (22 s utilisées dans les essais).
- Vitesse de simulation avec MQTT et commandes : non mesurée par l'assistant, valeurs rapportées seulement.

## 15. Étape 4.4.4 : essais de robustesse (sketch inchangé)

Aucune modification du sketch : `esp32_wokwi/sketch.ino` reste la version 4.4.3 (empreinte SHA-256
`c4bfcd08c0bfa01b66d36343f5e96a361dd28ad1f29d2fd6fa4db5b8307af357`). Essais faits dans Wokwi, avec le chargeur du PC branché.

### Décision

| N° | Décision |
|---|---|
| D43 | Règles de reprise à appliquer par Flask (Phase 5) : (1) identifiants de commande **jamais réutilisés** (compteur croissant conservé, y compris après un redémarrage de Flask ou de l'ESP32, 1 à 9 chiffres) ; (2) attendre l'accusé (`field7` égal à l'identifiant) avant d'envoyer la commande suivante ; (3) sans accusé, réécrire **la même commande avec le même identifiant** (un doublon d'une commande déjà exécutée est ignoré) ; (4) au moins 15 s (20 s retenues) entre deux écritures dans le canal B, et traiter la réponse `0` comme un échec ; (5) ne pas utiliser `status` par MQTT ; (6) ne pas compter sur un `off` pour arrêter la pompe : la durée de la commande `on` (600 s au plus) reste le filet de sécurité. |

### Essais

**1. Pompe sans réseau (observé, journal série).** `on 15` à 30 s, `net off` à 34 s : arrêt `POMPE OFF (duree ecoulee)` à 45 s, soit 15 s,
sans aucune publication entre 34 s et la reconnexion à 62 s. Après `net on` : Wi-Fi en 1 s, MQTT connecté, abonnement refait,
publication immédiate avec `field6=0`. `net off` simule la perte de réseau depuis le sketch ; ce n'est pas une vraie coupure du Wi-Fi.

**2. Commande écrite pendant la coupure (observé, un seul essai).** `20:on 5` a été écrite dans le canal B à 20:25:52 UTC, `net off`
étant actif (coupure estimée de 20:25:48 environ à 20:26:50 environ d'après le temps simulé). Après la reconnexion, l'ESP32 n'a
jamais reçu `20:on 5` (aucune ligne de commande, `field7` resté à 0). La commande `21:on 5`, écrite une fois reconnecté, a été reçue
et exécutée normalement (accusé `field7=21`, `field8=1`). Une commande écrite pendant une coupure est donc **perdue** dans cet essai,
ce qui est cohérent avec le QoS 0 de ThingSpeak. Un seul essai, heures estimées : à ne pas généraliser.

**3. Redémarrage (observé).** Après relance de la simulation, `21:on 5` (identifiant déjà exécuté avant le redémarrage) a été **acceptée**
et la pompe a tourné 5 s : le compteur de l'ESP32 repart de 0 et `ack_id` aussi.

**4. Essai long, environ 5 minutes (302 s simulées ; 10 minutes prévues, non faites).** 15 publications à 6, 26, 46… 286 s, aucune
coupure MQTT, un seul `ATTENTION` de 565 ms à la connexion. Relecture HTTP du canal A : 15 entrées stockées (première
`up6`, dernière `up286`), écart de 20 à 21 s entre entrées, de 07:21:23 à 07:26:13 UTC (290 s réelles pour 280 s simulées). Vitesse de
simulation rapportée par l'étudiante : de 83 à 103 %.

### Non vérifié ou limites

- Essai 2 : un seul essai, heures de la coupure estimées, pas de test d'une écriture juste avant la reconnexion.
- Essai 4 : 5 minutes seulement, à vitesse normale. Pas d'essai long à très basse vitesse.
- Démarrage avec un Wi-Fi qui ne se connecte pas : signalé par l'étudiante (relances manuelles), **aucun journal d'échec** collecté ; non diagnostiqué.
  Délais de première connexion observés : de 2 s à 17 s.
- Aucun essai sur un ESP32 réel, ni avec une vraie coupure du réseau.
- Vitesse de simulation : valeurs rapportées, non mesurées par l'assistant ; elle dépend de l'alimentation du PC (batterie ou secteur,
  observation de l'étudiante).
- `.env.example` (modèle des variables de Flask) reste à créer en Phase 5.

## 16. Limites de la licence gratuite ThingSpeak (lues dans la documentation officielle)

Sources : [Licensing FAQ](https://thingspeak.mathworks.com/pages/license_faq) ; réponse « Vinod » (statut non précisé) sur [MATLAB Answers](https://fr.mathworks.com/matlabcentral/answers/504006-message-update-interval-limit-mqtt-subscriptions). Pages consultées le 2026-11-28 ; les conditions peuvent changer.

| Limite | Valeur de la licence gratuite |
|---|---|
| Usage | non commercial, une seule licence gratuite par personne |
| Intervalle entre deux mises à jour | 15 s au minimum, **par canal** |
| Messages envoyés au service | 3 millions par an au plus |
| Canaux | 4 au plus (le projet en utilise 2) |
| Message | 8 champs au plus, 3000 octets au plus |
| MQTT et HTTP | aucune différence documentée : même limite, quel que soit le protocole |

Conséquences pour le projet :
- Publication toutes les 20 s dans le canal A : environ 1 576 800 messages par an si la simulation tournait en continu toute l'année, sous le plafond de 3 millions. En pratique, elle ne tourne que pendant les essais.
- Les écritures dans le canal B ne se font que pour une commande (au moins 20 s d'écart, D43). Si les deux canaux étaient écrits toutes les 20 s en continu, le total dépasserait 3 millions. Ce n'est pas le cas prévu, mais la règle D43 doit rester respectée.
- Le plafond annuel semble compté pour l'ensemble du service ; le FAQ ne le précise pas canal par canal.
- Le respect de la licence pour l'usage précis de ce projet (étude simulée) n'est pas vérifié par ce document : c'est à confirmer par l'utilisatrice dans le FAQ (Q1).
