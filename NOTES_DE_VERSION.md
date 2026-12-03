# SONDOO – Notes de version : évolutions de novembre 2026

Livraison unique regroupant sept chantiers, faite sur le code reçu (`SONDOO.zip`).
Migrations : **0005 à 0013**, appliquées automatiquement au démarrage de l'API, suivies d'un complément des données de référence (`app.seed`) qui ne modifie rien d'existant.
Sauvegardez la base avant de mettre à jour.

Vérifications faites :
- **Tests automatiques** : 143 tests passent, contre 63 au départ.
- **Migrations sur MariaDB 10.11** :
  - la base de départ est au schéma reçu (0004), avec un lancement validé par l'ancien code ;
  - les migrations ont été appliquées, annulées, puis réappliquées ;
  - après migration, le lancement est relisible et son rejeu est identique ;
  - `alembic check` confirme que le schéma correspond exactement aux modèles.
- **Captures d'écran** : chaque écran ajouté ou modifié a été capturé.

---

## Livraison 1 – Adminer

Adminer démarre avec `docker compose up -d`, sur <http://localhost:8081>. Il n'est joignable que depuis le poste qui fait tourner Docker. Le mode d'emploi est dans le README.

---

## Chantier 1 – Sources déclarables et modèles de campagne

**Pourquoi.** Ajouter une campagne (Max It, par exemple) demandait jusqu'ici d'écrire du code.

**Ce qui change**
- **Sources déclarables** (écran « Données sources ») :
  - on déclare une source avec son nom, les mots de son nom de fichier, ses colonnes, sa colonne de date et sa clé ;
  - un fichier est reconnu par sa signature de colonnes ; la signature la plus précise l'emporte, puis le nom de fichier départage ;
  - les données arrivent dans une table générique, avec le même chargement idempotent que les sources historiques ;
  - elles sont comprises dans les exports et la purge de conservation.
- **Modèles de campagne** (écran « Modèles de campagne ») :
  - un modèle décrit un déroulé en 7 étapes : sources et fenêtre, jointure, champs calculés, découpage en lignes de quota, filtres, données gardées, dimensionnement ;
  - le découpage se fait par table de correspondance ou par règles ordonnées. Le dimensionnement suit l'une de ces stratégies : échantillon, capacité au prorata, planchers puis capacité, tous les éligibles, volume choisi ;
  - les versions passent par brouillon, publié et archivé. Un « aperçu à blanc » montre ce que donnerait un lancement sur les données chargées, et un mode JSON avancé reste disponible.
- **Campagnes historiques** : les cinq campagnes (À froid, À chaud, SVI, Dimelo, OE) sont devenues des **modèles système**. Leurs réglages restent dans la fiche de campagne.
- **Rejeu** : chaque lancement garde une copie du modèle utilisé. Le rejeu reste donc identique même si le modèle change ensuite.

**Non-régression.** Une copie figée de l'ancien moteur (`tests/reference/ancien_moteur.py`) est comparée au nouveau moteur pour chaque campagne. Les candidats retenus, les rejets par motif et les grilles sont identiques. Seule différence : l'ancien code ne triait pas les retenus, donc la comparaison se fait sur des listes triées.

**Exemple Max It.** Lancez `python scripts/exemple_max_it.py`. Le script crée la source, le modèle, la campagne et le questionnaire, uniquement par configuration.

**Hypothèses**
- Max It est **fictif**, faute d'éléments métier : colonnes, découpage par canal et questions sont inventés.
- La calculette COPC reste propre aux modèles qui en déclarent une (À froid, À chaud, SVI).

**Performances mesurées**
- Chargement de 200 000 lignes d'une source déclarée : 29 s.
- Calcul d'un lancement sur ces données : 19 s.

---

## Chantier 2 – Sites, assignation des lancements et matrice des droits

