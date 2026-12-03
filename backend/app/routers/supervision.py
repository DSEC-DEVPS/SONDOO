"""Supervision minimale du lot 1 : vue équipe, affectation et réaffectation (10.2, C-05)."""
from datetime import date, datetime, timedelta
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from ..db import get_db
from ..engine.numeros import formater_paires
from ..engine.questionnaire import AUTRE, questions_manquantes, violations
from ..services.file_appel import reponses_dict
from ..models import (
    ISSUES_SANS_CONTACT,
    STATUTS_FINAUX,
    Campagne,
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
from ..services import distribution, perimetre, surveillance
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
    """Lancements traités par le site de l'utilisateur (ses agents) ; None : tous (vision globale).
    Un superviseur ne suit que les lancements confiés à son équipe (ou à tout son site, s'ils ne sont pas distribués)."""
    if u.role == "superviseur":
        return {l.id for l in db.scalars(select(Lancement).where(Lancement.site_executant_id == u.site_id))
                if not l.equipes or u.equipe_id in l.equipes}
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
    if u.role == "superviseur":  # ceux confiés à son équipe
        stmt = stmt.where(Lancement.id.in_(_lancements_traites(db, u) or {-1}))
    res = []
    for l in db.scalars(stmt):
        lots = distribution.etat(db, l)
        if u.role == "superviseur":
            lots = [x for x in lots if x["equipe_id"] == u.equipe_id]
        res.append({"id": l.id, "campagne": l.campagne.nom, "date_reference": l.date_reference, "priorite": l.priorite,
                    "en_pause": l.en_pause, "date_limite": l.date_limite, "traite": perimetre.execute_lancement(db, u, l),
                    "site_executant_id": l.site_executant_id, "equipes": l.equipes or [], "lots": lots})
    return res


@router.get("/lancements")
def lancements_suivis(db: Session = Depends(get_db), u: Utilisateur = Depends(superviseur)):
    """Lancements à proposer dans les filtres de contrôle : en cours, et clôturés tant que leurs entrées ne sont pas
    purgées (les contrôles, signalements et contre-appels se poursuivent après la clôture)."""
    visibles = perimetre.lancements_visibles(db, u)
    avec_entrees = select(Entree.id).where(Entree.lancement_id == Lancement.id).exists()
    stmt = (select(Lancement).where(Lancement.statut.in_(("valide", "cloture")), avec_entrees)
            .order_by(Lancement.statut.desc(), Lancement.id.desc()))
    if visibles is not None:
        stmt = stmt.where(Lancement.id.in_(visibles or {-1}))
    if u.role == "superviseur":  # ceux confiés à son équipe
        stmt = stmt.where(Lancement.id.in_(_lancements_traites(db, u) or {-1}))
    res = []
    for l in db.scalars(stmt):
        libelle = f"#{l.id} {l.campagne.nom} du {l.date_reference:%d/%m}"
        if l.statut == "cloture" and l.cloture_le:
            libelle += f" · clôturé le {l.cloture_le:%d/%m}"
        res.append({"id": l.id, "campagne": l.campagne.nom, "date_reference": l.date_reference, "statut": l.statut,
                    "cloture_le": l.cloture_le, "libelle": libelle, "traite": perimetre.execute_lancement(db, u, l)})
    return res


@router.get("/lancements/{lid}/resume")
def resume_controles(lid: int, db: Session = Depends(get_db), u: Utilisateur = Depends(superviseur)):
    """Compteurs de contrôle d'un lancement, en cours ou clôturé (encart de la page du lancement)."""
    l = db.get(Lancement, lid)
    if l is None:
        raise HTTPException(404, "Lancement introuvable.")
    perimetre.verifier_lancement(db, u, l, execution=True)
    controles = {"relecture": {k: 0 for k in STATUTS_RELECTURE}, "contre_appel": {k: 0 for k in STATUTS_CONTRE_APPEL}}
    for type_, statut, n in db.execute(select(Controle.type, Controle.statut, func.count()).join(
            Entree, Entree.id == Controle.entree_id).where(Entree.lancement_id == lid).group_by(Controle.type, Controle.statut)):
        controles.setdefault(type_, {})[statut] = n
    signalements = db.scalar(select(func.count()).select_from(Signalement).join(Entree, Entree.id == Signalement.entree_id)
                             .where(Entree.lancement_id == lid, Signalement.statut == "ouvert"))
    alertes = db.scalar(select(func.count()).select_from(Tentative).join(Entree, Entree.id == Tentative.entree_id)
                        .where(Entree.lancement_id == lid, Tentative.signalee.is_(True), Tentative.vue_le.is_(None)))
    return {"lancement_id": lid, "statut": l.statut, "controles": controles, "signalements_ouverts": signalements,
            "alertes_a_voir": alertes, "libelles": {"relecture": STATUTS_RELECTURE, "contre_appel": STATUTS_CONTRE_APPEL}}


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
# Circuit à sens unique : un contrôle terminé ne se rouvre pas à la main.
# Relecture : Non relu → Conforme | Anomalie à traiter → (correction : Corrigé) | Anomalie close.
# Contre-appel : À contre-appeler → Confirmé | Non confirmé | « rappeler » (un essai de plus ; au dernier : Client injoignable).
TRANSITIONS = {
    "relecture": {"a_controler": ("conforme", "a_verifier"), "a_verifier": ("anomalie_close",)},
    "contre_appel": {"a_controler": ("confirme", "non_confirme", "rappeler")},
}
COMMENTAIRE_OBLIGATOIRE = {"a_verifier": "Décrivez l'anomalie à traiter.", "non_confirme": "Notez ce que le client a dit.",
                           "anomalie_close": "Expliquez pourquoi l'anomalie est close sans correction."}


def essais_max(db: Session) -> int:
    return int((parametre(db, "controle") or {}).get("contre_appel_essais", 2))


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
    maxi = essais_max(db)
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
                    "essais": c.essais or 0, "essais_max": maxi, "rappel_a": c.rappel_a, "relecture_id": c.relecture_id,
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
    rappel_a: datetime | None = None  # contre-appel : heure demandée par le client


def _relecture_de(db: Session, c: Controle) -> Controle | None:
    if c.relecture_id:
        return db.get(Controle, c.relecture_id)
    return db.scalar(select(Controle).where(Controle.entree_id == c.entree_id, Controle.type == "relecture"))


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
        cible = "rappeler plus tard" if data.statut == "rappeler" else statut_controle(c.type, data.statut)
        raise HTTPException(409, f"Ce contrôle est « {statut_controle(c.type, c.statut)} » : il est terminé, il ne peut "
                                 f"plus passer à « {cible} »." if c.statut not in TRANSITIONS[c.type] else
                                 f"Ce contrôle est « {statut_controle(c.type, c.statut)} » : il ne peut pas passer à « {cible} ».")
    commentaire = (data.commentaire or "").strip() or None
    if data.statut in COMMENTAIRE_OBLIGATOIRE and not commentaire:
        raise HTTPException(400, COMMENTAIRE_OBLIGATOIRE[data.statut])
    maintenant_ = datetime.now()
    avant = c.statut
    effets = []
    if data.statut == "anomalie_close":  # l'anomalie décrite reste, la clôture s'ajoute
        c.statut, c.suivi, c.suivi_par, c.suivi_le = data.statut, commentaire, u.id, maintenant_
    elif data.statut == "rappeler":
        # Le client demande qu'on le rappelle, ou ne répond pas : un essai de plus ; au dernier, « Client injoignable »
        c.essais = (c.essais or 0) + 1
        c.rappel_a = data.rappel_a
        if commentaire:
            c.commentaire = commentaire
        if c.essais >= essais_max(db):
            c.statut, c.controle_par, c.controle_le, c.rappel_a = "injoignable", u.id, maintenant_, None
    else:
        c.statut, c.commentaire, c.controle_par, c.controle_le = data.statut, commentaire, u.id, maintenant_
        c.rappel_a = None
        if c.type == "contre_appel":
            r = _relecture_de(db, c)
            if data.statut == "confirme" and r is not None and r.statut == "a_verifier" and c.relecture_id == r.id:
                # Le client confirme : l'anomalie que ce contre-appel devait trancher est close
                r.statut, r.suivi, r.suivi_par, r.suivi_le = ("anomalie_close", "Confirmé par le client au contre-appel"
                                                              + (f" : {commentaire}" if commentaire else ""), u.id, maintenant_)
                effets.append("anomalie_close")
            elif data.statut == "non_confirme":
                # Le client ne confirme pas : la relecture passe en anomalie à traiter (corriger ou clore)
                texte = f"Non confirmé par le client au contre-appel : {commentaire}"[:500]
                if r is None:
                    r = Controle(entree_id=c.entree_id, agent_id=c.agent_id, type="relecture", raison="contre_appel")
                    db.add(r)
                elif r.statut == "a_verifier":
                    texte = f"{r.commentaire} — {texte}"[:500] if r.commentaire else texte
                else:
                    journaliser(db, u.id, "controle.relecture", f"entree:{c.entree_id}", avant={"statut": r.statut},
                                apres={"statut": "a_verifier"}, commentaire="Rouverte : client non confirmé au contre-appel")
                r.statut, r.commentaire, r.controle_par, r.controle_le = "a_verifier", texte, u.id, maintenant_
                r.suivi = r.suivi_par = r.suivi_le = None
                effets.append("anomalie_ouverte")
    journaliser(db, u.id, f"controle.{c.type}", f"entree:{c.entree_id}", avant={"statut": avant},
                apres={"statut": c.statut, "essais": c.essais if c.type == "contre_appel" else None}, commentaire=commentaire)
    db.commit()
    return {"ok": True, "statut": c.statut, "statut_libelle": statut_controle(c.type, c.statut), "essais": c.essais,
            "essais_max": essais_max(db), "effets": effets}


@router.post("/controles/{cid}/contre-appel")
def demander_contre_appel(cid: int, db: Session = Depends(get_db), u: Utilisateur = Depends(permission("supervision.controler"))):
    """Une anomalie à trancher avec le client : contre-appel rattaché à la relecture."""
    r = db.get(Controle, cid)
    if r is None or r.type != "relecture":
        raise HTTPException(404, "Relecture introuvable.")
    equipe = _equipe_ids(db, u)
    if equipe is not None and r.agent_id not in equipe:
        raise HTTPException(403, "Cette entrée a été traitée par un agent d'une autre équipe.")
    if r.statut != "a_verifier":
        raise HTTPException(409, "Un contre-appel se demande depuis une anomalie à traiter.")
    ca = db.scalar(select(Controle).where(Controle.entree_id == r.entree_id, Controle.type == "contre_appel"))
    if ca is not None and ca.statut != "a_controler":
        raise HTTPException(409, f"Ce client a déjà été contre-appelé : « {statut_controle('contre_appel', ca.statut)} »"
                                 + (f" ({ca.commentaire})" if ca.commentaire else "") + ". Tranchez l'anomalie avec ce résultat.")
    if ca is None:
        ca = Controle(entree_id=r.entree_id, agent_id=r.agent_id, type="contre_appel", raison="anomalie")
        db.add(ca)
    ca.relecture_id = r.id
    journaliser(db, u.id, "controle.contre_appel_demande", f"entree:{r.entree_id}")
    db.commit()
    return {"ok": True, "id": ca.id}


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
def signalements(statut: str = "ouvert", lancement_id: int | None = None, db: Session = Depends(get_db),
                 u: Utilisateur = Depends(superviseur)):
    """Entrées signalées par les agents eux-mêmes (distinctes des alertes automatiques sur les tentatives)."""
    stmt = (select(Signalement, Entree, Utilisateur.nom).join(Entree, Entree.id == Signalement.entree_id)
            .join(Utilisateur, Utilisateur.id == Signalement.agent_id).order_by(Signalement.id.desc()).limit(300))
    if lancement_id:
        stmt = stmt.where(Entree.lancement_id == lancement_id)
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
def tentatives_signalees(vues: str = "non", lancement_id: int | None = None, db: Session = Depends(get_db),
                         u: Utilisateur = Depends(superviseur)):
    """Tentatives repérées automatiquement par SONDOO ; la supervision les marque comme vues."""
    stmt = (select(Tentative, Entree).join(Entree, Entree.id == Tentative.entree_id)
            .where(Tentative.signalee.is_(True)).order_by(Tentative.id.desc()).limit(500))
    if lancement_id:
        stmt = stmt.where(Entree.lancement_id == lancement_id)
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
    agent = db.get(Utilisateur, data.agent_id)
    stmt = (select(Entree).where(Entree.lancement_id == data.lancement_id, Entree.statut.in_(("disponible", "non_joint")),
                                 Entree.attribuee_a.is_(None), Entree.reservee_par.is_(None),
                                 # Lot de l'équipe de l'agent, si le lancement est distribué
                                 or_(Entree.equipe_id.is_(None), Entree.equipe_id == agent.equipe_id))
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


class Repartition(BaseModel):
    lancement_id: int
    ligne: str | None = None


@router.post("/portefeuille/repartir")
def repartir_portefeuilles(data: Repartition, db: Session = Depends(get_db),
                           u: Utilisateur = Depends(permission("supervision.affecter"))):
    """Les entrées encore libres du lot de l'équipe vont, à parts égales, à ses agents actifs qui traitent ce lancement."""
    l = _verifier_traite(db, u, data.lancement_id)
    if u.role == "superviseur" and l.equipes and u.equipe_id not in l.equipes:
        raise HTTPException(403, "Ce lancement n'est pas confié à votre équipe.")
    agents = [a for a in _agents(db, u) if perimetre.agent_peut_traiter(l, a)]
    if not agents:
        raise HTTPException(409, "Aucun agent de votre équipe ne traite ce lancement.")
    res = distribution.repartir_entre_agents(db, l, agents, data.ligne)
    noms = {a.id: a.nom for a in agents}
    journaliser(db, u.id, "entree.portefeuille_repartition", f"lancement:{l.id}",
                apres={"ligne": data.ligne, "par_agent": {noms[k]: v for k, v in res.items()}})
    db.commit()
    return {"entrees": sum(res.values()), "agents": len(res), "par_agent": [{"agent": noms[k], "entrees": v} for k, v in res.items()]}


@router.get("/lancements/choix")
def choisir_lancement(du: date | None = None, au: date | None = None, campagne_id: int | None = None,
                      statut: str | None = None, recherche: str | None = None, page: int = 1, taille: int = 10,
                      db: Session = Depends(get_db), u: Utilisateur = Depends(superviseur)):
    """Sélecteur de lancement : date de référence, campagne, en cours ou clôturé, page par page (périmètre de suivi)."""
    taille = max(1, min(taille, 50))
    visibles = perimetre.lancements_visibles(db, u)
    traites = _lancements_traites(db, u) if u.role == "superviseur" else None
    avec_entrees = select(Entree.id).where(Entree.lancement_id == Lancement.id).exists()
    stmt = select(Lancement).where(Lancement.statut.in_((statut,) if statut in ("valide", "cloture") else ("valide", "cloture")),
                                   avec_entrees)
    for ids in (visibles, traites):
        if ids is not None:
            stmt = stmt.where(Lancement.id.in_(ids or {-1}))
    if du:
        stmt = stmt.where(Lancement.date_reference >= du)
    if au:
        stmt = stmt.where(Lancement.date_reference <= au)
    if campagne_id:
        stmt = stmt.where(Lancement.campagne_id == campagne_id)
    if recherche and recherche.strip():
        r = recherche.strip().lstrip("#")
        noms = select(Campagne.id).where(Campagne.nom.ilike(f"%{r}%"))
        stmt = stmt.where(or_(Lancement.campagne_id.in_(noms), Lancement.id == int(r)) if r.isdigit()
                          else Lancement.campagne_id.in_(noms))
    total = db.scalar(select(func.count()).select_from(stmt.subquery()))
    pages = max(1, -(-total // taille))
    page = max(1, min(page, pages))
    lignes = db.scalars(stmt.order_by(Lancement.statut.desc(), Lancement.date_reference.desc(), Lancement.id.desc())
                        .offset((page - 1) * taille).limit(taille))
    return {"total": total, "page": page, "pages": pages, "taille": taille, "lignes": [
        {"id": l.id, "campagne": l.campagne.nom, "campagne_id": l.campagne_id, "date_reference": l.date_reference,
         "statut": l.statut, "cloture_le": l.cloture_le,
         "libelle": f"#{l.id} {l.campagne.nom} du {l.date_reference:%d/%m/%Y}" + (" · clôturé" if l.statut == "cloture" else ""),
         "equipes": distribution.etat(db, l)} for l in lignes]}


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
