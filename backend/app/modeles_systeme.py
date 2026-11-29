"""Sources du système et modèles de campagne livrés avec SONDOO.

Les 5 modèles reproduisent exactement le comportement des campagnes d'origine (5.4 à 5.9). Le test
`tests/test_modeles.py` le vérifie en comparant leur résultat à celui de l'ancien moteur, sur les mêmes données.
"""

# --- Catalogue des sources du système (3.2) ---------------------------------------------

_CRM = [
    ("numero_case", "Numéro du case", "texte"), ("numero", "Numéro Appelant", "numero"), ("cree_le", "Créé le", "date"),
    ("modifie_le", "Modifier le", "date"), ("groupe_traitement", "Groupe de traitement de l'agent", "texte"),
    ("service", "Service", "texte"), ("site", "Site", "texte"), ("motif", "Motif", "texte"), ("cree_par", "Créé par", "texte"),
]
_DIGITAL = [
    ("numero_case", "Numéro du case", "texte"), ("numero", "Lignes du clients", "numero"), ("cree_le", "Créé le (Case)", "date"),
    ("id_conversation", "ID Conversation", "texte"), ("canal_social", "Canal Social", "texte"), ("source", "Source", "texte"),
    ("groupe_traitement", "Groupe de traitement de l'agent", "texte"), ("motif", "Motif", "texte"),
]


def _colonnes(liste):
    return [{"cle": c, "libelle": l, "type": t} for c, l, t in liste]


SOURCES_SYSTEME = [
    {"code": "creation", "nom": "Créations de tickets (CRM)", "ordre": 1, "colonnes": _colonnes(_CRM),
     "colonnes_date": ["cree_le"], "signature": ["Numéro Appelant", "Groupe de traitement de l'agent"],
     "mots_nom_fichier": ["creation", "crea", "créa"], "description": "Export des tickets créés, utilisé par le chaud, l'OE et le froid (FO)."},
    {"code": "cloture", "nom": "Clôtures de tickets (CRM)", "ordre": 2, "colonnes": _colonnes(_CRM),
     "colonnes_date": ["modifie_le", "cree_le"], "signature": ["Numéro Appelant", "Groupe de traitement de l'agent"],
     "mots_nom_fichier": ["cloture", "clot", "clôt"], "description": "Export des tickets clôturés, utilisé par le froid."},
    {"code": "digital", "nom": "Tickets digitaux (CRM)", "ordre": 3, "colonnes": _colonnes(_DIGITAL),
     "colonnes_date": ["cree_le"], "signature": ["ID Conversation", "Canal Social"]},
    {"code": "email", "nom": "Tickets e-mail (CRM)", "ordre": 4,
     "colonnes": _colonnes([(c, "ID de la conversation DIMELO" if c == "id_conversation" else l, t) for c, l, t in _DIGITAL]),
     "colonnes_date": ["cree_le"], "signature": ["ID de la conversation DIMELO", "Canal Social"]},
    {"code": "dimelo", "nom": "Interventions Dimelo", "ordre": 5,
     "colonnes": _colonnes([("ident", "id", "texte"), ("content_thread_id", "content_thread_id", "texte"),
                            ("source_type", "source_type", "texte"), ("source_name", "source_name", "texte"),
                            ("created_at", "created_at", "date")]),
     "colonne_numero": None, "colonnes_date": ["created_at"], "signature": ["content_thread_id", "source_type"]},
    {"code": "svi", "nom": "Appels SVI (Bigdata)", "ordre": 6,
     "colonnes": _colonnes([("interaction_id", "INTERACTION_ID", "texte"), ("numero", "SOURCE_ADDRESS", "numero"),
                            ("numero_col", "NUMERO", "texte"), ("service", "SERVICE", "texte"),
                            ("dim_attribute_1", "DIM_ATTRIBUTE_1", "texte"), ("dim_attribute_2", "DIM_ATTRIBUTE_2", "texte"),
                            ("date_debut", "DATE_DEBUT", "date")]),
     "colonnes_date": ["date_debut"], "signature": ["INTERACTION_ID", "SOURCE_ADDRESS", "DIM_ATTRIBUTE_1"]},
]
for _s in SOURCES_SYSTEME:
    _s.setdefault("colonne_numero", "numero")
    _s.setdefault("mots_nom_fichier", [])
    _s.setdefault("description", None)


# --- Modèles de campagne livrés --------------------------------------------------------

DONNEES_CRM = {
    "numero_case": {"colonne": "numero_case"}, "service": {"colonne": "service"}, "site": {"colonne": "site"},
    "motif": {"colonne": "motif"}, "groupe": {"colonne": "groupe_traitement"}, "conseiller": {"colonne": "cree_par"},
    "date_ticket": {"date_jj": {"colonnes": ["modifie_le", "cree_le"]}}, "canal": {"valeur": "Appel"},
}

