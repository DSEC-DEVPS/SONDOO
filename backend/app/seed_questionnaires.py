"""Lot 2 : référentiels et questionnaires des cinq campagnes (6.4), créés s'ils manquent.

Les textes sont reconstruits à partir de la liste des questions du cahier des charges ; ils sont à aligner
sur les questionnaires officiels du métier, et la traduction en bambara est à saisir (B-10).
La liste des motifs de contact SVI est provisoire : la liste officielle (environ 140 motifs) se colle
dans l'écran Référentiels.
"""
import copy
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from .models import (
    CalculetteLigne,
    Campagne,
    Echelle,
    ListeValeur,
    ParametreQuota,
    QuestionBibliotheque,
    Questionnaire,
    QuestionnaireVersion,
)


def _echelle(*libelles: str) -> list[dict]:
    return [{"valeur": l, "libelle": l, "libelle_bm": "", "rang": 5 - i} for i, l in enumerate(libelles)]


def _simples(*libelles: str) -> list[dict]:
    return [{"valeur": l, "libelle": l, "libelle_bm": ""} for l in libelles]


ECHELLES = {
    "Satisfaction": _echelle("Très satisfait", "Satisfait", "Sans avis", "Insatisfait", "Très insatisfait"),
    "Satisfaction (froid)": _echelle("Très satisfait", "Satisfait", "Je ne sais pas / Je préfère ne pas répondre",
                                     "Insatisfait", "Très insatisfait"),
    "Effort": _echelle("Très facile", "Facile", "Sans avis", "Difficile", "Très difficile"),
    "Effort (froid)": _echelle("Très facile", "Facile", "Je ne sais pas / Je préfère ne pas répondre", "Difficile",
                               "Très difficile"),
    "Délai": _echelle("Très court", "Court", "Sans avis", "Long", "Très long"),
    "Délai (froid)": _echelle("Très court", "Court", "Je ne sais pas / Je préfère ne pas répondre", "Long", "Très long"),
    "Appréciation": _echelle("Très satisfaisante", "Satisfaisante", "Neutre", "Insatisfaisante", "Très insatisfaisante"),
    "Appréciation (froid)": _echelle("Très bonne", "Bonne", "Je ne sais pas / Je préfère ne pas répondre", "Mauvaise",
                                     "Très mauvaise"),
    "Oui / Non": _simples("Oui", "Non"),
    "Oui / Non / Je ne sais pas": _simples("Oui", "Non", "Je ne sais pas"),
    "Oui / Partiellement / Non": _simples("Oui", "Partiellement", "Non"),
}

LISTES = {
    "Motifs de contact SVI (provisoire)": [
        "Consultation de solde", "Achat de forfait internet", "Achat de forfait appels", "Recharge de crédit",
        "Orange Money – transfert", "Orange Money – retrait", "Orange Money – paiement de facture",
        "Orange Money – code secret", "Code PUK", "Changement ou remplacement de SIM", "Problème de réseau",
        "Problème de connexion internet", "Réclamation sur la facture", "Activation d'un service",
        "Désactivation d'un service", "Offres et promotions", "Portabilité du numéro", "Résiliation",
        "Suspension ou blocage de ligne", "Box et fibre", "Orange Energie", "Itinérance (roaming)",
        "Information sur une agence", "Parler à un conseiller",
    ],
    "Motifs de transfert vers un conseiller": [
        "Le menu ne proposait pas mon besoin", "Je n'ai pas compris les choix du menu", "Le serveur n'a pas résolu ma demande",
        "Je voulais parler à une personne", "Réclamation", "Problème technique",
    ],
    "Motifs d'abandon": [
        "Attente trop longue", "Menu trop long ou compliqué", "J'ai trouvé la réponse", "Appel coupé",
        "Je n'ai pas trouvé le bon choix", "J'ai été interrompu",
    ],
}


def _q(code, texte, type_, options=None, indicateur=None, obligatoire=True, condition=None, commentaire=False,
       avec_autre=False):
    q = {"code": code, "type": type_, "texte": {"fr": texte, "bm": ""}, "obligatoire": obligatoire,
         "commentaire": commentaire}
    if options:
        q["options"] = [dict(o) for o in options]
    if avec_autre:
        q["avec_autre"] = True
    if indicateur:
        q["indicateur"] = indicateur
    if condition:
        q["condition"] = condition
    return q


