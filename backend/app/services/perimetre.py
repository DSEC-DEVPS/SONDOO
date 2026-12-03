"""Périmètre par site : qui voit et gère quelles campagnes, et qui traite quels lancements.

- Un site gère ses campagnes (site gestionnaire) : paramétrage, questionnaires, calcul et validation des lancements.
- Un lancement est traité par un site (site exécutant), par toutes ses équipes ou par celles retenues.
- Un site à vision globale (et l'administrateur) voit et gère tout. Un site gestionnaire suit en temps réel ses
  lancements, y compris les agents d'un autre site qui les traitent ; le site exécutant gère ses propres agents.
- Les droits d'action viennent de la matrice ; ce module ne décide que du périmètre.
"""
from datetime import datetime

from fastapi import HTTPException
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from ..models import STATUTS_FINAUX, Campagne, Entree, Equipe, Lancement, Site, Utilisateur
from .audit import journaliser


def site_de(db: Session, u: Utilisateur) -> Site | None:
    return db.get(Site, u.site_id) if u.site_id else None


def vision_globale(db: Session, u: Utilisateur) -> bool:
    if u.role == "admin":
        return True
    s = site_de(db, u)
    return bool(s and s.vision_globale)


def site_par_defaut(db: Session) -> Site | None:
    return db.scalar(select(Site).where(Site.executant_defaut.is_(True), Site.actif.is_(True)).limit(1))


def site_executant_propose(db: Session, c: Campagne) -> int | None:
    """L'exception de la campagne si elle en a une (et que ce site est actif), sinon le site exécutant par défaut."""
    if c.site_executant_id:
        s = db.get(Site, c.site_executant_id)
        if s and s.actif:
            return s.id
    s = site_par_defaut(db)
    return s.id if s else None


# --- Campagnes ----------------------------------------------------------------------------


def campagnes_gerees(db: Session, u: Utilisateur) -> set[int] | None:
    """None : toutes (vision globale)."""
    if vision_globale(db, u):
        return None
    return set(db.scalars(select(Campagne.id).where(Campagne.site_id == u.site_id)))


def campagnes_visibles(db: Session, u: Utilisateur) -> set[int] | None:
    """Campagnes gérées par le site, et celles dont il traite au moins un lancement (en lecture)."""
    gerees = campagnes_gerees(db, u)
    if gerees is None:
        return None
    executees = set(db.scalars(select(Lancement.campagne_id).where(Lancement.site_executant_id == u.site_id).distinct()))
    return gerees | executees


def verifier_campagne(db: Session, u: Utilisateur, c: Campagne, gestion: bool = False) -> None:
    ids = campagnes_gerees(db, u) if gestion else campagnes_visibles(db, u)
    if ids is not None and c.id not in ids:
        raise HTTPException(403, "Cette campagne est gérée par un autre site." if gestion and c.id in (
            campagnes_visibles(db, u) or set()) else "Cette campagne n'est pas dans le périmètre de votre site.")


# --- Lancements ---------------------------------------------------------------------------


def lancements_visibles(db: Session, u: Utilisateur) -> set[int] | None:
    """Lancements des campagnes du site et lancements qu'il traite. None : tous."""
    if vision_globale(db, u):
        return None
    return set(db.scalars(select(Lancement.id).join(Campagne, Campagne.id == Lancement.campagne_id).where(
        or_(Campagne.site_id == u.site_id, Lancement.site_executant_id == u.site_id))))


def gere_lancement(db: Session, u: Utilisateur, l: Lancement) -> bool:
    return vision_globale(db, u) or db.get(Campagne, l.campagne_id).site_id == u.site_id


def execute_lancement(db: Session, u: Utilisateur, l: Lancement) -> bool:
    return vision_globale(db, u) or l.site_executant_id == u.site_id


def verifier_lancement(db: Session, u: Utilisateur, l: Lancement, gestion: bool = False, execution: bool = False) -> None:
    """gestion : site gestionnaire (ou vision globale) ; execution : site gestionnaire ou site exécutant."""
    if gestion and not gere_lancement(db, u, l):
        raise HTTPException(403, "Ce lancement appartient à une campagne d'un autre site.")
    if execution and not (gere_lancement(db, u, l) or execute_lancement(db, u, l)):
        raise HTTPException(403, "Ce lancement n'est ni géré ni traité par votre site.")
    ids = lancements_visibles(db, u)
    if ids is not None and l.id not in ids:
        raise HTTPException(403, "Ce lancement n'est pas dans le périmètre de votre site.")


