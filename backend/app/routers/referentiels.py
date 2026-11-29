"""Référentiels des questionnaires : échelles, listes longues, bibliothèque de questions (B-07, B-12)."""
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db import get_db
from ..engine.questionnaire import TYPES
from ..models import Echelle, ListeValeur, QuestionBibliotheque, Utilisateur
from ..security import permission
from ..services.audit import journaliser

router = APIRouter(prefix="/api/referentiels", tags=["référentiels"])
lecture = permission("referentiels.consulter")
ecriture = permission("referentiels.gerer")


class ValeurEchelle(BaseModel):
    valeur: str
    libelle: str
    libelle_bm: str | None = None
    rang: int | None = None


class EchelleIn(BaseModel):
    nom: str
    valeurs: list[ValeurEchelle]


class ValeurListe(BaseModel):
    valeur: str
    libelle: str


class ListeIn(BaseModel):
    nom: str
    valeurs: list[ValeurListe]
    avec_autre: bool = True


def _e(e: Echelle) -> dict:
    return {"id": e.id, "nom": e.nom, "valeurs": e.valeurs}


def _l(l: ListeValeur, complet: bool = True) -> dict:
    d = {"id": l.id, "nom": l.nom, "avec_autre": l.avec_autre, "nombre": len(l.valeurs or [])}
    if complet:
        d["valeurs"] = l.valeurs
    return d


def _verifier_valeurs(valeurs: list) -> None:
    if not valeurs:
        raise HTTPException(400, "La liste de valeurs est vide.")
    codes = [v.valeur.strip() for v in valeurs]
    if any(not c for c in codes) or len(set(codes)) != len(codes):
        raise HTTPException(400, "Chaque valeur doit être renseignée et unique.")
    for v in valeurs:
        if getattr(v, "rang", None) is not None and not 1 <= v.rang <= 5:
            raise HTTPException(400, f"« {v.libelle} » : le rang doit être compris entre 1 et 5.")


def _unique(db: Session, modele, nom: str, sauf: int | None = None) -> None:
    autre = db.scalar(select(modele).where(modele.nom == nom.strip()))
    if autre and autre.id != sauf:
        raise HTTPException(409, f"Le nom « {nom} » est déjà utilisé.")


# --- Échelles ---------------------------------------------------------------


@router.get("/echelles")
def echelles(db: Session = Depends(get_db), _=Depends(lecture)):
    return [_e(e) for e in db.scalars(select(Echelle).order_by(Echelle.nom))]


@router.post("/echelles")
def creer_echelle(data: EchelleIn, db: Session = Depends(get_db), u: Utilisateur = Depends(ecriture)):
    _verifier_valeurs(data.valeurs)
    _unique(db, Echelle, data.nom)
    e = Echelle(nom=data.nom.strip(), valeurs=[v.model_dump() for v in data.valeurs])
    db.add(e)
    db.flush()
    journaliser(db, u.id, "referentiel.echelle", f"echelle:{e.id}", apres=_e(e))
    db.commit()
    return _e(e)


@router.put("/echelles/{eid}")
def modifier_echelle(eid: int, data: EchelleIn, db: Session = Depends(get_db), u: Utilisateur = Depends(ecriture)):
    """Ne change pas les questionnaires publiés : leurs réponses sont copiées dans la version."""
    e = db.get(Echelle, eid) or _404()
    _verifier_valeurs(data.valeurs)
    _unique(db, Echelle, data.nom, eid)
    avant = _e(e)
    e.nom, e.valeurs = data.nom.strip(), [v.model_dump() for v in data.valeurs]
    journaliser(db, u.id, "referentiel.echelle", f"echelle:{e.id}", avant=avant, apres=_e(e))
    db.commit()
    return _e(e)