def _texte(fr: str) -> dict:
    return {"fr": fr, "bm": ""}


def _liste(nom: str) -> list[dict]:
    return [{"valeur": v, "libelle": v} for v in LISTES[nom]]


INSATISFAIT = {"op": "in", "valeurs": ["Insatisfait", "Très insatisfait"]}
E = ECHELLES


def _motif_insatisfaction(code: str, sur: str) -> dict:
    return _q(code, "Pour quelle raison n'êtes-vous pas satisfait ?", "texte", condition={"question": sur, **INSATISFAIT})


CHAUD = {
    "accroche": _texte("Bonjour, je suis {agent} du service client. Vous avez appelé notre service {service} le "
                       "{date_ticket} au sujet de « {motif} »."),
    "consentement": _texte("Acceptez-vous de répondre à quelques questions sur cet appel ? Cela prendra 2 minutes."),
    "sections": [
        {"titre": "Satisfaction", "questions": [
            _q("Q1", "Globalement, êtes-vous satisfait de votre appel au service client ?", "echelle", E["Satisfaction"], "CSAT"),
            _motif_insatisfaction("Q1b", "Q1"),
            _q("Q2", "Votre demande a-t-elle été résolue ?", "oui_non", E["Oui / Non"]),
            _q("Q3", "A-t-elle été résolue dès ce premier appel ?", "oui_non", E["Oui / Non"], "FCR"),
            _q("Q4", "Quel effort avez-vous dû fournir pour obtenir une solution ?", "echelle", E["Effort"],
               condition={"question": "Q2", "op": "eq", "valeur": "Oui"}),
        ]},
        {"titre": "Qualité du contact", "questions": [
            _q("Q5", "Comment jugez-vous la pertinence des réponses du conseiller ?", "echelle", E["Appréciation"]),
            _q("Q6", "Comment jugez-vous le temps d'attente avant d'être mis en relation ?", "echelle", E["Délai"]),
            _q("Q7", "Comment jugez-vous l'attitude du conseiller (accueil, écoute, courtoisie) ?", "echelle", E["Appréciation"]),
        ]},
    ],
    "cloture": _texte("Merci pour votre temps et vos réponses. Bonne journée !"),
}

DIMELO = {
    "accroche": _texte("Bonjour, je suis {agent} du service client. Vous nous avez écrit par {canal} le {date_ticket} "
                       "au sujet de « {motif} »."),
    "consentement": _texte("Acceptez-vous de répondre à quelques questions sur cet échange ? Cela prendra 3 minutes."),
    "sections": [
        {"titre": "Satisfaction", "questions": [
            _q("Q1", "Globalement, êtes-vous satisfait de notre réponse à votre message ?", "echelle", E["Satisfaction"], "CSAT"),
            _motif_insatisfaction("Q1b", "Q1"),
            _q("Q2", "Votre demande a-t-elle été résolue ?", "oui_non", E["Oui / Non"], "FCR", commentaire=True),
            _q("Q3", "Le service vous a-t-il fait un retour sur le traitement de votre demande ?", "oui_non", E["Oui / Non"]),
        ]},
        {"titre": "Délais et effort", "questions": [
            _q("Q4", "Comment jugez-vous le délai de notre première réponse ?", "echelle", E["Délai"]),
            _q("Q5", "Comment jugez-vous le délai de traitement de votre demande ?", "echelle", E["Délai"]),
            _q("Q6", "Quel effort avez-vous dû fournir pour obtenir une solution ?", "echelle", E["Effort"]),
        ]},
        {"titre": "Recommandation", "questions": [
            _q("Q7", "Sur une échelle de 0 à 10, recommanderiez-vous notre service client à un proche ?", "nps",
               indicateur="NPS", commentaire=True),
            _q("Q8", "Avez-vous des remarques ou des suggestions ?", "texte", obligatoire=False),
        ]},
    ],
    "cloture": _texte("Merci pour votre temps et vos réponses. Bonne journée !"),
}


