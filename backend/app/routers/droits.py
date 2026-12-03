"""Matrice des droits (profils × permissions) et droits par utilisateur (dérogations, éventuellement temporaires)."""
import re
import unicodedata
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from ..db import get_db
from ..droits import CODES, FAMILLES, LIBELLES, LIBELLES_FAMILLES, MODULES, PERMISSIONS, module_de
from ..models import DerogationPermission, Profil, ProfilPermission, Site, Utilisateur
from ..security import permission, permissions_effectives
from ..services.audit import journaliser

router = APIRouter(prefix="/api/droits", tags=["droits"])
gestion = permission("admin.droits")
# La matrice elle-même reste à l'administrateur : ce droit ne se donne à aucun autre profil ni compte
RESERVEES_ADMIN = {"admin.droits"}


def _profils(db: Session) -> list[Profil]:
    ordre = {f: i for i, f in enumerate(FAMILLES)}
    return sorted(db.scalars(select(Profil)), key=lambda p: (not p.systeme, ordre.get(p.code, 99), p.libelle))


@router.get("/matrice")
def matrice(db: Session = Depends(get_db), _=Depends(gestion)):
    accordees: dict[str, list[str]] = {}
    for x in db.scalars(select(ProfilPermission)):
        accordees.setdefault(x.profil, []).append(x.permission)
    nb = {}
    for u in db.scalars(select(Utilisateur).where(Utilisateur.actif.is_(True))):
        nb[u.profil or u.role] = nb.get(u.profil or u.role, 0) + 1
    return {
        "modules": [{"code": k, "libelle": v} for k, v in MODULES.items()],
        "permissions": [{"code": c, "libelle": l, "module": module_de(c)} for c, l, _ in PERMISSIONS],
        "profils": [{"code": p.code, "libelle": p.libelle, "famille": p.famille, "systeme": p.systeme,
                     "verrouille": p.code == "admin", "utilisateurs": nb.get(p.code, 0),
                     "permissions": sorted(CODES) if p.code == "admin" else sorted(accordees.get(p.code, []))}
                    for p in _profils(db)],
        "familles": [{"code": f, "libelle": LIBELLES_FAMILLES[f]} for f in FAMILLES],
    }


@router.get("/profils")
def profils(db: Session = Depends(get_db), _=Depends(permission("admin.utilisateurs"))):
    """Profils proposés à la création d'un compte (chacun dans sa famille)."""
    return [{"code": p.code, "libelle": p.libelle, "famille": p.famille, "systeme": p.systeme} for p in _profils(db)]


class Accord(BaseModel):
    accorde: bool


def _profil(db: Session, code: str) -> Profil:
    p = db.get(Profil, code)
    if p is None:
        raise HTTPException(404, "Profil inconnu.")
    if p.code == "admin":
        raise HTTPException(400, "Le profil administrateur a toutes les permissions ; il ne se modifie pas.")
    return p


def _accorder(db: Session, profil: str, codes: list[str], accorde: bool) -> list[str]:
    actuelles = set(db.scalars(select(ProfilPermission.permission).where(ProfilPermission.profil == profil)))
    changees = []
    for c in codes:
        if accorde and c not in actuelles:
            db.add(ProfilPermission(profil=profil, permission=c))
            changees.append(c)
        elif not accorde and c in actuelles:
            db.execute(delete(ProfilPermission).where(ProfilPermission.profil == profil, ProfilPermission.permission == c))
            changees.append(c)
    return changees


@router.put("/profils/{code}/permissions/{perm}")
def accorder(code: str, perm: str, data: Accord, db: Session = Depends(get_db), u: Utilisateur = Depends(gestion)):
    _profil(db, code)
    if perm not in CODES:
        raise HTTPException(404, "Permission inconnue.")
    if perm in RESERVEES_ADMIN and data.accorde:
        raise HTTPException(400, "La matrice des droits reste réservée à l'administrateur.")
    if _accorder(db, code, [perm], data.accorde):
        journaliser(db, u.id, "droits.matrice", f"profil:{code}/permission:{perm}", apres={"accorde": data.accorde})
    db.commit()
    return {"ok": True}


