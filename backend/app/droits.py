"""Matrice des droits : permissions `module.action`, profils et dérogations par utilisateur.

- Une permission autorise une action. Le serveur la vérifie sur chaque route ; l'écran n'affiche que ce qui est permis.
- Un profil (les 6 rôles d'origine, puis ceux créés dans la matrice) reçoit des permissions. Chaque profil appartient
  à une famille, l'un des 6 rôles d'origine, qui fixe son périmètre : un agent voit son travail, un superviseur son
  équipe, les autres leur site (tous les sites pour un site à vision globale).
- Les droits d'un utilisateur : ceux de son profil, plus les permissions accordées, moins les permissions refusées
  par dérogation (éventuellement jusqu'à une date). L'administrateur a toutes les permissions, toujours.

Les droits par défaut ci-dessous reproduisent exactement les droits d'avant la matrice (test `test_droits.py`).
"""

FAMILLES = ("admin", "gestionnaire", "responsable", "superviseur", "agent", "lecteur")
LIBELLES_FAMILLES = {
    "admin": "Administrateur", "gestionnaire": "Gestionnaire de campagnes", "responsable": "Responsable des campagnes",
    "superviseur": "Superviseur sondage", "agent": "Agent sondeur", "lecteur": "Lecteur",
}

MODULES = {
    "sources": "Données sources",
    "modeles": "Modèles de campagne",
    "campagnes": "Campagnes",
    "questionnaires": "Questionnaires",
    "referentiels": "Référentiels des questionnaires",
    "lancements": "Lancements",
    "poste": "Poste agent",
    "supervision": "Supervision",
    "reporting": "Reporting",
    "causes": "Causes d'insatisfaction",
    "conservation": "Conservation des données",
    "admin": "Administration",
}

G, R, S, A, L = "gestionnaire", "responsable", "superviseur", "agent", "lecteur"
SUIVI = (G, R, S)

# code, libellé, profils qui l'ont par défaut (l'administrateur les a toutes)
PERMISSIONS: list[tuple[str, str, tuple[str, ...]]] = [
    ("sources.consulter", "Voir les chargements, les volumes et le catalogue des sources", (G, R)),
    ("sources.charger", "Déposer un export, lire le dossier partagé", (G, R)),
    ("sources.parametrer", "Déclarer une source, régler les colonnes des exports", (R,)),

    ("modeles.consulter", "Voir les modèles de campagne, faire un aperçu à blanc", SUIVI),
    ("modeles.gerer", "Créer, modifier et publier un modèle de campagne", (R,)),

    ("campagnes.consulter", "Voir la fiche, la calculette, les correspondances et l'historique d'une campagne", SUIVI),
    ("campagnes.creer", "Créer une campagne à partir d'un modèle", (R,)),
    ("campagnes.parametrer", "Modifier la fiche, la calculette, les paramètres de quota et les correspondances", (G, R)),
    ("campagnes.delai_exclusion", "Modifier le délai d'exclusion DEJA SONDE", (R,)),

    ("questionnaires.modifier", "Créer, dupliquer et modifier un brouillon de questionnaire", (G, R)),
    ("questionnaires.publier", "Publier ou archiver une version de questionnaire", (R,)),
    ("questionnaires.regles_coherence", "Écrire les règles de cohérence entre questions d'un brouillon", (R,)),

    ("referentiels.consulter", "Voir les échelles, listes longues et la bibliothèque de questions", SUIVI),
    ("referentiels.gerer", "Modifier les échelles, listes longues et la bibliothèque", (G, R)),

    ("lancements.consulter", "Voir les lancements, leur grille, leur avancement et leurs entrées", SUIVI),
    ("lancements.calculer", "Calculer un lancement et ajuster sa grille", (G, R)),
    ("lancements.valider", "Valider un lancement (ouvrir la file d'appel)", (G, R)),
    ("lancements.assigner", "Choisir le site et les équipes qui traitent un lancement", (G, R)),
    ("lancements.rejouer", "Rejouer le tirage d'un lancement pour audit", (G, R)),
    ("lancements.annuler", "Annuler un lancement", (R,)),
    ("lancements.piloter", "Mettre en pause un lancement, changer sa priorité", SUIVI),
    ("lancements.distribuer", "Distribuer les lancements de son site entre ses équipes (lots d'entrées)", (R,)),

    ("poste.sonder", "Appeler les clients depuis le poste agent", (S, A)),

    ("supervision.suivre", "Voir l'équipe, les alertes, les contrôles, signalements et portefeuilles", SUIVI),
    ("supervision.affecter", "Affecter, réaffecter des entrées, attribuer des portefeuilles", (S,)),
    ("supervision.noter", "Noter le résultat d'une relecture ou d'un contre-appel", SUIVI),
    ("supervision.controler", "Tirer des contre-appels, mettre un questionnaire en relecture", (S,)),
    ("supervision.corriger", "Corriger une réponse d'un questionnaire (avec motif)", (S,)),
    ("supervision.signalements", "Traiter les signalements des agents", (S,)),

    ("reporting.consulter", "Voir les tableaux de bord, verbatims et exports de son périmètre", (G, R, S, A, L)),
    ("reporting.sondages_complets", "Exporter les sondages complets (réponses, commentaires, corrections, contrôles)", (G, R, S, L)),
    # En clair pour tous par défaut (écrans et exports) ; la matrice permet encore de masquer pour un profil ou un compte
    ("reporting.voir_numeros", "Voir les numéros des clients en clair", FAMILLES),

    ("causes.consulter", "Voir les analyses de causes d'insatisfaction et les exporter", (G, R, L)),
    ("causes.analyser", "Analyser la cause d'un client insatisfait, modifier une analyse", (G, R)),
    ("causes.arborescence", "Voir l'onglet « Arborescence des causes »", (G, R)),
    ("causes.parametrer", "Créer et modifier l'arborescence des causes et ses options", (G,)),

    ("conservation.exporter", "Exporter les données (archive)", (R,)),
    ("conservation.liberer", "Exporter puis supprimer les données (libérer l'outil)", (R,)),

    ("admin.utilisateurs_consulter", "Voir les comptes", (S,)),
    ("admin.utilisateurs", "Créer et modifier les comptes", ()),
    ("admin.equipes_consulter", "Voir les équipes", SUIVI),
    ("admin.equipes", "Gérer les équipes de son site et y assigner les agents", ()),
    ("admin.sites", "Gérer les sites", ()),
    ("admin.droits", "Modifier la matrice des droits et les droits par utilisateur", ()),
    ("admin.exclusions", "Gérer les numéros PERMANENT et reprendre les DEJA SONDE", ()),
    ("admin.deja_sonde_consulter", "Consulter les DEJA SONDE", (G, R)),
    ("admin.parametres", "Modifier les paramètres globaux", ()),
    ("admin.journal", "Consulter le journal d'audit", (R,)),
]

CODES = [p[0] for p in PERMISSIONS]
LIBELLES = {c: l for c, l, _ in PERMISSIONS}


def module_de(code: str) -> str:
    return code.split(".", 1)[0]


def defauts(famille: str) -> set[str]:
    """Permissions par défaut d'un profil système (les 6 rôles d'origine)."""
    if famille == "admin":
        return set(CODES)
    return {c for c, _, profils in PERMISSIONS if famille in profils}
