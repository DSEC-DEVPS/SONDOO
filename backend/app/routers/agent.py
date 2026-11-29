"""Poste agent (module D)."""
from datetime import datetime, timedelta

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db import get_db
from ..engine.numeros import formater_paires
from ..models import STATUTS_FINAUX, Campagne, Entree, Lancement, QuestionnaireVersion, Signalement, Tentative, Utilisateur
from ..security import permission
from ..services import file_appel as f
from ..services.audit import parametre

router = APIRouter(prefix="/api/agent", tags=["poste agent"])
agent = permission("poste.sonder")
STATUTS_AGENT = ("disponible", "pause", "formation", "hors_ligne")


def _entree(db: Session, e: Entree, u: Utilisateur) -> dict:
    lancement = db.get(Lancement, e.lancement_id)
    campagne = db.get(Campagne, lancement.campagne_id)
    version = db.get(QuestionnaireVersion, e.questionnaire_version_id) if e.questionnaire_version_id else None
    tentatives = list(db.scalars(select(Tentative).where(Tentative.entree_id == e.id).order_by(Tentative.id)))
    ouverte = next((t for t in tentatives if t.fin is None), None)
    return {
        "id": e.id, "campagne": campagne.nom, "lancement_id": lancement.id, "ligne": e.ligne,
        # D-01 : le numéro n'est visible que pendant le traitement de l'entrée
        "numero": e.numero, "numero_affiche": formater_paires(e.numero),
        "donnees": e.donnees, "statut_precedent": e.statut_precedent, "nb_tentatives": e.nb_tentatives,
        "max_tentatives": campagne.max_tentatives, "rappel_note": e.rappel_note, "rappel_a": e.rappel_a,
        "contexte": e.contexte or {}, "derniere_question": e.derniere_question,
        "reservee_jusqua": e.reservee_jusqua,
        "tentative_ouverte": {"id": ouverte.id, "debut": ouverte.debut} if ouverte else None,
        "historique": [{"debut": t.debut, "fin": t.fin, "issue": t.issue, "note": t.note} for t in tentatives if t.fin],
        "questionnaire": version.definition if version else None,
        "reponses": f.reponses_dict(db, e.id),
        "agent": {"nom": u.nom, "matricule": u.matricule, "login": u.login},
    }


def _mienne(db: Session, eid: int, u: Utilisateur) -> Entree:
    e = db.get(Entree, eid)
    if e is None or e.reservee_par != u.id:
        raise HTTPException(409, "Cette entrée ne vous est plus réservée.")
    return e


@router.get("/contexte")
def contexte(db: Session = Depends(get_db), u: Utilisateur = Depends(agent)):
    return {"regions": parametre(db, "regions"), "langues": parametre(db, "langues"),
            "statut": u.statut_agent, "statut_depuis": u.statut_depuis}


@router.get("/courante")
def courante(db: Session = Depends(get_db), u: Utilisateur = Depends(agent)):
    e = f.entree_en_cours(db, u)
    return _entree(db, e, u) if e else None


@router.post("/suivant")
def suivant(db: Session = Depends(get_db), u: Utilisateur = Depends(agent)):
    if u.statut_agent in ("pause", "formation", "hors_ligne"):
        f.changer_statut_agent(db, u, "disponible")
        db.commit()
    e = f.servir_suivant(db, u)
    if e is None:
        return None
    return _entree(db, e, u)


@router.post("/entrees/{eid}/j-appelle")
def j_appelle(eid: int, db: Session = Depends(get_db), u: Utilisateur = Depends(agent)):
    e = _mienne(db, eid, u)
    try:
        f.j_appelle(db, e, u)
    except f.ErreurFile as err:
        raise HTTPException(409, str(err))
    return _entree(db, e, u)


class Sauvegarde(BaseModel):
    reponses: dict = {}
    derniere_question: str | None = None
    contexte: dict | None = None


@router.put("/entrees/{eid}/reponses")
def sauvegarder(eid: int, data: Sauvegarde, db: Session = Depends(get_db), u: Utilisateur = Depends(agent)):
    e = _mienne(db, eid, u)
    try:
        f.sauvegarder(db, e, u, data.reponses, data.derniere_question, data.contexte)
    except f.ErreurFile as err:
        raise HTTPException(409, str(err))
    return {"ok": True, "reservee_jusqua": e.reservee_jusqua}


class Issue(BaseModel):
    issue: str
    note: str | None = None
    rappel_a: datetime | None = None
    rappel_par_moi: bool = False
    justifications: dict[str, str] = {}


@router.post("/entrees/{eid}/issue")
def issue(eid: int, data: Issue, db: Session = Depends(get_db), u: Utilisateur = Depends(agent)):
    e = _mienne(db, eid, u)
    try:
        statut = f.enregistrer_issue(db, e, u, data.issue, data.rappel_a.replace(tzinfo=None) if data.rappel_a else None,
                                     data.note, data.rappel_par_moi, justifications=data.justifications)
    except f.ErreurFile as err:
        db.rollback()
        raise HTTPException(409, str(err))
    return {"statut": statut}


