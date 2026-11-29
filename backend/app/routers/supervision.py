"""Supervision minimale du lot 1 : vue équipe, affectation et réaffectation (10.2, C-05)."""
from datetime import date, datetime, timedelta
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..db import get_db
from ..engine.numeros import formater_paires
from ..engine.questionnaire import violations
from ..services.file_appel import reponses_dict
from ..models import (
    ISSUES_SANS_CONTACT,
    STATUTS_FINAUX,
    Controle,
    Entree,
    Lancement,
    QuestionnaireVersion,
    Reponse,
    Signalement,
    Tentative,
    Utilisateur,
)
from ..security import permission
from ..services import perimetre, surveillance
from ..services.audit import journaliser, parametre

router = APIRouter(prefix="/api/supervision", tags=["supervision"])
superviseur = permission("supervision.suivre")


def _agents(db: Session, u: Utilisateur):
    """Agents encadrés : l'équipe du superviseur, les agents du site, ou tous pour un site à vision globale."""
    stmt = select(Utilisateur).where(Utilisateur.role == "agent", Utilisateur.actif.is_(True))
    ids = perimetre.agents_du_site(db, u)
    if ids is not None:
        stmt = stmt.where(Utilisateur.id.in_(ids or {-1}))
    return list(db.scalars(stmt.order_by(Utilisateur.nom)))


def _lancements_traites(db: Session, u: Utilisateur) -> set[int] | None:
    """Lancements traités par le site de l'utilisateur (ses agents) ; None : tous (vision globale)."""
    if perimetre.vision_globale(db, u):
        return None
    return set(db.scalars(select(Lancement.id).where(Lancement.site_executant_id == u.site_id)))


def _verifier_traite(db: Session, u: Utilisateur, lid: int) -> Lancement:
    l = db.get(Lancement, lid)
    if l is None:
        raise HTTPException(404, "Lancement introuvable.")
    if not perimetre.execute_lancement(db, u, l):
        raise HTTPException(403, "Ce lancement est traité par un autre site : c'est ce site qui gère ses agents.")
    return l


@router.get("/equipe")
def equipe(db: Session = Depends(get_db), u: Utilisateur = Depends(superviseur)):
    agents = _agents(db, u)
    ids = [a.id for a in agents]
    debut = datetime.combine(date.today(), datetime.min.time())
    stats: dict[int, dict] = {a: {"tentatives": 0, "sondes": 0, "duree_sonde": None, "signalees": 0,
                                  "sans_contact": 0} for a in ids}
    durees: dict[int, list[float]] = {}
    if ids:
        for t in db.scalars(select(Tentative).where(Tentative.agent_id.in_(ids), Tentative.fin >= debut)):
            s = stats[t.agent_id]
            if t.issue:
                s["tentatives"] += 1
            if t.issue in ISSUES_SANS_CONTACT:
                s["sans_contact"] += 1
            if t.signalee:
                s["signalees"] += 1
            if t.issue == "sonde":
                s["sondes"] += 1
                durees.setdefault(t.agent_id, []).append((t.fin - t.debut).total_seconds())
        for a, d in durees.items():
            stats[a]["duree_sonde"] = sum(d) / len(d)
    en_cours = {e.reservee_par: e for e in db.scalars(select(Entree).where(Entree.reservee_par.in_(ids)))} if ids else {}
    now = datetime.now()
    stmt_rappels = select(Entree).where(Entree.statut == "a_rappeler", Entree.rappel_a <= now + timedelta(hours=1))
    traites = _lancements_traites(db, u)
    if traites is not None:
        stmt_rappels = stmt_rappels.where(Entree.lancement_id.in_(traites or {-1}))
    rappels = list(db.scalars(stmt_rappels.order_by(Entree.rappel_a).limit(100)))
    noms = {a.id: a.nom for a in agents}
    temps = surveillance.temps_par_statut(db, ids, date.today(), now)
    for a in agents:
        stats[a.id]["temps"] = {k: round(v) for k, v in temps[a.id].items()}
    a_relire = db.scalar(select(func.count()).select_from(Controle).where(
        Controle.statut == "a_controler", Controle.agent_id.in_(ids))) if ids else 0
    ouverts = db.scalar(select(func.count()).select_from(Signalement).where(
        Signalement.statut == "ouvert", Signalement.agent_id.in_(ids))) if ids else 0
    return {
        "a_controler": a_relire,
        "signalements": ouverts,
        "agents": [{"id": a.id, "nom": a.nom, "statut": a.statut_agent, "depuis": a.statut_depuis,
                    "entree_id": en_cours[a.id].id if a.id in en_cours else None,
                    "lancement_id": en_cours[a.id].lancement_id if a.id in en_cours else None,
                    "objectif": a.objectif_jour, **stats[a.id]} for a in agents],
        "rappels": [{"id": e.id, "rappel_a": e.rappel_a, "agent": noms.get(e.rappel_agent_id), "ligne": e.ligne,
                     "echu": e.rappel_a < now - timedelta(minutes=30)} for e in rappels],
        "rafraichissement_s": parametre(db, "rafraichissement_s"),
    }