def lancements_servis(db: Session, agent: Utilisateur, lancements: list[Lancement]) -> list[Lancement]:
    """File d'appel : un agent ne reçoit que les lancements de son site, et de son équipe si des équipes sont retenues."""
    res = []
    for l in lancements:
        if l.site_executant_id is not None and l.site_executant_id != agent.site_id:
            continue
        if l.equipes and agent.equipe_id not in l.equipes:
            continue
        res.append(l)
    return res


def agent_peut_traiter(l: Lancement, agent: Utilisateur) -> bool:
    return bool(lancements_servis(None, agent, [l]))


# --- Agents ---------------------------------------------------------------------------------


def agents_du_site(db: Session, u: Utilisateur) -> set[int] | None:
    """Agents que l'utilisateur encadre : son équipe (superviseur), son site, ou tous (vision globale)."""
    stmt = select(Utilisateur.id).where(Utilisateur.role == "agent")
    if u.role == "superviseur":
        return set(db.scalars(stmt.where(Utilisateur.equipe_id == u.equipe_id)))
    if vision_globale(db, u):
        return None
    return set(db.scalars(stmt.where(Utilisateur.site_id == u.site_id)))


# --- Assignation d'un lancement ------------------------------------------------------------


def options_assignation(db: Session, u: Utilisateur, l: Lancement) -> dict:
    """Ce que l'utilisateur peut choisir : site et équipes (gestionnaire ou vision globale), équipes seules (exécutant)."""
    globale = vision_globale(db, u)
    gere = gere_lancement(db, u, l)
    sites = [s for s in db.scalars(select(Site).where(Site.actif.is_(True)).order_by(Site.nom))]
    equipes = {s.id: [{"id": e.id, "nom": e.nom} for e in db.scalars(select(Equipe).where(Equipe.site_id == s.id)
                                                                         .order_by(Equipe.nom))] for s in sites}
    return {
        "peut_changer_site": gere, "peut_choisir_equipes_partout": globale,
        "site_utilisateur": u.site_id,
        "sites": [{"id": s.id, "nom": s.nom, "vision_globale": s.vision_globale, "equipes": equipes[s.id],
                   # Équipes choisissables : partout pour la vision globale, sinon celles de son propre site
                   "equipes_choisissables": globale or s.id == u.site_id} for s in sites],
    }


