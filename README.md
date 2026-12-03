# SONDOO – Plateforme de gestion des sondages clients

Application construite à partir du *Cahier des charges – Plateforme de gestion des sondages clients*.
Livraisons faites : **lots 0 et 1** (le socle et la campagne **À froid** de bout en bout), **lot 2** (questionnaires complets) **lot 3** (les cinq campagnes tournent dans SONDOO) **lot 4** (supervision) et **lot 5** (reporting et conservation des données),
puis les **évolutions de novembre 2026** : modèles de campagne et sources déclarables, sites et matrice des droits, règles de cohérence des questionnaires, export « Sondages complets », filtres en cascade, supervision clarifiée (détail dans [NOTES_DE_VERSION.md](NOTES_DE_VERSION.md)).

| Composant | Technologie |
|---|---|
| Front-end | Angular 20 (pilotage, poste agent, supervision, administration) |
| API | Python 3.12, FastAPI, Pydantic, SQLAlchemy 2, Alembic |
| Planificateur | Processus Python séparé (APScheduler) |
| Base | MySQL 8 (InnoDB, utf8mb4) |
| Déploiement | Docker Compose : nginx, API, planificateur, MySQL |

## Démarrer

```bash
cp .env.example .env      # puis adapter le secret JWT et les mots de passe
docker compose up -d --build
```

L'application répond sur <http://localhost:8080> (documentation de l'API : `/api/docs`).

Comptes créés au premier démarrage :

- `admin` / `Admin123!` (à changer via `.env` avant la mise en production)
- si `SONDOO_DONNEES_DEMO=true` : `gestionnaire`, `responsable`, `superviseur`, `agent1`, `agent2`, `lecteur`, avec le mot de passe `Sondoo2026!`

La campagne À froid est préremplie avec la calculette de la section 5.5 (9 KCRP, 619 clients), les correspondances groupes CRM → KCRP (décisions du métier du 04/11/2026) et un questionnaire « Backoffice » publié.

### Données de démonstration

```bash
python backend/scripts/generer_demo.py depot 2500
```

Ce script écrit dans `depot/` des exports fictifs de la veille pour les cinq campagnes : clôtures, créations, export SVI, tickets digitaux et e-mail, interventions Dimelo, plus les créations de la semaine précédente pour l'OE. Le planificateur les charge tout seul dans les 5 minutes ; le bouton « Lire le dossier partagé maintenant » le fait tout de suite.

### Consulter la base de données

MySQL n'est joignable que depuis le poste qui fait tourner Docker (port lié à `127.0.0.1`).

- **Dans le navigateur (Adminer)** : démarré avec les autres conteneurs par `docker compose up -d`, sur <http://localhost:8081> (variable `SONDOO_ADMINER_PORT`).
  Système `MySQL`, serveur `mysql`, utilisateur `sondoo`, mot de passe = `SONDOO_MYSQL_PASSWORD` du fichier `.env`, base `sondoo`.
- **Avec un client (DBeaver, MySQL Workbench…)** : hôte `127.0.0.1`, port `3307` (variable `SONDOO_MYSQL_PORT`), mêmes identifiants.

Adminer s'arrête seul avec `docker compose stop adminer`.

### Mettre à jour une installation existante

```bash
docker compose up -d --build
```

Au démarrage, l'API applique les migrations (`alembic upgrade head`, jusqu'à la 0013) puis complète les données de référence (`python -m app.seed`) sans toucher à ce qui existe :
les cinq campagnes deviennent des modèles système, les profils de droits reproduisent exactement les droits des six rôles, un site « Siège » (vision globale, exécutant par défaut) reçoit tout ce qui existait, et les règles de cohérence d'exemple sont proposées dans des **brouillons** de questionnaire, jamais publiées d'office. Sauvegardez la base avant la mise à jour.

### Campagne d'exemple « Max It »

```bash
docker compose exec api python scripts/exemple_max_it.py
```

Déclare une source « Souscriptions Max It », un modèle et une campagne d'exemple (fictifs), sans une ligne de code : c'est le mode d'emploi pour ajouter une nouvelle campagne.

## Ce que couvre la livraison

