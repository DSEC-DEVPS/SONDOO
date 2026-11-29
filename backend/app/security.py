"""Authentification JWT (14.2) et contrôle des droits (section 2, ENF-07)."""
import secrets
from datetime import datetime, timedelta

import bcrypt
import jwt
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from sqlalchemy import select

from .config import get_settings
from .db import get_db
from .droits import CODES
from .models import DerogationPermission, JetonRafraichissement, ProfilPermission, Utilisateur

_bearer = HTTPBearer(auto_error=False)


def hacher(mot_de_passe: str) -> str:
    return bcrypt.hashpw(mot_de_passe.encode(), bcrypt.gensalt()).decode()


def verifier(mot_de_passe: str, empreinte: str) -> bool:
    try:
        return bcrypt.checkpw(mot_de_passe.encode(), empreinte.encode())
    except ValueError:
        return False


def jeton_acces(u: Utilisateur) -> str:
    s = get_settings()
    now = datetime.now()
    return jwt.encode(
        {"sub": str(u.id), "role": u.role, "typ": "acces", "iat": now, "exp": now + timedelta(minutes=s.access_minutes)},
        s.jwt_secret, algorithm=s.jwt_algo,
    )


def creer_rafraichissement(db: Session, u: Utilisateur) -> str:
    s = get_settings()
    now = datetime.now()
    jti = secrets.token_hex(32)
    db.add(JetonRafraichissement(jti=jti, utilisateur_id=u.id, expire_le=now + timedelta(hours=s.refresh_hours),
                                 derniere_activite=now))
    return jti


def revoquer_tout(db: Session, utilisateur_id: int) -> None:
    db.query(JetonRafraichissement).filter_by(utilisateur_id=utilisateur_id, revoque=False).update({"revoque": True})


def utilisateur_courant(cred: HTTPAuthorizationCredentials | None = Depends(_bearer),
                        db: Session = Depends(get_db)) -> Utilisateur:
    if cred is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Authentification requise.")
    s = get_settings()
    try:
        charge = jwt.decode(cred.credentials, s.jwt_secret, algorithms=[s.jwt_algo])
    except jwt.ExpiredSignatureError:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Jeton expiré.")
    except jwt.InvalidTokenError:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Jeton invalide.")
    if charge.get("typ") != "acces":
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Jeton invalide.")
    u = db.get(Utilisateur, int(charge["sub"]))
    if u is None or not u.actif or u.verrouille:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Compte inactif.")
    return u


def permissions_effectives(db: Session, u: Utilisateur) -> set[str]:
    """Droits du profil, plus les permissions accordées, moins celles retirées (dérogations non expirées).

    L'administrateur a toutes les permissions. Le résultat est gardé le temps de la requête.
    """
    deja = getattr(u, "_permissions", None)
    if deja is not None:
        return deja
    if u.role == "admin":
        res = set(CODES)
    else:
        res = set(db.scalars(select(ProfilPermission.permission).where(ProfilPermission.profil == (u.profil or u.role))))
        now = datetime.now()
        for d in db.scalars(select(DerogationPermission).where(DerogationPermission.utilisateur_id == u.id)):
            if d.expire_le is not None and d.expire_le < now:
                continue
            if d.effet == "autoriser":
                res.add(d.permission)
            else:
                res.discard(d.permission)
        res &= set(CODES)
    u._permissions = res
    return res


def a(db: Session, u: Utilisateur, code: str) -> bool:
    return code in permissions_effectives(db, u)


def permission(*codes: str):
    """Dépendance FastAPI : l'utilisateur doit avoir toutes ces permissions (matrice des droits)."""
    for c in codes:
        if c not in CODES:
            raise ValueError(f"Permission inconnue : {c}")

    def _perm(u: Utilisateur = Depends(utilisateur_courant), db: Session = Depends(get_db)) -> Utilisateur:
        manquantes = [c for c in codes if not a(db, u, c)]
        if manquantes:
            raise HTTPException(status.HTTP_403_FORBIDDEN, "Action non autorisée pour votre profil.")
        return u

    _perm.permissions = codes
    return _perm
