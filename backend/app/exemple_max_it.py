"""Exemple « Max It » : une campagne ajoutée sans code, sur une source déclarée.

Les valeurs sont fictives et à ajuster le jour où les règles du métier seront connues (source, filtres, volume).
Installation : `python -m scripts.exemple_max_it` (ou `python scripts/exemple_max_it.py`) ; sans effet si déjà installé.
"""
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from .models import Campagne, ModeleCampagne, ModeleVersion, ParametreQuota, Questionnaire, QuestionnaireVersion, TypeSource

SOURCE = {
    "code": "maxit_souscriptions",
    "nom": "Souscriptions Max It (exemple)",
    "description": "Export fictif des souscriptions Max It, pour la démonstration.",
    "colonnes": [
        {"cle": "numero_souscription", "libelle": "N° Souscription", "type": "texte"},
        {"cle": "msisdn", "libelle": "MSISDN", "type": "numero"},
        {"cle": "date_souscription", "libelle": "Date souscription", "type": "date"},
        {"cle": "offre", "libelle": "Offre", "type": "texte"},
        {"cle": "canal", "libelle": "Canal de souscription", "type": "texte"},
        {"cle": "statut", "libelle": "Statut", "type": "texte"},
    ],
    "colonne_numero": "msisdn",
    "colonnes_date": ["date_souscription"],
    "signature": ["N° Souscription", "MSISDN", "Offre"],
}

DEFINITION = {
    "sources": [{"source": "maxit_souscriptions", "fenetre": {"colonnes": ["date_souscription"], "jours": 1},
                 "recence": ["date_souscription"], "libelle": "souscriptions",
                 "absence": "Aucune souscription Max It chargée pour le {jour}."}],
    "completude": {"mode": "chaque"},
    "date_par_defaut": "veille",
    "decoupage": {"type": "regles", "regles": [], "defaut": {"champ": "canal", "rejet": "canal absent"}},
    "filtres": [{"action": "garder", "rejet": "souscription non validée",
                 "si": {"champ": "statut", "op": "dans", "valeur": {"param": "statuts_retenus"}}},
                {"action": "exclure", "rejet": "offre exclue",
                 "si": {"champ": "offre", "op": "contient", "valeur": {"param": "offre_exclue"}}}],
    "donnees": {"offre": {"colonne": "offre"}, "canal": {"colonne": "canal"},
                "date_ticket": {"date_jj": {"colonnes": ["date_souscription"]}}, "agence": {"colonne": "Agence"}},
    "dedoublonnage": "numero", "unicite": "numero",
    "dimensionnement": {"strategie": "volume"},
    "bases": None,
    "entonnoir": {"chargement": "Souscriptions chargées pour la date", "selection": "Après filtres Max It"},
    "parametres": [
        {"cle": "statuts_retenus", "libelle": "Statuts retenus", "type": "liste", "defaut": ["Validée"]},
        {"cle": "offre_exclue", "libelle": "Exclure les offres contenant", "type": "texte", "defaut": ""},
    ],
}