@router.post("/entrees/{eid}/liberer")
def liberer(eid: int, db: Session = Depends(get_db), u: Utilisateur = Depends(agent)):
    """Rend l'entrée à la file sans issue (possible seulement avant « J'appelle »)."""
    e = _mienne(db, eid, u)
    if f.tentative_ouverte(db, e):
        raise HTTPException(409, "Un appel est en cours : saisissez son issue.")
    e.statut, e.reservee_par, e.reservee_jusqua = e.statut_precedent or "disponible", None, None
    db.commit()
    return {"ok": True}


@router.get("/rappels")
def rappels(db: Session = Depends(get_db), u: Utilisateur = Depends(agent)):
    return [{"id": e.id, "rappel_a": e.rappel_a, "note": e.rappel_note, "ligne": e.ligne,
             "motif": (e.donnees or {}).get("motif")} for e in f.mes_rappels(db, u)]


@router.get("/compteur")
def compteur(db: Session = Depends(get_db), u: Utilisateur = Depends(agent)):
    return {**f.compteur(db, u), "statut": u.statut_agent, "statut_depuis": u.statut_depuis}


class Statut(BaseModel):
    statut: str


@router.post("/statut")
def statut(data: Statut, db: Session = Depends(get_db), u: Utilisateur = Depends(agent)):
    if data.statut not in STATUTS_AGENT:
        raise HTTPException(400, "Statut inconnu.")
    if u.statut_agent == "en_appel":
        raise HTTPException(409, "Saisissez d'abord l'issue de l'appel en cours.")
    f.changer_statut_agent(db, u, data.statut)
    db.commit()
    return {"statut": u.statut_agent, "statut_depuis": u.statut_depuis}


MOTIFS_SIGNALEMENT = ("client_mecontent", "donnees_erronees", "autre")


class SignalementIn(BaseModel):
    motif: str
    commentaire: str | None = None


@router.post("/entrees/{eid}/signaler")
def signaler(eid: int, data: SignalementIn, db: Session = Depends(get_db), u: Utilisateur = Depends(agent)):
    """D-10 : signaler une entrée au superviseur (client mécontent, données de ticket erronées)."""
    e = _mienne(db, eid, u)
    if data.motif not in MOTIFS_SIGNALEMENT:
        raise HTTPException(400, "Motif inconnu.")
    if data.motif == "autre" and not (data.commentaire or "").strip():
        raise HTTPException(400, "Précisez la raison du signalement.")
    db.add(Signalement(entree_id=e.id, agent_id=u.id, motif=data.motif, commentaire=data.commentaire))
    db.commit()
    return {"ok": True}


@router.get("/portefeuille")
def portefeuille(db: Session = Depends(get_db), u: Utilisateur = Depends(agent)):
    """7.1 : entrées attribuées à l'agent (portefeuille ou affectation manuelle), à traiter dans l'ordre de son choix."""
    now = datetime.now()
    entrees = db.scalars(select(Entree).where(Entree.attribuee_a == u.id, Entree.statut.not_in(STATUTS_FINAUX))
                         .order_by(Entree.lancement_id, Entree.id).limit(300))
    return [{"id": e.id, "ligne": e.ligne, "statut": e.statut, "nb_tentatives": e.nb_tentatives,
             "motif": (e.donnees or {}).get("motif"), "service": (e.donnees or {}).get("service"),
             "date_ticket": (e.donnees or {}).get("date_ticket"),
             "appelable": e.statut in f.SERVABLES and (e.prochaine_tentative_a is None or e.prochaine_tentative_a <= now),
             "prochaine_tentative_a": e.prochaine_tentative_a} for e in entrees]


@router.post("/entrees/{eid}/prendre")
def prendre(eid: int, db: Session = Depends(get_db), u: Utilisateur = Depends(agent)):
    if f.entree_en_cours(db, u):
        raise HTTPException(409, "Terminez d'abord l'entrée en cours.")
    e = db.scalar(select(Entree).where(Entree.id == eid).with_for_update())
    now = datetime.now()
    if (e is None or e.attribuee_a != u.id or e.statut not in f.SERVABLES
            or (e.prochaine_tentative_a and e.prochaine_tentative_a > now)):
        db.rollback()
        raise HTTPException(409, "Cette entrée n'est pas appelable pour le moment.")
    campagne = db.get(Campagne, db.get(Lancement, e.lancement_id).campagne_id)
    e.statut_precedent, e.statut = e.statut, "en_cours"
    e.reservee_par, e.reservee_jusqua = u.id, now + timedelta(minutes=campagne.reservation_min)
    db.commit()
    return _entree(db, e, u)