@router.delete("/echelles/{eid}")
def supprimer_echelle(eid: int, db: Session = Depends(get_db), u: Utilisateur = Depends(ecriture)):
    e = db.get(Echelle, eid) or _404()
    journaliser(db, u.id, "referentiel.suppression", f"echelle:{e.id}", avant=_e(e))
    db.delete(e)
    db.commit()
    return {"ok": True}


# --- Listes longues ---------------------------------------------------------


@router.get("/listes")
def listes(db: Session = Depends(get_db), _=Depends(lecture)):
    return [_l(l, complet=False) for l in db.scalars(select(ListeValeur).order_by(ListeValeur.nom))]


@router.get("/listes/{lid}")
def liste(lid: int, db: Session = Depends(get_db), _=Depends(lecture)):
    return _l(db.get(ListeValeur, lid) or _404())


@router.post("/listes")
def creer_liste(data: ListeIn, db: Session = Depends(get_db), u: Utilisateur = Depends(ecriture)):
    _verifier_valeurs(data.valeurs)
    _unique(db, ListeValeur, data.nom)
    l = ListeValeur(nom=data.nom.strip(), valeurs=[v.model_dump() for v in data.valeurs], avec_autre=data.avec_autre)
    db.add(l)
    db.flush()
    journaliser(db, u.id, "referentiel.liste", f"liste:{l.id}", apres=_l(l, False))
    db.commit()
    return _l(l)


@router.put("/listes/{lid}")
def modifier_liste(lid: int, data: ListeIn, db: Session = Depends(get_db), u: Utilisateur = Depends(ecriture)):
    l = db.get(ListeValeur, lid) or _404()
    _verifier_valeurs(data.valeurs)
    _unique(db, ListeValeur, data.nom, lid)
    avant = _l(l, False)
    l.nom, l.valeurs, l.avec_autre = data.nom.strip(), [v.model_dump() for v in data.valeurs], data.avec_autre
    journaliser(db, u.id, "referentiel.liste", f"liste:{l.id}", avant=avant, apres=_l(l, False))
    db.commit()
    return _l(l)


@router.delete("/listes/{lid}")
def supprimer_liste(lid: int, db: Session = Depends(get_db), u: Utilisateur = Depends(ecriture)):
    l = db.get(ListeValeur, lid) or _404()
    journaliser(db, u.id, "referentiel.suppression", f"liste:{l.id}", avant=_l(l, False))
    db.delete(l)
    db.commit()
    return {"ok": True}


# --- Bibliothèque de questions ---------------------------------------------


class QuestionIn(BaseModel):
    libelle: str | None = None
    definition: dict


def _q(q: QuestionBibliotheque) -> dict:
    return {"id": q.id, "libelle": q.libelle, "definition": q.definition, "cree_le": q.cree_le}


@router.get("/bibliotheque")
def bibliotheque(db: Session = Depends(get_db), _=Depends(lecture)):
    return [_q(q) for q in db.scalars(select(QuestionBibliotheque).order_by(QuestionBibliotheque.libelle))]


@router.post("/bibliotheque")
def ajouter_question(data: QuestionIn, db: Session = Depends(get_db), u: Utilisateur = Depends(ecriture)):
    d = {k: v for k, v in data.definition.items() if k != "condition"}  # une condition dépend de son questionnaire
    if d.get("type") not in TYPES or not (d.get("texte") or {}).get("fr"):
        raise HTTPException(400, "Question incomplète : type et texte en français obligatoires.")
    q = QuestionBibliotheque(libelle=(data.libelle or d["texte"]["fr"])[:255], definition=d, cree_par=u.id)
    db.add(q)
    db.commit()
    return _q(q)


@router.delete("/bibliotheque/{qid}")
def retirer_question(qid: int, db: Session = Depends(get_db), u: Utilisateur = Depends(ecriture)):
    q = db.get(QuestionBibliotheque, qid) or _404()
    db.delete(q)
    db.commit()
    return {"ok": True}


def _404():
    raise HTTPException(404, "Introuvable.")
