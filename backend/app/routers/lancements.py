from datetime import date, datetime, timedelta

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..db import get_db
from ..engine.numeros import formater_paires
from ..libelles import ACTIONS_SIGNALEMENT, MOTIFS_SIGNALEMENT, RAISONS_CONTROLE, statut_controle
from ..models import (
    Site,
    ISSUES_SANS_CONTACT,
    STATUTS_FINAUX,
    Campagne,
    Controle,
    Entree,
    Equipe,
    Lancement,
    QuestionnaireVersion,
    Quota,
    JustificationCoherence,
    Reponse,
    Signalement,
    Tentative,
    Utilisateur,
)
from ..security import a as a_droit, permission
from ..services import constitution as cons
from ..services import modeles as mod
from ..services import distribution, perimetre
from ..services import surveillance
from ..services.audit import journaliser, parametre

router = APIRouter(prefix="/api/lancements", tags=["lancements"])
pilotage = permission("lancements.calculer")
lecture = permission("lancements.consulter")


def masquer(db: Session, numero: str, u: Utilisateur) -> str:
    """ENF-08 : numéro en clair pour les profils qui en ont besoin, masqué pour les autres."""
    if a_droit(db, u, "reporting.voir_numeros"):
        return formater_paires(numero)
    return f"{numero[:2]} •• •• {numero[-2:]}"


def _l(db: Session, l: Lancement) -> dict:
    stats = dict(db.execute(select(Entree.statut, func.count()).where(Entree.lancement_id == l.id)
                            .group_by(Entree.statut)).all())
    return {"id": l.id, "campagne_id": l.campagne_id, "campagne": l.campagne.nom, "type": l.campagne.type,
            "date_reference": l.date_reference, "statut": l.statut, "graine": l.graine, "priorite": l.priorite,
            "en_pause": l.en_pause, "date_limite": l.date_limite, "cree_le": l.cree_le, "valide_le": l.valide_le,
            "entonnoir": l.entonnoir, "alertes": l.alertes, "blocages": l.blocages, "statuts": stats,
            "entrees": sum(stats.values()), "sondees": stats.get("sondee", 0),
            "site_executant_id": l.site_executant_id, "site_executant": _nom_site(db, l.site_executant_id),
            "site_gestionnaire": _nom_site(db, l.campagne.site_id), "equipes": l.equipes or []}


def _nom_site(db: Session, sid: int | None) -> str | None:
    s = db.get(Site, sid) if sid else None
    return s.nom if s else None


def _lancement(db: Session, lid: int, u: Utilisateur | None = None, gestion: bool = False,
               execution: bool = False) -> Lancement:
    """Lancement du périmètre : visible, géré (site de la campagne) ou traité (site exécutant) par l'utilisateur."""
    l = db.get(Lancement, lid)
    if l is None:
        raise HTTPException(404, "Lancement introuvable.")
    if u is not None:
        perimetre.verifier_lancement(db, u, l, gestion=gestion, execution=execution)
    return l


@router.get("")
def lister(campagne_id: int | None = None, statut: str | None = None, db: Session = Depends(get_db),
           u: Utilisateur = Depends(lecture)):
    stmt = select(Lancement).order_by(Lancement.id.desc()).limit(100)
    visibles = perimetre.lancements_visibles(db, u)
    if visibles is not None:
        stmt = stmt.where(Lancement.id.in_(visibles or {-1}))
    if campagne_id:
        stmt = stmt.where(Lancement.campagne_id == campagne_id)
    if statut:
        stmt = stmt.where(Lancement.statut.in_(statut.split(",")))
    return [_l(db, l) for l in db.scalars(stmt)]


def _visibles_stmt(db: Session, u: Utilisateur):
    stmt = select(Lancement)
    visibles = perimetre.lancements_visibles(db, u)
    if visibles is not None:
        stmt = stmt.where(Lancement.id.in_(visibles or {-1}))
    return stmt


