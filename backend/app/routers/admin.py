"""Administration : comptes, équipes, numéros PERMANENT, paramètres, reprise des DEJA SONDE."""
from datetime import datetime
from typing import Any

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..db import get_db
from ..engine.numeros import normaliser
from ..models import (
    ROLES,
    Campagne,
    Lancement,
    Profil,
    Site,
    DejaSonde,
    Equipe,
    JournalAudit,
    NumeroPermanent,
    ParametreGlobal,
    Utilisateur,
)
from ..security import hacher, permission, revoquer_tout, utilisateur_courant
from ..services import perimetre
from ..services import sources
from ..services.audit import PARAMETRES_DEFAUT, ParametreInvalide, dossier_partage, journaliser, parametre, valider_parametre

router = APIRouter(prefix="/api/admin", tags=["administration"])
admin = permission("admin.utilisateurs")
equipes_gestion = permission("admin.equipes")
exclusions = permission("admin.exclusions")
parametres = permission("admin.parametres")


class UtilisateurIn(BaseModel):
    login: str
    nom: str
    role: str
    profil: str | None = None
    site_id: int | None = None
    matricule: str | None = None
    equipe_id: int | None = None
    mot_de_passe: str | None = None
    actif: bool = True
    campagnes_autorisees: list[int] = []
    langues: list[str] = []
    objectif_jour: int | None = None


def _u(u: Utilisateur) -> dict:
    return {"id": u.id, "login": u.login, "nom": u.nom, "role": u.role, "profil": u.profil or u.role, "site_id": u.site_id,
            "matricule": u.matricule,
            "equipe_id": u.equipe_id, "actif": u.actif, "verrouille": u.verrouille,
            "campagnes_autorisees": u.campagnes_autorisees or [], "langues": u.langues or [],
            "objectif_jour": u.objectif_jour, "doit_changer_mdp": u.doit_changer_mdp}


consulter_comptes = permission("admin.utilisateurs_consulter")


def _site_impose(db: Session, moi: Utilisateur) -> int | None:
    """Site auquel l'utilisateur est limité (le sien) ; None pour la vision globale."""
    return None if perimetre.vision_globale(db, moi) else moi.site_id


@router.get("/utilisateurs")
def lister_utilisateurs(db: Session = Depends(get_db), moi: Utilisateur = Depends(consulter_comptes)):
    stmt = select(Utilisateur).order_by(Utilisateur.role, Utilisateur.nom)
    if (site := _site_impose(db, moi)) is not None:
        stmt = stmt.where(Utilisateur.site_id == site)
    return [_u(u) for u in db.scalars(stmt)]