def _svi(base: str) -> dict:
    questions = [
        _q("Q1", "Globalement, êtes-vous satisfait de notre serveur vocal ?", "echelle", E["Satisfaction"], "CSAT"),
        _motif_insatisfaction("Q1b", "Q1"),
        _q("Q2", "Pour quel motif avez-vous appelé ?", "liste", _liste("Motifs de contact SVI (provisoire)"), avec_autre=True),
        _q("Q3", "Le serveur vocal a-t-il résolu votre demande ?", "oui_non", E["Oui / Non"], "FCR"),
        _q("Q4", "Quel effort avez-vous dû fournir pour obtenir une réponse ?", "echelle", E["Effort"]),
    ]
    if base != "ABANDON":
        questions.append(_q("Q5", "Les informations données par le serveur vocal étaient-elles complètes ?", "choix_unique",
                            E["Oui / Partiellement / Non"]))
    questions += [
        _q("Q6", "Les choix du serveur vocal étaient-ils faciles à comprendre ?", "oui_non", E["Oui / Non"]),
        _q("Q6b", "Qu'est-ce qui vous a paru compliqué ?", "texte", condition={"question": "Q6", "op": "eq", "valeur": "Non"}),
    ]
    transfert = _q("Q7", "Pour quelle raison avez-vous demandé à parler à un conseiller ?", "liste",
                   _liste("Motifs de transfert vers un conseiller"), avec_autre=True)
    if base == "GLOBALE":
        questions += [
            _q("Q7a", "Avez-vous été transféré vers un conseiller ?", "oui_non", E["Oui / Non"]),
            {**transfert, "condition": {"question": "Q7a", "op": "eq", "valeur": "Oui"}},
        ]
    elif base == "AVEC SORTIE":
        questions.append(transfert)
    else:
        questions.append(_q("Q7", "Pourquoi avez-vous raccroché avant la fin de l'appel ?", "liste",
                            _liste("Motifs d'abandon"), avec_autre=True))
    questions.append(_q("Q8", "Avez-vous une suggestion pour améliorer notre serveur vocal ?", "texte", obligatoire=False))
    return {
        "accroche": _texte("Bonjour, je suis {agent} du service client. Vous avez appelé notre serveur vocal le "
                           "{date_ticket}."),
        "consentement": _texte("Acceptez-vous de répondre à quelques questions sur cet appel ? Cela prendra 2 minutes."),
        "sections": [{"titre": "Serveur vocal", "questions": questions}],
        "cloture": _texte("Merci pour votre temps et vos réponses. Bonne journée !"),
    }


# Campagnes du lot 3 : fiche, calculette (exemples des sections 5.8 et 5.9) et paramètres de quota
CAMPAGNES = [
    {"nom": "À chaud", "type": "chaud", "delai_traitement_h": 48, "capacite": 700,
     "calculette": [("7400 HV", 36), ("7400 CM", 35), ("7400 TCC", 37), ("37070 CM", 38), ("37070 TCC", 37),
                    ("37171 CM", 96), ("37171 TCC", 27), ("7414 CM", 29), ("7414 TCC", 32)]},
    {"nom": "Dimelo", "type": "dimelo", "calculette": []},
    {"nom": "Orange Energie", "type": "oe", "calculette": []},
    {"nom": "SVI", "type": "svi", "capacite": 500, "planchers": 50,
     "calculette": [("7400", 34), ("37070", 86), ("37171", 80), ("7414", 36)]},
]

QUESTIONNAIRES = [
    ("chaud", "À chaud", None, CHAUD),
    ("oe", "Orange Energie (copie du chaud)", None, CHAUD),
    ("dimelo", "Dimelo", None, DIMELO),
    ("svi", "SVI GLOBALE", "GLOBALE", _svi("GLOBALE")),
    ("svi", "SVI ABANDON", "ABANDON", _svi("ABANDON")),
    ("svi", "SVI AVEC SORTIE", "AVEC SORTIE", _svi("AVEC SORTIE")),
]