QUESTIONNAIRE = {
    "accroche": {"fr": "Bonjour, vous avez souscrit à {offre} le {date_ticket} par {canal}.", "bm": ""},
    "consentement": {"fr": "Acceptez-vous de répondre à quatre questions ?", "bm": ""},
    "sections": [{"titre": "Satisfaction", "questions": [
        {"code": "Q1", "type": "oui_non", "texte": {"fr": "La souscription s'est-elle bien passée ?", "bm": ""},
         "obligatoire": True, "options": [
             {"valeur": "Oui", "libelle": "Oui"},
             {"valeur": "Non", "libelle": "Non", "commentaire": "obligatoire",
              "invite": {"fr": "Qu'est-ce qui s'est mal passé ?", "bm": ""}}]},
        {"code": "Q2", "type": "nps", "indicateur": "NPS", "obligatoire": True,
         "texte": {"fr": "De 0 à 10, recommanderiez-vous Max It à un proche ?", "bm": ""}},
        {"code": "Q3", "type": "oui_non", "obligatoire": True,
         "texte": {"fr": "Avez-vous utilisé Max It depuis votre souscription ?", "bm": ""},
         "options": [{"valeur": "Oui", "libelle": "Oui"}, {"valeur": "Non", "libelle": "Non", "commentaire": "demande",
                                                         "invite": {"fr": "Pourquoi ne l'avez-vous pas utilisé ?", "bm": ""}}]},
        {"code": "Q4", "type": "choix_unique", "obligatoire": True,
         "texte": {"fr": "À quelle fréquence l'utilisez-vous ?", "bm": ""},
         "options": [{"valeur": "jamais", "libelle": "Jamais"}, {"valeur": "mois", "libelle": "Quelques fois par mois"},
                     {"valeur": "semaine", "libelle": "Chaque semaine"}, {"valeur": "jour", "libelle": "Chaque jour"}]}]}],
    "cloture": {"fr": "Merci.", "bm": ""},
    # Exemples à valider par le métier (campagne fictive)
    "regles": [
        {"code": "R1", "libelle": "Pas utilisé mais fréquence déclarée", "niveau": "bloquante",
         "si": {"question": "Q3", "op": "eq", "valeur": "Non"}, "alors": {"question": "Q4", "op": "eq", "valeur": "jamais"},
         "message": {"fr": "Le client dit ne pas avoir utilisé Max It : la fréquence ne peut être que « Jamais ».", "bm": ""},
         "a_valider_metier": True},
        {"code": "R2", "libelle": "Souscription ratée mais recommande fortement", "niveau": "avertissement",
         "si": {"question": "Q1", "op": "eq", "valeur": "Non"}, "alors": {"question": "Q2", "op": "lte", "valeur": 8},
         "message": {"fr": "La souscription s'est mal passée mais le client recommande fortement (9 ou 10). Faites-le confirmer.",
                     "bm": ""},
         "a_valider_metier": True},
    ],
}


def installer(db: Session, auteur: int | None) -> Campagne:
    """Déclare la source, crée et publie le modèle, puis la campagne « Max It (exemple) » et son questionnaire."""
    if db.get(TypeSource, SOURCE["code"]) is None:
        db.add(TypeSource(**SOURCE, systeme=False, actif=True, cree_par=auteur))
    m = db.scalar(select(ModeleCampagne).where(ModeleCampagne.code == "max_it"))
    if m is None:
        m = ModeleCampagne(code="max_it", nom="Souscriptions Max It (exemple)", systeme=False, cree_par=auteur,
                           description="Exemple de modèle créé par paramétrage : souscriptions validées de la veille, "
                                       "une ligne par canal, volume choisi au lancement. À ajuster.")
        db.add(m)
        db.flush()
        db.add(ModeleVersion(modele_id=m.id, numero=1, statut="publie", definition=DEFINITION, cree_par=auteur,
                             publiee_par=auteur, publiee_le=datetime.now(), commentaire="Exemple livré"))
    c = db.scalar(select(Campagne).where(Campagne.nom == "Max It (exemple)"))
    if c is None:
        c = Campagne(nom="Max It (exemple)", type="max_it", modele_id=m.id, delai_traitement_h=72,
                     filtres={"offre_exclue": "Test interne"})
        db.add(c)
        db.flush()
        db.add(ParametreQuota(campagne_id=c.id, volume_oe=50))
        q = Questionnaire(nom="Satisfaction souscription", campagne_id=c.id)
        db.add(q)
        db.flush()
        db.add(QuestionnaireVersion(questionnaire_id=q.id, numero=1, statut="publie", definition=QUESTIONNAIRE,
                                    publiee_par=auteur, publiee_le=datetime.now()))
    db.commit()
    return c