class Affectation(BaseModel):
    agent_id: int | None


@router.post("/entrees/{eid}/affecter")
def affecter(eid: int, data: Affectation, db: Session = Depends(get_db),
             u: Utilisateur = Depends(permission("supervision.affecter"))):
    """Affectation manuelle (7.1) : l'entrée n'est plus servie qu'à cet agent."""
    e = db.get(Entree, eid)
    if e is None or e.statut in STATUTS_FINAUX:
        raise HTTPException(409, "Entrée introuvable ou déjà terminée.")
    l = _verifier_traite(db, u, e.lancement_id)
    if data.agent_id and data.agent_id not in {a.id for a in _agents(db, u)}:
        raise HTTPException(403, "Cet agent n'est pas dans votre équipe.")
    if data.agent_id and not perimetre.agent_peut_traiter(l, db.get(Utilisateur, data.agent_id)):
        raise HTTPException(409, "Cet agent ne fait pas partie des équipes qui traitent ce lancement.")
    avant = e.attribuee_a
    e.attribuee_a = data.agent_id
    if e.rappel_agent_id and data.agent_id:
        e.rappel_agent_id = data.agent_id
    journaliser(db, u.id, "entree.affectation", f"entree:{e.id}", avant={"agent": avant}, apres={"agent": data.agent_id})
    db.commit()
    return {"ok": True}


class Reaffectation(BaseModel):
    vers_agent_id: int | None = None  # None : remet à toute l'équipe


@router.post("/agents/{aid}/reaffecter")
def reaffecter(aid: int, data: Reaffectation, db: Session = Depends(get_db),
               u: Utilisateur = Depends(permission("supervision.affecter"))):
    """C-05 : réaffecte les entrées et rappels d'un agent absent."""
    equipe = {a.id for a in _agents(db, u)}
    if aid not in equipe or (data.vers_agent_id and data.vers_agent_id not in equipe):
        raise HTTPException(403, "Agent hors de votre équipe.")
    n = 0
    for e in db.scalars(select(Entree).where(Entree.statut.not_in(STATUTS_FINAUX),
                                             (Entree.attribuee_a == aid) | (Entree.rappel_agent_id == aid)
                                             | (Entree.reservee_par == aid))):
        if e.reservee_par == aid and e.statut == "en_cours":
            e.statut, e.reservee_par, e.reservee_jusqua = e.statut_precedent or "disponible", None, None
        if e.attribuee_a == aid:
            e.attribuee_a = data.vers_agent_id
        if e.rappel_agent_id == aid:
            e.rappel_agent_id = data.vers_agent_id
        n += 1
    journaliser(db, u.id, "agent.reaffectation", f"utilisateur:{aid}", apres={"vers": data.vers_agent_id, "entrees": n})
    db.commit()
    return {"entrees": n}


@router.get("/lancements-ouverts")
def lancements_ouverts(db: Session = Depends(get_db), u: Utilisateur = Depends(superviseur)):
    """Lancements ouverts du périmètre ; « traite » : ceux dont le site de l'utilisateur gère les agents."""
    visibles = perimetre.lancements_visibles(db, u)
    stmt = select(Lancement).where(Lancement.statut == "valide").order_by(Lancement.date_limite)
    if visibles is not None:
        stmt = stmt.where(Lancement.id.in_(visibles or {-1}))
    return [{"id": l.id, "campagne": l.campagne.nom, "date_reference": l.date_reference, "priorite": l.priorite,
             "en_pause": l.en_pause, "date_limite": l.date_limite, "traite": perimetre.execute_lancement(db, u, l),
             "site_executant_id": l.site_executant_id, "equipes": l.equipes or []}
            for l in db.scalars(stmt)]


# --- Alertes (10.3) ------------------------------------------------------------------


