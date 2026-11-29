from datetime import datetime, timedelta

from fastapi import APIRouter, Cookie, Depends, HTTPException, Response
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..config import get_settings
from ..db import get_db
from ..models import JetonRafraichissement, Profil, Site, Utilisateur
from ..security import creer_rafraichissement, hacher, jeton_acces, permissions_effectives, revoquer_tout, utilisateur_courant, verifier
from ..services.audit import journaliser, parametre

router = APIRouter(prefix="/api/auth", tags=["authentification"])
COOKIE = "sondoo_refresh"


class Connexion(BaseModel):
    login: str
    mot_de_passe: str


class ChangementMdp(BaseModel):
    ancien: str
    nouveau: str


def profil(u: Utilisateur, db: Session | None = None) -> dict:
    d = {"id": u.id, "login": u.login, "nom": u.nom, "role": u.role, "matricule": u.matricule,
         "equipe_id": u.equipe_id, "doit_changer_mdp": u.doit_changer_mdp, "statut_agent": u.statut_agent}
    if db is not None:
        site = db.get(Site, u.site_id) if u.site_id else None
        p = db.get(Profil, u.profil or u.role)
        d.update({"profil": u.profil or u.role, "profil_libelle": p.libelle if p else u.role,
                  "permissions": sorted(permissions_effectives(db, u)),
                  "site": {"id": site.id, "nom": site.nom, "vision_globale": site.vision_globale} if site else None,
                  "vision_globale": u.role == "admin" or bool(site and site.vision_globale)})
    return d


def _reponse_jetons(db: Session, u: Utilisateur, response: Response) -> dict:
    s = get_settings()
    jti = creer_rafraichissement(db, u)
    db.commit()
    response.set_cookie(COOKIE, jti, httponly=True, secure=s.cookie_secure, samesite="strict",
                        max_age=s.refresh_hours * 3600, path="/api/auth")
    return {"jeton": jeton_acces(u), "expire_dans": s.access_minutes * 60, "utilisateur": profil(u, db),
            "inactivite_minutes": parametre(db, "securite")["inactivite_minutes"]}


@router.post("/connexion")
def connexion(data: Connexion, response: Response, db: Session = Depends(get_db)):
    s = get_settings()
    u = db.scalar(select(Utilisateur).where(Utilisateur.login == data.login.strip()))
    if u is None or not u.actif:
        raise HTTPException(401, "Identifiant ou mot de passe incorrect.")
    if u.verrouille:
        raise HTTPException(423, "Compte verrouillé après plusieurs échecs : contactez l'administrateur.")
    if not verifier(data.mot_de_passe, u.mot_de_passe_hash):
        u.echecs_connexion += 1
        if u.echecs_connexion >= parametre(db, "securite")["echecs_avant_verrouillage"]:
            u.verrouille = True
            journaliser(db, u.id, "compte.verrouillage", f"utilisateur:{u.id}")
        db.commit()
        raise HTTPException(401, "Identifiant ou mot de passe incorrect.")
    u.echecs_connexion = 0
    journaliser(db, u.id, "connexion", f"utilisateur:{u.id}")
    return _reponse_jetons(db, u, response)


@router.post("/rafraichir")
def rafraichir(response: Response, sondoo_refresh: str | None = Cookie(None), db: Session = Depends(get_db)):
    s = get_settings()
    j = db.get(JetonRafraichissement, sondoo_refresh) if sondoo_refresh else None
    now = datetime.now()
    if (j is None or j.revoque or j.expire_le < now
            or j.derniere_activite < now - timedelta(minutes=parametre(db, "securite")["inactivite_minutes"])):
        raise HTTPException(401, "Session expirée : reconnectez-vous.")
    u = db.get(Utilisateur, j.utilisateur_id)
    if u is None or not u.actif or u.verrouille:
        raise HTTPException(401, "Compte inactif.")
    j.revoque = True  # rotation du jeton de rafraîchissement
    return _reponse_jetons(db, u, response)


@router.post("/activite")
def activite(sondoo_refresh: str | None = Cookie(None), db: Session = Depends(get_db),
             u: Utilisateur = Depends(utilisateur_courant)):
    """Signal d'activité de l'utilisateur : repousse la déconnexion pour inactivité (30 min)."""
    j = db.get(JetonRafraichissement, sondoo_refresh) if sondoo_refresh else None
    if j and j.utilisateur_id == u.id and not j.revoque:
        j.derniere_activite = datetime.now()
        db.commit()
    return {"ok": True}


@router.post("/deconnexion")
def deconnexion(response: Response, sondoo_refresh: str | None = Cookie(None), db: Session = Depends(get_db)):
    j = db.get(JetonRafraichissement, sondoo_refresh) if sondoo_refresh else None
    if j:
        j.revoque = True
        db.commit()
    response.delete_cookie(COOKIE, path="/api/auth")
    return {"ok": True}


@router.get("/moi")
def moi(db: Session = Depends(get_db), u: Utilisateur = Depends(utilisateur_courant)):
    return profil(u, db)


@router.post("/mot-de-passe")
def changer_mdp(data: ChangementMdp, db: Session = Depends(get_db), u: Utilisateur = Depends(utilisateur_courant)):
    if not verifier(data.ancien, u.mot_de_passe_hash):
        raise HTTPException(400, "Ancien mot de passe incorrect.")
    if len(data.nouveau) < 8:
        raise HTTPException(400, "Le mot de passe doit contenir au moins 8 caractères.")
    u.mot_de_passe_hash = hacher(data.nouveau)
    u.doit_changer_mdp = False
    journaliser(db, u.id, "mot_de_passe.changement", f"utilisateur:{u.id}")
    revoquer_tout(db, u.id)
    db.commit()
    return {"ok": True}