@router.put("/profils/{code}/modules/{module}")
def accorder_module(code: str, module: str, data: Accord, db: Session = Depends(get_db), u: Utilisateur = Depends(gestion)):
    """Coche ou décoche d'un coup toutes les permissions d'un module pour un profil."""
    _profil(db, code)
    if module not in MODULES:
        raise HTTPException(404, "Module inconnu.")
    changees = _accorder(db, code, [c for c in CODES if module_de(c) == module
                                    and not (data.accorde and c in RESERVEES_ADMIN)], data.accorde)
    if changees:
        journaliser(db, u.id, "droits.matrice", f"profil:{code}/module:{module}",
                    apres={"accorde": data.accorde, "permissions": changees})
    db.commit()
    return {"changees": changees}


def _code(texte: str) -> str:
    t = "".join(c for c in unicodedata.normalize("NFD", texte) if unicodedata.category(c) != "Mn")
    return re.sub(r"[^a-z0-9]+", "_", t.lower()).strip("_")[:40] or "profil"


class ProfilIn(BaseModel):
    libelle: str
    famille: str
    copie_de: str | None = None


@router.post("/profils")
def creer_profil(data: ProfilIn, db: Session = Depends(get_db), u: Utilisateur = Depends(gestion)):
    """Nouveau profil d'une famille (son périmètre), vide ou copié d'un autre profil."""
    libelle = data.libelle.strip()
    if not libelle:
        raise HTTPException(400, "Donnez un nom au profil.")
    if data.famille not in FAMILLES or data.famille == "admin":
        raise HTTPException(400, "Famille inconnue (un seul profil administrateur).")
    if db.scalar(select(Profil).where(Profil.libelle == libelle)):
        raise HTTPException(409, "Un profil porte déjà ce nom.")
    code, k = _code(libelle), 2
    while db.get(Profil, code):
        code, k = f"{_code(libelle)[:36]}_{k}", k + 1
    db.add(Profil(code=code, libelle=libelle, famille=data.famille, systeme=False))
    db.flush()
    if data.copie_de:
        source = db.get(Profil, data.copie_de)
        if source is None:
            raise HTTPException(404, "Profil à copier inconnu.")
        codes = CODES if source.code == "admin" else list(db.scalars(select(ProfilPermission.permission).where(
            ProfilPermission.profil == source.code)))
        _accorder(db, code, [c for c in codes if c not in RESERVEES_ADMIN], True)
    journaliser(db, u.id, "droits.profil_creation", f"profil:{code}", apres=data.model_dump())
    db.commit()
    return {"code": code, "libelle": libelle, "famille": data.famille}


@router.delete("/profils/{code}")
def supprimer_profil(code: str, db: Session = Depends(get_db), u: Utilisateur = Depends(gestion)):
    p = _profil(db, code)
    if p.systeme:
        raise HTTPException(400, "Les profils d'origine ne se suppriment pas.")
    if db.scalar(select(Utilisateur).where(Utilisateur.profil == code).limit(1)):
        raise HTTPException(409, "Des comptes ont ce profil : changez-leur de profil d'abord.")
    db.execute(delete(ProfilPermission).where(ProfilPermission.profil == code))
    db.delete(p)
    journaliser(db, u.id, "droits.profil_suppression", f"profil:{code}")
    db.commit()
    return {"ok": True}


# --- Droits par utilisateur ---------------------------------------------------------------