def _alerte(a) -> dict:
    return {"id": a.id, "type": a.type, "niveau": a.niveau, "message": a.message, "lancement_id": a.lancement_id,
            "agent_id": a.agent_id, "depuis": a.creee_le}


@router.get("/alertes")
def alertes(db: Session = Depends(get_db), u: Utilisateur = Depends(superviseur)):
    return [_alerte(a) for a in surveillance.alertes_pour(db, u)]


@router.post("/alertes/recalculer")
def recalculer(db: Session = Depends(get_db), u: Utilisateur = Depends(superviseur)):
    surveillance.calculer_alertes(db)
    return [_alerte(a) for a in surveillance.alertes_pour(db, u)]


# --- Contrôle des réponses (10.4) et contre-appels (8.1) -----------------------------


RESULTATS = {"relecture": ("conforme", "a_verifier", "corrige"), "contre_appel": ("confirme", "non_confirme", "injoignable")}


def _equipe_ids(db: Session, u: Utilisateur) -> set[int] | None:
    """Agents dont l'utilisateur contrôle le travail : son équipe, son site, ou tous (vision globale)."""
    return perimetre.agents_du_site(db, u)


def _dernier_agent(db: Session, eid: int) -> int | None:
    return db.scalar(select(Tentative.agent_id).where(Tentative.entree_id == eid, Tentative.issue.is_not(None))
                     .order_by(Tentative.id.desc()).limit(1))


@router.get("/controles")
def controles(type: str = "relecture", statut: str = "a_controler", db: Session = Depends(get_db),
              u: Utilisateur = Depends(superviseur)):
    stmt = (select(Controle, Entree, Utilisateur.nom).join(Entree, Entree.id == Controle.entree_id)
            .outerjoin(Utilisateur, Utilisateur.id == Controle.agent_id)
            .where(Controle.type == type).order_by(Controle.id.desc()).limit(300))
    if statut != "tous":
        stmt = stmt.where(Controle.statut.in_(statut.split(",")))
    equipe = _equipe_ids(db, u)
    if equipe is not None:
        stmt = stmt.where(Controle.agent_id.in_(equipe))
    res = []
    for c, e, nom in db.execute(stmt):
        t = db.scalar(select(Tentative).where(Tentative.entree_id == e.id, Tentative.issue.is_not(None))
                      .order_by(Tentative.id.desc()).limit(1))
        res.append({"id": c.id, "type": c.type, "entree_id": e.id, "lancement_id": e.lancement_id, "ligne": e.ligne,
                    "agent": nom, "raison": c.raison, "statut": c.statut, "commentaire": c.commentaire, "cree_le": c.cree_le,
                    "issue": t.issue if t else None, "duree_s": (t.fin - t.debut).total_seconds() if t and t.fin else None,
                    "statut_entree": e.statut, "numero": formater_paires(e.numero) if c.type == "contre_appel" else None})
    return res


class ResultatControle(BaseModel):
    statut: str
    commentaire: str | None = None


@router.post("/controles/{cid}")
def noter_controle(cid: int, data: ResultatControle, db: Session = Depends(get_db),
                   u: Utilisateur = Depends(permission("supervision.noter"))):
    c = db.get(Controle, cid)
    if c is None:
        raise HTTPException(404, "Contrôle introuvable.")
    equipe = _equipe_ids(db, u)
    if equipe is not None and c.agent_id not in equipe:
        raise HTTPException(403, "Cette entrée a été traitée par un agent d'une autre équipe.")
    if data.statut not in RESULTATS[c.type]:
        raise HTTPException(400, "Résultat inconnu.")
    if data.statut in ("a_verifier", "non_confirme") and not (data.commentaire or "").strip():
        raise HTTPException(400, "Expliquez ce qui doit être vérifié.")
    avant = c.statut
    c.statut, c.commentaire, c.controle_par, c.controle_le = data.statut, data.commentaire, u.id, datetime.now()
    journaliser(db, u.id, f"controle.{c.type}", f"entree:{c.entree_id}", avant={"statut": avant},
                apres={"statut": c.statut}, commentaire=data.commentaire)
    db.commit()
    return {"ok": True}


class DemandeContreAppels(BaseModel):
    lancement_id: int
    nombre: int = 10


