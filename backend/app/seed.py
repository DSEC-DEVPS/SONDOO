"""Données initiales : comptes, campagne à froid (calculette et correspondances du cahier, 5.5), questionnaire."""
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from .config import get_settings
from .droits import CODES, FAMILLES, LIBELLES_FAMILLES, defauts
from .modeles_systeme import MODELES_SYSTEME, SOURCES_SYSTEME
from .models import (
    CalculetteLigne,
    Campagne,
    CorrespondanceLigne,
    Equipe,
    Lancement,
    ModeleCampagne,
    ModeleVersion,
    ParametreGlobal,
    ParametreQuota,
    Profil,
    ProfilPermission,
    Site,
    Questionnaire,
    QuestionnaireVersion,
    TypeSource,
    Utilisateur,
)
from .security import hacher
from .seed_questionnaires import completer, proposer_regles_exemple

CALCULETTE_FROID = [
    # KCRP, volume à sonder, volume réel, volume journalier, volume mensuel majoré, volume journalier majoré
    ("BACK OFFICE_CM", 1313, 1313, 59.7, 1804, 164.0),
    ("BACK OFFICE_Résidentiel", 833, 833, 37.8, 1166, 106.0),
    ("BACK OFFICE_TCC", 428, 428, 19.5, 589, 53.5),
    ("Plateau_7444", 387, 387, 17.6, 578, 52.6),
    ("BACK OFFICE HV", 383, 383, 17.4, 564, 51.3),
    ("BO 7414 TCC", 350, 380, 17.3, 537, 48.8),
    ("BO 7414 CM", 305, 380, 17.3, 532, 48.4),
    ("BO_SAV B2B", 210, 380, 17.3, 525, 47.7),
    ("EXPERT_N3", 330, 380, 17.3, 507, 46.1),
]

# Groupe CRM → KCRP (5.5, décisions du métier du 04/11/2026)
CORRESPONDANCES_FROID = [
    ("cloture", "EXPERT_N3", "ligne", "EXPERT_N3"),
    ("cloture", "BACKOFFICE_CM", "ligne", "BACK OFFICE_CM"),
    ("cloture", "BACKOFFICE_TCC", "ligne", "BACK OFFICE_TCC"),
    ("cloture", "BACKOFFICE RESIDENTIEL", "ligne", "BACK OFFICE_Résidentiel"),
    ("cloture", "BACKOFFICE_HV", "ligne", "BACK OFFICE HV"),
    ("cloture", "BACKOFFICE RESIDENTIEL CM", "ligne", "BO 7414 CM"),
    ("cloture", "BACKOFFICE RESIDENTIEL TCC", "ligne", "BO 7414 TCC"),
    ("cloture", "SAV B2B", "ligne", "BO_SAV B2B"),
    ("cloture", "SAV DEDIE B2B", "tout_prendre", None),
    ("creation", "Plateau_7444", "ligne", "Plateau_7444"),
    ("creation", "PLATEAU_CM_7414", "ligne", "BO 7414 CM"),
    ("creation", "PLATEAU_TCC_7414", "ligne", "BO 7414 TCC"),
]


def _echelle(*libelles: str) -> list[dict]:
    return [{"valeur": l, "libelle": l, "rang": 5 - i} for i, l in enumerate(libelles)]


SATISFACTION = _echelle("Très satisfait", "Satisfait", "Je ne sais pas / Je préfère ne pas répondre", "Insatisfait",
                        "Très insatisfait")
APPRECIATION = _echelle("Très bonne", "Bonne", "Je ne sais pas / Je préfère ne pas répondre", "Mauvaise", "Très mauvaise")
DELAI = _echelle("Très court", "Court", "Je ne sais pas / Je préfère ne pas répondre", "Long", "Très long")
EFFORT = _echelle("Très facile", "Facile", "Je ne sais pas / Je préfère ne pas répondre", "Difficile", "Très difficile")
OUI_NON_NSP = [{"valeur": "Oui", "libelle": "Oui"}, {"valeur": "Non", "libelle": "Non"},
               {"valeur": "NSP", "libelle": "Je ne sais pas"}]


def _q(code, texte, type_, options=None, indicateur=None, obligatoire=True, condition=None):
    q = {"code": code, "type": type_, "texte": {"fr": texte, "bm": ""}, "obligatoire": obligatoire, "commentaire": True}
    if options:
        q["options"] = options
    if indicateur:
        q["indicateur"] = indicateur
    if condition:
        q["condition"] = condition
    return q