@router.get("/utilisateurs/page")
def page_utilisateurs(recherche: str | None = None, site_id: int | None = None, profil: str | None = None,
                      equipe_id: int | None = None, etat: str | None = None, page: int = 1, taille: int = 20,
                      db: Session = Depends(get_db), moi: Utilisateur = Depends(consulter_comptes)):
    """Comptes du périmètre (son site, ou tous pour la vision globale) : recherche, filtres, pagination."""
    taille = max(1, min(taille, 100))
    stmt = select(Utilisateur)
    if (site := _site_impose(db, moi)) is not None:
        stmt = stmt.where(Utilisateur.site_id == site)
    elif site_id:
        stmt = stmt.where(Utilisateur.site_id == site_id)
    if recherche and recherche.strip():
        motif = f"%{recherche.strip()}%"
        stmt = stmt.where(Utilisateur.login.ilike(motif) | Utilisateur.nom.ilike(motif) | Utilisateur.matricule.ilike(motif))
    if profil:
        stmt = stmt.where(func.coalesce(Utilisateur.profil, Utilisateur.role) == profil)
    if equipe_id == 0:
        stmt = stmt.where(Utilisateur.equipe_id.is_(None))
    elif equipe_id:
        stmt = stmt.where(Utilisateur.equipe_id == equipe_id)
    if etat == "actif":
        stmt = stmt.where(Utilisateur.actif.is_(True), Utilisateur.verrouille.is_(False))
    elif etat == "verrouille":
        stmt = stmt.where(Utilisateur.verrouille.is_(True))
    elif etat == "desactive":
        stmt = stmt.where(Utilisateur.actif.is_(False))
    total = db.scalar(select(func.count()).select_from(stmt.subquery()))
    pages = max(1, -(-total // taille))
    page = max(1, min(page, pages))
    lignes = db.scalars(stmt.order_by(Utilisateur.nom, Utilisateur.id).offset((page - 1) * taille).limit(taille))
    return {"total": total, "page": page, "pages": pages, "taille": taille, "lignes": [_u(u) for u in lignes]}


@router.get("/utilisateurs/{uid}")
def lire_utilisateur(uid: int, db: Session = Depends(get_db), moi: Utilisateur = Depends(consulter_comptes)):
    u = db.get(Utilisateur, uid) or _404()
    if (site := _site_impose(db, moi)) is not None and u.site_id != site:
        raise HTTPException(403, "Ce compte appartient à un autre site.")
    return _u(u)


def _verifier_compte(db: Session, data: UtilisateurIn, moi: Utilisateur, cible: Utilisateur | None = None) -> None:
    """Le profil appartient à la famille du rôle ; le site existe et est actif ; l'équipe est de ce site.
    Seul un administrateur crée ou modifie un administrateur ; personne d'autre ne change son propre rôle ou profil."""
    if data.role not in ROLES:
        raise HTTPException(400, "Rôle inconnu.")
    if moi.role != "admin":
        if data.role == "admin" or (cible is not None and cible.role == "admin"):
            raise HTTPException(403, "Seul un administrateur crée ou modifie un compte administrateur.")
        if cible is not None and cible.id == moi.id and (
                data.role != cible.role or (data.profil or data.role) != (cible.profil or cible.role)):
            raise HTTPException(403, "Vous ne pouvez pas changer votre propre rôle ou profil.")
    if (impose := _site_impose(db, moi)) is not None:
        # Sans vision globale : seulement les comptes de son site, et ils y restent
        if (cible is not None and cible.site_id != impose) or (data.site_id or impose) != impose:
            raise HTTPException(403, "Vous gérez seulement les comptes de votre site.")
        data.site_id = impose
    data.profil = data.profil or data.role
    p = db.get(Profil, data.profil)
    if p is None or p.famille != data.role:
        raise HTTPException(400, "Ce profil n'est pas de la famille du rôle choisi.")
    if data.site_id is None:
        data.site_id = db.scalar(select(Site.id).where(Site.vision_globale.is_(True), Site.actif.is_(True)).order_by(Site.id).limit(1))
    site = db.get(Site, data.site_id) if data.site_id else None
    if site is None or not site.actif:
        raise HTTPException(400, "Choisissez un site actif.")
    if data.equipe_id is not None:
        e = db.get(Equipe, data.equipe_id)
        if e is None or (e.site_id is not None and e.site_id != data.site_id):
            raise HTTPException(400, "L'équipe choisie n'appartient pas au site du compte.")


@router.post("/utilisateurs")
def creer_utilisateur(data: UtilisateurIn, db: Session = Depends(get_db), moi: Utilisateur = Depends(admin)):
    _verifier_compte(db, data, moi)
    if db.scalar(select(Utilisateur).where(Utilisateur.login == data.login)):
        raise HTTPException(409, "Cet identifiant existe déjà.")
    if not data.mot_de_passe or len(data.mot_de_passe) < 8:
        raise HTTPException(400, "Mot de passe initial de 8 caractères minimum requis.")
    u = Utilisateur(**data.model_dump(exclude={"mot_de_passe"}), mot_de_passe_hash=hacher(data.mot_de_passe),
                    doit_changer_mdp=True)
    db.add(u)
    db.flush()
    journaliser(db, moi.id, "utilisateur.creation", f"utilisateur:{u.id}", apres=_u(u))
    db.commit()
    return _u(u)


@router.put("/utilisateurs/{uid}")
def modifier_utilisateur(uid: int, data: UtilisateurIn, db: Session = Depends(get_db), moi: Utilisateur = Depends(admin)):
    u = db.get(Utilisateur, uid) or _404()
    _verifier_compte(db, data, moi, u)
    avant = _u(u)
    for k, v in data.model_dump(exclude={"mot_de_passe", "login"}).items():
        setattr(u, k, v)
    liberees = 0
    if (avant["site_id"], avant["equipe_id"]) != (u.site_id, u.equipe_id) or not u.actif:
        # Changement d'équipe ou de site : ses rappels, portefeuilles et réservations hors périmètre sont libérés
        db.flush()
        liberees = perimetre.liberer_agent(db, u)
    if data.mot_de_passe:
        # Réinitialisation par l'administrateur : à changer à la connexion suivante (14.2)
        u.mot_de_passe_hash = hacher(data.mot_de_passe)
        u.doit_changer_mdp = True
        u.verrouille = False
        u.echecs_connexion = 0
    if not u.actif:
        revoquer_tout(db, u.id)
    journaliser(db, moi.id, "utilisateur.modification", f"utilisateur:{u.id}", avant=avant,
                apres={**_u(u), "entrees_liberees": liberees} if liberees else _u(u))
    db.commit()
    return {**_u(u), "entrees_liberees": liberees}


@router.post("/utilisateurs/{uid}/deverrouiller")
def deverrouiller(uid: int, db: Session = Depends(get_db), moi: Utilisateur = Depends(admin)):
    u = db.get(Utilisateur, uid) or _404()
    if u.role == "admin" and moi.role != "admin":
        raise HTTPException(403, "Seul un administrateur déverrouille un compte administrateur.")
    u.verrouille, u.echecs_connexion = False, 0
    journaliser(db, moi.id, "compte.deverrouillage", f"utilisateur:{u.id}")
    db.commit()
    return _u(u)


class EquipeIn(BaseModel):
    nom: str
    superviseur_id: int | None = None
    site_id: int | None = None


consulter_equipes = permission("admin.equipes_consulter")


def _e(db: Session, e: Equipe) -> dict:
    sup = db.get(Utilisateur, e.superviseur_id) if e.superviseur_id else None
    return {"id": e.id, "nom": e.nom, "superviseur_id": e.superviseur_id, "superviseur": sup.nom if sup else None,
            "site_id": e.site_id,
            "agents": db.scalar(select(func.count()).select_from(Utilisateur).where(
                Utilisateur.equipe_id == e.id, Utilisateur.role == "agent", Utilisateur.actif.is_(True)))}


def _verifier_site_equipe(db: Session, moi: Utilisateur, site_id: int | None) -> None:
    if (impose := _site_impose(db, moi)) is not None and site_id != impose:
        raise HTTPException(403, "Vous gérez seulement les équipes de votre site.")


@router.get("/equipes")
def equipes(site_id: int | None = None, db: Session = Depends(get_db), moi: Utilisateur = Depends(consulter_equipes)):
    stmt = select(Equipe).order_by(Equipe.nom)
    if (impose := _site_impose(db, moi)) is not None:
        stmt = stmt.where(Equipe.site_id == impose)
    elif site_id:
        stmt = stmt.where(Equipe.site_id == site_id)
    return [_e(db, e) for e in db.scalars(stmt)]


def _verifier_equipe(db: Session, data: EquipeIn, eid: int | None, moi: Utilisateur) -> None:
    site = db.get(Site, data.site_id) if data.site_id else None
    if site is None or not site.actif:
        raise HTTPException(400, "Choisissez le site de l'équipe.")
    _verifier_site_equipe(db, moi, data.site_id)
    if not (data.nom or "").strip():
        raise HTTPException(400, "Le nom de l'équipe est obligatoire.")
    if db.scalar(select(Equipe).where(Equipe.nom == data.nom.strip(), Equipe.id != (eid or -1))):
        raise HTTPException(409, f"L'équipe « {data.nom.strip()} » existe déjà.")
    if eid is not None and db.scalar(select(Utilisateur).where(Utilisateur.equipe_id == eid,
                                                               Utilisateur.site_id != data.site_id).limit(1)):
        raise HTTPException(409, "Des membres de l'équipe sont rattachés à un autre site : changez-les d'abord de site.")
    if data.superviseur_id is not None:
        sup = db.get(Utilisateur, data.superviseur_id)
        if sup is None or sup.role != "superviseur" or sup.site_id != data.site_id:
            raise HTTPException(400, "Le superviseur doit être un compte superviseur du même site.")


def _rattacher_superviseur(db: Session, e: Equipe) -> list[str]:
    """Le superviseur encadre l'équipe : il y est rattaché ; une autre équipe qu'il encadrait perd son superviseur."""
    if e.superviseur_id is None:
        return []
    sup = db.get(Utilisateur, e.superviseur_id)
    liberees = []
    for autre in db.scalars(select(Equipe).where(Equipe.superviseur_id == sup.id, Equipe.id != e.id)):
        autre.superviseur_id = None
        liberees.append(autre.nom)
    sup.equipe_id = e.id
    return liberees


@router.post("/equipes")
def creer_equipe(data: EquipeIn, db: Session = Depends(get_db), moi: Utilisateur = Depends(equipes_gestion)):
    _verifier_equipe(db, data, None, moi)
    e = Equipe(nom=data.nom.strip(), superviseur_id=data.superviseur_id, site_id=data.site_id)
    db.add(e)
    db.flush()
    quittees = _rattacher_superviseur(db, e)
    journaliser(db, moi.id, "equipe.creation", f"equipe:{e.id}", apres=_e(db, e))
    db.commit()
    return {**_e(db, e), "equipes_sans_superviseur": quittees}


@router.put("/equipes/{eid}")
def modifier_equipe(eid: int, data: EquipeIn, db: Session = Depends(get_db), moi: Utilisateur = Depends(equipes_gestion)):
    e = db.get(Equipe, eid) or _404()
    _verifier_site_equipe(db, moi, e.site_id)
    _verifier_equipe(db, data, eid, moi)
    avant = _e(db, e)
    ancien_sup = e.superviseur_id
    e.nom, e.superviseur_id, e.site_id = data.nom.strip(), data.superviseur_id, data.site_id
    if ancien_sup and ancien_sup != e.superviseur_id:
        ancien = db.get(Utilisateur, ancien_sup)
        if ancien and ancien.equipe_id == e.id:
            ancien.equipe_id = None
    quittees = _rattacher_superviseur(db, e)
    journaliser(db, moi.id, "equipe.modification", f"equipe:{e.id}", avant=avant, apres=_e(db, e))
    db.commit()
    return {**_e(db, e), "equipes_sans_superviseur": quittees}


@router.get("/equipes/agents")
def agents_assignables(site_id: int | None = None, recherche: str | None = None, db: Session = Depends(get_db),
                       moi: Utilisateur = Depends(equipes_gestion)):
    """Agents actifs du site, avec leur équipe actuelle (écran d'assignation)."""
    site_id = _site_impose(db, moi) or site_id
    if not site_id:
        raise HTTPException(400, "Choisissez un site.")
    stmt = select(Utilisateur).where(Utilisateur.role == "agent", Utilisateur.actif.is_(True), Utilisateur.site_id == site_id)
    if recherche and recherche.strip():
        motif = f"%{recherche.strip()}%"
        stmt = stmt.where(Utilisateur.login.ilike(motif) | Utilisateur.nom.ilike(motif) | Utilisateur.matricule.ilike(motif))
    noms = {e.id: e.nom for e in db.scalars(select(Equipe).where(Equipe.site_id == site_id))}
    return [{"id": u.id, "login": u.login, "nom": u.nom, "matricule": u.matricule, "equipe_id": u.equipe_id,
             "equipe": noms.get(u.equipe_id)} for u in db.scalars(stmt.order_by(Utilisateur.nom).limit(200))]


@router.get("/equipes/superviseurs")
def superviseurs_du_site(site_id: int | None = None, db: Session = Depends(get_db), moi: Utilisateur = Depends(consulter_equipes)):
    site_id = _site_impose(db, moi) or site_id
    return [{"id": u.id, "nom": u.nom, "login": u.login, "equipe_id": u.equipe_id} for u in db.scalars(
        select(Utilisateur).where(Utilisateur.role == "superviseur", Utilisateur.actif.is_(True), Utilisateur.site_id == site_id)
        .order_by(Utilisateur.nom))]


@router.get("/equipes/{eid}/membres")
def membres(eid: int, db: Session = Depends(get_db), moi: Utilisateur = Depends(consulter_equipes)):
    e = db.get(Equipe, eid) or _404()
    _verifier_site_equipe(db, moi, e.site_id)
    return [{"id": u.id, "nom": u.nom, "login": u.login, "matricule": u.matricule} for u in db.scalars(
        select(Utilisateur).where(Utilisateur.equipe_id == eid, Utilisateur.role == "agent", Utilisateur.actif.is_(True))
        .order_by(Utilisateur.nom))]


class AgentsIn(BaseModel):
    agents: list[int]


def _agents_du_site(db: Session, moi: Utilisateur, ids: list[int], site_id: int | None) -> list[Utilisateur]:
    if not ids:
        raise HTTPException(400, "Choisissez au moins un agent.")
    agents = [db.get(Utilisateur, i) for i in ids]
    if any(a is None or a.role != "agent" for a in agents):
        raise HTTPException(400, "Seuls des agents s'assignent à une équipe.")
    if any(a.site_id != site_id for a in agents):
        raise HTTPException(400, "Un agent choisi n'appartient pas au site de l'équipe.")
    _verifier_site_equipe(db, moi, site_id)
    return agents


@router.post("/equipes/{eid}/assigner")
def assigner_agents(eid: int, data: AgentsIn, db: Session = Depends(get_db), moi: Utilisateur = Depends(equipes_gestion)):
    """Rattache des agents à l'équipe ; un agent déjà dans une équipe en change. Ce qu'il tenait d'un lancement
    qu'il ne traite plus (réservation, portefeuille, rappel) retourne dans la file."""
    e = db.get(Equipe, eid) or _404()
    agents = _agents_du_site(db, moi, data.agents, e.site_id)
    changes, liberees = [], 0
    for a in agents:
        if a.equipe_id == e.id:
            continue
        changes.append({"agent": a.login, "avant": a.equipe_id})
        a.equipe_id = e.id
        db.flush()
        liberees += perimetre.liberer_agent(db, a)
    journaliser(db, moi.id, "equipe.assignation", f"equipe:{e.id}", apres={"agents": changes, "entrees_liberees": liberees})
    db.commit()
    return {"assignes": len(changes), "deja": len(agents) - len(changes), "entrees_liberees": liberees, "equipe": _e(db, e)}


@router.post("/equipes/retirer")
def retirer_agents(data: AgentsIn, db: Session = Depends(get_db), moi: Utilisateur = Depends(equipes_gestion)):
    agents = [db.get(Utilisateur, i) for i in data.agents]
    if not agents or any(a is None for a in agents):
        raise HTTPException(400, "Choisissez au moins un agent.")
    liberees = 0
    for a in agents:
        _verifier_site_equipe(db, moi, a.site_id)
        a.equipe_id = None
        db.flush()
        liberees += perimetre.liberer_agent(db, a)
    journaliser(db, moi.id, "equipe.retrait", "equipe", apres={"agents": [a.login for a in agents], "entrees_liberees": liberees})
    db.commit()
    return {"retires": len(agents), "entrees_liberees": liberees}


# --- Sites -----------------------------------------------------------------------------------

sites_gestion = permission("admin.sites")


def _s(db: Session, s: Site) -> dict:
    return {"id": s.id, "nom": s.nom, "vision_globale": s.vision_globale, "executant_defaut": s.executant_defaut,
            "actif": s.actif,
            "utilisateurs": db.scalar(select(func.count()).select_from(Utilisateur).where(Utilisateur.site_id == s.id,
                                                                                         Utilisateur.actif.is_(True))),
            "equipes": db.scalar(select(func.count()).select_from(Equipe).where(Equipe.site_id == s.id)),
            "campagnes": db.scalar(select(func.count()).select_from(Campagne).where(Campagne.site_id == s.id,
                                                                                   Campagne.actif.is_(True))),
            "lancements_ouverts": db.scalar(select(func.count()).select_from(Lancement).where(
                Lancement.site_executant_id == s.id, Lancement.statut.in_(("calcule", "valide"))))}


@router.get("/sites")
def sites(db: Session = Depends(get_db), _=Depends(utilisateur_courant)):
    """Liste des sites (tous les comptes en ont besoin pour les écrans de pilotage et d'assignation)."""
    return [_s(db, s) for s in db.scalars(select(Site).order_by(Site.nom))]


class SiteIn(BaseModel):
    nom: str
    vision_globale: bool = False
    executant_defaut: bool = False
    actif: bool = True


@router.post("/sites")
def creer_site(data: SiteIn, db: Session = Depends(get_db), moi: Utilisateur = Depends(sites_gestion)):
    if not data.nom.strip() or db.scalar(select(Site).where(Site.nom == data.nom.strip())):
        raise HTTPException(409, "Nom vide ou déjà pris.")
    s = Site(nom=data.nom.strip(), vision_globale=data.vision_globale, actif=True)
    db.add(s)
    db.flush()
    if data.executant_defaut:
        _definir_defaut(db, s)
    journaliser(db, moi.id, "site.creation", f"site:{s.id}", apres=data.model_dump())
    db.commit()
    return _s(db, s)


def _definir_defaut(db: Session, s: Site) -> None:
    for autre in db.scalars(select(Site).where(Site.executant_defaut.is_(True), Site.id != s.id)):
        autre.executant_defaut = False
    s.executant_defaut = True


@router.put("/sites/{sid}")
def modifier_site(sid: int, data: SiteIn, db: Session = Depends(get_db), moi: Utilisateur = Depends(sites_gestion)):
    s = db.get(Site, sid) or _404()
    if db.scalar(select(Site).where(Site.nom == data.nom.strip(), Site.id != sid)):
        raise HTTPException(409, "Un autre site porte ce nom.")
    avant = _s(db, s)
    if not data.actif and s.actif:
        if s.executant_defaut:
            raise HTTPException(409, "C'est le site exécutant par défaut : désignez-en un autre d'abord.")
        if avant["campagnes"] or avant["lancements_ouverts"] or avant["utilisateurs"]:
            raise HTTPException(409, "Ce site gère des campagnes actives, traite des lancements ouverts ou a des comptes "
                                     "actifs : rattachez-les ailleurs avant de le désactiver.")
    if not data.executant_defaut and s.executant_defaut:
        raise HTTPException(400, "Il faut toujours un site exécutant par défaut : désignez-en un autre plutôt.")
    if s.vision_globale and not data.vision_globale and not db.scalar(
            select(Site).where(Site.vision_globale.is_(True), Site.actif.is_(True), Site.id != sid).limit(1)):
        raise HTTPException(409, "Il faut au moins un site à vision globale.")
    s.nom, s.vision_globale, s.actif = data.nom.strip(), data.vision_globale, data.actif
    if data.executant_defaut:
        if not data.actif:
            raise HTTPException(400, "Un site désactivé ne peut pas être le site exécutant par défaut.")
        _definir_defaut(db, s)
    journaliser(db, moi.id, "site.modification", f"site:{sid}", avant=avant, apres=data.model_dump())
    db.commit()
    return _s(db, s)


# --- Numéros PERMANENT -------------------------------------------------------


class PermanentIn(BaseModel):
    numero: str
    motif: str


class Retrait(BaseModel):
    motif: str


def _p(p: NumeroPermanent) -> dict:
    return {"id": p.id, "numero": p.numero, "statut": p.statut, "motif": p.motif, "date": p.date,
            "entree_id": p.entree_id, "motif_retrait": p.motif_retrait}


@router.get("/permanents")
def permanents(statut: str | None = None, recherche: str | None = None, db: Session = Depends(get_db), _=Depends(exclusions)):
    stmt = select(NumeroPermanent).order_by(NumeroPermanent.date.desc()).limit(500)
    if statut:
        stmt = stmt.where(NumeroPermanent.statut == statut)
    if recherche:
        stmt = stmt.where(NumeroPermanent.numero.contains(recherche.replace(" ", "")))
    return [_p(p) for p in db.scalars(stmt)]


@router.post("/permanents")
def ajouter_permanent(data: PermanentIn, db: Session = Depends(get_db), moi: Utilisateur = Depends(exclusions)):
    numero, motif = normaliser(data.numero)
    if numero is None:
        raise HTTPException(400, f"Numéro refusé : {motif}.")
    p = NumeroPermanent(numero=numero, statut="actif", motif=data.motif or "ajout manuel", ajoute_par=moi.id)
    db.add(p)
    db.flush()
    journaliser(db, moi.id, "permanent.ajout", f"numero:{numero}", apres=_p(p))
    db.commit()
    return _p(p)


@router.post("/permanents/{pid}/valider")
def valider_proposition(pid: int, db: Session = Depends(get_db), moi: Utilisateur = Depends(exclusions)):
    p = db.get(NumeroPermanent, pid) or _404()
    p.statut = "actif"
    journaliser(db, moi.id, "permanent.validation", f"numero:{p.numero}")
    db.commit()
    return _p(p)


@router.post("/permanents/{pid}/retirer")
def retirer_permanent(pid: int, data: Retrait, db: Session = Depends(get_db), moi: Utilisateur = Depends(exclusions)):
    if not data.motif.strip():
        raise HTTPException(400, "Un motif de retrait est obligatoire.")
    p = db.get(NumeroPermanent, pid) or _404()
    p.statut, p.retire_par, p.motif_retrait = "retire", moi.id, data.motif
    journaliser(db, moi.id, "permanent.retrait", f"numero:{p.numero}", commentaire=data.motif)
    db.commit()
    return _p(p)


@router.post("/permanents/import")
async def importer_permanents(fichier: UploadFile = File(...), db: Session = Depends(get_db),
                              moi: Utilisateur = Depends(exclusions)):
    return sources.reprendre_permanents(db, fichier.filename, await fichier.read(), moi.id)


# --- Reprise des DEJA SONDE --------------------------------------------------


@router.post("/deja-sonde/import")
async def importer_deja_sonde(campagne_id: int = Form(...), fichier: UploadFile = File(...),
                              db: Session = Depends(get_db), moi: Utilisateur = Depends(exclusions)):
    if db.get(Campagne, campagne_id) is None:
        raise HTTPException(404, "Campagne introuvable.")
    r = sources.reprendre_deja_sonde(db, campagne_id, fichier.filename, await fichier.read())
    journaliser(db, moi.id, "deja_sonde.reprise", f"campagne:{campagne_id}", apres=r, commentaire=fichier.filename)
    db.commit()
    return r


@router.get("/deja-sonde")
def deja_sonde(campagne_id: int, numero: str | None = None, db: Session = Depends(get_db),
               _=Depends(permission("admin.deja_sonde_consulter"))):
    total = db.scalar(select(func.count()).select_from(DejaSonde).where(DejaSonde.campagne_id == campagne_id,
                                                                         DejaSonde.retire.is_(False)))
    lignes = []
    if numero:
        n, _ = normaliser(numero)
        lignes = [{"numero": d.numero, "date": d.date, "lancement_id": d.lancement_id, "retire": d.retire,
                   "repris": d.repris}
                  for d in db.scalars(select(DejaSonde).where(DejaSonde.campagne_id == campagne_id,
                                                              DejaSonde.numero == (n or numero)))]
    return {"total": total, "lignes": lignes}


# --- Paramètres globaux et journal -------------------------------------------


@router.get("/parametres")
def lire_parametres(db: Session = Depends(get_db), _=Depends(parametres)):
    """Valeurs en vigueur, valeurs par défaut, et chemin effectif du dossier partagé."""
    from pathlib import Path

    d = dossier_partage(db)
    return {"valeurs": {cle: parametre(db, cle) for cle in PARAMETRES_DEFAUT}, "defauts": PARAMETRES_DEFAUT,
            "modifies": [p.cle for p in db.scalars(select(ParametreGlobal)) if p.cle in PARAMETRES_DEFAUT],
            "dossier_effectif": {**d, "accessible": Path(d["chemin"]).is_dir()}}


class ValeurParametre(BaseModel):
    valeur: Any


@router.put("/parametres/{cle}")
def ecrire_parametre(cle: str, data: ValeurParametre, db: Session = Depends(get_db), moi: Utilisateur = Depends(parametres)):
    try:
        valeur = valider_parametre(cle, data.valeur)
    except ParametreInvalide as e:
        raise HTTPException(404 if str(e) == "Paramètre inconnu." else 400, str(e))
    p = db.get(ParametreGlobal, cle)
    avant = parametre(db, cle)
    if p is None:
        db.add(ParametreGlobal(cle=cle, valeur=valeur))
    else:
        p.valeur = valeur
    journaliser(db, moi.id, "parametre.modification", f"parametre:{cle}", avant={"valeur": avant}, apres={"valeur": valeur})
    db.commit()
    return {"cle": cle, "valeur": valeur}


@router.delete("/parametres/{cle}")
def retablir_parametre(cle: str, db: Session = Depends(get_db), moi: Utilisateur = Depends(parametres)):
    """Revient à la valeur par défaut du cahier des charges."""
    p = db.get(ParametreGlobal, cle)
    if p is not None:
        journaliser(db, moi.id, "parametre.retablissement", f"parametre:{cle}", avant={"valeur": p.valeur},
                    apres={"valeur": PARAMETRES_DEFAUT.get(cle)})
        db.delete(p)
        db.commit()
    return {"cle": cle, "valeur": PARAMETRES_DEFAUT.get(cle)}


@router.get("/journal")
def journal(action: str | None = None, db: Session = Depends(get_db), _=Depends(permission("admin.journal"))):
    stmt = select(JournalAudit, Utilisateur.nom).outerjoin(Utilisateur, Utilisateur.id == JournalAudit.utilisateur_id) \
        .order_by(JournalAudit.id.desc()).limit(300)
    if action:
        stmt = stmt.where(JournalAudit.action.startswith(action))
    return [{"id": j.id, "utilisateur": nom, "action": j.action, "objet": j.objet, "avant": j.avant, "apres": j.apres,
             "commentaire": j.commentaire, "horodatage": j.horodatage} for j, nom in db.execute(stmt)]


def _404():
    raise HTTPException(404, "Introuvable.")