**Sites** (Administration → Sites)
- **Rôles des sites** :
  - le **site à vision globale** voit et gère toutes les campagnes ;
  - un **site ordinaire** gère ses propres campagnes ;
  - le **site exécutant par défaut** (« Appel sortant », par exemple) reçoit les lancements validés.
- **Exception par campagne** : la fiche de campagne peut désigner un autre site exécutant.
- **Réassignation** : depuis la page du lancement, le gestionnaire choisit le site exécutant et une ou plusieurs de ses équipes. Un site peut exécuter autant de lancements qu'on lui en confie.
- **Suivi** : le site gestionnaire suit ses lancements en temps réel, y compris les agents du site exécutant, sans les gérer.
- **Effets de bord traités** :
  - à une réassignation, les entrées réservées par des agents qui ne traitent plus le lancement retournent dans la file, et leur tentative ouverte est close et tracée ;
  - quand un agent change d'équipe ou de site, ses réservations sont libérées ;
  - une équipe appartient à un seul site ;
  - un site ne peut pas être désactivé tant qu'il porte des campagnes, des lancements ouverts ou des comptes ;
  - il y a toujours exactement un site exécutant par défaut et au moins un site à vision globale.

**Matrice des droits** (Administration → Droits), à la manière de QUALITUS
- **Permissions** : des permissions `module.action` regroupées en modules.
- **Profils** : 6 profils système, qui reproduisent **exactement** les droits d'avant (contrôlé route par route par `tests/reference/droits_par_route.json`), et des profils personnalisés, créés par copie.
- **Droits par utilisateur** : chaque permission peut être héritée du profil, autorisée ou refusée. Une dérogation peut avoir une date d'expiration et un motif, par exemple pour un intérim.
- **Qui modifie** : seul l'administrateur modifie la matrice. Le profil d'un compte doit être de la même famille que son rôle.
- **Nouvelles permissions** : celles qu'apportent les chantiers suivants sont accordées une seule fois aux profils système par défaut. Elles restent ensuite modifiables dans la matrice.

**Mise à jour d'une base existante.** Un site « Siège » (vision globale et exécutant par défaut) est créé, et tout ce qui existait lui est rattaché. Rien ne change pour les utilisateurs tant que l'administrateur ne crée pas d'autres sites.

---

## Chantier 3 – Moteur de questionnaires