CANAUX = {"FACEBOOK": "Facebook", "MESSENGER": "Messenger", "TWITTER": "Twitter", "X": "Twitter", "INSTAGRAM": "Instagram",
          "WHATSAPP": "WhatsApp", "DIMELO_SDK": "WhatsApp", "EMAIL": "E-mail", "E-MAIL": "E-mail", "MAIL": "E-mail"}


def _source(code, colonnes, jours=1, recence=None, libelle=None, absence=None):
    return {"source": code, "fenetre": {"colonnes": colonnes, "jours": jours}, "recence": recence or colonnes,
            "libelle": libelle or code, "absence": absence}


FROID = {
    "sources": [
        _source("cloture", ["modifie_le", "cree_le"], libelle="clôtures", absence="Aucune clôture chargée pour le {jour}."),
        _source("creation", ["cree_le"], recence=["modifie_le", "cree_le"], libelle="créations",
                absence="Aucune création chargée pour le {jour} (groupes FO)."),
    ],
    "completude": {"mode": "chaque"},
    "date_par_defaut": "veille",
    "decoupage": {
        "type": "correspondance", "champ": "groupe_traitement", "inconnue": {"cloture": "bloquer"},
        "rejet_inconnue": "groupe hors campagne", "rejet_ecartee": "groupe écarté",
        "blocage": "Le groupe « {valeur} » ({n} tickets) n'est rattaché à aucun KCRP : rattachez-le, ou marquez-le "
                   "« tout prendre » ou « écarter ».",
    },
    "filtres": [{"action": "exclure", "rejet": "motif « {fo_texte} »", "si": {"tous": [
        {"champ": "groupe_traitement", "op": "dans", "valeur": {"param": "fo_groupes"}},
        {"champ": "motif", "op": "contient", "valeur": {"param": "fo_texte"}},
    ]}}],
    "donnees": DONNEES_CRM,
    "dedoublonnage": "numero", "unicite": "numero",
    "dimensionnement": {"strategie": "echantillon"},
    "bases": None,
    "entonnoir": {"chargement": "Lignes chargées pour la date", "detail_chargement": True,
                  "selection": "Après filtre des groupes"},
    "parametres": [
        {"cle": "fo_groupes", "libelle": "Groupes FO B2B concernés par le filtre du motif", "type": "liste", "defaut": [],
         "ancien": ["exclure_motif", "groupes"]},
        {"cle": "fo_texte", "libelle": "Retirer leurs tickets si le motif contient", "type": "texte", "defaut": "",
         "ancien": ["exclure_motif", "texte"]},
    ],
}

CHAUD = {
    "sources": [_source("creation", ["cree_le"], libelle="créations", absence="Aucune création chargée pour le {jour}.")],
    "completude": {"mode": "chaque"},
    "date_par_defaut": "veille",
    "decoupage": {"type": "regles", "regles": [],
                  "defaut": {"calculette": "{service} {site}", "rejet": "service × site hors grille"}},
    "filtres": [],
    "donnees": DONNEES_CRM,
    "dedoublonnage": "numero", "unicite": "numero",
    "dimensionnement": {"strategie": "capacite_prorata", "sous_groupes_repartis": ["CM", "TCC"]},
    "bases": None,
    "entonnoir": {"chargement": "Créations chargées pour la date", "selection": "Après filtre service × site"},
    "parametres": [],
}

SVI = {
    "sources": [_source("svi", ["date_debut"], libelle="appels SVI", absence="Aucun export SVI chargé pour le {jour}.")],
    "completude": {"mode": "chaque"},
    "date_par_defaut": "veille",
    "decoupage": {"type": "regles", "regles": [
        {"si": {"tous": [{"champ": "dim_attribute_1", "op": "egal", "valeur": "none"},
                         {"champ": "dim_attribute_2", "op": "egal", "valeur": "none"}]},
         "ligne": "ABANDON", "base": "ABANDON"},
        {"si": {"tous": [{"champ": "dim_attribute_1", "op": "egal", "valeur": "PARLER_TELECONSEILLER"},
                         {"champ": "dim_attribute_2", "op": "dans", "valeur": ["1", "1.0"]}]},
         "ligne": "AVEC SORTIE", "base": "AVEC SORTIE"},
    ], "defaut": {"base": "GLOBALE", "calculette": "{service}", "rejet": "service hors grille"}},
    "filtres": [],
    "donnees": {"service": {"colonne": "service"}, "base": {"champ": "_base"},
                "date_ticket": {"date_jj": {"colonnes": ["date_debut"]}}, "numero_appele": {"colonne": "numero_col"},
                "canal": {"valeur": "Serveur vocal"}, "interaction": {"colonne": "interaction_id"}},
    "dedoublonnage": "numero", "unicite": "numero",
    "dimensionnement": {"strategie": "capacite_planchers", "planchers": ["ABANDON", "AVEC SORTIE"]},
    "bases": {"liste": ["ABANDON", "AVEC SORTIE", "GLOBALE"], "par_ligne": {"ABANDON": "ABANDON", "AVEC SORTIE": "AVEC SORTIE"},
              "defaut": "GLOBALE"},
    "entonnoir": {"chargement": "Appels SVI chargés pour la date", "selection": "Après identification des bases",
                  "detail_selection": "base"},
    "parametres": [],
}