- **Sources (section 3)** : lecture du dossier partagé en lecture seule toutes les 5 minutes, et glisser-déposer. Chaque fichier est reconnu d'après ses colonnes. Le chargement est idempotent grâce à l'empreinte SHA-256 de chaque ligne. La correspondance des colonnes est paramétrable. Les 6 types de sources sont chargés.
- **Constitution (sections 4 et 5)** : normalisation des numéros, entonnoir avec les rejets par motif, filtre FO B2B « APPEL DEST. », dédoublonnage, exclusion par le DEJA SONDE (45 jours) et par les numéros PERMANENT. Un groupe sans KCRP bloque le lancement. Quotas Q = min(arrondi(V), D), ajustement manuel contrôlé, validation en une seule transaction, annulation, graine aléatoire conservée.
- **Les cinq campagnes (lot 3)** :
  - À chaud : créations J-1, lignes service × site, échantillon complété jusqu'à la capacité au prorata du jour, le site HV ne recevant que son échantillon (5.8) ;
  - SVI : export Bigdata J-1, identification ABANDON, AVEC SORTIE ou GLOBALE, planchers puis services jusqu'à la capacité, manque redistribué (5.9) ;
  - Dimelo : tickets digitaux et e-mail joints aux interventions Dimelo, canal dimelo_sdk renommé WhatsApp, un client par numéro et par canal, tous les éligibles ;
  - OE : créations de la semaine précédente dont le motif contient le mot « OE », volume choisi au lancement.
- **Communs aux cinq campagnes** :
  - contrôle de complétude avant le calcul ;
  - capacité ou volume modifiables pour un seul lancement (5.6) ;
  - ajustement de la grille, avec un total égal à la capacité au chaud et au SVI ;
  - suivi de la majoration sur la calculette ;
  - rejeu du tirage à l'identique pour audit (A-13) ;
  - préparation automatique du lancement de la veille, que l'on active dans la fiche de campagne ; la validation reste humaine (A-11).
- **Questionnaires (lot 2, module B)** :
  - un éditeur visuel, sans JSON (B-01) : sections et questions à ajouter, réordonner et déplacer, 8 types de questions, indicateur CSAT, NPS ou FCR, textes en français et en bambara, commentaire libre ;
  - un constructeur de conditions (B-02, B-14) qui interdit de dépendre d'une question placée après ;
  - une prévisualisation en direct avec une entrée fictive, et un mode JSON avancé ;
  - le cycle de vie brouillon, publié, archivé (B-05), avec publication et archivage réservés au responsable ; un lancement garde la version en vigueur à sa validation ;
  - plusieurs questionnaires par campagne, un par base au SVI : chaque entrée reçoit celui de sa base (B-09) ;
  - la duplication indépendante vers n'importe quelle campagne (B-08) ;
  - un écran « Référentiels » (B-07, B-12) : échelles avec rang pour le CSAT, listes longues à coller depuis Excel, avec recherche par mots et choix « Autre » à préciser obligatoirement, bibliothèque de questions ;
  - les 6 questionnaires fournis par le métier reconstruits et publiés : chaud, OE (copie indépendante du chaud), Dimelo, SVI GLOBALE, ABANDON et AVEC SORTIE, en plus du Backoffice du froid. Les 4 campagnes correspondantes sont créées, leurs lancements arrivent au lot 3.
- **File d'appel et poste agent (sections 7 à 9)** : bouton « Suivant » avec l'ordre de priorité de la section 7.2, réservation verrouillée sans double attribution, « J'appelle », issues en un clic, raccourcis Alt+N, Alt+A et Alt+1 à 8. Tentatives et délais paramétrables, rappels réservés 15 minutes à l'agent qui les a promis, sauvegarde automatique et locale en cas de coupure, contrôles des issues trop rapides, expiration à la date limite, effets sur le DEJA SONDE et les PERMANENT.
- **Supervision (lot 4, module E)** :
  - **alertes (10.3)** : calculées toutes les 5 minutes et affichées dans un bandeau sur les écrans de suivi. Elles signalent une ligne en retard, une file bientôt vide, des rappels en souffrance, une joignabilité anormale, des issues suspectes (issues trop rapides, agent dont le taux de non-joints dépasse de 15 points celui de son équipe) et des données manquantes à 9 h. Une alerte dont la cause a disparu se résout seule ;
  - **relecture des questionnaires (10.4)** : 5 % par agent tirés au hasard, plus tous les questionnaires anormalement courts. Le résultat est « conforme » ou « à vérifier » ; la correction d'une réponse demande un motif, et la valeur saisie par l'agent reste visible ;
  - **contre-appels de contrôle (8.1)** : un échantillon de clients déclarés « Sondé » ou « Injoignable » est tiré, et le résultat est noté sur l'entrée ;
  - **signalements des agents au superviseur (D-10)** ;
  - **portefeuilles (7.1)** : un lot d'entrées réservé à un agent, qui les traite dans l'ordre de son choix ;
  - **affectation manuelle et réaffectation** des entrées et rappels d'un agent absent ;
  - **fiche de n'importe quelle entrée** : ticket, tentatives, réponses, contrôles ;
  - **vue équipe** avec le temps passé dans chaque statut (D-05) ;
  - **vue lancement** comparant joignabilité et refus à la moyenne des 30 derniers jours ;
  - pause et priorité d'un lancement.