- **Règles de cohérence** (onglet « Règles de cohérence » de l'éditeur) :
  - une règle se lit « si … alors … » ;
  - une règle **bloquante** désactive « Sondé » tant que les réponses se contredisent. Le serveur refuse aussi l'issue ;
  - un **avertissement** demande à l'agent une justification d'au moins 5 caractères. La justification est gardée avec le sondage, qui part en relecture avec la raison « Incohérence justifiée par l'agent » ;
  - une règle ne s'applique que lorsque toutes ses questions sont visibles et répondues ;
  - le serveur revérifie les règles à l'issue, quoi que le poste ait affiché ;
  - une correction du superviseur ne peut pas créer de contradiction bloquante.
- **Détection des contradictions** dans l'éditeur :
  - elle signale les réponses rendues impossibles, les règles qui ne se déclenchent jamais et les règles toujours violées ;
  - une contradiction qui empêche de terminer le questionnaire **bloque la publication** ;
  - les questions de texte libre ou de date ne sont pas analysables : elles sont seulement vérifiées pendant la saisie.
- **Prévisualisation** : elle applique les règles comme le poste agent, ce qui permet d'essayer une règle avant de la publier.
- **Commentaires** :
  - un commentaire facultatif est proposé sur **toutes** les questions, sauf le texte libre ;
  - une **réponse** peut appeler un commentaire facultatif, demandé ou obligatoire, avec une invite en français et en bambara. Un commentaire « obligatoire » bloque « Sondé » ; un commentaire « demandé » le rappelle sans bloquer.
- **Nouvelle permission** : `questionnaires.regles_coherence`, accordée par défaut au responsable des campagnes. Sans elle, un brouillon se modifie, mais pas ses règles.
- **Exemples « à valider métier »** :
  - À chaud, OE et Dimelo : les exemples sont proposés dans un **brouillon v2** et ne sont jamais publiés d'office. Les versions publiées ne changent pas ;
  - Max It (fictif) : les exemples sont publiés directement.
- **Migration 0007** : `reponse.commentaires_choix` et la table `justification_coherence`.

---

## Chantier 4 – Export « Sondages complets »

- **Contenu** : un fichier Excel, avec **uniquement les sondés**, une ligne par sondé et une feuille par questionnaire. Les versions successives d'un même questionnaire partagent une feuille.
- **Colonnes** :
  - le contexte : campagne, lancement, ligne de quota, numéro et données du ticket ;
  - le déroulé : date du sondage, agent sondeur, appels passés, historique des appels avec les alertes, durée, région, langue et version du questionnaire ;
  - une colonne par question (libellé de la question en en-tête, libellés des réponses), plus la précision « Autre », le commentaire de la question et le commentaire de la réponse ;
  - les corrections du superviseur : la valeur saisie par l'agent et le motif ;
  - les justifications de cohérence, la relecture et le contre-appel.
  - Les colonnes facultatives n'apparaissent que si elles servent.
- **Où le trouver** : page du lancement (bouton « Exporter les sondages complets ») et Reporting, où l'export suit les filtres.
- **Droits** :
  - nouvelle permission `reporting.sondages_complets`, accordée par défaut au gestionnaire, au responsable, au superviseur et au lecteur ;
  - les numéros apparaissent en clair, comme à l'écran (voir « Numéros en clair pour tous » plus bas) ;
  - le périmètre du rôle et du site est appliqué ;
  - chaque export est journalisé.

---

## Chantier 5 – Filtres du reporting en cascade

- **Calcul des listes** : chaque liste est calculée sur les entrées terminées qui respectent les **autres** filtres choisis. Par exemple, la liste des conseillers ne montre que ceux des tickets du lancement choisi.
- **Comptes** : chaque valeur affiche son nombre d'entrées. Les choix impossibles disparaissent.
- **Agents proposés** : seulement ceux qui ont réellement traité des entrées du périmètre.
- **Valeur déjà choisie** : elle reste dans sa liste même si elle ne donne plus rien, pour ne pas changer sous les yeux de l'utilisateur.

---

## Chantier 6 – Supervision clarifiée

- **Vocabulaire unique**, le même à l'écran, dans les exports et dans le journal :
  - relecture : Non relu, Conforme, Anomalie à traiter, Corrigé, Anomalie close ;
  - contre-appel : À rappeler, Confirmé, Non confirmé, Client injoignable.
- **Onglet Contrôles** : il réunit relectures et contre-appels, avec des compteurs cliquables par état et des filtres par type, état, agent, raison et lancement. Le tirage des contre-appels se fait au même endroit.
- **Suite d'une anomalie** : on corrige une réponse (l'anomalie passe à « Corrigé », avec le motif), ou on clôt l'anomalie avec un commentaire obligatoire. L'anomalie relevée reste lisible à côté de sa suite. Les transitions impossibles sont refusées, par exemple noter un contrôle déjà clos.
- **Signalements des agents** : ils sont séparés des alertes automatiques et se traitent depuis la fiche de l'entrée. Le formulaire demande la suite donnée (client rappelé, données corrigées, transmis au service, agent accompagné, classé sans suite) et ce qui a été fait. Le périmètre de l'équipe est contrôlé.
- **Alertes sur les appels** (issue trop rapide, appel abandonné, entrée reprise par une autre équipe) : elles ont un onglet à part, avec « Marquer comme vue » et « Tout marquer comme vu ».
- **Migration 0008** : suite d'une anomalie sur `controle`, marque « vue » sur `tentative`, suite donnée sur `signalement`.