DIMELO = {
    "sources": [_source("digital", ["cree_le"], libelle="digital"), _source("email", ["cree_le"], libelle="e-mail")],
    "completude": {"mode": "une_au_moins", "message": "Aucun ticket digital ni e-mail chargé pour le {jour}."},
    "date_par_defaut": "veille",
    "jointure": {"source": "dimelo", "colonne": "id_conversation", "colonne_jointe": "content_thread_id",
                 "recence": "created_at", "libelle_trouve": "avec intervention Dimelo",
                 "libelle_absent": "valeur du CRM conservée"},
    "champs": {
        # Si Dimelo ne renvoie rien, la valeur du CRM est conservée (5.4)
        "canal": {"premier_non_vide": [{"jointe": "source_type"}, {"colonne": "canal_social"},
                                       {"selon_source": {"email": "E-mail", "digital": "Digital"}}],
                  "normaliser": {"renommer": {"param": "renommer_canaux"}, "synonymes": CANAUX, "majuscule_initiale": True}},
        "source": {"premier_non_vide": [{"jointe": "source_name"}, {"colonne": "source"}]},
    },
    "decoupage": {"type": "regles", "regles": [], "defaut": {"champ": "canal", "tout_prendre": True}},
    "filtres": [],
    "donnees": {"numero_case": {"colonne": "numero_case"}, "motif": {"colonne": "motif"},
                "groupe": {"colonne": "groupe_traitement"}, "canal": {"champ": "canal"}, "source": {"champ": "source"},
                "date_ticket": {"date_jj": {"colonnes": ["cree_le"]}}, "conversation": {"colonne": "id_conversation"}},
    # Un client par numéro et par canal (5.2)
    "dedoublonnage": "source_numero", "unicite": "numero_ligne",
    "dimensionnement": {"strategie": "tous"},
    "bases": None,
    "entonnoir": {"chargement": "Tickets chargés pour la date", "detail_chargement": True,
                  "selection": "Après jointure Dimelo", "detail_selection": "jointure"},
    "parametres": [{"cle": "renommer_canaux", "libelle": "Canaux à renommer", "type": "renommages",
                    "defaut": {"dimelo_sdk": "WhatsApp"}, "ancien": ["renommer_canaux"]}],
}

OE = {
    "sources": [_source("creation", ["cree_le"], jours=7, libelle="créations",
                        absence="Aucune création chargée pour la semaine du {jour}.")],
    "completude": {"mode": "chaque"},
    "date_par_defaut": "semaine_precedente",
    "decoupage": {"type": "regles", "regles": [], "defaut": {"ligne": "OE"}},
    "filtres": [{"action": "garder", "rejet": "autre motif",
                 "si": {"champ": "motif", "op": "contient_mot", "valeur": {"param": "motif_contient"}}}],
    "donnees": DONNEES_CRM,
    "dedoublonnage": "numero", "unicite": "numero",
    "dimensionnement": {"strategie": "volume"},
    "bases": None,
    "entonnoir": {"chargement": "Créations du {debut} au {fin}", "selection": "Motif contenant « {motif_contient} »"},
    "parametres": [{"cle": "motif_contient", "libelle": "Garder les créations dont le motif contient le mot", "type": "texte",
                    "defaut": "OE", "ancien": ["motif_contient"]}],
}

MODELES_SYSTEME = [
    {"code": "froid", "nom": "À froid (clôtures et créations FO)", "definition": FROID,
     "description": "Clôtures et créations FO de la veille, groupes rattachés aux KCRP par une table de correspondance, "
                    "échantillon de la calculette COPC plafonné au disponible."},
    {"code": "chaud", "nom": "À chaud (créations par service × site)", "definition": CHAUD,
     "description": "Créations de la veille, une ligne par service × site, capacité répartie au prorata ; "
                    "les sous-groupes non répartis ne reçoivent que leur échantillon."},
    {"code": "svi", "nom": "SVI (bases ABANDON, AVEC SORTIE, GLOBALE)", "definition": SVI,
     "description": "Export SVI de la veille, classé en bases par des règles, planchers puis services jusqu'à la "
                    "capacité ; un questionnaire par base."},
    {"code": "dimelo", "nom": "Dimelo (tickets digitaux et e-mail)", "definition": DIMELO,
     "description": "Tickets digitaux et e-mail de la veille joints aux interventions Dimelo, une ligne par canal, "
                    "tous les éligibles."},
    {"code": "oe", "nom": "Créations de la semaine filtrées par un mot du motif", "definition": OE,
     "description": "Créations de la semaine précédente dont le motif contient un mot (OE, Max It…), volume choisi "
                    "au lancement."},
]