@router.post("/contre-appels")
def contre_appels(data: DemandeContreAppels, db: Session = Depends(get_db), u: Utilisateur = Depends(permission("supervision.controler"))):
    if not 1 <= data.nombre <= 200:
        raise HTTPException(400, "Entre 1 et 200 contre-appels à la fois.")
    _verifier_traite(db, u, data.lancement_id)
    n = surveillance.tirer_contre_appels(db, data.lancement_id, data.nombre)
    journaliser(db, u.id, "controle.tirage_contre_appels", f"lancement:{data.lancement_id}", apres={"tires": n})
    db.commit()
    return {"tires": n}


@router.post("/entrees/{eid}/relire")
def demander_relecture(eid: int, db: Session = Depends(get_db), u: Utilisateur = Depends(permission("supervision.controler"))):
    e = db.get(Entree, eid)
    if e is None or e.statut != "sondee":
        raise HTTPException(409, "Seule une entrée sondée se relit.")
    if not db.scalar(select(Controle).where(Controle.entree_id == eid, Controle.type == "relecture")):
        db.add(Controle(entree_id=eid, agent_id=_dernier_agent(db, eid), type="relecture", raison="demande"))
        db.commit()
    return {"ok": True}


class Correction(BaseModel):
    valeur: Any = None
    precision: str | None = None
    commentaire: str | None = None
    motif: str


@router.put("/entrees/{eid}/reponses/{question}")
def corriger(eid: int, question: str, data: Correction, db: Session = Depends(get_db),
             u: Utilisateur = Depends(permission("supervision.corriger"))):
    """10.4 : correction d'une réponse avec motif obligatoire ; l'ancienne valeur reste visible."""
    if not data.motif.strip():
        raise HTTPException(400, "Le motif de la correction est obligatoire.")
    e = db.get(Entree, eid)
    if e is None:
        raise HTTPException(404, "Entrée introuvable.")
    agent = _dernier_agent(db, eid)
    equipe = _equipe_ids(db, u)
    if equipe is not None and agent not in equipe:
        raise HTTPException(403, "Cette entrée a été traitée par un agent d'une autre équipe.")
    # Une correction ne peut pas créer de contradiction bloquante (mêmes règles que pour l'agent)
    version = db.get(QuestionnaireVersion, e.questionnaire_version_id) if e.questionnaire_version_id else None
    if version is not None:
        reps = reponses_dict(db, eid)
        reps[question] = {**reps.get(question, {}), "valeur": data.valeur, "precision": data.precision}
        bloquantes = [v for v in violations(version.definition, reps) if v["niveau"] == "bloquante"]
        if bloquantes:
            raise HTTPException(400, "Correction incohérente : " + " ; ".join(v["message"].get("fr") or v["code"] for v in bloquantes))
    r = db.scalar(select(Reponse).where(Reponse.entree_id == eid, Reponse.question == question))
    if r is None:
        r = Reponse(entree_id=eid, question=question, saisie_par=agent or u.id)
        db.add(r)
    avant = {"valeur": r.valeur, "precision": r.precision, "commentaire": r.commentaire}
    if r.ancienne_valeur is None:  # on garde la valeur saisie par l'agent, même après plusieurs corrections
        r.ancienne_valeur = avant
    r.valeur, r.precision, r.commentaire = data.valeur, data.precision, data.commentaire
    r.corrigee_par, r.motif_correction = u.id, data.motif.strip()
    c = db.scalar(select(Controle).where(Controle.entree_id == eid, Controle.type == "relecture"))
    if c is None:
        c = Controle(entree_id=eid, agent_id=agent, type="relecture", raison="demande")
        db.add(c)
    c.statut, c.controle_par, c.controle_le = "corrige", u.id, datetime.now()
    journaliser(db, u.id, "reponse.correction", f"entree:{eid}/question:{question}", avant=avant,
                apres={"valeur": data.valeur, "precision": data.precision, "commentaire": data.commentaire},
                commentaire=data.motif)
    db.commit()
    return {"ok": True}


# --- Signalements des agents (D-10) --------------------------------------------------


@router.get("/signalements")
def signalements(statut: str = "ouvert", db: Session = Depends(get_db), u: Utilisateur = Depends(superviseur)):
    stmt = (select(Signalement, Entree, Utilisateur.nom).join(Entree, Entree.id == Signalement.entree_id)
            .join(Utilisateur, Utilisateur.id == Signalement.agent_id).order_by(Signalement.id.desc()).limit(300))
    if statut != "tous":
        stmt = stmt.where(Signalement.statut == statut)
    equipe = _equipe_ids(db, u)
    if equipe is not None:
        stmt = stmt.where(Signalement.agent_id.in_(equipe))
    return [{"id": s.id, "entree_id": e.id, "lancement_id": e.lancement_id, "ligne": e.ligne, "agent": nom,
             "motif": s.motif, "commentaire": s.commentaire, "statut": s.statut, "cree_le": s.cree_le,
             "reponse": s.reponse, "motif_ticket": (e.donnees or {}).get("motif")} for s, e, nom in db.execute(stmt)]