# Questionnaire « Backoffice » de la campagne à froid (6.4). Les textes sont à aligner sur le
# questionnaire officiel du métier, et la traduction en bambara à saisir (B-10).
QUESTIONNAIRE_FROID = {
    "accroche": {"fr": "Bonjour, je suis {agent} du service client. Vous avez contacté notre service {service} le "
                       "{date_ticket} au sujet de « {motif} ». Votre demande a été traitée par nos équipes.", "bm": ""},
    "consentement": {"fr": "Acceptez-vous de répondre à quelques questions sur ce traitement ? Cela prendra 3 minutes.",
                     "bm": ""},
    "sections": [
        {"titre": "Satisfaction", "questions": [
            _q("Q1", "Globalement, êtes-vous satisfait du traitement de votre demande ?", "echelle", SATISFACTION, "CSAT"),
            _q("Q2", "Votre demande a-t-elle été résolue ?", "oui_non", OUI_NON_NSP, "FCR"),
            _q("Q3", "Le service vous a-t-il fait un retour sur le traitement de votre demande ?", "oui_non", OUI_NON_NSP),
        ]},
        {"titre": "Qualité du traitement", "questions": [
            _q("Q4", "Comment jugez-vous la pertinence des réponses apportées ?", "echelle", APPRECIATION),
            _q("Q5", "Comment jugez-vous le délai de traitement de votre demande ?", "echelle", DELAI),
            _q("Q6", "Quel effort avez-vous dû fournir pour obtenir une solution ?", "echelle", EFFORT),
        ]},
        {"titre": "Suggestions", "questions": [
            {**_q("Q7", "Avez-vous des remarques ou des suggestions pour améliorer notre service ?", "texte",
                  obligatoire=False), "commentaire": False},
        ]},
    ],
    "cloture": {"fr": "Merci pour votre temps et vos réponses. Bonne journée !", "bm": ""},
}

COMPTES_DEMO = [
    ("gestionnaire", "Awa Traoré", "gestionnaire"),
    ("responsable", "Moussa Keïta", "responsable"),
    ("superviseur", "Fatoumata Diarra", "superviseur"),
    ("agent1", "Ibrahim Coulibaly", "agent"),
    ("agent2", "Mariam Sangaré", "agent"),
    ("lecteur", "Direction", "lecteur"),
]


def main() -> None:
    from .db import SessionLocal

    with SessionLocal() as db:
        initialiser(db)


def initialiser(db: Session) -> None:
    s = get_settings()
    if not db.scalar(select(Utilisateur).limit(1)):
        _socle(db, s)
    admin = db.scalar(select(Utilisateur).where(Utilisateur.role == "admin").limit(1))
    assurer_catalogue(db)
    completer(db, admin.id if admin else None)
    assurer_modeles(db, admin.id if admin else None)
    assurer_droits(db)
    assurer_sites(db)
    proposer_regles_exemple(db)


def assurer_droits(db: Session) -> None:
    """Profils système et leurs permissions par défaut.

    Une permission apparue avec une nouvelle version est donnée une fois aux profils système qui l'ont par défaut ;
    ensuite, la matrice fait foi (un retrait fait dans l'écran n'est jamais annulé au démarrage).
    """
    existants = {p.code for p in db.scalars(select(Profil))}
    for f in FAMILLES:
        if f not in existants:
            db.add(Profil(code=f, libelle=LIBELLES_FAMILLES[f], famille=f, systeme=True))
    db.flush()
    p = db.get(ParametreGlobal, "_permissions_connues")
    # Aucune permission enregistrée (installation neuve, ou tables recréées) : tout est à donner
    connues = set(p.valeur) if p and db.scalar(select(ProfilPermission).limit(1)) else set()
    nouvelles = [c for c in CODES if c not in connues]
    if nouvelles:
        accordees = {(x.profil, x.permission) for x in db.scalars(select(ProfilPermission))}
        for f in FAMILLES:
            for c in nouvelles:
                if c in defauts(f) and (f, c) not in accordees:
                    db.add(ProfilPermission(profil=f, permission=c))
        if p is None:
            db.add(ParametreGlobal(cle="_permissions_connues", valeur=sorted(CODES)))
        else:
            p.valeur = sorted(connues | set(CODES))
    for u in db.scalars(select(Utilisateur).where(Utilisateur.profil.is_(None))):
        u.profil = u.role
    # Une fois : numéros en clair pour tous les profils, écrans et exports (décision métier de novembre 2026).
    # Les dérogations « refuser » posées sur un compte restent appliquées.
    if db.get(ParametreGlobal, "_numeros_en_clair_pour_tous") is None:
        db.flush()
        accordees = {(x.profil, x.permission) for x in db.scalars(select(ProfilPermission))}
        for prof in db.scalars(select(Profil)):
            if (prof.code, "reporting.voir_numeros") not in accordees:
                db.add(ProfilPermission(profil=prof.code, permission="reporting.voir_numeros"))
        db.add(ParametreGlobal(cle="_numeros_en_clair_pour_tous", valeur=True))
    db.commit()