- **Reporting (lot 5, module F)** :
  - indicateurs de la section 11.1 (joignabilité, complétion, réussite, refus, tentatives par sondé, délai ticket → sondage, CSAT, DSAT, NPS, FCR), calculés à partir des réponses rattachées à un indicateur ;
  - filtres sur tous les axes de la section 11.2 ;
  - comparaison avec la période précédente, évolution jour par jour (courbe) et mois par mois ;
  - suivi COPC avec projection de fin de mois, productivité des agents, verbatims avec recherche ;
  - export Excel ou CSV de chaque tableau, filtres appliqués ;
  - pour un mois, le raccourci « Mois » des filtres puis « Tout le tableau de bord » (le rapport mensuel figé a été retiré : il ignorait le périmètre) ;
  - causes d'insatisfaction (menu à part) : clients dont la CSAT, le NPS ou le FCR est alarmant, analysés par indicateur sur une arborescence de 5 niveaux propre à chaque campagne (arbre dépliable, recherche, glisser-déposer), avec export ;
  - périmètre du rôle appliqué par le serveur : un superviseur voit son équipe, un agent ses chiffres, et le lecteur ne voit jamais de numéro, y compris dans les verbatims et les exports.
- **Conservation des données (3.3)** :
  - export à la demande, sur n'importe quelle période et pour une ou plusieurs campagnes, dans un ZIP : un classeur par lancement (une feuille par base, plus les tentatives, les réponses et la grille de quotas), un par campagne pour le DEJA SONDE, un par type de source ;
  - mode « exporter puis libérer l'outil » : la suppression n'a lieu que si les comptes de lignes concordent, sinon elle est annulée et l'administrateur alerté ;
  - restent toujours le DEJA SONDE récent, les PERMANENT et les indicateurs mensuels ; les sources ne sont supprimées que si toutes les campagnes sont cochées ;
  - chaque export reste téléchargeable 30 jours et est tracé dans un historique.
- **Modèles de campagne et sources déclarables (évolutions)** :
  - une source se **déclare** depuis l'écran « Données sources » : nom, mots du nom de fichier, colonnes reconnues, colonne de date, clé de jointure. Les fichiers sont reconnus par leur signature de colonnes ;
  - un **modèle de campagne** décrit le déroulé en étapes (sources et fenêtre, jointure, champs calculés, découpage en lignes de quota, filtres, données gardées, dimensionnement) ; il est versionné (brouillon, publié, archivé) et se teste « à blanc » sur les données chargées ;
  - les cinq campagnes historiques sont devenues des modèles système, avec un résultat identique à l'ancien moteur (vérifié par test) ;
  - chaque lancement garde une copie du modèle utilisé : le rejeu reste identique même si le modèle change.