class Traitement(BaseModel):
    reponse: str | None = None


@router.post("/signalements/{sid}/traiter")
def traiter(sid: int, data: Traitement, db: Session = Depends(get_db), u: Utilisateur = Depends(permission("supervision.signalements"))):
    s = db.get(Signalement, sid)
    if s is None:
        raise HTTPException(404, "Signalement introuvable.")
    s.statut, s.traite_par, s.traite_le, s.reponse = "traite", u.id, datetime.now(), data.reponse
    journaliser(db, u.id, "signalement.traitement", f"entree:{s.entree_id}", commentaire=data.reponse)
    db.commit()
    return {"ok": True}


# --- Portefeuilles (7.1) ---------------------------------------------------------------


class Portefeuille(BaseModel):
    agent_id: int
    lancement_id: int
    ligne: str | None = None
    nombre: int


@router.post("/portefeuille")
def attribuer_portefeuille(data: Portefeuille, db: Session = Depends(get_db), u: Utilisateur = Depends(permission("supervision.affecter"))):
    """Attribue un lot d'entrées encore libres à un agent, qui les traite dans l'ordre de son choix."""
    if data.agent_id not in {a.id for a in _agents(db, u)}:
        raise HTTPException(403, "Cet agent n'est pas dans votre équipe.")
    l = _verifier_traite(db, u, data.lancement_id)
    if not perimetre.agent_peut_traiter(l, db.get(Utilisateur, data.agent_id)):
        raise HTTPException(409, "Cet agent ne fait pas partie des équipes qui traitent ce lancement.")
    if not 1 <= data.nombre <= 500:
        raise HTTPException(400, "Entre 1 et 500 entrées à la fois.")
    stmt = (select(Entree).where(Entree.lancement_id == data.lancement_id, Entree.statut.in_(("disponible", "non_joint")),
                                 Entree.attribuee_a.is_(None), Entree.reservee_par.is_(None))
            .order_by(Entree.nb_tentatives, Entree.alea).limit(data.nombre))
    if data.ligne:
        stmt = stmt.where(Entree.ligne == data.ligne)
    entrees = list(db.scalars(stmt))
    for e in entrees:
        e.attribuee_a = data.agent_id
    journaliser(db, u.id, "entree.portefeuille", f"utilisateur:{data.agent_id}",
                apres={"lancement": data.lancement_id, "ligne": data.ligne, "entrees": len(entrees)})
    db.commit()
    return {"attribuees": len(entrees)}


@router.get("/portefeuilles")
def portefeuilles(db: Session = Depends(get_db), u: Utilisateur = Depends(superviseur)):
    agents = {a.id: a.nom for a in _agents(db, u)}
    if not agents:
        return []
    rows = db.execute(select(Entree.attribuee_a, Entree.lancement_id, func.count()).where(
        Entree.attribuee_a.in_(agents), Entree.statut.not_in(STATUTS_FINAUX))
        .group_by(Entree.attribuee_a, Entree.lancement_id)).all()
    return [{"agent_id": a, "agent": agents[a], "lancement_id": l, "entrees": n} for a, l, n in rows]


class RetraitPortefeuille(BaseModel):
    agent_id: int
    lancement_id: int | None = None


@router.post("/portefeuille/retirer")
def retirer_portefeuille(data: RetraitPortefeuille, db: Session = Depends(get_db), u: Utilisateur = Depends(permission("supervision.affecter"))):
    if data.agent_id not in {a.id for a in _agents(db, u)}:
        raise HTTPException(403, "Cet agent n'est pas dans votre équipe.")
    stmt = select(Entree).where(Entree.attribuee_a == data.agent_id, Entree.statut.not_in(STATUTS_FINAUX))
    if data.lancement_id:
        stmt = stmt.where(Entree.lancement_id == data.lancement_id)
    n = 0
    for e in db.scalars(stmt):
        e.attribuee_a = None
        n += 1
    journaliser(db, u.id, "entree.portefeuille_retrait", f"utilisateur:{data.agent_id}", apres={"entrees": n})
    db.commit()
    return {"rendues": n}
