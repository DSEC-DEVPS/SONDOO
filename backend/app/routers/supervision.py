"""Supervision minimale du lot 1 : vue équipe, affectation et réaffectation (10.2, C-05)."""
from datetime import date, datetime, timedelta
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..db import get_db
from ..engine.numeros import formater_paires
from ..engine.questionnaire import AUTRE, questions_manquantes, violations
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
from ..security import a as a_droit, permission
from ..services import perimetre, surveillance
from ..libelles import ACTIONS_SIGNALEMENT, ISSUES as ISSUES_LIB, MOTIFS_SIGNALEMENT, RAISONS_CONTROLE, STATUTS_CONTRE_APPEL, STATUTS_RELECTURE, statut_controle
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
        Controle.statut.in_(("a_controler", "a_verifier")), Controle.agent_id.in_(ids))) if ids else 0
    a_voir = db.scalar(select(func.count()).select_from(Tentative).where(
        Tentative.signalee.is_(True), Tentative.vue_le.is_(None), Tentative.agent_id.in_(ids))) if ids else 0
    ouverts = db.scalar(select(func.count()).select_from(Signalement).where(
        Signalement.statut == "ouvert", Signalement.agent_id.in_(ids))) if ids else 0
    return {
        "a_controler": a_relire,
        "signalements": ouverts,
        "tentatives_a_voir": a_voir,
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


# Ce qu'un contrôleur peut noter, selon l'état du contrôle (la correction d'une réponse passe par /reponses)
TRANSITIONS = {
    "relecture": {"a_controler": ("conforme", "a_verifier"), "conforme": ("a_verifier",), "a_verifier": ("anomalie_close",)},
    "contre_appel": {"a_controler": ("confirme", "non_confirme", "injoignable"), "injoignable": ("confirme", "non_confirme")},
}
COMMENTAIRE_OBLIGATOIRE = {"a_verifier": "Décrivez l'anomalie à traiter.", "non_confirme": "Notez ce que le client a dit.",
                           "anomalie_close": "Expliquez pourquoi l'anomalie est close sans correction."}


def _equipe_ids(db: Session, u: Utilisateur) -> set[int] | None:
    """Agents dont l'utilisateur contrôle le travail : son équipe, son site, ou tous (vision globale)."""
    return perimetre.agents_du_site(db, u)


def _dernier_agent(db: Session, eid: int) -> int | None:
    return db.scalar(select(Tentative.agent_id).where(Tentative.entree_id == eid, Tentative.issue.is_not(None))
                     .order_by(Tentative.id.desc()).limit(1))


def _controles_stmt(db: Session, u: Utilisateur, type: str, agent_id: int | None, raison: str | None,
                    lancement_id: int | None):
    stmt = select(Controle, Entree).join(Entree, Entree.id == Controle.entree_id)
    if type != "tous":
        stmt = stmt.where(Controle.type == type)
    if agent_id:
        stmt = stmt.where(Controle.agent_id == agent_id)
    if raison:
        stmt = stmt.where(Controle.raison == raison)
    if lancement_id:
        stmt = stmt.where(Entree.lancement_id == lancement_id)
    equipe = _equipe_ids(db, u)
    if equipe is not None:
        stmt = stmt.where(Controle.agent_id.in_(equipe or {-1}))
    return stmt


@router.get("/controles")
def controles(type: str = "tous", statut: str = "a_traiter", agent_id: int | None = None, raison: str | None = None,
              lancement_id: int | None = None, db: Session = Depends(get_db), u: Utilisateur = Depends(superviseur)):
    """Contrôles réunis : relectures et contre-appels. « a_traiter » = Non relu, Anomalie à traiter, À rappeler."""
    stmt = _controles_stmt(db, u, type, agent_id, raison, lancement_id).order_by(Controle.id.desc()).limit(500)
    if statut == "a_traiter":
        stmt = stmt.where(Controle.statut.in_(("a_controler", "a_verifier")))
    elif statut != "tous":
        stmt = stmt.where(Controle.statut.in_(statut.split(",")))
    lignes = db.execute(stmt).all()
    noms = dict(db.execute(select(Utilisateur.id, Utilisateur.nom)).all())
    voir = a_droit(db, u, "reporting.voir_numeros")
    dernieres = {}
    ids = [e.id for _, e in lignes]
    if ids:
        for t in db.scalars(select(Tentative).where(Tentative.entree_id.in_(ids), Tentative.issue.is_not(None))
                            .order_by(Tentative.id)):
            dernieres[t.entree_id] = t
    res = []
    for c, e in lignes:
        t = dernieres.get(e.id)
        res.append({"id": c.id, "type": c.type, "type_libelle": "Relecture" if c.type == "relecture" else "Contre-appel",
                    "entree_id": e.id, "lancement_id": e.lancement_id, "ligne": e.ligne, "agent": noms.get(c.agent_id),
                    "agent_id": c.agent_id, "raison": c.raison, "raison_libelle": RAISONS_CONTROLE.get(c.raison, c.raison),
                    "statut": c.statut, "statut_libelle": statut_controle(c.type, c.statut), "commentaire": c.commentaire,
                    "suivi": c.suivi, "controle_par": noms.get(c.controle_par), "controle_le": c.controle_le,
                    "cree_le": c.cree_le, "issue": t.issue if t else None,
                    "duree_s": (t.fin - t.debut).total_seconds() if t and t.fin else None, "statut_entree": e.statut,
                    "numero": (formater_paires(e.numero) if voir else f"{e.numero[:2]} •• •• {e.numero[-2:]}")
                    if c.type == "contre_appel" else None})
    return res


@router.get("/controles/compteurs")
def compteurs_controles(agent_id: int | None = None, raison: str | None = None, lancement_id: int | None = None,
                        db: Session = Depends(get_db), u: Utilisateur = Depends(superviseur)):
    """Nombre de contrôles par type et par état, dans le périmètre et selon les filtres."""
    sous = _controles_stmt(db, u, "tous", agent_id, raison, lancement_id).with_only_columns(
        Controle.type, Controle.statut, func.count()).group_by(Controle.type, Controle.statut)
    res = {"relecture": {k: 0 for k in STATUTS_RELECTURE}, "contre_appel": {k: 0 for k in STATUTS_CONTRE_APPEL}}
    for type_, statut, n in db.execute(sous):
        res.setdefault(type_, {})[statut] = n
    return {"compteurs": res, "libelles": {"relecture": STATUTS_RELECTURE, "contre_appel": STATUTS_CONTRE_APPEL},
            "raisons": RAISONS_CONTROLE}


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
    tous = {x for v in TRANSITIONS[c.type].values() for x in v}
    if data.statut not in tous:
        raise HTTPException(400, "Résultat inconnu.")
    if data.statut not in TRANSITIONS[c.type].get(c.statut, ()):
        raise HTTPException(409, f"Ce contrôle est « {statut_controle(c.type, c.statut)} » : il ne peut pas passer à "
                                 f"« {statut_controle(c.type, data.statut)} ».")
    commentaire = (data.commentaire or "").strip() or None
    if data.statut in COMMENTAIRE_OBLIGATOIRE and not commentaire:
        raise HTTPException(400, COMMENTAIRE_OBLIGATOIRE[data.statut])
    avant = c.statut
    if data.statut == "anomalie_close":  # l'anomalie décrite reste, la clôture s'ajoute
        c.statut, c.suivi, c.suivi_par, c.suivi_le = data.statut, commentaire, u.id, datetime.now()
    else:
        c.statut, c.commentaire, c.controle_par, c.controle_le = data.statut, commentaire, u.id, datetime.now()
    journaliser(db, u.id, f"controle.{c.type}", f"entree:{c.entree_id}", avant={"statut": avant},
                apres={"statut": c.statut}, commentaire=commentaire)
    db.commit()
    return {"ok": True, "statut": c.statut, "statut_libelle": statut_controle(c.type, c.statut)}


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
    equipe = _equipe_ids(db, u)
    if equipe is not None and _dernier_agent(db, eid) not in equipe:
        raise HTTPException(403, "Cette entrée a été traitée par un agent d'une autre équipe.")
    if not db.scalar(select(Controle).where(Controle.entree_id == eid, Controle.type == "relecture")):
        db.add(Controle(entree_id=eid, agent_id=_dernier_agent(db, eid), type="relecture", raison="demande"))
        db.commit()
    return {"ok": True}


class Correction(BaseModel):
    valeur: Any = None
    precision: str | None = None
    commentaire: str | None = None
    commentaires_choix: dict[str, str] | None = None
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
    r = db.scalar(select(Reponse).where(Reponse.entree_id == eid, Reponse.question == question))
    envoyes = data.model_fields_set
    autre = data.valeur == AUTRE or (isinstance(data.valeur, list) and AUTRE in data.valeur)
    precision = data.precision if "precision" in envoyes else (r.precision if r is not None and autre else None)
    commentaire = data.commentaire if "commentaire" in envoyes else (r.commentaire if r is not None else None)
    # Commentaires de réponse : ceux des réponses encore choisies, plus ceux envoyés avec la correction
    choisies = set(data.valeur if isinstance(data.valeur, list) else [data.valeur])
    choix = {k: v for k, v in ((r.commentaires_choix or {}) if r is not None else {}).items() if k in choisies}
    choix.update({k: v.strip() for k, v in (data.commentaires_choix or {}).items() if k in choisies and isinstance(v, str) and v.strip()})
    # Une correction ne crée ni contradiction bloquante ni réponse incomplète (mêmes règles que pour l'agent)
    version = db.get(QuestionnaireVersion, e.questionnaire_version_id) if e.questionnaire_version_id else None
    if version is not None:
        reps = reponses_dict(db, eid)
        reps[question] = {"valeur": data.valeur, "precision": precision, "commentaire": commentaire, "commentaires_choix": choix}
        bloquantes = [v for v in violations(version.definition, reps, final=True) if v["niveau"] == "bloquante"]
        if bloquantes:
            raise HTTPException(400, "Correction incohérente : " + " ; ".join(v["message"].get("fr") or v["code"] for v in bloquantes))
        if question in questions_manquantes(version.definition, reps):
            raise HTTPException(400, "Cette réponse est incomplète : précisez « Autre » ou saisissez le commentaire qu'elle demande.")
    if r is None:
        r = Reponse(entree_id=eid, question=question, saisie_par=agent or u.id)
        db.add(r)
    avant = {"valeur": r.valeur, "precision": r.precision, "commentaire": r.commentaire,
             "commentaires_choix": r.commentaires_choix}
    if r.ancienne_valeur is None:  # on garde la valeur saisie par l'agent, même après plusieurs corrections
        r.ancienne_valeur = avant
    r.valeur, r.precision, r.commentaire, r.commentaires_choix = data.valeur, precision, commentaire, choix or None
    r.corrigee_par, r.motif_correction = u.id, data.motif.strip()
    c = db.scalar(select(Controle).where(Controle.entree_id == eid, Controle.type == "relecture"))
    if c is None:
        c = Controle(entree_id=eid, agent_id=agent, type="relecture", raison="demande")
        db.add(c)
    if c.statut == "a_verifier":  # suite de l'anomalie : la correction la traite
        c.suivi, c.suivi_par, c.suivi_le = f"{question} corrigée : {data.motif.strip()}"[:500], u.id, datetime.now()
    else:
        c.controle_par, c.controle_le = u.id, datetime.now()
    c.statut = "corrige"
    journaliser(db, u.id, "reponse.correction", f"entree:{eid}/question:{question}", avant=avant,
                apres={"valeur": data.valeur, "precision": precision, "commentaire": commentaire, "commentaires_choix": choix},
                commentaire=data.motif)
    db.commit()
    return {"ok": True}


# --- Signalements des agents (D-10) --------------------------------------------------


def _signalement(s: Signalement, e: Entree, nom: str | None, noms: dict) -> dict:
    return {"id": s.id, "entree_id": e.id, "lancement_id": e.lancement_id, "ligne": e.ligne, "agent": nom,
            "motif": s.motif, "motif_libelle": MOTIFS_SIGNALEMENT.get(s.motif, s.motif), "commentaire": s.commentaire,
            "statut": s.statut, "cree_le": s.cree_le, "reponse": s.reponse, "action": s.action,
            "action_libelle": ACTIONS_SIGNALEMENT.get(s.action or "", s.action), "traite_par": noms.get(s.traite_par),
            "traite_le": s.traite_le, "motif_ticket": (e.donnees or {}).get("motif")}


@router.get("/signalements")
def signalements(statut: str = "ouvert", db: Session = Depends(get_db), u: Utilisateur = Depends(superviseur)):
    """Entrées signalées par les agents eux-mêmes (distinctes des alertes automatiques sur les tentatives)."""
    stmt = (select(Signalement, Entree, Utilisateur.nom).join(Entree, Entree.id == Signalement.entree_id)
            .join(Utilisateur, Utilisateur.id == Signalement.agent_id).order_by(Signalement.id.desc()).limit(300))
    if statut != "tous":
        stmt = stmt.where(Signalement.statut == statut)
    equipe = _equipe_ids(db, u)
    if equipe is not None:
        stmt = stmt.where(Signalement.agent_id.in_(equipe or {-1}))
    noms = dict(db.execute(select(Utilisateur.id, Utilisateur.nom)).all())
    return [_signalement(s, e, nom, noms) for s, e, nom in db.execute(stmt)]


@router.get("/signalements/actions")
def actions_signalement(_=Depends(superviseur)):
    return ACTIONS_SIGNALEMENT


class Traitement(BaseModel):
    action: str
    reponse: str


@router.post("/signalements/{sid}/traiter")
def traiter(sid: int, data: Traitement, db: Session = Depends(get_db), u: Utilisateur = Depends(permission("supervision.signalements"))):
    s = db.get(Signalement, sid)
    if s is None:
        raise HTTPException(404, "Signalement introuvable.")
    equipe = _equipe_ids(db, u)
    if equipe is not None and s.agent_id not in equipe:
        raise HTTPException(403, "Ce signalement vient d'un agent d'une autre équipe.")
    if s.statut != "ouvert":
        raise HTTPException(409, "Ce signalement a déjà été traité.")
    if data.action not in ACTIONS_SIGNALEMENT:
        raise HTTPException(400, "Choisissez la suite donnée au signalement.")
    if len(data.reponse.strip()) < 3:
        raise HTTPException(400, "Décrivez ce qui a été fait.")
    s.statut, s.traite_par, s.traite_le = "traite", u.id, datetime.now()
    s.action, s.reponse = data.action, data.reponse.strip()
    journaliser(db, u.id, "signalement.traitement", f"entree:{s.entree_id}", apres={"action": data.action},
                commentaire=s.reponse)
    db.commit()
    return {"ok": True}


# --- Alertes automatiques sur les tentatives (issue trop rapide, appel abandonné…) ----------


@router.get("/tentatives-signalees")
def tentatives_signalees(vues: str = "non", db: Session = Depends(get_db), u: Utilisateur = Depends(superviseur)):
    """Tentatives repérées automatiquement par SONDOO ; la supervision les marque comme vues."""
    stmt = (select(Tentative, Entree).join(Entree, Entree.id == Tentative.entree_id)
            .where(Tentative.signalee.is_(True)).order_by(Tentative.id.desc()).limit(500))
    if vues == "non":
        stmt = stmt.where(Tentative.vue_le.is_(None))
    elif vues == "oui":
        stmt = stmt.where(Tentative.vue_le.is_not(None))
    equipe = _equipe_ids(db, u)
    if equipe is not None:
        stmt = stmt.where(Tentative.agent_id.in_(equipe or {-1}))
    noms = dict(db.execute(select(Utilisateur.id, Utilisateur.nom)).all())
    return [{"id": t.id, "entree_id": e.id, "lancement_id": e.lancement_id, "ligne": e.ligne, "agent": noms.get(t.agent_id),
             "debut": t.debut, "fin": t.fin, "issue": t.issue, "issue_libelle": ISSUES_LIB.get(t.issue or "", "Sans issue"),
             "motif": t.motif_signalement, "vue_par": noms.get(t.vue_par), "vue_le": t.vue_le}
            for t, e in db.execute(stmt)]


class Vues(BaseModel):
    ids: list[int]


@router.post("/tentatives-signalees/vues")
def marquer_vues(data: Vues, db: Session = Depends(get_db), u: Utilisateur = Depends(permission("supervision.noter"))):
    equipe = _equipe_ids(db, u)
    n = 0
    for t in db.scalars(select(Tentative).where(Tentative.id.in_(data.ids or [-1]), Tentative.signalee.is_(True),
                                               Tentative.vue_le.is_(None))):
        if equipe is not None and t.agent_id not in equipe:
            raise HTTPException(403, "Une de ces tentatives a été faite par un agent d'une autre équipe.")
        t.vue_par, t.vue_le = u.id, datetime.now()
        n += 1
    db.commit()
    return {"vues": n}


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