def assurer_sites(db: Session) -> None:
    """Un site « Siège » à vision globale, exécutant par défaut, auquel tout ce qui n'a pas de site est rattaché."""
    siege = db.scalar(select(Site).order_by(Site.id).limit(1))
    if siege is None:
        siege = Site(nom="Siège", vision_globale=True, executant_defaut=True)
        db.add(siege)
        db.flush()
    for modele in (Utilisateur, Equipe, Campagne):
        for x in db.scalars(select(modele).where(modele.site_id.is_(None))):
            x.site_id = siege.id
    for l in db.scalars(select(Lancement).where(Lancement.site_executant_id.is_(None))):
        l.site_executant_id = siege.id
    db.commit()


def assurer_catalogue(db: Session) -> None:
    """Sources du système dans le catalogue (sans toucher aux libellés modifiés dans l'écran de paramétrage)."""
    connus = set(db.scalars(select(TypeSource.code)))
    for src in SOURCES_SYSTEME:
        if src["code"] not in connus:
            db.add(TypeSource(systeme=True, actif=True, **src))
    db.commit()


def assurer_modeles(db: Session, auteur: int | None) -> None:
    """Modèles livrés (version 1 publiée), puis rattachement des campagnes existantes à leur modèle d'origine."""
    par_code = {m.code: m for m in db.scalars(select(ModeleCampagne))}
    for m in MODELES_SYSTEME:
        if m["code"] in par_code:
            continue
        modele = ModeleCampagne(code=m["code"], nom=m["nom"], description=m["description"], systeme=True, cree_par=auteur)
        db.add(modele)
        db.flush()
        db.add(ModeleVersion(modele_id=modele.id, numero=1, statut="publie", definition=m["definition"],
                             commentaire="Version livrée avec SONDOO", cree_par=auteur, publiee_par=auteur,
                             publiee_le=datetime.now()))
        par_code[m["code"]] = modele
    for c in db.scalars(select(Campagne).where(Campagne.modele_id.is_(None))):
        if c.type in par_code:
            c.modele_id = par_code[c.type].id
    db.commit()


def _socle(db: Session, s) -> None:
    admin = Utilisateur(login=s.admin_login, nom="Administrateur", role="admin",
                        mot_de_passe_hash=hacher(s.admin_mot_de_passe), doit_changer_mdp=not s.donnees_demo)
    db.add(admin)
    db.flush()

    froid = Campagne(nom="À froid", type="froid", max_tentatives=3, delai_traitement_h=72,
                     filtres={"exclure_motif": {"groupes": ["Plateau_7444"], "texte": "APPEL DEST."}})
    db.add(froid)
    db.flush()
    db.add(ParametreQuota(campagne_id=froid.id))
    for i, (ligne, vs, vr, vj, vmm, vjm) in enumerate(CALCULETTE_FROID):
        db.add(CalculetteLigne(campagne_id=froid.id, ligne=ligne, ordre=i, volume_a_sonder=vs, volume_reel=vr,
                               volume_journalier=vj, volume_mensuel_majore=vmm, volume_journalier_majore=vjm,
                               modifie_par=admin.id, modifie_le=datetime.now()))
    for origine, groupe, action, ligne in CORRESPONDANCES_FROID:
        db.add(CorrespondanceLigne(campagne_id=froid.id, origine=origine, valeur_source=groupe, action=action, ligne=ligne))
    qst = Questionnaire(nom="Backoffice", campagne_id=froid.id)
    db.add(qst)
    db.flush()
    db.add(QuestionnaireVersion(questionnaire_id=qst.id, numero=1, statut="publie", definition=QUESTIONNAIRE_FROID,
                                publiee_par=admin.id, publiee_le=datetime.now()))

    if s.donnees_demo:
        equipe = Equipe(nom="Équipe sondage 1")
        db.add(equipe)
        db.flush()
        for login, nom, role in COMPTES_DEMO:
            u = Utilisateur(login=login, nom=nom, role=role, mot_de_passe_hash=hacher("Sondoo2026!"),
                            matricule=f"M{1000 + len(login)}", objectif_jour=40 if role == "agent" else None,
                            equipe_id=equipe.id if role in ("superviseur", "agent") else None)
            db.add(u)
            db.flush()
            if role == "superviseur":
                equipe.superviseur_id = u.id
    db.commit()


if __name__ == "__main__":
    main()
