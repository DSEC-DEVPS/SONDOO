"""Modèle de données SONDOO (cahier des charges, section 12)."""
from datetime import date, datetime

from sqlalchemy import (
    JSON,
    Boolean,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .db import Base

# --- Énumérations (stockées en texte) ---------------------------------------

ROLES = ("admin", "gestionnaire", "responsable", "superviseur", "agent", "lecteur")
TYPES_CAMPAGNE = ("froid", "chaud", "dimelo", "oe", "svi")
TYPES_SOURCE = ("creation", "cloture", "digital", "email", "dimelo", "svi")

# Statuts d'une entrée (section 9)
STATUTS_EN_COURS = ("disponible", "en_cours", "a_rappeler", "non_joint")
STATUTS_FINAUX = ("sondee", "refus", "faux_numero", "hors_cible", "injoignable", "expiree", "annulee")

# Issues saisies par l'agent (D-03)
ISSUES_SANS_CONTACT = ("pas_de_reponse", "occupe", "messagerie")
ISSUES = ("sonde", "a_rappeler", *ISSUES_SANS_CONTACT, "refus", "faux_numero", "hors_cible")


def maintenant() -> datetime:
    return datetime.now()


# --- Organisation ------------------------------------------------------------


class Site(Base):
    """Lieu d'organisation : gère des campagnes, traite des lancements. Sans lien avec le « site » d'un ticket.

    Un site à vision globale voit et gère toutes les campagnes. Le site exécutant par défaut reçoit les lancements
    validés (sauf exception propre à une campagne).
    """

    __tablename__ = "site"
    id: Mapped[int] = mapped_column(primary_key=True)
    nom: Mapped[str] = mapped_column(String(100), unique=True)
    vision_globale: Mapped[bool] = mapped_column(Boolean, default=False)
    executant_defaut: Mapped[bool] = mapped_column(Boolean, default=False)
    actif: Mapped[bool] = mapped_column(Boolean, default=True)
    cree_le: Mapped[datetime] = mapped_column(DateTime, default=maintenant)


class Profil(Base):
    """Les 6 rôles d'origine et les profils créés dans la matrice. La famille fixe le périmètre (voir droits.py)."""

    __tablename__ = "profil"
    code: Mapped[str] = mapped_column(String(40), primary_key=True)
    libelle: Mapped[str] = mapped_column(String(120), unique=True)
    famille: Mapped[str] = mapped_column(String(20))
    systeme: Mapped[bool] = mapped_column(Boolean, default=False)
    cree_le: Mapped[datetime] = mapped_column(DateTime, default=maintenant)


class ProfilPermission(Base):
    __tablename__ = "profil_permission"
    profil: Mapped[str] = mapped_column(ForeignKey("profil.code"), primary_key=True)
    permission: Mapped[str] = mapped_column(String(60), primary_key=True)


class Equipe(Base):
    __tablename__ = "equipe"
    id: Mapped[int] = mapped_column(primary_key=True)
    nom: Mapped[str] = mapped_column(String(100), unique=True)
    superviseur_id: Mapped[int | None] = mapped_column(ForeignKey("utilisateur.id", use_alter=True))
    site_id: Mapped[int | None] = mapped_column(ForeignKey("site.id"), index=True)


class Utilisateur(Base):
    __tablename__ = "utilisateur"
    id: Mapped[int] = mapped_column(primary_key=True)
    login: Mapped[str] = mapped_column(String(60), unique=True)
    nom: Mapped[str] = mapped_column(String(120))
    matricule: Mapped[str | None] = mapped_column(String(40))
    # Famille du profil (l'un des 6 rôles d'origine) : fixe le périmètre et le fonctionnement (file d'appel…)
    role: Mapped[str] = mapped_column(String(20))
    # Profil de la matrice des droits ; par défaut, le profil système du même nom que le rôle
    profil: Mapped[str | None] = mapped_column(ForeignKey("profil.code"))
    site_id: Mapped[int | None] = mapped_column(ForeignKey("site.id"), index=True)
    mot_de_passe_hash: Mapped[str] = mapped_column(String(100))
    equipe_id: Mapped[int | None] = mapped_column(ForeignKey("equipe.id"))
    actif: Mapped[bool] = mapped_column(Boolean, default=True)
    echecs_connexion: Mapped[int] = mapped_column(Integer, default=0)
    verrouille: Mapped[bool] = mapped_column(Boolean, default=False)
    doit_changer_mdp: Mapped[bool] = mapped_column(Boolean, default=False)
    # Compétences (C-06) : listes vides = aucune restriction
    campagnes_autorisees: Mapped[list] = mapped_column(JSON, default=list)
    langues: Mapped[list] = mapped_column(JSON, default=list)
    objectif_jour: Mapped[int | None] = mapped_column(Integer)
    # Statut agent (D-05)
    statut_agent: Mapped[str] = mapped_column(String(20), default="hors_ligne")
    statut_depuis: Mapped[datetime | None] = mapped_column(DateTime)
    cree_le: Mapped[datetime] = mapped_column(DateTime, default=maintenant)

    equipe: Mapped[Equipe | None] = relationship(foreign_keys=[equipe_id])


class DerogationPermission(Base):
    """Droit accordé ou retiré à une personne, en plus de son profil ; éventuellement jusqu'à une date."""

    __tablename__ = "derogation_permission"
    __table_args__ = (UniqueConstraint("utilisateur_id", "permission"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    utilisateur_id: Mapped[int] = mapped_column(ForeignKey("utilisateur.id"), index=True)
    permission: Mapped[str] = mapped_column(String(60))
    effet: Mapped[str] = mapped_column(String(10))  # autoriser | refuser
    expire_le: Mapped[datetime | None] = mapped_column(DateTime)
    motif: Mapped[str | None] = mapped_column(String(500))
    cree_par: Mapped[int | None] = mapped_column(ForeignKey("utilisateur.id"))
    cree_le: Mapped[datetime] = mapped_column(DateTime, default=maintenant)


class StatutAgentHisto(Base):
    __tablename__ = "statut_agent"
    id: Mapped[int] = mapped_column(primary_key=True)
    utilisateur_id: Mapped[int] = mapped_column(ForeignKey("utilisateur.id"), index=True)
    statut: Mapped[str] = mapped_column(String(20))
    debut: Mapped[datetime] = mapped_column(DateTime)
    fin: Mapped[datetime | None] = mapped_column(DateTime)


class JetonRafraichissement(Base):
    __tablename__ = "jeton_rafraichissement"
    jti: Mapped[str] = mapped_column(String(64), primary_key=True)
    utilisateur_id: Mapped[int] = mapped_column(ForeignKey("utilisateur.id"), index=True)
    expire_le: Mapped[datetime] = mapped_column(DateTime)
    derniere_activite: Mapped[datetime] = mapped_column(DateTime)
    revoque: Mapped[bool] = mapped_column(Boolean, default=False)


class ParametreGlobal(Base):
    """Paramètres techniques et règles chiffrées modifiables (section 5 : rien en dur)."""

    __tablename__ = "parametre_global"
    cle: Mapped[str] = mapped_column(String(80), primary_key=True)
    valeur: Mapped[dict | list | int | str | float] = mapped_column(JSON)


class JournalAudit(Base):
    __tablename__ = "journal_audit"
    id: Mapped[int] = mapped_column(primary_key=True)
    utilisateur_id: Mapped[int | None] = mapped_column(ForeignKey("utilisateur.id"))
    action: Mapped[str] = mapped_column(String(80), index=True)
    objet: Mapped[str] = mapped_column(String(120))
    avant: Mapped[dict | None] = mapped_column(JSON)
    apres: Mapped[dict | None] = mapped_column(JSON)
    commentaire: Mapped[str | None] = mapped_column(String(500))
    horodatage: Mapped[datetime] = mapped_column(DateTime, default=maintenant, index=True)


# --- Sources (section 3) -----------------------------------------------------


class ImportLot(Base):
    __tablename__ = "import_lot"
    id: Mapped[int] = mapped_column(primary_key=True)
    nom_fichier: Mapped[str] = mapped_column(String(255))
    empreinte: Mapped[str] = mapped_column(String(64), unique=True)
    type_source: Mapped[str | None] = mapped_column(String(30))
    origine: Mapped[str] = mapped_column(String(20))  # dossier | televersement
    statut: Mapped[str] = mapped_column(String(20))  # charge | rejete
    charge_le: Mapped[datetime] = mapped_column(DateTime, default=maintenant)
    charge_par: Mapped[int | None] = mapped_column(ForeignKey("utilisateur.id"))
    lignes_lues: Mapped[int] = mapped_column(Integer, default=0)
    nouvelles: Mapped[int] = mapped_column(Integer, default=0)
    deja_presentes: Mapped[int] = mapped_column(Integer, default=0)
    rejetees: Mapped[int] = mapped_column(Integer, default=0)
    erreurs: Mapped[str | None] = mapped_column(Text)


class CorrespondanceColonne(Base):
    """Libellé d'un export → colonne d'une table de sources (paramétrable, 3.2)."""

    __tablename__ = "correspondance_colonne"
    __table_args__ = (UniqueConstraint("type_source", "colonne"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    type_source: Mapped[str] = mapped_column(String(20))
    colonne: Mapped[str] = mapped_column(String(60))
    libelle_export: Mapped[str] = mapped_column(String(255))


class _SourceMixin:
    id: Mapped[int] = mapped_column(primary_key=True)
    empreinte: Mapped[str] = mapped_column(String(64), unique=True)
    lot_id: Mapped[int] = mapped_column(ForeignKey("import_lot.id"), index=True)
    numero_brut: Mapped[str | None] = mapped_column(String(60))
    numero: Mapped[str | None] = mapped_column(String(8), index=True)
    motif_rejet_numero: Mapped[str | None] = mapped_column(String(40))
    autres: Mapped[dict] = mapped_column(JSON, default=dict)


class _TicketCrmMixin(_SourceMixin):
    numero_case: Mapped[str | None] = mapped_column(String(60), index=True)
    cree_le: Mapped[datetime | None] = mapped_column(DateTime, index=True)
    modifie_le: Mapped[datetime | None] = mapped_column(DateTime, index=True)
    groupe_traitement: Mapped[str | None] = mapped_column(String(120))
    service: Mapped[str | None] = mapped_column(String(60))
    site: Mapped[str | None] = mapped_column(String(60))
    motif: Mapped[str | None] = mapped_column(String(255))
    cree_par: Mapped[str | None] = mapped_column(String(120))


class SrcTicketCreation(_TicketCrmMixin, Base):
    __tablename__ = "src_ticket_creation"


class SrcTicketCloture(_TicketCrmMixin, Base):
    __tablename__ = "src_ticket_cloture"


class _TicketDigitalMixin(_SourceMixin):
    numero_case: Mapped[str | None] = mapped_column(String(60), index=True)
    cree_le: Mapped[datetime | None] = mapped_column(DateTime, index=True)
    id_conversation: Mapped[str | None] = mapped_column(String(120), index=True)
    canal_social: Mapped[str | None] = mapped_column(String(60))
    source: Mapped[str | None] = mapped_column(String(120))
    groupe_traitement: Mapped[str | None] = mapped_column(String(120))
    motif: Mapped[str | None] = mapped_column(String(255))


class SrcTicketDigital(_TicketDigitalMixin, Base):
    __tablename__ = "src_ticket_digital"


class SrcTicketEmail(_TicketDigitalMixin, Base):
    __tablename__ = "src_ticket_email"


class SrcDimeloIntervention(_SourceMixin, Base):
    __tablename__ = "src_dimelo_intervention"
    ident: Mapped[str | None] = mapped_column(String(60), index=True)
    content_thread_id: Mapped[str | None] = mapped_column(String(120), index=True)
    source_type: Mapped[str | None] = mapped_column(String(60))
    source_name: Mapped[str | None] = mapped_column(String(120))
    created_at: Mapped[datetime | None] = mapped_column(DateTime, index=True)


class SrcSviAppel(_SourceMixin, Base):
    __tablename__ = "src_svi_appel"
    interaction_id: Mapped[str | None] = mapped_column(String(80), index=True)
    numero_col: Mapped[str | None] = mapped_column(String(60))
    service: Mapped[str | None] = mapped_column(String(60))
    dim_attribute_1: Mapped[str | None] = mapped_column(String(120))
    dim_attribute_2: Mapped[str | None] = mapped_column(String(120))
    date_debut: Mapped[datetime | None] = mapped_column(DateTime, index=True)


class TypeSource(Base):
    """Catalogue des sources (3.2) : les 6 sources du système et les sources déclarées sans code.

    `colonnes` : [{"cle", "libelle", "type"}] avec type texte | date | nombre | numero. Pour une source du système,
    les clés sont les colonnes de sa table et les libellés restent modifiables par `CorrespondanceColonne`.
    """

    __tablename__ = "type_source"
    code: Mapped[str] = mapped_column(String(30), primary_key=True)
    nom: Mapped[str] = mapped_column(String(120), unique=True)
    description: Mapped[str | None] = mapped_column(String(500))
    systeme: Mapped[bool] = mapped_column(Boolean, default=False)
    actif: Mapped[bool] = mapped_column(Boolean, default=True)
    colonnes: Mapped[list] = mapped_column(JSON, default=list)
    colonne_numero: Mapped[str | None] = mapped_column(String(60))
    # Date de référence d'une ligne : la première de ces colonnes qui est renseignée
    colonnes_date: Mapped[list] = mapped_column(JSON, default=list)
    # Libellés d'en-têtes qui suffisent à reconnaître le fichier
    signature: Mapped[list] = mapped_column(JSON, default=list)
    # Mots du nom de fichier qui départagent deux sources aux mêmes en-têtes (créations et clôtures)
    mots_nom_fichier: Mapped[list] = mapped_column(JSON, default=list)
    ordre: Mapped[int] = mapped_column(Integer, default=100)
    cree_par: Mapped[int | None] = mapped_column(ForeignKey("utilisateur.id"))
    cree_le: Mapped[datetime] = mapped_column(DateTime, default=maintenant)
    modifie_le: Mapped[datetime | None] = mapped_column(DateTime)


class SrcGenerique(_SourceMixin, Base):
    """Lignes des sources déclarées : numéro normalisé, date de référence et valeurs des colonnes déclarées."""

    __tablename__ = "src_generique"
    __table_args__ = (Index("ix_src_generique_type_date", "type_source", "date_ref"),)
    type_source: Mapped[str] = mapped_column(ForeignKey("type_source.code"))  # index composé avec date_ref
    date_ref: Mapped[datetime | None] = mapped_column(DateTime, index=True)
    valeurs: Mapped[dict] = mapped_column(JSON, default=dict)


TABLES_SOURCES: dict[str, type[_SourceMixin]] = {
    "creation": SrcTicketCreation,
    "cloture": SrcTicketCloture,
    "digital": SrcTicketDigital,
    "email": SrcTicketEmail,
    "dimelo": SrcDimeloIntervention,
    "svi": SrcSviAppel,
}


# --- Campagnes (module A) ----------------------------------------------------


class ModeleCampagne(Base):
    """Modèle de campagne : le déroulé d'un lancement (sources, filtres, découpage, dimensionnement…), versionné."""

    __tablename__ = "modele_campagne"
    id: Mapped[int] = mapped_column(primary_key=True)
    code: Mapped[str] = mapped_column(String(40), unique=True)
    nom: Mapped[str] = mapped_column(String(120), unique=True)
    description: Mapped[str | None] = mapped_column(String(1000))
    systeme: Mapped[bool] = mapped_column(Boolean, default=False)  # livré avec SONDOO
    actif: Mapped[bool] = mapped_column(Boolean, default=True)
    cree_par: Mapped[int | None] = mapped_column(ForeignKey("utilisateur.id"))
    cree_le: Mapped[datetime] = mapped_column(DateTime, default=maintenant)


class ModeleVersion(Base):
    """brouillon → publie → archive. Un lancement garde la définition de la version en vigueur à son calcul."""

    __tablename__ = "modele_version"
    __table_args__ = (UniqueConstraint("modele_id", "numero"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    modele_id: Mapped[int] = mapped_column(ForeignKey("modele_campagne.id"), index=True)
    numero: Mapped[int] = mapped_column(Integer)
    statut: Mapped[str] = mapped_column(String(20), default="brouillon")
    definition: Mapped[dict] = mapped_column(JSON, default=dict)
    commentaire: Mapped[str | None] = mapped_column(String(500))
    cree_par: Mapped[int | None] = mapped_column(ForeignKey("utilisateur.id"))
    cree_le: Mapped[datetime] = mapped_column(DateTime, default=maintenant)
    publiee_par: Mapped[int | None] = mapped_column(ForeignKey("utilisateur.id"))
    publiee_le: Mapped[datetime | None] = mapped_column(DateTime)


class Campagne(Base):
    __tablename__ = "campagne"
    id: Mapped[int] = mapped_column(primary_key=True)
    nom: Mapped[str] = mapped_column(String(100), unique=True)
    # Code du modèle d'origine (froid, chaud, svi, dimelo, oe…) : indicatif, aucun traitement n'en dépend
    type: Mapped[str] = mapped_column(String(40))
    modele_id: Mapped[int | None] = mapped_column(ForeignKey("modele_campagne.id"), index=True)
    # Site gestionnaire ; site qui traite ses lancements par défaut, s'il diffère du site exécutant par défaut
    site_id: Mapped[int | None] = mapped_column(ForeignKey("site.id"), index=True)
    site_executant_id: Mapped[int | None] = mapped_column(ForeignKey("site.id"))
    actif: Mapped[bool] = mapped_column(Boolean, default=True)
    delai_exclusion_jours: Mapped[int] = mapped_column(Integer, default=45)
    # Paramètres d'appel (7.3)
    max_tentatives: Mapped[int] = mapped_column(Integer, default=3)
    delais_tentatives_min: Mapped[list] = mapped_column(JSON, default=lambda: [120, 1560, 1440])
    heure_debut: Mapped[int] = mapped_column(Integer, default=8)
    heure_fin: Mapped[int] = mapped_column(Integer, default=20)
    jours_appel: Mapped[list] = mapped_column(JSON, default=lambda: [0, 1, 2, 3, 4])
    delai_traitement_h: Mapped[int] = mapped_column(Integer, default=72)
    reservation_min: Mapped[int] = mapped_column(Integer, default=15)
    # Filtres propres à la campagne (5.4), par ex. texte « APPEL DEST. » au froid
    filtres: Mapped[dict] = mapped_column(JSON, default=dict)


class CalculetteLigne(Base):
    __tablename__ = "calculette_ligne"
    __table_args__ = (UniqueConstraint("campagne_id", "ligne"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    campagne_id: Mapped[int] = mapped_column(ForeignKey("campagne.id"), index=True)
    ligne: Mapped[str] = mapped_column(String(80))
    ordre: Mapped[int] = mapped_column(Integer, default=0)
    volume_a_sonder: Mapped[float | None] = mapped_column(Float)
    volume_reel: Mapped[float | None] = mapped_column(Float)
    volume_journalier: Mapped[float | None] = mapped_column(Float)
    volume_mensuel_majore: Mapped[float | None] = mapped_column(Float)
    volume_journalier_majore: Mapped[float] = mapped_column(Float, default=0)
    modifie_par: Mapped[int | None] = mapped_column(ForeignKey("utilisateur.id"))
    modifie_le: Mapped[datetime | None] = mapped_column(DateTime)


class ParametreQuota(Base):
    __tablename__ = "parametre_quota"
    campagne_id: Mapped[int] = mapped_column(ForeignKey("campagne.id"), primary_key=True)
    capacite: Mapped[int | None] = mapped_column(Integer)
    plancher_abandon: Mapped[int | None] = mapped_column(Integer)
    plancher_avec_sortie: Mapped[int | None] = mapped_column(Integer)
    volume_oe: Mapped[int | None] = mapped_column(Integer)  # volume par défaut des modèles « volume choisi »
    planchers: Mapped[dict] = mapped_column(JSON, default=dict)  # ligne → plancher (stratégie avec planchers)


class CorrespondanceLigne(Base):
    """Valeur d'une source → ligne de quota (A-04). action : ligne | tout_prendre | ecarter."""

    __tablename__ = "correspondance_ligne"
    __table_args__ = (UniqueConstraint("campagne_id", "origine", "valeur_source"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    campagne_id: Mapped[int] = mapped_column(ForeignKey("campagne.id"), index=True)
    # Pour le froid : table où le groupe est pris (cloture pour BO/Expert/SAV, creation pour FO)
    origine: Mapped[str] = mapped_column(String(20), default="cloture")
    valeur_source: Mapped[str] = mapped_column(String(120))
    action: Mapped[str] = mapped_column(String(20), default="ligne")
    ligne: Mapped[str | None] = mapped_column(String(80))


class HistoriqueParametre(Base):
    __tablename__ = "historique_parametre"
    id: Mapped[int] = mapped_column(primary_key=True)
    campagne_id: Mapped[int] = mapped_column(ForeignKey("campagne.id"), index=True)
    objet: Mapped[str] = mapped_column(String(120))
    avant: Mapped[dict | list | None] = mapped_column(JSON)
    apres: Mapped[dict | list | None] = mapped_column(JSON)
    auteur_id: Mapped[int | None] = mapped_column(ForeignKey("utilisateur.id"))
    date: Mapped[datetime] = mapped_column(DateTime, default=maintenant)


# --- Lancements --------------------------------------------------------------


class Lancement(Base):
    __tablename__ = "lancement"
    id: Mapped[int] = mapped_column(primary_key=True)
    campagne_id: Mapped[int] = mapped_column(ForeignKey("campagne.id"), index=True)
    date_reference: Mapped[date] = mapped_column(Date)
    # calcule → valide → cloture ; ou annule
    statut: Mapped[str] = mapped_column(String(20), default="calcule")
    graine: Mapped[int] = mapped_column(Integer)
    instantane: Mapped[dict] = mapped_column(JSON, default=dict)  # calculette, paramètres, délai
    entonnoir: Mapped[list] = mapped_column(JSON, default=list)
    alertes: Mapped[list] = mapped_column(JSON, default=list)
    blocages: Mapped[list] = mapped_column(JSON, default=list)
    priorite: Mapped[int] = mapped_column(Integer, default=0)
    en_pause: Mapped[bool] = mapped_column(Boolean, default=False)
    # Site qui traite le lancement, et ses équipes retenues (liste vide : toutes les équipes du site). Chaque équipe
    # retenue reçoit un lot d'entrées (Entree.equipe_id), fixé par la distribution du site exécutant.
    site_executant_id: Mapped[int | None] = mapped_column(ForeignKey("site.id"), index=True)
    equipes: Mapped[list] = mapped_column(JSON, default=list)
    date_limite: Mapped[datetime | None] = mapped_column(DateTime)
    cree_par: Mapped[int | None] = mapped_column(ForeignKey("utilisateur.id"))
    cree_le: Mapped[datetime] = mapped_column(DateTime, default=maintenant)
    valide_par: Mapped[int | None] = mapped_column(ForeignKey("utilisateur.id"))
    valide_le: Mapped[datetime | None] = mapped_column(DateTime)
    cloture_le: Mapped[datetime | None] = mapped_column(DateTime)

    campagne: Mapped[Campagne] = relationship()


class Candidat(Base):
    """Client éligible après nettoyage et exclusion, avant tirage (conservé pour le rejeu A-13)."""

    __tablename__ = "candidat"
    id: Mapped[int] = mapped_column(primary_key=True)
    lancement_id: Mapped[int] = mapped_column(ForeignKey("lancement.id", ondelete="CASCADE"), index=True)
    ligne: Mapped[str] = mapped_column(String(80))
    numero: Mapped[str] = mapped_column(String(8))
    source_ref: Mapped[str] = mapped_column(String(60))
    donnees: Mapped[dict] = mapped_column(JSON, default=dict)


class Quota(Base):
    __tablename__ = "quota"
    __table_args__ = (UniqueConstraint("lancement_id", "ligne"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    lancement_id: Mapped[int] = mapped_column(ForeignKey("lancement.id", ondelete="CASCADE"), index=True)
    ligne: Mapped[str] = mapped_column(String(80))
    ordre: Mapped[int] = mapped_column(Integer, default=0)
    echantillon: Mapped[int] = mapped_column(Integer, default=0)
    disponible: Mapped[int] = mapped_column(Integer, default=0)
    quota_calcule: Mapped[int] = mapped_column(Integer, default=0)
    quota_final: Mapped[int] = mapped_column(Integer, default=0)
    tout_prendre: Mapped[bool] = mapped_column(Boolean, default=False)
    objectif_mensuel: Mapped[float | None] = mapped_column(Float)
    sondes: Mapped[int] = mapped_column(Integer, default=0)
    ajuste_par: Mapped[int | None] = mapped_column(ForeignKey("utilisateur.id"))


# --- Sondage -----------------------------------------------------------------


class Entree(Base):
    __tablename__ = "entree"
    __table_args__ = (Index("ix_entree_file", "statut", "prochaine_tentative_a", "lancement_id"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    lancement_id: Mapped[int] = mapped_column(ForeignKey("lancement.id"), index=True)
    quota_id: Mapped[int] = mapped_column(ForeignKey("quota.id"), index=True)
    ligne: Mapped[str] = mapped_column(String(80))
    numero: Mapped[str] = mapped_column(String(8), index=True)
    source_ref: Mapped[str] = mapped_column(String(60))
    donnees: Mapped[dict] = mapped_column(JSON, default=dict)
    questionnaire_version_id: Mapped[int | None] = mapped_column(ForeignKey("questionnaire_version.id"))
    statut: Mapped[str] = mapped_column(String(20), default="disponible")
    statut_precedent: Mapped[str | None] = mapped_column(String(20))
    alea: Mapped[float] = mapped_column(Float, default=0)
    nb_tentatives: Mapped[int] = mapped_column(Integer, default=0)  # tentatives sans contact
    prochaine_tentative_a: Mapped[datetime | None] = mapped_column(DateTime)
    reservee_par: Mapped[int | None] = mapped_column(ForeignKey("utilisateur.id"), index=True)
    reservee_jusqua: Mapped[datetime | None] = mapped_column(DateTime)
    attribuee_a: Mapped[int | None] = mapped_column(ForeignKey("utilisateur.id"), index=True)
    # Lot d'équipe : quand un lancement est distribué entre plusieurs équipes, l'entrée n'est servie qu'à cette équipe
    equipe_id: Mapped[int | None] = mapped_column(ForeignKey("equipe.id"), index=True)
    rappel_a: Mapped[datetime | None] = mapped_column(DateTime)
    rappel_agent_id: Mapped[int | None] = mapped_column(ForeignKey("utilisateur.id"))
    rappel_note: Mapped[str | None] = mapped_column(String(500))
    contexte: Mapped[dict] = mapped_column(JSON, default=dict)  # région, langue (B-13)
    derniere_question: Mapped[str | None] = mapped_column(String(40))
    final_le: Mapped[datetime | None] = mapped_column(DateTime)
    maj_le: Mapped[datetime] = mapped_column(DateTime, default=maintenant, onupdate=maintenant)


class Tentative(Base):
    __tablename__ = "tentative"
    id: Mapped[int] = mapped_column(primary_key=True)
    entree_id: Mapped[int] = mapped_column(ForeignKey("entree.id"), index=True)
    agent_id: Mapped[int] = mapped_column(ForeignKey("utilisateur.id"), index=True)
    debut: Mapped[datetime] = mapped_column(DateTime)
    fin: Mapped[datetime | None] = mapped_column(DateTime)
    issue: Mapped[str | None] = mapped_column(String(20))
    note: Mapped[str | None] = mapped_column(String(500))
    rappel_pour: Mapped[datetime | None] = mapped_column(DateTime)
    signalee: Mapped[bool] = mapped_column(Boolean, default=False)
    motif_signalement: Mapped[str | None] = mapped_column(String(120))
    # Alerte automatique sur la tentative, marquée comme vue par la supervision
    vue_par: Mapped[int | None] = mapped_column(ForeignKey("utilisateur.id"))
    vue_le: Mapped[datetime | None] = mapped_column(DateTime)


class Reponse(Base):
    __tablename__ = "reponse"
    __table_args__ = (UniqueConstraint("entree_id", "question"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    entree_id: Mapped[int] = mapped_column(ForeignKey("entree.id"), index=True)
    question: Mapped[str] = mapped_column(String(40))
    valeur: Mapped[dict | list | str | int | float | None] = mapped_column(JSON)
    commentaire: Mapped[str | None] = mapped_column(Text)
    precision: Mapped[str | None] = mapped_column(String(500))  # texte saisi pour le choix « Autre » (B-12)
    # commentaire demandé par une réponse choisie : {valeur de l'option: texte}
    commentaires_choix: Mapped[dict | None] = mapped_column(JSON)
    saisie_par: Mapped[int] = mapped_column(ForeignKey("utilisateur.id"))
    saisie_le: Mapped[datetime] = mapped_column(DateTime, default=maintenant)
    corrigee_par: Mapped[int | None] = mapped_column(ForeignKey("utilisateur.id"))
    motif_correction: Mapped[str | None] = mapped_column(String(500))
    ancienne_valeur: Mapped[dict | list | str | int | float | None] = mapped_column(JSON)


class JustificationCoherence(Base):
    """Justification donnée par l'agent pour une règle de cohérence « avertissement » non respectée."""

    __tablename__ = "justification_coherence"
    id: Mapped[int] = mapped_column(primary_key=True)
    entree_id: Mapped[int] = mapped_column(ForeignKey("entree.id"), index=True)
    tentative_id: Mapped[int | None] = mapped_column(ForeignKey("tentative.id"))
    regle: Mapped[str] = mapped_column(String(40))
    libelle: Mapped[str | None] = mapped_column(String(255))
    message: Mapped[str | None] = mapped_column(String(500))
    questions: Mapped[list] = mapped_column(JSON, default=list)
    justification: Mapped[str] = mapped_column(Text)
    agent_id: Mapped[int] = mapped_column(ForeignKey("utilisateur.id"))
    cree_le: Mapped[datetime] = mapped_column(DateTime, default=maintenant)


# --- Supervision (module E) --------------------------------------------------


class Alerte(Base):
    """Alerte calculée par le serveur toutes les 5 minutes (10.3). `cle` identifie une même situation."""

    __tablename__ = "alerte"
    id: Mapped[int] = mapped_column(primary_key=True)
    cle: Mapped[str] = mapped_column(String(160), index=True)
    type: Mapped[str] = mapped_column(String(40))
    niveau: Mapped[str] = mapped_column(String(10), default="warn")  # warn | danger
    message: Mapped[str] = mapped_column(String(500))
    destinataires: Mapped[list] = mapped_column(JSON)  # rôles
    lancement_id: Mapped[int | None] = mapped_column(ForeignKey("lancement.id"))
    agent_id: Mapped[int | None] = mapped_column(ForeignKey("utilisateur.id"))
    equipe_id: Mapped[int | None] = mapped_column(ForeignKey("equipe.id"))
    active: Mapped[bool] = mapped_column(Boolean, default=True, index=True)
    creee_le: Mapped[datetime] = mapped_column(DateTime, default=maintenant)
    maj_le: Mapped[datetime] = mapped_column(DateTime, default=maintenant)
    resolue_le: Mapped[datetime | None] = mapped_column(DateTime)


class Controle(Base):
    """Contrôle d'une entrée (10.4 et 8.1) : relecture d'un questionnaire ou contre-appel de contrôle."""

    __tablename__ = "controle"
    __table_args__ = (UniqueConstraint("entree_id", "type"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    entree_id: Mapped[int] = mapped_column(ForeignKey("entree.id"), index=True)
    agent_id: Mapped[int | None] = mapped_column(ForeignKey("utilisateur.id"), index=True)
    type: Mapped[str] = mapped_column(String(20))  # relecture | contre_appel
    raison: Mapped[str] = mapped_column(String(40))  # echantillon | questionnaire_court | demande | incoherence
    # Relecture : a_controler (Non relu), conforme, a_verifier (Anomalie à traiter), puis corrige ou anomalie_close.
    # Contre-appel : a_controler (À rappeler), confirme, non_confirme, injoignable. Libellés : app/libelles.py
    statut: Mapped[str] = mapped_column(String(20), default="a_controler", index=True)
    commentaire: Mapped[str | None] = mapped_column(String(500))
    # Contre-appel : essais faits (sans réponse, ou client qui demande qu'on le rappelle) et heure demandée
    essais: Mapped[int] = mapped_column(Integer, default=0)
    rappel_a: Mapped[datetime | None] = mapped_column(DateTime)
    # Contre-appel demandé depuis une anomalie : la relecture qu'il vient trancher
    relecture_id: Mapped[int | None] = mapped_column(ForeignKey("controle.id"))
    # Suite donnée à une anomalie : motif de la correction, ou commentaire de clôture
    suivi: Mapped[str | None] = mapped_column(String(500))
    suivi_par: Mapped[int | None] = mapped_column(ForeignKey("utilisateur.id"))
    suivi_le: Mapped[datetime | None] = mapped_column(DateTime)
    cree_le: Mapped[datetime] = mapped_column(DateTime, default=maintenant)
    controle_par: Mapped[int | None] = mapped_column(ForeignKey("utilisateur.id"))
    controle_le: Mapped[datetime | None] = mapped_column(DateTime)


class Signalement(Base):
    """Entrée signalée par un agent à son superviseur (D-10)."""

    __tablename__ = "signalement"
    id: Mapped[int] = mapped_column(primary_key=True)
    entree_id: Mapped[int] = mapped_column(ForeignKey("entree.id"), index=True)
    agent_id: Mapped[int] = mapped_column(ForeignKey("utilisateur.id"), index=True)
    motif: Mapped[str] = mapped_column(String(40))  # client_mecontent | donnees_erronees | autre
    commentaire: Mapped[str | None] = mapped_column(String(500))
    statut: Mapped[str] = mapped_column(String(20), default="ouvert", index=True)  # ouvert | traite
    cree_le: Mapped[datetime] = mapped_column(DateTime, default=maintenant)
    traite_par: Mapped[int | None] = mapped_column(ForeignKey("utilisateur.id"))
    traite_le: Mapped[datetime | None] = mapped_column(DateTime)
    reponse: Mapped[str | None] = mapped_column(String(500))
    action: Mapped[str | None] = mapped_column(String(40))  # suite donnée, voir app/libelles.py


# --- Reporting et conservation (module F, 3.3) -------------------------------


class IndicateurMensuel(Base):
    """Compteurs agrégés par mois, campagne et ligne, sans numéro client : gardés après la libération de l'outil."""

    __tablename__ = "indicateur_mensuel"
    __table_args__ = (UniqueConstraint("mois", "campagne_id", "ligne"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    mois: Mapped[str] = mapped_column(String(7), index=True)  # AAAA-MM
    campagne_id: Mapped[int] = mapped_column(ForeignKey("campagne.id"), index=True)
    ligne: Mapped[str] = mapped_column(String(80))
    finales: Mapped[int] = mapped_column(Integer, default=0)
    contact: Mapped[int] = mapped_column(Integer, default=0)
    sondees: Mapped[int] = mapped_column(Integer, default=0)
    refus: Mapped[int] = mapped_column(Integer, default=0)
    tentatives: Mapped[int] = mapped_column(Integer, default=0)
    csat_favorables: Mapped[int] = mapped_column(Integer, default=0)
    csat_reponses: Mapped[int] = mapped_column(Integer, default=0)
    # Ajouté en décembre 2026 : vide pour les mois agrégés avant, tant qu'ils n'ont pas été recalculés
    dsat_defavorables: Mapped[int | None] = mapped_column(Integer)
    nps_promoteurs: Mapped[int] = mapped_column(Integer, default=0)
    nps_detracteurs: Mapped[int] = mapped_column(Integer, default=0)
    nps_reponses: Mapped[int] = mapped_column(Integer, default=0)
    fcr_oui: Mapped[int] = mapped_column(Integer, default=0)
    fcr_reponses: Mapped[int] = mapped_column(Integer, default=0)
    objectif: Mapped[float | None] = mapped_column(Float)
    calcule_le: Mapped[datetime] = mapped_column(DateTime, default=maintenant)


class CauseOption(Base):
    """Option de l'arborescence des causes d'insatisfaction : une arborescence par campagne et par indicateur
    (DSAT, NPS, FCR), sur 5 niveaux de listes liées (le niveau 1 n'a pas de parent)."""

    __tablename__ = "cause_option"
    id: Mapped[int] = mapped_column(primary_key=True)
    campagne_id: Mapped[int] = mapped_column(ForeignKey("campagne.id"), index=True)
    indicateur: Mapped[str] = mapped_column(String(10))  # DSAT | NPS | FCR
    parent_id: Mapped[int | None] = mapped_column(ForeignKey("cause_option.id"), index=True)
    niveau: Mapped[int] = mapped_column(Integer)  # 1 à 5
    libelle: Mapped[str] = mapped_column(String(200))
    ordre: Mapped[int] = mapped_column(Integer, default=0)


class AnalyseCause(Base):
    """Analyse de la cause d'un indicateur alarmant d'une entrée : une par entrée et par indicateur.
    Les libellés choisis sont recopiés, pour qu'une modification de l'arborescence ne change pas l'analyse."""

    __tablename__ = "analyse_cause"
    __table_args__ = (UniqueConstraint("entree_id", "indicateur", name="uq_analyse_entree_indicateur"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    entree_id: Mapped[int] = mapped_column(ForeignKey("entree.id"), index=True)
    indicateur: Mapped[str] = mapped_column(String(10))  # DSAT | NPS | FCR
    valeur: Mapped[str | None] = mapped_column(String(100))  # réponse du client au moment de l'analyse
    niveau1: Mapped[str | None] = mapped_column(String(200))
    niveau2: Mapped[str | None] = mapped_column(String(200))
    niveau3: Mapped[str | None] = mapped_column(String(200))
    niveau4: Mapped[str | None] = mapped_column(String(200))
    niveau5: Mapped[str | None] = mapped_column(String(200))
    commentaire: Mapped[str] = mapped_column(Text)
    action: Mapped[str | None] = mapped_column(String(500))  # action menée auprès du client
    auteur_id: Mapped[int | None] = mapped_column(ForeignKey("utilisateur.id"))
    cree_le: Mapped[datetime] = mapped_column(DateTime, default=maintenant)
    modifie_par: Mapped[int | None] = mapped_column(ForeignKey("utilisateur.id"))
    modifie_le: Mapped[datetime | None] = mapped_column(DateTime)

class Fichier(Base):
    """Fichier produit par SONDOO et téléchargeable depuis l'outil : export de conservation."""

    __tablename__ = "fichier"
    id: Mapped[int] = mapped_column(primary_key=True)
    type: Mapped[str] = mapped_column(String(20), index=True)  # archive | export
    nom: Mapped[str] = mapped_column(String(255))
    chemin: Mapped[str] = mapped_column(String(500))
    taille: Mapped[int] = mapped_column(Integer, default=0)
    cree_par: Mapped[int | None] = mapped_column(ForeignKey("utilisateur.id"))
    cree_le: Mapped[datetime] = mapped_column(DateTime, default=maintenant)
    expire_le: Mapped[datetime | None] = mapped_column(DateTime)
    # Journal de l'export (3.3) : campagnes, période, mode, nombre de lignes, contrôle avant suppression
    details: Mapped[dict] = mapped_column(JSON, default=dict)


# --- Questionnaires (module B) ----------------------------------------------


class Questionnaire(Base):
    __tablename__ = "questionnaire"
    id: Mapped[int] = mapped_column(primary_key=True)
    nom: Mapped[str] = mapped_column(String(120))
    campagne_id: Mapped[int | None] = mapped_column(ForeignKey("campagne.id"), index=True)
    base: Mapped[str | None] = mapped_column(String(40))  # ABANDON / AVEC SORTIE / GLOBALE pour le SVI


class QuestionnaireVersion(Base):
    __tablename__ = "questionnaire_version"
    __table_args__ = (UniqueConstraint("questionnaire_id", "numero"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    questionnaire_id: Mapped[int] = mapped_column(ForeignKey("questionnaire.id"), index=True)
    numero: Mapped[int] = mapped_column(Integer)
    statut: Mapped[str] = mapped_column(String(20), default="brouillon")  # brouillon | publie | archive
    definition: Mapped[dict] = mapped_column(JSON)
    cree_le: Mapped[datetime] = mapped_column(DateTime, default=maintenant)
    publiee_par: Mapped[int | None] = mapped_column(ForeignKey("utilisateur.id"))
    publiee_le: Mapped[datetime | None] = mapped_column(DateTime)


class Echelle(Base):
    """Échelle de réponse réutilisable (6.4) ; chaque valeur a un rang de 1 à 5 pour le CSAT."""

    __tablename__ = "echelle"
    id: Mapped[int] = mapped_column(primary_key=True)
    nom: Mapped[str] = mapped_column(String(80), unique=True)
    valeurs: Mapped[list] = mapped_column(JSON)  # [{"valeur", "libelle", "libelle_bm", "rang"}]


class ListeValeur(Base):
    """Liste longue de réponses (ex. ~140 motifs de contact SVI), avec recherche et choix « Autre »."""

    __tablename__ = "liste_valeur"
    id: Mapped[int] = mapped_column(primary_key=True)
    nom: Mapped[str] = mapped_column(String(80), unique=True)
    valeurs: Mapped[list] = mapped_column(JSON)  # [{"valeur", "libelle"}]
    avec_autre: Mapped[bool] = mapped_column(Boolean, default=True)


class QuestionBibliotheque(Base):
    """Question réutilisable d'une campagne à l'autre (B-07)."""

    __tablename__ = "question_bibliotheque"
    id: Mapped[int] = mapped_column(primary_key=True)
    libelle: Mapped[str] = mapped_column(String(255))
    definition: Mapped[dict] = mapped_column(JSON)
    cree_par: Mapped[int | None] = mapped_column(ForeignKey("utilisateur.id"))
    cree_le: Mapped[datetime] = mapped_column(DateTime, default=maintenant)


# --- Exclusion ---------------------------------------------------------------


class DejaSonde(Base):
    __tablename__ = "deja_sonde"
    __table_args__ = (Index("ix_deja_sonde_excl", "campagne_id", "numero", "date"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    campagne_id: Mapped[int] = mapped_column(ForeignKey("campagne.id"))
    numero: Mapped[str] = mapped_column(String(8))
    date: Mapped[date] = mapped_column(Date)
    lancement_id: Mapped[int | None] = mapped_column(ForeignKey("lancement.id"))
    entree_id: Mapped[int | None] = mapped_column(ForeignKey("entree.id"), index=True)
    retire: Mapped[bool] = mapped_column(Boolean, default=False)
    repris: Mapped[bool] = mapped_column(Boolean, default=False)  # issu de l'import de l'existant


class NumeroPermanent(Base):
    __tablename__ = "numero_permanent"
    id: Mapped[int] = mapped_column(primary_key=True)
    numero: Mapped[str] = mapped_column(String(8), index=True)
    # actif : exclu de toutes les campagnes ; propose : faux numéro à valider ; retire
    statut: Mapped[str] = mapped_column(String(20), default="actif")
    motif: Mapped[str] = mapped_column(String(120))
    entree_id: Mapped[int | None] = mapped_column(ForeignKey("entree.id"))
    ajoute_par: Mapped[int | None] = mapped_column(ForeignKey("utilisateur.id"))
    date: Mapped[datetime] = mapped_column(DateTime, default=maintenant)
    retire_par: Mapped[int | None] = mapped_column(ForeignKey("utilisateur.id"))
    motif_retrait: Mapped[str | None] = mapped_column(String(255))