---

## Numéros en clair pour tous (demande du 29 novembre)

- Les numéros des clients apparaissent **en clair pour toute personne qui a accès à un écran ou à un export**, lecteur compris : colonne « Numéro », numéros cités dans les commentaires, verbatims, contre-appels, suivi des clients.
- Techniquement, la permission « Voir les numéros des clients en clair » (`reporting.voir_numeros`) est désormais donnée **par défaut à tous les profils**. Sur une installation existante, elle est accordée **une seule fois** au démarrage à tous les profils, personnalisés compris.
- Le masquage reste disponible si un jour il le faut : l'administrateur retire cette permission à un profil, ou à un compte par dérogation, dans la matrice des droits. Un retrait fait dans l'écran n'est jamais annulé au démarrage suivant.

---

## Tout le tableau de bord en un export (demande du 29 novembre)

- Un bouton **« Tout exporter »** en haut du Reporting télécharge un seul classeur Excel qui suit les filtres en cours. Il contient :
  - **Filtres** : les filtres appliqués et la période de comparaison ;
  - **Synthèse** : chaque indicateur sur la période, sur la période précédente, et l'écart (en points pour les pourcentages) ;
  - **Jour par jour** et **Mois par mois** : tous les indicateurs. La série mensuelle ne se filtre que par campagne ; avec d'autres filtres, la feuille l'explique ;
  - **une feuille par axe** : campagne, lancement, ligne, service, site, groupe, conseiller, motif, canal, agent ;
  - **COPC** du mois de fin de période, **Agents** (productivité) et **Verbatims**.
- Le périmètre et les droits de l'utilisateur s'appliquent, comme à l'écran, et l'export est journalisé. Les exports tableau par tableau restent disponibles.

---

## Conditions combinées dans les règles de cohérence (demande du 29 novembre)

- « Si » et « Alors » se construisent en **groupes** : chaque groupe lie ses conditions par **ET** (toutes) ou par **OU** (au moins une), et peut contenir des sous-groupes, sur 3 niveaux au plus. Exemple : *Si (Q1 est « Très satisfait » ou « Satisfait ») et (Q5 est « Insatisfaisante » ou « Très insatisfaisante » ou Q4 est « Difficile » ou « Très difficile »), alors Q2 est « Oui »*.
- Les opérateurs s'appellent « est l'une de » et « n'est aucune de », avec les réponses en cases à cocher. La phrase de relecture place les parenthèses.
- Le format des règles, le moteur et la vérification côté serveur ne changent pas ; les règles existantes s'ouvrent telles quelles. Le serveur refuse un groupe vide et plus de 3 niveaux d'imbrication.
- Vérifié : 3 000 règles imbriquées tirées au hasard donnent le même résultat sur le poste agent et sur le serveur.

---

## Supervision des lancements clôturés, contre-appels, DSAT et courbe (demande du 2 décembre)

**Lancements clôturés encore suivis**
- Les filtres Contrôles, Signalements et Alertes, et le tirage des contre-appels, proposent les lancements **en cours** et les lancements **clôturés** dont les données ne sont pas encore purgées, rangés en deux groupes, avec « · clôturé le jj/mm ».
- La page d'un lancement affiche une carte **Contrôles** (compteurs par état, signalements à traiter, alertes à voir) et un lien « Ouvrir dans la Supervision » filtré sur ce lancement. L'onglet Équipe et les portefeuilles ne changent pas.