- **Sites et droits (évolutions)** :
  - **sites** : un site à vision globale voit et gère tout ; les autres gèrent leurs campagnes. Un lancement validé est traité par le site **exécutant par défaut** (« Appel sortant »), sauf exception fixée sur la campagne ; le gestionnaire peut le réassigner à un autre site. Le **distributeur** du site exécutant le confie ensuite à une ou plusieurs de ses équipes, avec un lot d'entrées par équipe, que chaque superviseur répartit entre ses agents (menus « Distribution » et « Équipes »). Le site qui gère la campagne suit ses lancements en temps réel, agents du site exécutant compris, sans les gérer ;
  - **matrice des droits** façon QUALITUS : permissions `module.action` regroupées en modules, profils système (identiques aux droits d'avant, vérifié route par route) et profils personnalisés ; seul l'administrateur modifie la matrice ;
  - **droits par utilisateur** : hériter, autoriser ou refuser une permission, avec date d'expiration et motif (intérim, remplacement).
- **Questionnaires (évolutions)** :
  - **règles de cohérence** entre questions (« si … alors … », conditions combinées en groupes ET / OU imbriqués) : *bloquante* (« Sondé » impossible tant que l'agent n'a pas corrigé) ou *avertissement* (l'agent justifie ; la justification est gardée et le sondage part en relecture). Le serveur revérifie à l'issue, et une correction du superviseur ne peut pas créer de contradiction bloquante ;
  - l'éditeur **détecte les contradictions** entre règles ; une contradiction qui rend le questionnaire impossible à terminer bloque la publication. Droit dédié : `questionnaires.regles_coherence` ;
  - un **commentaire facultatif** est proposé sur chaque question, sauf le texte libre ;
  - une **réponse peut appeler un commentaire** (facultatif, demandé ou obligatoire), avec une invite en français et en bambara.
- **Export « Sondages complets »** : une ligne par client sondé, une feuille par questionnaire : contexte du ticket, déroulé des appels, réponses en libellés avec précision et commentaires, corrections (valeur de l'agent et motif), justifications de cohérence, relecture et contre-appel, avec l'état des contrôles et l'option « contrôles terminés seulement ». Depuis la page d'un lancement ou depuis Reporting (filtres appliqués) ; numéros en clair, comme à l'écran ; export journalisé.
- **Tout le tableau de bord en un export** : le bouton « Tout le tableau de bord », en haut à droite du Reporting, télécharge un classeur qui suit les filtres : filtres appliqués, synthèse avec comparaison, jour par jour, mois par mois, une feuille par axe, COPC, agents et verbatims.
- **Filtres du reporting en cascade** : chaque liste ne propose que les valeurs qui existent avec les autres filtres choisis (par exemple les conseillers des tickets du lancement choisi), avec le nombre d'entrées ; les agents proposés sont ceux qui ont traité ces entrées.
- **Supervision clarifiée** : un onglet **Contrôles** réunit relectures et contre-appels, avec compteurs et filtres, dans un vocabulaire unique (Non relu, Conforme, Anomalie à traiter, Corrigé, Anomalie close ; À contre-appeler, Confirmé, Non confirmé, Client injoignable). Une anomalie se corrige, se clôt avec un commentaire, ou se tranche par un contre-appel. Le contre-appel a trois issues (Confirmé, Non confirmé, À rappeler) ; au-delà du nombre d'essais paramétré (2 par défaut), le client est « injoignable ». Les lancements clôturés restent suivis en Supervision jusqu'à la purge. Les **signalements des agents** se traitent depuis la fiche avec un formulaire (suite donnée et ce qui a été fait) ; les **alertes automatiques sur les appels** ont leur propre onglet, avec « marquer comme vue ».
- **Sécurité** : JWT de 15 minutes et cookie de rafraîchissement HttpOnly de 8 heures avec rotation, verrouillage après 5 échecs, déconnexion après 30 minutes d'inactivité, contrôle des droits côté serveur, journal d'audit. Les numéros sont en clair pour tous les profils, à l'écran comme dans les exports ; l'administrateur peut encore les masquer pour un profil ou un compte en retirant « Voir les numéros des clients en clair » dans la matrice des droits.

## Tests

```bash
cd backend
python -m venv .venv && .venv/Scripts/pip install -r requirements.txt   # sous Linux : .venv/bin/pip
.venv/Scripts/python -m pytest
```

Les 143 tests reprennent les exemples chiffrés et les critères de recette du cahier des charges : normalisation, exclusion à 44 et 46 jours, grilles chaud (700) et SVI (planchers, 13 manquants redistribués), logique conditionnelle et conditions relevées dans les questionnaires du métier, « Autre » à préciser, versions et droits de publication, duplication, bases SVI, parcours complets du froid, du chaud, du SVI, de Dimelo et de l'OE, alertes, relectures, corrections, contre-appels, signalements et portefeuilles, CSAT et FCR identiques au calcul à la main, droits du lecteur, exports, conservation avec suppression contrôlée, 3 tentatives puis « Injoignable », sécurité.
S'y ajoutent, pour les évolutions : la comparaison de chaque campagne historique avec une copie figée de l'ancien moteur (`tests/reference/ancien_moteur.py`), l'équivalence des droits route par route avec l'ancien contrôle par rôle (`tests/reference/droits_par_route.json`), les sites de bout en bout, les règles de cohérence (poste, serveur, contradictions), l'export « Sondages complets », les filtres en cascade et le cycle des anomalies.

Mesures faites sur la pile Docker de développement :

- 200 000 lignes chargées en 70 s (objectif : moins de 2 minutes) ;
- « Suivant » répond en 50 ms pour un appel isolé ;
- 100 agents qui cliquent en même temps reçoivent 100 entrées distinctes (`backend/scripts/test_charge.py`). Dans ce cas, la médiane monte à 2,3 s avec 4 workers.

## Points à reprendre avec le métier

- Les textes des 7 questionnaires ont été reconstruits à partir de la liste des questions de la section 6.4. Ils sont à aligner sur les questionnaires officiels, et la version en bambara est à saisir : l'éditeur signale « bm ? » sur chaque question à traduire.
- La liste « Motifs de contact SVI (provisoire) » ne compte que 24 motifs. La liste officielle d'environ 140 motifs se colle dans Référentiels → Listes longues, puis se recharge dans la question Q2 des trois questionnaires SVI (en créant une nouvelle version).
- Le délai « le lendemain, à une autre plage horaire » après la 2e tentative est réglé à 26 heures. Il reste modifiable dans la fiche de campagne.
- Les règles de cohérence d'exemple (À chaud, OE, Dimelo) et les commentaires demandés sur certaines réponses sont marqués « à valider métier » dans des brouillons : à relire, ajuster et publier par le responsable des campagnes.
- La campagne Max It est un exemple fictif (source, colonnes, découpage par canal et questions inventés) : elle illustre la méthode, pas la vraie campagne.

## Suite (lot 6)

Lot 6 (option) : rapprochement avec les journaux d'appels du standard, selon ce que le standard peut fournir.