BIBLIOTHEQUE = [
    ("Satisfaction globale (CSAT)", CHAUD["sections"][0]["questions"][0]),
    ("Motif d'insatisfaction", CHAUD["sections"][0]["questions"][1]),
    ("Résolution de la demande", CHAUD["sections"][0]["questions"][2]),
    ("Résolution au premier contact (FCR)", CHAUD["sections"][0]["questions"][3]),
    ("Effort client", CHAUD["sections"][0]["questions"][4]),
    ("Recommandation (NPS)", DIMELO["sections"][2]["questions"][0]),
    ("Remarques et suggestions", DIMELO["sections"][2]["questions"][1]),
]


# Exemples de règles de cohérence et de commentaires par réponse, à valider par le métier : ils sont proposés dans un
# brouillon, jamais publiés d'office.
def _regle(code, libelle, niveau, si, alors, message):
    return {"code": code, "libelle": libelle, "niveau": niveau, "si": si, "alors": alors,
            "message": {"fr": message, "bm": ""}, "a_valider_metier": True}


REGLES_EXEMPLE = {
    "chaud": [
        _regle("R1", "Non résolue mais résolue au premier appel", "bloquante",
               {"question": "Q2", "op": "eq", "valeur": "Non"}, {"question": "Q3", "op": "eq", "valeur": "Non"},
               "La demande n'est pas résolue : elle ne peut pas l'avoir été dès le premier appel. Vérifiez Q2 et Q3."),
        _regle("R2", "Très satisfait mais demande non résolue", "avertissement",
               {"question": "Q1", "op": "eq", "valeur": "Très satisfait"}, {"question": "Q2", "op": "eq", "valeur": "Oui"},
               "Le client se dit très satisfait alors que sa demande n'est pas résolue. Faites-le confirmer."),
        _regle("R3", "Très insatisfait mais tout jugé excellent", "avertissement",
               {"question": "Q1", "op": "eq", "valeur": "Très insatisfait"},
               {"un_parmi": [{"question": "Q5", "op": "ne", "valeur": "Très satisfaisante"},
                             {"question": "Q7", "op": "ne", "valeur": "Très satisfaisante"}]},
               "Le client est très insatisfait mais juge très satisfaisantes les réponses et l'attitude du conseiller."),
    ],
    "dimelo": [
        _regle("R1", "Très satisfait mais ne recommande pas", "avertissement",
               {"question": "Q1", "op": "eq", "valeur": "Très satisfait"}, {"question": "Q7", "op": "gte", "valeur": 5},
               "Le client se dit très satisfait mais donne une note de recommandation très basse (0 à 4)."),
        _regle("R2", "Très insatisfait mais recommande fortement", "avertissement",
               {"question": "Q1", "op": "eq", "valeur": "Très insatisfait"}, {"question": "Q7", "op": "lte", "valeur": 8},
               "Le client est très insatisfait mais recommanderait fortement le service (9 ou 10)."),
    ],
}
# Réponses qui appellent un commentaire : question → {valeur: (niveau, invite)}
COMMENTAIRES_EXEMPLE = {
    "chaud": {"Q3": {"Non": ("demande", "Combien de fois le client a-t-il dû rappeler ?")}},
    "dimelo": {"Q2": {"Non": ("obligatoire", "Notez ce qu'il reste à faire pour le client.")}},
}
REGLES_EXEMPLE["oe"] = REGLES_EXEMPLE["chaud"]
COMMENTAIRES_EXEMPLE["oe"] = COMMENTAIRES_EXEMPLE["chaud"]


def definition_avec_exemples(type_: str, definition: dict) -> dict:
    d = copy.deepcopy(definition)
    for s in d.get("sections", []):
        for q in s.get("questions", []):
            for o in q.get("options") or []:
                demande = COMMENTAIRES_EXEMPLE.get(type_, {}).get(q["code"], {}).get(o.get("valeur"))
                if demande:
                    o["commentaire"], o["invite"] = demande[0], {"fr": demande[1], "bm": ""}
    d["regles"] = copy.deepcopy(REGLES_EXEMPLE.get(type_, []))
    return d


