"""Authentification JWT (14.2) et contrôle des droits (section 2, ENF-07)."""
import secrets
from datetime import datetime, timedelta

import bcrypt
import jwt
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from .config import get_settings
from .db import get_db
from .models import JetonRafraichissement, Utilisateur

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


def exiger(*roles: str):
    """Dépendance FastAPI : l'utilisateur doit avoir l'un des rôles donnés. L'administrateur peut tout faire."""

    def _dep(u: Utilisateur = Depends(utilisateur_courant)) -> Utilisateur:
        if u.role != "admin" and u.role not in roles:
            raise HTTPException(status.HTTP_403_FORBIDDEN, "Action non autorisée pour votre rôle.")
        return u

    return _dep


PILOTAGE = ("gestionnaire", "responsable")
SUIVI = ("admin", "gestionnaire", "responsable", "superviseur")
VOIT_NUMEROS = ("admin", "gestionnaire", "responsable", "superviseur")
