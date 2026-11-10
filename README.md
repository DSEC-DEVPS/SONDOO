# SONDOO – Plateforme de gestion des sondages clients

Application construite à partir du *Cahier des charges – Plateforme de gestion des sondages clients*.
Livraisons faites : **lots 0 et 1** (le socle et la campagne **À froid** de bout en bout), **lot 2** (questionnaires complets) **lot 3** (les cinq campagnes tournent dans SONDOO) **lot 4** (supervision) et **lot 5** (reporting et conservation des données).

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

- **Dans le navigateur (Adminer)** : `docker compose --profile outils up -d adminer`, puis <http://localhost:8081>.
  Système `MySQL`, serveur `mysql`, utilisateur `sondoo`, mot de passe = `SONDOO_MYSQL_PASSWORD` du fichier `.env`, base `sondoo`.
- **Avec un client (DBeaver, MySQL Workbench…)** : hôte `127.0.0.1`, port `3307` (variable `SONDOO_MYSQL_PORT`), mêmes identifiants.

Adminer s'arrête avec `docker compose stop adminer` ; il ne démarre jamais avec un simple `docker compose up`.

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
  - indicateurs de la section 11.1 (joignabilité, complétion, réussite, refus, tentatives par sondé, délai ticket → sondage, CSAT, NPS, FCR), calculés à partir des réponses rattachées à un indicateur ;
  - filtres sur tous les axes de la section 11.2 ;
  - comparaison avec la période précédente, évolution jour par jour (courbe) et mois par mois ;
  - suivi COPC avec projection de fin de mois, productivité des agents, verbatims avec recherche ;
  - export Excel ou CSV de chaque tableau, filtres appliqués ;
  - rapport mensuel produit le 1er du mois ;
  - clients très insatisfaits remontés au gestionnaire (F-06) ;
  - périmètre du rôle appliqué par le serveur : un superviseur voit son équipe, un agent ses chiffres, et le lecteur ne voit jamais de numéro, y compris dans les verbatims et les exports.
- **Conservation des données (3.3)** :
  - export à la demande, sur n'importe quelle période et pour une ou plusieurs campagnes, dans un ZIP : un classeur par lancement (une feuille par base, plus les tentatives, les réponses et la grille de quotas), un par campagne pour le DEJA SONDE, un par type de source ;
  - mode « exporter puis libérer l'outil » : la suppression n'a lieu que si les comptes de lignes concordent, sinon elle est annulée et l'administrateur alerté ;
  - restent toujours le DEJA SONDE récent, les PERMANENT et les indicateurs mensuels ; les sources ne sont supprimées que si toutes les campagnes sont cochées ;
  - chaque export reste téléchargeable 30 jours et est tracé dans un historique.
- **Sécurité** : JWT de 15 minutes et cookie de rafraîchissement HttpOnly de 8 heures avec rotation, verrouillage après 5 échecs, déconnexion après 30 minutes d'inactivité, contrôle des droits côté serveur, numéros masqués pour les rôles qui n'en ont pas besoin, journal d'audit.

## Tests

```bash
cd backend
python -m venv .venv && .venv/Scripts/pip install -r requirements.txt   # sous Linux : .venv/bin/pip
.venv/Scripts/python -m pytest
```

Les 63 tests reprennent les exemples chiffrés et les critères de recette du cahier des charges : normalisation, exclusion à 44 et 46 jours, grilles chaud (700) et SVI (planchers, 13 manquants redistribués), logique conditionnelle et conditions relevées dans les questionnaires du métier, « Autre » à préciser, versions et droits de publication, duplication, bases SVI, parcours complets du froid, du chaud, du SVI, de Dimelo et de l'OE, alertes, relectures, corrections, contre-appels, signalements et portefeuilles, CSAT et FCR identiques au calcul à la main, droits du lecteur, exports, conservation avec suppression contrôlée, 3 tentatives puis « Injoignable », sécurité.

Mesures faites sur la pile Docker de développement :

- 200 000 lignes chargées en 70 s (objectif : moins de 2 minutes) ;
- « Suivant » répond en 50 ms pour un appel isolé ;
- 100 agents qui cliquent en même temps reçoivent 100 entrées distinctes (`backend/scripts/test_charge.py`). Dans ce cas, la médiane monte à 2,3 s avec 4 workers.

## Points à reprendre avec le métier

- Les textes des 7 questionnaires ont été reconstruits à partir de la liste des questions de la section 6.4. Ils sont à aligner sur les questionnaires officiels, et la version en bambara est à saisir : l'éditeur signale « bm ? » sur chaque question à traduire.
- La liste « Motifs de contact SVI (provisoire) » ne compte que 24 motifs. La liste officielle d'environ 140 motifs se colle dans Référentiels → Listes longues, puis se recharge dans la question Q2 des trois questionnaires SVI (en créant une nouvelle version).
- Le délai « le lendemain, à une autre plage horaire » après la 2e tentative est réglé à 26 heures. Il reste modifiable dans la fiche de campagne.

## Suite (lot 6)

Lot 6 (option) : rapprochement avec les journaux d'appels du standard, selon ce que le standard peut fournir.