def assigner(db: Session, u: Utilisateur, l: Lancement, site_id: int | None, equipes: list[int] | None = None) -> dict:
    """Confie un lancement à un site. Le choix des équipes (lots d'entrées) relève de la distribution du site
    exécutant (droit « Distribuer les lancements ») : des équipes données ici sont réparties à parts égales.

    Changer de site retire la distribution ; les entrées réservées, les portefeuilles et les rappels promis par des
    agents qui ne traitent plus le lancement retournent dans la file commune (le rappel garde son heure, pas son agent).
    """
    from . import distribution
    from ..security import a as a_droit

    if l.statut in ("cloture", "annule"):
        raise HTTPException(409, "Ce lancement est terminé.")
    gere = gere_lancement(db, u, l)
    if not gere and not execute_lancement(db, u, l):
        raise HTTPException(403, "Ce lancement n'est ni géré ni traité par votre site.")
    site_id = site_id or l.site_executant_id
    if site_id != l.site_executant_id and not gere:
        raise HTTPException(403, "Seul le site qui gère la campagne choisit le site qui traite le lancement.")
    site = db.get(Site, site_id) if site_id else None
    if site is None or not site.actif:
        raise HTTPException(400, "Choisissez un site actif.")
    equipes = sorted(set(equipes or []))
    change_site = site_id != l.site_executant_id
    if equipes and equipes != sorted(l.equipes or []):
        if not a_droit(db, u, "lancements.distribuer") or (not vision_globale(db, u) and site_id != u.site_id):
            raise HTTPException(403, "Les équipes d'un site sont choisies par son distributeur (droit « Distribuer les lancements »).")
    avant = {"site_id": l.site_executant_id, "equipes": l.equipes or []}
    l.site_executant_id = site_id
    if change_site:
        # Nouveau site : ses équipes à lui ; l'ancienne distribution ne vaut plus
        l.equipes = []
        for e in db.scalars(select(Entree).where(Entree.lancement_id == l.id, Entree.equipe_id.is_not(None))):
            e.equipe_id = None
    db.flush()
    liberees = liberer_entrees(db, [l])
    journaliser(db, u.id, "lancement.assignation", f"lancement:{l.id}", avant=avant,
                apres={"site_id": site_id, "entrees_liberees": liberees})
    db.commit()
    avertissements = []
    if equipes and equipes != sorted(l.equipes or []):
        if l.statut == "valide":
            r = distribution.distribuer(db, u, l, [{"equipe_id": e} for e in equipes])
            liberees += r["entrees_liberees"]
            avertissements += r["avertissements"]
        else:  # pas encore validé : les lots seront faits à la distribution
            valides = set(db.scalars(select(Equipe.id).where(Equipe.site_id == site_id)))
            if not set(equipes) <= valides:
                raise HTTPException(400, "Une équipe choisie n'appartient pas à ce site.")
            l.equipes = equipes
            db.commit()
    agents = list(db.scalars(select(Utilisateur).where(Utilisateur.role == "agent", Utilisateur.actif.is_(True),
                                                       Utilisateur.site_id == site_id)))
    if l.equipes:
        agents = [x for x in agents if x.equipe_id in l.equipes]
    if not agents:
        avertissements.append("Aucun agent actif dans le site ou les équipes choisis : la file de ce lancement ne sera pas servie.")
    elif not any(not x.campagnes_autorisees or l.campagne_id in x.campagnes_autorisees for x in agents):
        avertissements.append("Aucun agent de ces équipes n'a cette campagne dans ses compétences : ajoutez-la à leur fiche.")
    return {"entrees_liberees": liberees, "avertissements": avertissements}


def liberer_entrees(db: Session, lancements: list[Lancement], agent: Utilisateur | None = None) -> int:
    """Rend à la file commune ce que tiennent des agents qui ne traitent plus ces lancements (ou cet agent)."""
    n = 0
    for l in lancements:
        stmt = select(Entree).where(Entree.lancement_id == l.id, Entree.statut.not_in(STATUTS_FINAUX),
                                    or_(Entree.reservee_par.is_not(None), Entree.attribuee_a.is_not(None),
                                        Entree.rappel_agent_id.is_not(None)))
        for e in db.scalars(stmt):
            change = False
            for champ in ("reservee_par", "attribuee_a", "rappel_agent_id"):
                aid = getattr(e, champ)
                if aid is None:
                    continue
                a = db.get(Utilisateur, aid)
                garde = (a is not None and (agent is None or a.id != agent.id) and agent_peut_traiter(l, a)
                         and (e.equipe_id is None or a.equipe_id == e.equipe_id))
                if not garde:
                    setattr(e, champ, None)
                    if champ == "reservee_par":
                        e.reservee_jusqua = None
                        if e.statut == "en_cours":
                            # Comme une réservation expirée (C-02) : la tentative ouverte est close sans issue
                            from .file_appel import tentative_ouverte
                            t = tentative_ouverte(db, e)
                            if t:
                                t.fin, t.issue = datetime.now(), None
                                t.signalee, t.motif_signalement = True, "entrée réassignée à une autre équipe"
                            e.statut = e.statut_precedent or "disponible"
                    change = True
            n += change
    return n


def liberer_agent(db: Session, agent: Utilisateur) -> int:
    """Un agent change d'équipe ou de site : ses entrées des lancements qu'il ne traite plus sont libérées."""
    ids = set(db.scalars(select(Entree.lancement_id).where(
        Entree.statut.not_in(STATUTS_FINAUX),
        or_(Entree.reservee_par == agent.id, Entree.attribuee_a == agent.id, Entree.rappel_agent_id == agent.id)).distinct()))
    # Tous ses lancements : même s'il traite encore le lancement, une entrée du lot d'une autre équipe est rendue
    lancements = [l for l in (db.get(Lancement, i) for i in ids) if l]
    return liberer_entrees(db, lancements)


def maintenant() -> datetime:
    return datetime.now()