def proposer_regles_exemple(db: Session) -> None:
    """Une fois par questionnaire : un brouillon avec les règles d'exemple, si la version publiée n'en a aucune
    et qu'aucun brouillon n'est en cours (on ne touche jamais au travail du métier)."""
    from .engine.questionnaire import analyser_regles, valider_definition
    from .models import ParametreGlobal

    p = db.get(ParametreGlobal, "_regles_exemple_proposees")
    faits = set(p.valeur) if p else set()
    for type_, nom, base, _ in QUESTIONNAIRES:
        if type_ not in REGLES_EXEMPLE:
            continue
        camp = db.scalar(select(Campagne).where(Campagne.type == type_))
        qst = camp and db.scalar(select(Questionnaire).where(
            Questionnaire.campagne_id == camp.id, Questionnaire.base.is_(None) if base is None else Questionnaire.base == base))
        if qst is None or qst.id in faits:
            continue
        derniere = db.scalar(select(QuestionnaireVersion).where(QuestionnaireVersion.questionnaire_id == qst.id)
                             .order_by(QuestionnaireVersion.numero.desc()).limit(1))
        if derniere is None or derniere.statut == "brouillon":
            continue
        faits.add(qst.id)
        if derniere.definition.get("regles"):
            continue
        proposee = definition_avec_exemples(type_, derniere.definition)
        if valider_definition(proposee) or analyser_regles(proposee)["erreurs"]:
            continue  # questionnaire modifié par le métier : les exemples ne s'y appliquent plus
        db.add(QuestionnaireVersion(questionnaire_id=qst.id, numero=derniere.numero + 1, statut="brouillon",
                                    definition=proposee))
    if p is None:
        db.add(ParametreGlobal(cle="_regles_exemple_proposees", valeur=sorted(faits)))
    else:
        p.valeur = sorted(faits)
    db.commit()


def completer(db: Session, auteur_id: int | None) -> None:
    """Ajoute ce qui manque ; ne modifie jamais un élément existant (le métier a pu le changer)."""
    for nom, valeurs in ECHELLES.items():
        if not db.scalar(select(Echelle).where(Echelle.nom == nom)):
            db.add(Echelle(nom=nom, valeurs=valeurs))
    for nom in LISTES:
        if not db.scalar(select(ListeValeur).where(ListeValeur.nom == nom)):
            db.add(ListeValeur(nom=nom, valeurs=_liste(nom), avec_autre=True))
    if not db.scalar(select(QuestionBibliotheque).limit(1)):
        for libelle, q in BIBLIOTHEQUE:
            d = {k: v for k, v in copy.deepcopy(q).items() if k != "condition"}
            db.add(QuestionBibliotheque(libelle=libelle, definition=d, cree_par=auteur_id))

    par_type: dict[str, Campagne] = {c.type: c for c in db.scalars(select(Campagne))}
    for c in CAMPAGNES:
        if c["type"] in par_type:
            continue
        camp = Campagne(nom=c["nom"], type=c["type"], delai_traitement_h=c.get("delai_traitement_h", 72), filtres={})
        db.add(camp)
        db.flush()
        par_type[c["type"]] = camp
        db.add(ParametreQuota(campagne_id=camp.id, capacite=c.get("capacite"), plancher_abandon=c.get("planchers"),
                              plancher_avec_sortie=c.get("planchers")))
        for i, (ligne, vjm) in enumerate(c["calculette"]):
            db.add(CalculetteLigne(campagne_id=camp.id, ligne=ligne, ordre=i, volume_journalier_majore=vjm,
                                   modifie_par=auteur_id, modifie_le=datetime.now()))
    for type_, nom, base, definition in QUESTIONNAIRES:
        camp = par_type[type_]
        existe = db.scalar(select(Questionnaire).where(Questionnaire.campagne_id == camp.id,
                                                       Questionnaire.base.is_(None) if base is None else Questionnaire.base == base))
        if existe:
            continue
        qst = Questionnaire(nom=nom, campagne_id=camp.id, base=base)
        db.add(qst)
        db.flush()
        db.add(QuestionnaireVersion(questionnaire_id=qst.id, numero=1, statut="publie", definition=copy.deepcopy(definition),
                                    publiee_par=auteur_id, publiee_le=datetime.now()))
    db.commit()

