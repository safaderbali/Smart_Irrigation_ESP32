# Phase 1 : documentation du dataset et de la construction de la cible

Projet : Smart Irrigation System Based on Artificial Intelligence (tomate, simulation)
Dernière mise à jour : 2026-11-20
Statut : Phase 1 validée le 2026-11-20 (par l'étudiante), après corrections documentaires.
Aucun modèle n'a été entraîné à ce stade.

## 1. Source des données

- Dataset : Belli L., Davoli L., Oddi G., Preite L., Galaverni M., Ganino T., Ferrari G.,
  "IoT-based Dataset of a Tomato Cultivation Under Different Irrigation Regimes",
  Mendeley Data, V2, doi:10.17632/35wh56287y.2
  (https://data.mendeley.com/datasets/35wh56287y/2)
- Article descriptif : "Smart agriculture dataset in a tomato cultivation under different
  irrigation regimes", Data in Brief 60 (2025) 111521, doi:10.1016/j.dib.2025.111521
  (https://pmc.ncbi.nlm.nih.gov/articles/PMC12002878/)
- Article d'analyse associé, cité par l'article descriptif : Galaverni M. et al., Computers and
  Electronics in Agriculture 229 (2025) 109660, doi:10.1016/j.compag.2024.109660.
  Il n'a pas été lu en détail dans ce projet.
- Site et culture : Azienda Sperimentale Stuard, Parma, Italie ; tomate cv. HEINZ 1301 ;
  du 29 juin au 13 septembre 2023.
- Licence : l'article descriptif est publié sous licence CC BY. La licence du jeu de données
  lui-même reste à vérifier sur la page Mendeley. Citer systématiquement les auteurs.
- Les données brutes ne sont pas versionnées (`dataset/raw/` est dans `.gitignore`) :
  les télécharger depuis Mendeley et les extraire dans `dataset/raw/tomato/`.

## 2. Fichiers utilisés

| Fichier | Capteurs | Lignes après nettoyage | Fréquence annoncée |
|---|---|---|---|
| stuard_environmental_data.csv | 1 Milesight EM500-CO2 (air) | 10 964 | 10 min |
| stuard_water_meter_data.csv | 3 Talkpool OY1310 (1 par ligne) | 32 647 (10 800 / 10 906 / 10 941) | 10 min |
| stuard_soil_data.csv | 3 Milesight EM500 SMTC, à 20 cm | 32 666 (10 966 / 10 862 / 10 838) | 10 min |
| indicators.csv | calculé (GDD, unités thermiques) | valeurs journalières | 1 jour |

`indicators.csv` n'est pas utilisé dans la Phase 1.

## 3. Nettoyage appliqué

- En-têtes répétés au milieu des fichiers d'eau et de sol (2 par fichier, aux frontières
  entre lignes de culture) : retirés. Aucun autre type de ligne invalide, aucun doublon.
- La valeur textuelle `NULL` est lue comme manquante. `battery` est vide à plus de 99 % :
  abandonnée.
- Horodatages en millisecondes (UTC), convertis en heure locale (Europe/Rome).
- Données d'air : le premier relevé est à 08:14 le 29 juin, le suivant à 15:02 (trou de 6 h 45).
- Trous de mesure : au-delà de 15 minutes entre deux relevés pour 267 intervalles (eau,
  ligne 1), 96 (sol, ligne 1) et 37 (air).
- Compteur d'eau : bruit de +/-1 sur la ligne 3 (3 diminutions). Corrigé par un maximum
  cumulé (`cummax`) : la somme des hausses égale alors le compteur final (15 094).
- Humidité du sol à 0 % : 1 relevé sur la ligne 1 et 1 sur la ligne 3 (défaut de capteur),
  traités comme manquants. La conductivité à 0 apparaît 2 fois sur chacune de ces lignes.

## 4. UNITÉ DE `current_volume` : NON RÉSOLUE

**Statut : l'unité n'est pas vérifiée. Ne jamais convertir en litres sans confirmation des
auteurs.**

| Élément | Constat |
|---|---|
| Unité déclarée | m3 (README du dataset, tableau 2 et légende de la figure 5 de l'article) |
| Valeurs observées | Entiers de 0 à 38 280 (ligne 1), 25 028 (ligne 2), 15 094 (ligne 3) |
| Lecture littérale en m3 | Plusieurs dizaines de milliers de m3 pour une rangée de tomates : irréaliste |
| Débit moyen apparent (ligne 1, calcul manuel sur quelques épisodes, à recalculer) | Environ 3,4 à 5,6 unités par minute (ex. 1 706 unités en 380 min) |
| Si l'unité est le litre | Environ 0,20 à 0,33 m3/h : plausible, mais la surface de la ligne est inconnue |
| Si l'unité est le m3 | Environ 200 à 330 m3/h par ligne : irréaliste |

Hypothèses : (H1) litres ; (H2) un autre multiple (par exemple des impulsions du compteur).
Les données seules ne permettent pas de trancher.

**Règle adoptée dans tout le projet :**
- La colonne cible s'appelle `volume_counter_units`. Elle est dans l'unité d'origine du compteur.
- Dans les rapports et le dashboard : « unités du compteur » (u.c.), jamais « litres ».
- Le débit simulé de la pompe sera exprimé en u.c. par minute. La durée
  (durée = quantité / débit) reste cohérente sans connaître l'unité.
- Seule la présentation en litres dépendra de la confirmation : une seule constante de
  conversion sera alors ajoutée.

**Action en cours :** contacter les auteurs (auteure correspondante : Laura Belli,
laura.belli@unipr.it). Brouillon :

> Subject: Question about the unit of "current_volume" in the Stuard tomato dataset (doi:10.17632/35wh56287y.2)
>
> Dear Dr Belli, I am a Master's student using your dataset for a university project.
> In stuard_water_meter_data.csv, the column current_volume is documented in m3, but the
> values are integers up to 38280 (line 1) over the season, increasing in steps when irrigation
> occurs. Could you please confirm the actual unit (for example litres, or a pulse count with
> a given volume per pulse), and whether the counter is cumulative since installation or reset
> at the start of the experiment? Thank you very much for your help and for sharing the data.

## 5. Les régimes d'irrigation

- Ligne 1 : 100 % de la recommandation du service italien Irriframe ; ligne 2 : 60 % ;
  ligne 3 : 30 %. Irriframe fournit chaque jour un volume et une durée, à partir des conditions
  environnementales, du type de culture, de la localisation, des dimensions et du système
  d'irrigation.
- Les doses différenciées ont été appliquées **à partir du début de la floraison** (article).
  Avant cette date, les trois lignes ne reflètent pas les régimes.
- Date de début des régimes retenue : **10 juillet 2023, estimée** à partir des volumes
  hebdomadaires (l'article ne donne pas de date). L'épisode du 10 juillet lui-même est exclu :
  c'est un jour de transition (rapport de la ligne 3 de 0,63 au lieu de 0,30).
- Rapports observés par rapport à la ligne 1, avant le 10/07 : 1,18 (ligne 2) et 0,98 (ligne 3) ;
  depuis le 10/07 : 0,610 et 0,345 (valeurs nominales : 0,6 et 0,3).
- Sur les épisodes examinés (par exemple 21/07, 31/07, 02/08), les trois lignes démarrent à
  quelques minutes d'écart, ce qui suggère un déclenchement commun ; ce n'est pas vérifié sur
  tous les jours.

## 6. Définition d'un cycle d'irrigation

- Le compteur est cumulatif : un événement est une suite de relevés où il augmente.
- Les pauses entre événements se répartissent en trois familles séparées par de vrais vides :
  10 à 30 min ; 80 à 210 min ; au moins 870 min. Aucune pause entre 40 et 65 min, ni entre
  210 et 870 min.
- **Définition retenue : une journée d'irrigation**, soit une tolérance de 48 relevés stables
  (environ 8 h). Justification : Irriframe donne une recommandation quotidienne, et il existe
  un vide naturel entre 210 et 870 min.
- Épisodes de volume inférieur à 100 u.c. exclus : volumes de 6 u.c. (ligne 1, 16/08) et de
  8 u.c. (ligne 3, 29/07), alors que les plus petits volumes suivants sont de 1 036 (ligne 1),
  441 (ligne 2) et 306 (ligne 3) : bruit de compteur, pas un cycle.
- Début d'un épisode : heure du relevé précédant la première hausse. Les variables d'entrée
  n'utilisent que des mesures antérieures ou égales à cet instant.

Résultat de la construction (exécution du 2026-11-20) : épisodes par ligne, tous : 23 / 22 / 20 ;
à partir du 11/07 : 18 / 17 / 16 ; après exclusion des volumes < 100 : 17 / 17 / 15. Le tableau
d'entraînement (ligne 1) couvre du 12/07 au 25/08/2023. Couverture minimale des moyennes :
5 relevés de sol sur 1 h, 6 relevés d'air sur 1 h, 142 relevés d'air sur 24 h.

## 7. Cible et variables d'entrée

**Cible :** `volume_counter_units`, volume apporté à la ligne 1 (100 % Irriframe) par journée
d'irrigation. Ce volume est une recommandation produite par un modèle agro-météorologique,
appliquée par un technicien. **Ce n'est pas un optimum agronomique mesuré** : le dataset ne
contient aucune donnée de rendement. Formulation honnête : le modèle approxime, avec des
capteurs locaux, la recommandation de référence Irriframe.

**Variables d'entrée, deux jeux comparés :**
1. Instantané : humidité du sol, température du sol, température de l'air, humidité de l'air
   (moyennes sur l'heure précédant le début).
2. Instantané + agrégats 24 h : température maximale de l'air et humidité moyenne de l'air
   sur les 24 h précédentes.

**Variables non retenues :** CO2, pression, conductivité du sol (non simulables avec DHT22 et
potentiomètre) ; luminosité (absente du dataset) ; heure de début (habitude du technicien, pas
un besoin de la plante). Le temps écoulé depuis la dernière irrigation et la météo moyenne de
l'intervalle ont été examinés en exploration (rho de Spearman de -0,04 et environ 0,5), mais ne
font pas partie des deux jeux de variables validés.

## 8. Protocole d'évaluation (à appliquer en Phase 2)

- Validation leave-one-day-out : chaque jour est testé sans avoir servi à l'entraînement.
- Références à battre : la moyenne de la cible, et une régression linéaire sur la température
  maximale de l'air. Si le Random Forest ne les bat pas, le dire dans le rapport.
- Métriques : MAE, RMSE, R², calculées sur les prédictions hors entraînement. Un R² négatif est
  possible et doit être rapporté tel quel.
- Résultats toujours présentés avec et sans le jour du 21 juillet (4 489 u.c., environ 12 % du
  compteur final de la ligne 1).
- Le jour du 21 juillet représente environ 13 % de la somme de la cible du tableau
  d'entraînement et se situe à environ 5,4 écarts-types de la moyenne des 16 autres jours
  (moyenne 1 806, écart-type 494) : analyses avec et sans obligatoires.
- Ne pas optimiser les hyperparamètres sur les mêmes jours que ceux évalués (sinon validation
  imbriquée). Avec peu de jours, privilégier des hyperparamètres fixes et simples.
- Les lignes 2 et 3 servent uniquement à l'analyse de sensibilité.

## 9. Limites méthodologiques (à reprendre dans le rapport)

1. **Très petit échantillon : 17 jours d'entraînement.** Toute métrique a une grande
   incertitude. Un bon R² sur si peu de jours ne prouve pas que le modèle généralise.
2. Une seule saison (2023), un seul site, une seule variété : aucune généralisation à d'autres
   conditions n'est démontrée.
3. La cible est la sortie d'un modèle (Irriframe), pas un besoin mesuré de la plante ; pas de
   rendement dans les données.
4. Irriframe tient compte d'éléments absents du dataset (pluie, stade de culture). Ces
   informations manquent au modèle.
5. Un seul capteur de sol par ligne : l'effet du régime et l'écart entre capteurs sont confondus.
   Un seul capteur d'air pour tout le champ.
6. Les trois lignes partagent la même météo : les exemples des trois lignes d'un même jour ne
   sont pas indépendants.
7. Les lignes 2 et 3 sont volontairement sous-irriguées : leur sol sec reflète le régime, pas un
   besoin. Le rapport observé de la ligne 3 (0,345) s'écarte du nominal (0,30) : diviser par
   0,3 introduirait un biais d'environ 15 à 23 % selon que l'on prend le rapport agrégé (0,345)
   ou le rapport médian par jour (0,37).
8. Corrélations exploratoires (Spearman, n = 18) : onze variables examinées, plusieurs
   corrélées entre elles. Les liens avec la température (environ 0,5) sont des indices, pas des
   preuves. L'humidité du sol n'apporte aucun signal visible dans ces données.
9. Date de début des régimes (10 juillet) estimée, pas documentée.
10. Unité du compteur non résolue (section 4).
11. La suppression des épisodes sous 100 u.c., la tolérance de 48 relevés et l'exclusion du
    10 juillet sont des choix du projet, justifiés par la structure des données.
12. La simulation ne valide pas expérimentalement une irrigation physique réelle.
13. Domaine de validité. Le modèle n'a vu que : humidité du sol 13,9 à 29,8 %, température du
    sol 19,7 à 27,3 °C, température de l'air (1 h avant) 24,5 à 37,5 °C, humidité de l'air
    (1 h avant) 36,1 à 66,1 %, température max 24 h 33,0 à 42,6 °C, humidité moyenne 24 h
    40,7 à 67,0 %. La cible vaut entre 1 036 et 4 489 u.c. Un Random Forest ne prédit jamais
    en dehors de la plage des cibles vues : toute prédiction restera entre ces deux bornes. Les
    scénarios de simulation doivent rester dans ces plages.
14. Le tableau d'entraînement ne contient que des journées d'irrigation. Le modèle estime donc
    une quantité sachant qu'on irrigue, et n'apprend pas à décider s'il faut irriguer. Le
    déclenchement devra être défini séparément dans le système (à décider en Phase 5).

## 10. Journal des décisions (2026-11-20)

| N° | Décision |
|---|---|
| D1 | Cycle = journée d'irrigation, tolérance de 48 relevés |
| D2 | Volume minimal d'un épisode : 100 u.c. |
| D3 | Régimes à partir du 10/07 ; épisode du 10/07 et épisodes antérieurs exclus |
| D4 | Cible : volume de la ligne 1 par journée d'irrigation |
| D5 | Jour du 21/07 conservé et marqué ; analyses avec et sans |
| D6 | Lignes 2 et 3 réservées à l'analyse de sensibilité |
| D7 | Deux jeux de variables comparés en leave-one-day-out |
| D8 | Unité du compteur conservée telle quelle (u.c.) |
| D9 | Phase 1 validée après application des corrections documentaires |

## 11. Points ouverts

- [ ] Confirmation de l'unité par les auteurs.
- [ ] Licence du dataset à vérifier sur Mendeley.
- [ ] Recalculer le débit moyen apparent sur les 17 épisodes (utile pour le débit de pompe en Phase 5).
- [x] Nombre d'exemples d'entraînement : confirmé par l'exécution de `python -m ml_model.build_training_table` le 2026-11-20. Le tableau d'entraînement contient bien 17 exemples (ligne 1, du 2023-07-12 au 2023-08-25), sans valeurs manquantes ni jours en double.
- [x] Validation finale de la Phase 1 (2026-11-20).

## 12. Fichiers produits par la Phase 1

| Fichier | Contenu |
|---|---|
| ml_model/data_loading.py | Chargement et nettoyage des trois CSV |
| ml_model/events.py | Extraction des épisodes et des variables d'entrée |
| ml_model/build_training_table.py | Construction du tableau d'entraînement |
| notebooks/01 à 05 | Scripts d'exploration, dans l'ordre |
| dataset/processed/training_table_line1.csv | 17 exemples d'entraînement (ligne 1) |
| dataset/processed/sensitivity_table_lines23.csv | 32 exemples (17 pour la ligne 2, 15 pour la ligne 3) |
| dataset/processed/training_table_meta.json | Paramètres et statut de l'unité |
| dataset/processed/episodes_tol3.csv, episodes_tol48.csv | Tableaux intermédiaires, avant filtres |
| dataset/processed/irrigation_events_PRELIMINARY_do_not_use.csv | **Version préliminaire (renommée le 2026-11-20), sans correction du bruit (`cummax`) : ne pas utiliser dans le pipeline final** |