**Contre-appel simplifié**
- Trois issues : **Confirmé**, **Non confirmé** (commentaire obligatoire), **À rappeler** (pas de réponse, ou le client demande d'être rappelé plus tard ; date de rappel facultative).
- Chaque « À rappeler » compte un essai. Au nombre d'essais fixé dans Paramètres (« Relecture et contre-appels », 2 par défaut, de 1 à 5), le contre-appel se termine en **Client injoignable**.
- Un contre-appel non encore noté s'affiche « À contre-appeler ».
- **Non confirmé** met la relecture de l'entrée en **Anomalie à traiter**, avec le commentaire (une relecture est créée si l'entrée n'en avait pas).
- Depuis une anomalie, on peut la corriger, la clore, ou **Demander un contre-appel**. Un **Confirmé** sur ce contre-appel clôt l'anomalie automatiquement. Un client déjà contre-appelé n'est pas rappelé une seconde fois.
- Un contrôle terminé n'est jamais rouvert à la main.

**Export « Sondages complets »**
- Nouvelle colonne **État des contrôles** (Aucun contrôle, Contrôle en cours, Terminé : …) et colonnes « Contre-appel : essais » et « Contre-appel demandé pour une anomalie ».
- Option **contrôles terminés seulement**, depuis la page du lancement et depuis Reporting.
- Une première feuille **Export** indique la date, l'auteur, les filtres, le nombre de sondages et combien ont encore un contrôle en cours.

**DSAT**
- DSAT = part des notes 1 et 2 (Insatisfait, Très insatisfait), sur la même base que le CSAT. Elle figure dans les tuiles, la courbe, le mois par mois, les axes et les exports.

**Courbe des tendances**
- Taille réelle, graduations rondes (0 à 100 % pour les taux), pas **Jour / Semaine / Mois** (choisi selon la période ; Mois seulement sans filtre autre que la campagne), barres grises du volume, infobulle, message quand il n'y a rien à tracer.
- Les points sont reliés sans trou : une période sans donnée est sautée, une vraie valeur 0 est tracée à 0.

**Migration 0009** : nombre d'essais, date de rappel et lien vers l'anomalie sur les contrôles ; compteur DSAT mensuel. Les contre-appels déjà « injoignables » reçoivent 1 essai. Testée sur MariaDB (appliquée, annulée, réappliquée ; `alembic check` sans écart).

---

## Indicateurs, verbatims et liste des lancements (demande du 2 décembre, suite)

**Une question par indicateur**
- Dans un questionnaire, chaque indicateur (CSAT, NPS, FCR) est porté par une seule question. L'éditeur grise l'indicateur déjà pris (« déjà sur Q1 ») ; l'enregistrement et la publication refusent un doublon avec un message clair. Dupliquer une question ou l'ajouter depuis la bibliothèque ne recopie pas un indicateur déjà porté.
- Aucun questionnaire existant n'est concerné : tous ont au plus une question par indicateur.

**Verbatims**
- Une colonne par indicateur : **CSAT** (libellé de la réponse), **NPS** (note et catégorie, par exemple « 4 · détracteur »), **FCR** (Oui / Non), à l'écran et dans les exports. La colonne reste vide si le questionnaire n'a pas l'indicateur. La DSAT se lit dans la colonne CSAT (notes 1 et 2).
- Filtre par indicateur : CSAT insatisfaits (DSAT) ou satisfaits, NPS détracteurs (0–6) ou promoteurs (9–10), FCR non résolus ou résolus. Il fonctionne pour une campagne sans CSAT (Max It).
- **Correction** : le commentaire demandé sur une réponse précise (« Commentaire sur « Non » ») n'apparaissait pas dans les verbatims. Il y figure désormais, avec « sur « Non » » à côté de la question.

**Page Lancements**
- Filtres : date de référence du … au …, statut, site (gestionnaire ou exécutant). Les choix proposés viennent des seuls lancements que l'utilisateur voit : un site sans vision globale ne découvre ni d'autres sites ni d'autres statuts. Le filtre Statut est toujours affiché ; le filtre Site l'est pour la vision globale (et l'administrateur), ou dès que l'utilisateur voit des lancements de plus d'un site.
- Pagination par 10, avec le total. La limite cachée des 100 derniers lancements disparaît.
- Un clic sur la ligne ouvre le lancement (Ctrl ou clic molette : nouvel onglet). Filtres et page sont gardés dans l'adresse.

**Détail d'un lancement, entrées par statut**
- Pagination par 10 pour chaque statut ; la limite cachée de 1 000 entrées disparaît.
- La ligne de l'entrée ouverte dans la fiche reste surlignée (barre orange), y compris après une modification ou un rafraîchissement.

---

## Exports du Reporting simplifiés (demande du 2 décembre, suite)

- **Rapports mensuels retirés** : ils reprenaient une partie de « Tout exporter », calculée pour toute l'entreprise sans tenir compte du périmètre ni du droit sur les numéros. L'onglet, la production automatique du 1er du mois et les droits « Voir / Produire un rapport mensuel » disparaissent ; la **migration 0010** efface les rapports déjà produits et ces deux droits de la matrice.
- **Raccourci « Mois »** dans les filtres : il règle la période du 1er au dernier jour du mois. « Tout le tableau de bord » donne alors l'équivalent complet de l'ancien rapport, dans le périmètre de chacun.
- **Boutons d'export** regroupés en haut à droite de la page, sous « Exporter en Excel, selon les filtres » : « Tout le tableau de bord » et « Sondages complets » (avec l'option « contrôles terminés seulement » juste dessous). Les filtres ne portent plus que les filtres.
- **Libérer l'outil** : en mode « Exporter puis libérer », l'écran Conservation rappelle que seuls les indicateurs mensuels resteront calculables, et recommande de faire « Tout le tableau de bord » sur chaque mois concerné avant de supprimer.

---

## Comptes, équipes par site et distribution des lancements (demande du 3 décembre, suite)

**Comptes (Administration › Comptes)**
- Recherche (identifiant, nom, matricule), filtres site, profil, équipe (ou « sans équipe »), état ; pagination par 20 ; filtres gardés dans l'adresse.
- **Périmètre appliqué** : un site sans vision globale ne voit et ne gère que ses comptes (avant, la liste montrait tous les sites).
- La fiche d'un compte s'ouvre sur sa propre page.

**Équipes (nouveau menu, droit « Gérer les équipes de son site et y assigner les agents »)**
- Par site (le sien sans vision globale) : équipes, superviseur, nombre d'agents ; création, renommage, changement de superviseur. Le superviseur choisi est rattaché à l'équipe et quitte celle qu'il encadrait.
- **Assignation en trois étapes**, reprise de QUALITUS : chercher et choisir les agents (puces avec leur équipe actuelle), choisir l'équipe, assigner. Un agent qui change d'équipe rend ce qu'il tenait d'un lot qui n'est plus le sien.
- Par défaut : l'administrateur ; tout autre profil ou compte qui reçoit le droit, pour son site.

**Distribution des lancements (nouveau menu, droit « Distribuer les lancements de son site »)**
- Le distributeur du site exécutant (responsable par défaut ; attribuable à un superviseur précis par les droits de son compte) voit les lancements validés de son site, filtrables par date de référence, campagne et état de distribution ; ceux à distribuer sont signalés.
- Il confie chaque lancement à une ou plusieurs équipes : **un lot d'entrées par équipe**, à parts égales ou selon des nombres choisis ; chaque lot garde le mélange des lignes. En lot : plusieurs lancements confiés en entier à une équipe.
- Les agents ne sont servis que sur le lot de leur équipe ; un lancement non distribué reste en file commune du site. Redistribuer rend à la file ce que tenaient des agents d'une autre équipe.
- Sur la page du lancement, le site gestionnaire choisit toujours le site exécutant ; le choix des équipes se fait désormais dans la distribution (changer de site retire la distribution).

**Supervision**
- Un superviseur ne suit que les lancements confiés à son équipe (et ceux non distribués de son site) ; la liste des lancements ouverts montre le lot de son équipe.
- **Sélecteur de lancement** (contrôles, signalements, alertes, contre-appels, portefeuilles) : recherche par n° ou campagne, date de référence du / au, en cours ou clôturé, page par page.
- Portefeuilles : seulement les entrées du lot de l'équipe de l'agent ; nouveau bouton **« Répartir à parts égales »** entre les agents actifs de l'équipe.

**Migration 0013** : lot d'équipe sur les entrées. Testée sur MariaDB (appliquée, annulée, réappliquée ; `alembic check` sans écart).

---

## Causes d'insatisfaction : page d'analyse, arbre à 5 niveaux (demande du 3 décembre, suite)

**Page d'analyse dédiée**
- Un clic sur un client (« À analyser » ou « Analysées ») ouvre la page « Analyse du client #N », à son adresse propre ; Ctrl ou clic molette l'ouvre dans un nouvel onglet.
- « ‹ Retour à la liste » ramène à l'onglet, aux filtres, au badge et à la page d'où l'on venait ; la ligne du client reste surlignée.
- Une fois tous ses indicateurs analysés, le bouton **« Client suivant à analyser »** ouvre le suivant de la même liste filtrée, avec le nombre de clients restants.

**Arborescences à 5 niveaux** : 5 listes liées dans l'analyse, colonne « Cause niveau 5 » dans l'export (**migration 0012**).

**Onglet « Arborescence des causes »**, repris des arborescences BI de QUALITUS :
- arbre dépliable, ouvert replié au niveau 1, badge de niveau et nombre de sous-options, « Tout déplier » / « Tout replier » ;
- sélection en cascade (niveau 1, puis sa suite…) : l'arbre se concentre sur la branche choisie, avec son chemin ;
- recherche dans la branche choisie (ou tout l'arbre), sans majuscules ni accents, texte trouvé surligné, nombre de résultats ;
- actions sur place : ＋ sous-option (niveau et parent déduits), ✎ renommer, 🗑 supprimer (nombre de sous-options annoncé) ;
- glisser-déposer par la poignée ⠿ : sous une autre option ou au niveau 1 ; refusé sous elle-même, sous une de ses sous-options ou au-delà du niveau 5 ; confirmation, niveaux recalculés par le serveur.

**Droits**
- Nouveau : **Voir l'onglet « Arborescence des causes »** (gestionnaire, responsable). Sans lui, l'onglet n'apparaît pas, même avec le droit de création.
- « Paramétrer » devient **Créer et modifier l'arborescence des causes et ses options** (gestionnaire, campagnes de son site) : il ajoute les boutons d'action.
- Le formulaire d'analyse propose toujours les listes à qui a le droit « Analyser ».

---

## Causes d'insatisfaction (demande du 3 décembre)

Nouveau menu **Analyse › Causes d'insatisfaction**, sur le modèle de la Business Intelligence de QUALITUS : ici, l'équivalent d'une évaluation est l'entrée d'un client insatisfait.

**Qui est à analyser** : tout client sondé dont un indicateur est alarmant. Quatre badges, recalculés selon les filtres et cliquables pour filtrer la liste :
- **Client très insatisfait** (CSAT 1) et **Client insatisfait** (CSAT 2), qui forment la DSAT ;
- **Détracteur** (NPS de 0 à 6) ;
- **Non résolu au 1er contact** (FCR « Non »).

**Une analyse par indicateur** : un client à la fois en DSAT et en FCR « Non » a deux analyses indépendantes ; analyser l'une ne le retire pas de l'autre liste.

**Onglets**
- **À analyser** : filtres campagne, lancement, dates de sondage ; pagination par 10. Un clic sur la ligne ouvre, sur la même page, le formulaire d'analyse et la fiche du client (réponses, verbatims) ; la ligne reste surlignée.
- **Analysées** : mêmes filtres, badges par indicateur, colonnes causes, commentaire, action, auteur ; **export Excel** selon les filtres.
- **Arborescence des causes** : une arborescence par campagne et par indicateur, sur **4 niveaux de listes liées** (chaque liste n'affiche que la suite du choix précédent). Ajouter, renommer, supprimer (avec la suite, après confirmation), et **Copier depuis** une autre campagne ou un autre indicateur.

**Règles**
- La cause se choisit jusqu'au dernier niveau de sa branche ; le **commentaire est obligatoire** ; l'« action menée auprès du client » est facultative.
- Les libellés choisis sont recopiés sur l'analyse : renommer ou supprimer une option ne change pas les analyses passées.
- Sans arborescence pour la campagne et l'indicateur, l'analyse se fait avec le commentaire seul.
- Une analyse se modifie ensuite (journal : auteur, date, avant / après).
- Les analyses partent avec leurs entrées à la libération de l'outil ; elles figurent dans l'archive (feuille « Analyses de causes » du classeur du lancement).

**Droits** (matrice, réglables par profil ou par compte) :
- **Consulter les analyses de causes** (et les exporter) : gestionnaire, responsable, lecteur ;
- **Analyser la cause d'un client insatisfait** : gestionnaire, responsable ;
- **Paramétrer l'arborescence des causes** : gestionnaire, pour les campagnes de son site.

**Retiré** : l'onglet « Clients très insatisfaits » du Reporting et son droit. La **migration 0011** reprend les suivis déjà traités en analyses (DSAT ou NPS, avec leur action et le commentaire « Repris de l'ancien suivi des clients très insatisfaits », sans cause) ; les clients encore ouverts réapparaissent d'eux-mêmes dans « À analyser ». Testée sur MariaDB (appliquée, annulée, réappliquée ; `alembic check` sans écart).

---

## Chantier 7 – Vérification et livraison

- Tous les tests ont été rejoués, les migrations testées sur MariaDB, et le code relu de façon indépendante.
- **Corrections issues de la relecture**, chacune couverte par un test (`tests/test_relecture_independante.py`) :
  - **comptes administrateur** : seul un administrateur crée, modifie ou déverrouille un compte administrateur ; personne ne change son propre rôle ou profil ; le droit de modifier la matrice ne se délègue à aucun profil ni compte ;
  - **export « Sondages complets »** : les numéros cités dans les textes libres (commentaires, précisions, notes, justifications) suivent le même droit que la colonne « Numéro » : en clair par défaut, masqués seulement si l'administrateur retire le droit. Le masquage couvre aussi les numéros à 10 chiffres ;
  - **cellules Excel et CSV** : un texte commençant par `=`, `+`, `-` ou `@` reste du texte et ne devient jamais une formule, dans tous les exports ;
  - **périmètre** :
    - « Mettre en relecture » et le traitement d'un client très insatisfait restent dans le périmètre de l'équipe ou du site ;
    - les numéros des contre-appels et du suivi des clients suivent le droit `reporting.voir_numeros` (en clair par défaut) ;
    - les filtres du reporting ne révèlent pas le nom d'un lancement hors périmètre ;
  - **règles de cohérence** : au moment de « Sondé », une question de « alors » laissée vide ne contourne plus une règle. Le poste et le serveur appliquent le même calcul. Une règle qui cite une réponse qui n'existe plus est signalée, et le code d'une règle est limité à 40 caractères ;
  - **correction par le superviseur** :
    - seuls les champs envoyés changent ;
    - le commentaire d'une réponse qui n'est plus choisie est retiré ;
    - une réponse corrigée doit rester complète (précision « Autre », commentaire obligatoire, saisissable depuis la fiche).
- Le README a été mis à jour : mise à jour d'une installation existante, exemple Max It, fonctions ajoutées, points à reprendre avec le métier.
- Le fichier `.env` n'est **pas** livré, car il contient vos secrets. Le modèle `.env.example` l'est, sans aucune valeur réelle.