def _fiche(db: Session, cible: Utilisateur) -> dict:
    profil = db.get(Profil, cible.profil or cible.role)
    du_profil = set(CODES) if cible.role == "admin" else set(db.scalars(select(ProfilPermission.permission).where(
        ProfilPermission.profil == (cible.profil or cible.role))))
    effectives = permissions_effectives(db, cible)
    now = datetime.now()
    derogations = []
    for d, auteur in db.execute(select(DerogationPermission, Utilisateur.nom).outerjoin(
            Utilisateur, Utilisateur.id == DerogationPermission.cree_par).where(DerogationPermission.utilisateur_id == cible.id)):
        derogations.append({"permission": d.permission, "effet": d.effet, "expire_le": d.expire_le, "motif": d.motif,
                            "auteur": auteur, "cree_le": d.cree_le, "expiree": bool(d.expire_le and d.expire_le < now)})
    site = db.get(Site, cible.site_id) if cible.site_id else None
    actives = [d for d in derogations if not d["expiree"]]
    return {
        "id": cible.id, "nom": cible.nom, "login": cible.login, "role": cible.role,
        "profil": cible.profil or cible.role, "profil_libelle": profil.libelle if profil else cible.role,
        "site": site.nom if site else None, "du_profil": sorted(du_profil), "effectives": sorted(effectives),
        "derogations": sorted(derogations, key=lambda d: d["permission"]),
        "en_plus": sum(1 for d in actives if d["effet"] == "autoriser"),
        "en_moins": sum(1 for d in actives if d["effet"] == "refuser"),
        "expirees": sum(1 for d in derogations if d["expiree"]),
        "derniere": max(derogations, key=lambda d: d["cree_le"]) if derogations else None,
        "permissions": [{"code": c, "libelle": l, "module": module_de(c)} for c, l, _ in PERMISSIONS],
        "modules": [{"code": k, "libelle": v} for k, v in MODULES.items()],
    }


@router.get("/utilisateurs/{uid}")
def droits_utilisateur(uid: int, db: Session = Depends(get_db), _=Depends(gestion)):
    cible = db.get(Utilisateur, uid)
    if cible is None:
        raise HTTPException(404, "Compte introuvable.")
    return _fiche(db, cible)


class DerogationIn(BaseModel):
    effet: str  # autoriser | refuser | heriter
    expire_le: datetime | None = None
    motif: str | None = None


@router.put("/utilisateurs/{uid}/permissions/{perm}")
def deroger(uid: int, perm: str, data: DerogationIn, db: Session = Depends(get_db), u: Utilisateur = Depends(gestion)):
    cible = db.get(Utilisateur, uid)
    if cible is None:
        raise HTTPException(404, "Compte introuvable.")
    if cible.role == "admin":
        raise HTTPException(400, "Un administrateur a toutes les permissions.")
    if perm not in CODES:
        raise HTTPException(404, "Permission inconnue.")
    if data.effet not in ("autoriser", "refuser", "heriter"):
        raise HTTPException(400, "Effet inconnu.")
    if perm in RESERVEES_ADMIN and data.effet == "autoriser":
        raise HTTPException(400, "La matrice des droits reste réservée à l'administrateur.")
    if data.expire_le is not None and data.expire_le <= datetime.now():
        raise HTTPException(400, "La date de fin doit être dans le futur.")
    d = db.scalar(select(DerogationPermission).where(DerogationPermission.utilisateur_id == uid,
                                                     DerogationPermission.permission == perm))
    avant = {"effet": d.effet, "expire_le": d.expire_le.isoformat() if d and d.expire_le else None} if d else None
    if data.effet == "heriter":
        if d:
            db.delete(d)
    else:
        if d is None:
            d = DerogationPermission(utilisateur_id=uid, permission=perm)
            db.add(d)
        d.effet, d.expire_le, d.motif, d.cree_par, d.cree_le = data.effet, data.expire_le, data.motif, u.id, datetime.now()
    journaliser(db, u.id, "droits.derogation", f"utilisateur:{uid}/permission:{perm}", avant=avant,
                apres={"effet": data.effet, "expire_le": data.expire_le.isoformat() if data.expire_le else None},
                commentaire=data.motif)
    db.commit()
    return _fiche(db, cible)


@router.get("/libelles")
def libelles(_=Depends(gestion)):
    return LIBELLES