@router.get("/filtres")
def filtres_liste(db: Session = Depends(get_db), u: Utilisateur = Depends(lecture)):
    """Choix des filtres de la liste, tirés des seuls lancements visibles : un site sans vision globale ne découvre
    ni les sites ni les statuts des lancements qu'il ne voit pas."""
    ids = select(_visibles_stmt(db, u).subquery().c.id)
    statuts = sorted(db.scalars(select(Lancement.statut).where(Lancement.id.in_(ids)).distinct()))
    sites = set(db.scalars(select(Lancement.site_executant_id).where(Lancement.id.in_(ids)).distinct()))
    sites |= set(db.scalars(select(Campagne.site_id).join(Lancement, Lancement.campagne_id == Campagne.id)
                            .where(Lancement.id.in_(ids)).distinct()))
    sites.discard(None)
    return {"statuts": statuts, "vision_globale": perimetre.vision_globale(db, u),
            "sites": sorted(({"id": s.id, "nom": s.nom} for s in db.scalars(select(Site).where(Site.id.in_(sites or {-1})))),
                            key=lambda x: x["nom"])}


@router.get("/page")
def page_lancements(du: date | None = None, au: date | None = None, statut: str | None = None, site_id: int | None = None,
                    page: int = 1, taille: int = 10, db: Session = Depends(get_db), u: Utilisateur = Depends(lecture)):
    """Liste paginée : date de référence du … au …, statut, site (gestionnaire ou exécutant), dans le périmètre."""
    taille = max(1, min(taille, 100))
    stmt = _visibles_stmt(db, u)
    if du:
        stmt = stmt.where(Lancement.date_reference >= du)
    if au:
        stmt = stmt.where(Lancement.date_reference <= au)
    if statut:
        stmt = stmt.where(Lancement.statut.in_(statut.split(",")))
    if site_id:
        geres = select(Campagne.id).where(Campagne.site_id == site_id)
        stmt = stmt.where((Lancement.site_executant_id == site_id) | Lancement.campagne_id.in_(geres))
    total = db.scalar(select(func.count()).select_from(stmt.subquery()))
    pages = max(1, -(-total // taille))
    page = max(1, min(page, pages))
    lignes = db.scalars(stmt.order_by(Lancement.id.desc()).offset((page - 1) * taille).limit(taille))
    return {"total": total, "page": page, "pages": pages, "taille": taille, "lignes": [_l(db, l) for l in lignes]}


# --- Distribution entre les équipes du site exécutant ----------------------------------------

distributeurs = permission("lancements.distribuer")


def _equipes_site(db: Session, site_id: int | None) -> list[dict]:
    res = []
    for e in db.scalars(select(Equipe).where(Equipe.site_id == site_id).order_by(Equipe.nom)):
        sup = db.get(Utilisateur, e.superviseur_id) if e.superviseur_id else None
        n = db.scalar(select(func.count()).select_from(Utilisateur).where(
            Utilisateur.equipe_id == e.id, Utilisateur.role == "agent", Utilisateur.actif.is_(True)))
        res.append({"id": e.id, "nom": e.nom, "superviseur": sup.nom if sup else None, "agents": n})
    return res


def _ligne_distribution(db: Session, l: Lancement) -> dict:
    reste = db.scalar(select(func.count()).select_from(Entree).where(Entree.lancement_id == l.id,
                                                                    Entree.statut.not_in(STATUTS_FINAUX)))
    site = db.get(Site, l.site_executant_id) if l.site_executant_id else None
    return {"id": l.id, "campagne": l.campagne.nom, "campagne_id": l.campagne_id, "date_reference": l.date_reference,
            "date_limite": l.date_limite, "statut": l.statut, "site_executant_id": l.site_executant_id,
            "site_executant": site.nom if site else None, "restantes": reste, "distribue": bool(l.equipes),
            "lots": distribution.etat(db, l)}


@router.get("/distribution")
def liste_distribution(du: date | None = None, au: date | None = None, campagne_id: int | None = None,
                       site_id: int | None = None, etat: str = "tous", page: int = 1, taille: int = 10,
                       db: Session = Depends(get_db), u: Utilisateur = Depends(distributeurs)):
    """Lancements validés que le site du distributeur traite (tous les sites pour la vision globale), à distribuer."""
    taille = max(1, min(taille, 100))
    stmt = select(Lancement).where(Lancement.statut == "valide")
    if not perimetre.vision_globale(db, u):
        stmt = stmt.where(Lancement.site_executant_id == u.site_id)
    elif site_id:
        stmt = stmt.where(Lancement.site_executant_id == site_id)
    if du:
        stmt = stmt.where(Lancement.date_reference >= du)
    if au:
        stmt = stmt.where(Lancement.date_reference <= au)
    if campagne_id:
        stmt = stmt.where(Lancement.campagne_id == campagne_id)
    lignes = list(db.scalars(stmt.order_by(Lancement.date_reference.desc(), Lancement.id.desc())))
    a_distribuer = sum(1 for l in lignes if not l.equipes)
    if etat == "a_distribuer":
        lignes = [l for l in lignes if not l.equipes]
    elif etat == "distribues":
        lignes = [l for l in lignes if l.equipes]
    total = len(lignes)
    pages = max(1, -(-total // taille))
    page = max(1, min(page, pages))
    return {"total": total, "page": page, "pages": pages, "taille": taille, "a_distribuer": a_distribuer,
            "lignes": [_ligne_distribution(db, l) for l in lignes[(page - 1) * taille: page * taille]]}


@router.get("/distribution/options")
def options_distribution(db: Session = Depends(get_db), u: Utilisateur = Depends(distributeurs)):
    """Campagnes et sites proposés dans les filtres, et les équipes du site du distributeur."""
    globale = perimetre.vision_globale(db, u)
    lancs = select(Lancement).where(Lancement.statut == "valide")
    if not globale:
        lancs = lancs.where(Lancement.site_executant_id == u.site_id)
    ls = list(db.scalars(lancs))
    camp = {l.campagne_id: l.campagne.nom for l in ls}
    sites = {l.site_executant_id for l in ls if l.site_executant_id}
    return {"vision_globale": globale,
            "campagnes": [{"id": k, "nom": v} for k, v in sorted(camp.items(), key=lambda x: x[1])],
            "sites": [{"id": s.id, "nom": s.nom} for s in db.scalars(select(Site).where(Site.id.in_(sites or {-1})).order_by(Site.nom))]}


class LotIn(BaseModel):
    equipe_id: int
    nombre: int | None = None


class DistributionIn(BaseModel):
    lots: list[LotIn] = []


class DistributionLot(BaseModel):
    lancements: list[int]
    equipe_id: int


@router.post("/distribution/en-lot")
def distribuer_en_lot(data: DistributionLot, db: Session = Depends(get_db), u: Utilisateur = Depends(distributeurs)):
    """Plusieurs lancements confiés en entier à une même équipe."""
    if not data.lancements:
        raise HTTPException(400, "Cochez au moins un lancement.")
    faits = []
    for lid in data.lancements:
        l = db.get(Lancement, lid) or _404_lancement()
        r = distribution.distribuer(db, u, l, [{"equipe_id": data.equipe_id}])
        faits.append({"lancement_id": lid, **r})
    return {"lancements": len(faits), "entrees": sum(sum(f["lots"].values()) for f in faits),
            "avertissements": sorted({a for f in faits for a in f["avertissements"]})}


def _404_lancement():
    raise HTTPException(404, "Lancement introuvable.")


class LancementIn(BaseModel):
    campagne_id: int
    date_reference: date | None = None
    forcer: bool = False
    capacite: int | None = None  # modèles avec capacité : capacité de ce jour seulement (5.6)
    volume: int | None = None  # modèles à volume choisi : volume du lancement


@router.post("")
def creer(data: LancementIn, db: Session = Depends(get_db), u: Utilisateur = Depends(pilotage)):
    c = db.get(Campagne, data.campagne_id)
    if c is None:
        raise HTTPException(404, "Campagne introuvable.")
    perimetre.verifier_campagne(db, u, c, gestion=True)
    definition = mod.definition_ou_none(db, c)
    if definition is None:
        raise HTTPException(409, f"La campagne {c.nom} n'a pas de modèle publié.")
    jour = data.date_reference or mod.date_par_defaut(definition)
    if data.capacite is not None and data.capacite <= 0 or data.volume is not None and data.volume <= 0:
        raise HTTPException(400, "La capacité et le volume doivent être positifs.")
    try:
        l = cons.calculer(db, c, jour, u.id, forcer=data.forcer, capacite=data.capacite, volume=data.volume)
    except cons.ErreurLancement as e:
        db.rollback()
        raise HTTPException(409, str(e))
    return _l(db, l)


@router.get("/{lid}")
def detail(lid: int, db: Session = Depends(get_db), u: Utilisateur = Depends(lecture)):
    l = _lancement(db, lid, u)
    return {**_l(db, l), "grille": cons.grille(db, l), "erreurs_grille": cons.erreurs_grille(db, l) if l.statut == "calcule" else [],
            "capacite": cons.capacite(db, l), "instantane": l.instantane,
            "capacites": mod.capacites(cons.definition_lancement(db, l)),
            "gere": perimetre.gere_lancement(db, u, l), "execute": perimetre.execute_lancement(db, u, l)}


class Ajustement(BaseModel):
    quota_final: int
    commentaire: str | None = None


@router.put("/{lid}/quotas/{qid}")
def ajuster(lid: int, qid: int, data: Ajustement, db: Session = Depends(get_db), u: Utilisateur = Depends(pilotage)):
    l = _lancement(db, lid, u, gestion=True)
    try:
        erreurs = cons.ajuster(db, l, qid, data.quota_final, u.id, data.commentaire)
    except cons.ErreurLancement as e:
        raise HTTPException(409, str(e))
    return {"grille": cons.grille(db, l), "erreurs_grille": erreurs}


@router.post("/{lid}/valider")
def valider(lid: int, db: Session = Depends(get_db), u: Utilisateur = Depends(permission("lancements.valider"))):
    l = _lancement(db, lid, u, gestion=True)
    try:
        r = cons.valider(db, l, u.id)
    except cons.ErreurLancement as e:
        db.rollback()
        raise HTTPException(409, str(e))
    return {**r, "lancement": _l(db, l)}


@router.post("/{lid}/rejouer")
def rejouer(lid: int, db: Session = Depends(get_db), u: Utilisateur = Depends(permission("lancements.rejouer"))):
    try:
        return cons.rejouer(db, _lancement(db, lid, u, gestion=True))
    except cons.ErreurLancement as e:
        raise HTTPException(409, str(e))


class Motif(BaseModel):
    motif: str | None = None


@router.post("/{lid}/annuler")
def annuler(lid: int, data: Motif, db: Session = Depends(get_db), u: Utilisateur = Depends(permission("lancements.annuler"))):
    l = _lancement(db, lid, u, gestion=True)
    try:
        return cons.annuler(db, l, u.id, data.motif)
    except cons.ErreurLancement as e:
        raise HTTPException(409, str(e))


class Pilotage(BaseModel):
    en_pause: bool | None = None
    priorite: int | None = None


@router.patch("/{lid}")
def piloter(lid: int, data: Pilotage, db: Session = Depends(get_db),
            u: Utilisateur = Depends(permission("lancements.piloter"))):
    """C-05 : mettre en pause, changer la priorité d'un lancement (site gestionnaire ou site qui le traite)."""
    l = _lancement(db, lid, u, execution=True)
    avant = {"en_pause": l.en_pause, "priorite": l.priorite}
    if data.en_pause is not None:
        l.en_pause = data.en_pause
    if data.priorite is not None:
        l.priorite = data.priorite
    journaliser(db, u.id, "lancement.pilotage", f"lancement:{l.id}", avant=avant,
                apres={"en_pause": l.en_pause, "priorite": l.priorite})
    db.commit()
    return _l(db, l)


@router.get("/{lid}/avancement")
def avancement(lid: int, db: Session = Depends(get_db), u: Utilisateur = Depends(lecture)):
    """Vue lancement (10.1) : avancement par ligne de quota, joignabilité, projection."""
    l = _lancement(db, lid, u)
    lignes = []
    par_ligne = db.execute(select(Entree.quota_id, Entree.statut, func.count()).where(Entree.lancement_id == lid)
                           .group_by(Entree.quota_id, Entree.statut)).all()
    compte: dict[int, dict[str, int]] = {}
    for qid, statut, n in par_ligne:
        compte.setdefault(qid, {})[statut] = n
    now = datetime.now()
    ecoule = (now - l.valide_le).total_seconds() if l.valide_le else 0
    restant = max((l.date_limite - now).total_seconds(), 0) if l.date_limite else 0
    for qt in db.scalars(select(Quota).where(Quota.lancement_id == lid).order_by(Quota.ordre)):
        c = compte.get(qt.id, {})
        rythme = qt.sondes / ecoule if ecoule > 0 else 0
        projection = qt.sondes + rythme * restant
        lignes.append({"ligne": qt.ligne, "quota": qt.quota_final, "sondes": qt.sondes,
                       "en_cours": c.get("en_cours", 0),
                       "dans_la_file": sum(c.get(s, 0) for s in ("disponible", "a_rappeler", "non_joint")),
                       "projection": round(min(projection, qt.quota_final)) if qt.quota_final else 0,
                       "en_retard": bool(qt.quota_final and ecoule > 3600 and projection < 0.9 * qt.quota_final)})
    issues = dict(db.execute(select(Tentative.issue, func.count()).join(Entree, Entree.id == Tentative.entree_id)
                             .where(Entree.lancement_id == lid, Tentative.issue.is_not(None))
                             .group_by(Tentative.issue)).all())
    finales = dict(db.execute(select(Entree.statut, func.count()).where(Entree.lancement_id == lid,
                                                                          Entree.statut.in_(STATUTS_FINAUX))
                              .group_by(Entree.statut)).all())
    n_final = sum(v for k, v in finales.items() if k != "annulee")
    contact = sum(finales.get(s, 0) for s in ("sondee", "refus", "hors_cible"))
    moyenne = surveillance.taux(db, campagne_id=l.campagne_id, depuis=now - timedelta(days=30))
    return {"lancement": _l(db, l), "lignes": lignes, "issues": issues,
            "joignabilite_30j": moyenne["joignabilite"], "taux_refus_30j": moyenne["taux_refus"],
            "joignabilite": contact / n_final if n_final else None,
            "taux_refus": finales.get("refus", 0) / contact if contact else None,
            "tentatives_sans_contact": sum(issues.get(i, 0) for i in ISSUES_SANS_CONTACT)}


@router.get("/{lid}/entrees")
def entrees(lid: int, statut: str | None = None, db: Session = Depends(get_db), u: Utilisateur = Depends(lecture)):
    _lancement(db, lid, u)
    stmt = select(Entree, Utilisateur.nom).outerjoin(Utilisateur, Utilisateur.id == Entree.reservee_par) \
        .where(Entree.lancement_id == lid).order_by(Entree.id).limit(1000)
    if statut:
        stmt = stmt.where(Entree.statut.in_(statut.split(",")))
    return [{"id": e.id, "ligne": e.ligne, "numero": masquer(db, e.numero, u), "statut": e.statut,
             "nb_tentatives": e.nb_tentatives, "prochaine_tentative_a": e.prochaine_tentative_a,
             "rappel_a": e.rappel_a, "reservee_par": nom, "attribuee_a": e.attribuee_a, "donnees": e.donnees}
            for e, nom in db.execute(stmt)]


@router.get("/{lid}/entrees/page")
def entrees_page(lid: int, statut: str | None = None, page: int = 1, taille: int = 10, db: Session = Depends(get_db),
                 u: Utilisateur = Depends(lecture)):
    """Entrées d'un statut, page par page (sans plafond)."""
    _lancement(db, lid, u)
    taille = max(1, min(taille, 100))
    base = select(Entree).where(Entree.lancement_id == lid)
    if statut:
        base = base.where(Entree.statut.in_(statut.split(",")))
    total = db.scalar(select(func.count()).select_from(base.subquery()))
    pages = max(1, -(-total // taille))
    page = max(1, min(page, pages))
    stmt = select(Entree, Utilisateur.nom).outerjoin(Utilisateur, Utilisateur.id == Entree.reservee_par) \
        .where(Entree.lancement_id == lid).order_by(Entree.id).offset((page - 1) * taille).limit(taille)
    if statut:
        stmt = stmt.where(Entree.statut.in_(statut.split(",")))
    return {"total": total, "page": page, "pages": pages, "taille": taille, "lignes": [
        {"id": e.id, "ligne": e.ligne, "numero": masquer(db, e.numero, u), "statut": e.statut,
         "nb_tentatives": e.nb_tentatives, "prochaine_tentative_a": e.prochaine_tentative_a,
         "rappel_a": e.rappel_a, "reservee_par": nom, "attribuee_a": e.attribuee_a, "donnees": e.donnees}
        for e, nom in db.execute(stmt)]}


@router.get("/entrees/{eid}")
def fiche_entree(eid: int, db: Session = Depends(get_db), u: Utilisateur = Depends(lecture)):
    e = db.get(Entree, eid)
    if e is None:
        raise HTTPException(404, "Entrée introuvable.")
    _lancement(db, e.lancement_id, u)
    if a_droit(db, u, "reporting.voir_numeros"):
        journaliser(db, u.id, "numero.consultation", f"entree:{e.id}")
        db.commit()
    tentatives = db.execute(select(Tentative, Utilisateur.nom).join(Utilisateur, Utilisateur.id == Tentative.agent_id)
                            .where(Tentative.entree_id == eid).order_by(Tentative.id)).all()
    version = db.get(QuestionnaireVersion, e.questionnaire_version_id) if e.questionnaire_version_id else None
    noms = dict(db.execute(select(Utilisateur.id, Utilisateur.nom)).all())
    controles = [{"id": c.id, "type": c.type, "statut": c.statut, "statut_libelle": statut_controle(c.type, c.statut),
                  "raison": c.raison, "raison_libelle": RAISONS_CONTROLE.get(c.raison, c.raison), "commentaire": c.commentaire,
                  "controle_par": noms.get(c.controle_par), "controle_le": c.controle_le, "suivi": c.suivi,
                  "essais": c.essais or 0, "rappel_a": c.rappel_a, "relecture_id": c.relecture_id,
                  "suivi_par": noms.get(c.suivi_par), "suivi_le": c.suivi_le}
                 for c in db.scalars(select(Controle).where(Controle.entree_id == eid).order_by(Controle.type.desc()))]
    signalements = [{"id": s.id, "agent": noms.get(s.agent_id), "motif": s.motif,
                     "motif_libelle": MOTIFS_SIGNALEMENT.get(s.motif, s.motif), "commentaire": s.commentaire,
                     "statut": s.statut, "cree_le": s.cree_le, "action": s.action,
                     "action_libelle": ACTIONS_SIGNALEMENT.get(s.action or "", s.action), "reponse": s.reponse,
                     "traite_par": noms.get(s.traite_par), "traite_le": s.traite_le}
                    for s in db.scalars(select(Signalement).where(Signalement.entree_id == eid).order_by(Signalement.id))]
    return {"id": e.id, "lancement_id": e.lancement_id, "ligne": e.ligne, "numero": masquer(db, e.numero, u), "statut": e.statut,
            "donnees": e.donnees, "contexte": e.contexte, "attribuee_a": e.attribuee_a, "nb_tentatives": e.nb_tentatives,
            "rappel_a": e.rappel_a, "questionnaire": version.definition if version else None, "controles": controles,
            "signalements": signalements,
            "contre_appel_essais_max": int((parametre(db, "controle") or {}).get("contre_appel_essais", 2)),
            "tentatives": [{"agent": nom, "debut": t.debut, "fin": t.fin, "issue": t.issue, "note": t.note,
                            "signalee": t.signalee, "motif_signalement": t.motif_signalement,
                            "vue_par": noms.get(t.vue_par), "vue_le": t.vue_le} for t, nom in tentatives],
            "reponses": [{"question": r.question, "valeur": r.valeur, "commentaire": r.commentaire, "precision": r.precision,
                          "commentaires_choix": r.commentaires_choix or {},
                          "ancienne_valeur": r.ancienne_valeur, "motif_correction": r.motif_correction}
                         for r in db.scalars(select(Reponse).where(Reponse.entree_id == eid))],
            "justifications": [{"regle": j.regle, "libelle": j.libelle, "message": j.message, "questions": j.questions,
                                "justification": j.justification, "le": j.cree_le}
                               for j in db.scalars(select(JustificationCoherence).where(JustificationCoherence.entree_id == eid)
                                                   .order_by(JustificationCoherence.id))]}


# --- Assignation : site et équipes qui traitent le lancement ----------------------------------


@router.get("/{lid}/assignation")
def lire_assignation(lid: int, db: Session = Depends(get_db), u: Utilisateur = Depends(lecture)):
    l = _lancement(db, lid, u)
    return {"site_executant_id": l.site_executant_id, "equipes": l.equipes or [], **perimetre.options_assignation(db, u, l)}


class Assignation(BaseModel):
    site_id: int | None = None
    equipes: list[int] = []


@router.put("/{lid}/assignation")
def assigner(lid: int, data: Assignation, db: Session = Depends(get_db),
             u: Utilisateur = Depends(permission("lancements.assigner"))):
    l = _lancement(db, lid, u, execution=True)
    r = perimetre.assigner(db, u, l, data.site_id, data.equipes)
    return {**r, "lancement": _l(db, l)}


@router.get("/{lid}/distribution")
def lire_distribution(lid: int, db: Session = Depends(get_db), u: Utilisateur = Depends(distributeurs)):
    l = db.get(Lancement, lid) or _404_lancement()
    distribution.verifier(db, u, l)
    return {**_ligne_distribution(db, l), "equipes": _equipes_site(db, l.site_executant_id)}


@router.put("/{lid}/distribution")
def distribuer(lid: int, data: DistributionIn, db: Session = Depends(get_db), u: Utilisateur = Depends(distributeurs)):
    l = db.get(Lancement, lid) or _404_lancement()
    r = distribution.distribuer(db, u, l, [x.model_dump() for x in data.lots])
    return {**r, "lancement": _ligne_distribution(db, l)}
