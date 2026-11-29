"""Module E : alertes (10.3), contrôles des issues (8.1) et des réponses (10.4)."""
import random
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..models import (
    ISSUES_SANS_CONTACT,
    STATUTS_FINAUX,
    Alerte,
    Campagne,
    Controle,
    Entree,
    ImportLot,
    Lancement,
    Quota,
    Tentative,
    Utilisateur,
)
from .audit import parametre
from .file_appel import SERVABLES, dans_heures_appel
from . import modeles as mod

CONTACT = ("sondee", "refus", "hors_cible")
FINAUX_UTILES = tuple(s for s in STATUTS_FINAUX if s != "annulee")


# --- Contrôle des réponses ----------------------------------------------------------


def apres_sondage(db: Session, e: Entree, t: Tentative, rng: random.Random | None = None,
                  raison_imposee: str | None = None) -> Controle | None:
    """Met l'entrée sondée en relecture : incohérence justifiée par l'agent, questionnaire anormalement court,
    ou tirage de 5 % par agent (10.4)."""
    raison = raison_imposee
    if raison:
        pass
    elif t.signalee:
        raison = "questionnaire_court"
    elif (rng or random).random() < float((parametre(db, "controle") or {}).get("taux_relecture", 0.05)):
        raison = "echantillon"
    if raison is None:
        return None
    c = Controle(entree_id=e.id, agent_id=t.agent_id, type="relecture", raison=raison)
    db.add(c)
    return c


def tirer_contre_appels(db: Session, lancement_id: int, nombre: int, rng: random.Random | None = None) -> int:
    """8.1 : petit échantillon de clients déclarés « Sondé » ou « Injoignable », à rappeler par le superviseur."""
    deja = select(Controle.entree_id).where(Controle.type == "contre_appel")
    ids = list(db.scalars(select(Entree.id).where(Entree.lancement_id == lancement_id,
                                                  Entree.statut.in_(("sondee", "injoignable")), Entree.id.not_in(deja))))
    tires = (rng or random).sample(ids, min(nombre, len(ids)))
    for eid in tires:
        agent = db.scalar(select(Tentative.agent_id).where(Tentative.entree_id == eid, Tentative.issue.is_not(None))
                          .order_by(Tentative.id.desc()).limit(1))
        db.add(Controle(entree_id=eid, agent_id=agent, type="contre_appel", raison="echantillon"))
    db.commit()
    return len(tires)


# --- Indicateurs utilisés par les alertes et la vue lancement ------------------------


def taux(db: Session, campagne_id: int | None = None, lancement_id: int | None = None, depuis: datetime | None = None) -> dict:
    """Joignabilité = avec contact ÷ finales ; refus = refus ÷ avec contact (11.1)."""
    stmt = select(Entree.statut, func.count()).where(Entree.statut.in_(FINAUX_UTILES))
    if lancement_id:
        stmt = stmt.where(Entree.lancement_id == lancement_id)
    if campagne_id:
        stmt = stmt.join(Lancement, Lancement.id == Entree.lancement_id).where(Lancement.campagne_id == campagne_id)
    if depuis:
        stmt = stmt.where(Entree.final_le >= depuis)
    n = dict(db.execute(stmt.group_by(Entree.statut)).all())
    finales = sum(n.values())
    contact = sum(n.get(s, 0) for s in CONTACT)
    return {"finales": finales, "joignabilite": contact / finales if finales else None,
            "taux_refus": n.get("refus", 0) / contact if contact else None}


def projection(db: Session, l: Lancement, now: datetime) -> list[dict]:
    """Projection d'atteinte de chaque ligne à la date limite, d'après le rythme constaté (10.1)."""
    ecoule = (now - l.valide_le).total_seconds() if l.valide_le else 0
    restant = max((l.date_limite - now).total_seconds(), 0) if l.date_limite else 0
    res = []
    for qt in db.scalars(select(Quota).where(Quota.lancement_id == l.id).order_by(Quota.ordre)):
        rythme = qt.sondes / ecoule if ecoule > 0 else 0
        res.append({"quota": qt, "projection": qt.sondes + rythme * restant})
    return res


# --- Alertes -------------------------------------------------------------------------


class _Collecte:
    def __init__(self):
        self.alertes: dict[str, dict] = {}

    def ajouter(self, cle: str, type_: str, message: str, destinataires: list[str], niveau: str = "warn", **liens):
        self.alertes[cle] = {"type": type_, "message": message, "destinataires": destinataires, "niveau": niveau, **liens}


def calculer_alertes(db: Session, now: datetime | None = None) -> dict:
    """Recalcule toutes les alertes. Une alerte dont la cause a disparu est résolue."""
    now = now or datetime.now()
    p = parametre(db, "alertes") or {}
    col = _Collecte()
    ouverts = list(db.scalars(select(Lancement).where(Lancement.statut == "valide")))

    for l in ouverts:
        nom = f"{l.campagne.nom} du {l.date_reference:%d/%m}"
        # Ligne en retard
        if l.valide_le and (now - l.valide_le).total_seconds() >= 60 * p.get("delai_avant_projection_min", 60):
            for x in projection(db, l, now):
                qt = x["quota"]
                if qt.quota_final and qt.sondes < qt.quota_final and x["projection"] < p.get("projection_min", 0.9) * qt.quota_final:
                    col.ajouter(f"ligne_en_retard:{qt.id}", "ligne_en_retard",
                                f"{nom} · {qt.ligne} : projection de {round(x['projection'])} sondés pour un quota de {qt.quota_final}.",
                                ["gestionnaire", "responsable", "superviseur"], lancement_id=l.id)
        # Joignabilité anormale
        t = taux(db, lancement_id=l.id)
        moyenne = taux(db, campagne_id=l.campagne_id, depuis=now - timedelta(days=30))
        if (t["finales"] >= p.get("min_entrees_joignabilite", 30) and moyenne["joignabilite"] is not None
                and t["joignabilite"] < moyenne["joignabilite"] - p.get("ecart_joignabilite", 0.2)):
            col.ajouter(f"joignabilite:{l.id}", "joignabilite_anormale",
                        f"{nom} : joignabilité de {t['joignabilite']:.0%}, contre {moyenne['joignabilite']:.0%} en moyenne sur 30 jours.",
                        ["gestionnaire", "responsable"], niveau="danger", lancement_id=l.id)

    # File bientôt vide, par équipe
    servables = db.scalar(select(func.count()).select_from(Entree).join(Lancement, Lancement.id == Entree.lancement_id).where(
        Lancement.statut == "valide", Lancement.en_pause.is_(False), Entree.statut.in_(SERVABLES),
        (Entree.prochaine_tentative_a.is_(None)) | (Entree.prochaine_tentative_a <= now + timedelta(minutes=30))))
    actifs = list(db.scalars(select(Utilisateur).where(Utilisateur.role == "agent", Utilisateur.actif.is_(True),
                                                       Utilisateur.statut_agent.in_(("disponible", "en_appel")))))
    campagnes_ouvertes = {l.campagne_id: l.campagne for l in ouverts}
    en_heures = any(dans_heures_appel(c, now) for c in campagnes_ouvertes.values())
    if actifs and ouverts and en_heures:
        durees = [(t.fin - t.debut).total_seconds() for t in db.scalars(select(Tentative).where(
            Tentative.fin >= now - timedelta(hours=2), Tentative.issue.is_not(None)))]
        # Les issues saisies trop vite (8.1) faussent la moyenne : une entrée occupe au moins une minute
        duree = max(sum(durees) / len(durees), 60) if durees else p.get("duree_moyenne_entree_s", 240)
        minutes = servables * duree / len(actifs) / 60
        if minutes < p.get("file_vide_min", 30):
            for equipe in {a.equipe_id for a in actifs}:
                col.ajouter(f"file_vide:{equipe}", "file_bientot_vide",
                            f"La file d'appel sera vide dans {max(round(minutes), 0)} min environ ({servables} entrées pour "
                            f"{len(actifs)} agents actifs).", ["superviseur"], equipe_id=equipe)

    # Rappels en souffrance
    retard = now - timedelta(minutes=p.get("rappel_retard_min", 30))
    for e in db.scalars(select(Entree).where(Entree.statut == "a_rappeler", Entree.rappel_a < retard)):
        agent = db.get(Utilisateur, e.rappel_agent_id) if e.rappel_agent_id else None
        col.ajouter(f"rappel:{e.id}", "rappel_en_souffrance",
                    f"Rappel promis pour {e.rappel_a:%d/%m %H:%M} non traité (entrée {e.id}, {e.ligne}"
                    + (f", {agent.nom})." if agent else ")."), ["superviseur"],
                    lancement_id=e.lancement_id, agent_id=e.rappel_agent_id, equipe_id=agent.equipe_id if agent else None)

    # Issues suspectes (8.1) : tentatives signalées et profils atypiques du jour
    debut = datetime.combine(now.date(), datetime.min.time())
    tentatives = list(db.scalars(select(Tentative).where(Tentative.fin >= debut, Tentative.issue.is_not(None))))
    agents = {u.id: u for u in db.scalars(select(Utilisateur).where(Utilisateur.role == "agent"))}
    signalees = Counter(t.agent_id for t in tentatives if t.signalee)
    for agent_id, n in signalees.items():
        a = agents.get(agent_id)
        if a:
            col.ajouter(f"issues_rapides:{agent_id}:{now:%Y%m%d}", "issues_suspectes",
                        f"{a.nom} : {n} issue{'s' if n > 1 else ''} saisie{'s' if n > 1 else ''} trop vite aujourd'hui.",
                        ["superviseur"], agent_id=agent_id, equipe_id=a.equipe_id)
    lancement_de = dict(db.execute(select(Entree.id, Entree.lancement_id).where(
        Entree.id.in_({t.entree_id for t in tentatives}))).all()) if tentatives else {}
    stats: dict[tuple, list[int]] = defaultdict(lambda: [0, 0])  # (lancement, équipe, agent) → [non joints, tentatives]
    for t in tentatives:
        a = agents.get(t.agent_id)
        if not a:
            continue
        s = stats[(lancement_de.get(t.entree_id), a.equipe_id, a.id)]
        s[1] += 1
        s[0] += t.issue in ISSUES_SANS_CONTACT
    equipes: dict[tuple, list[int]] = defaultdict(lambda: [0, 0])
    for (lid, eq, _), (nj, n) in stats.items():
        equipes[(lid, eq)][0] += nj
        equipes[(lid, eq)][1] += n
    for (lid, eq, aid), (nj, n) in stats.items():
        tot_nj, tot = equipes[(lid, eq)]
        autres = tot - n
        if n < p.get("min_tentatives_agent", 20) or autres <= 0:
            continue
        taux_agent, taux_equipe = nj / n, (tot_nj - nj) / autres
        if taux_agent > taux_equipe + p.get("ecart_non_joints_agent", 0.15):
            col.ajouter(f"profil:{aid}:{lid}:{now:%Y%m%d}", "issues_suspectes",
                        f"{agents[aid].nom} : {taux_agent:.0%} de non-joints sur le lancement #{lid}, contre "
                        f"{taux_equipe:.0%} pour le reste de l'équipe aujourd'hui.", ["superviseur"],
                        lancement_id=lid, agent_id=aid, equipe_id=eq)

    # Données manquantes : rien de chargé pour la veille à 9 h
    if now.hour >= p.get("heure_donnees_manquantes", 9):
        hier = now.date() - timedelta(days=1)
        for c in db.scalars(select(Campagne).where(Campagne.actif.is_(True))):
            definition = mod.definition_ou_none(db, c)
            # Les modèles à volume choisi (OE) ne se lancent pas chaque jour
            if definition is None or not mod.capacites(definition)["preparation_auto"]:
                continue
            if mod.completude(db, definition, hier):
                col.ajouter(f"donnees:{c.id}:{hier:%Y%m%d}", "donnees_manquantes",
                            f"Campagne {c.nom} : aucune donnée chargée pour la veille ({hier:%d/%m/%Y}).",
                            ["gestionnaire", "responsable"], niveau="danger")

    return _enregistrer(db, col.alertes, now)


def _enregistrer(db: Session, nouvelles: dict[str, dict], now: datetime) -> dict:
    actives = {a.cle: a for a in db.scalars(select(Alerte).where(Alerte.active.is_(True)))}
    creees = 0
    for cle, d in nouvelles.items():
        a = actives.pop(cle, None)
        if a is None:
            db.add(Alerte(cle=cle, **d, creee_le=now, maj_le=now))
            creees += 1
        else:
            a.message, a.niveau, a.maj_le = d["message"], d["niveau"], now
    for a in actives.values():
        a.active, a.resolue_le = False, now
    db.commit()
    return {"actives": len(nouvelles), "nouvelles": creees, "resolues": len(actives)}


def alertes_pour(db: Session, u: Utilisateur) -> list[Alerte]:
    """Les alertes destinées au rôle de l'utilisateur, dans le périmètre de son site ; un superviseur ne voit que
    celles de son équipe. Un site gestionnaire voit celles de ses lancements, même traités par un autre site."""
    from .perimetre import agents_du_site, campagnes_visibles, lancements_visibles

    res = []
    lancements = lancements_visibles(db, u)
    campagnes = campagnes_visibles(db, u)
    agents = agents_du_site(db, u) if u.role != "superviseur" else None
    for a in db.scalars(select(Alerte).where(Alerte.active.is_(True)).order_by(Alerte.niveau, Alerte.creee_le.desc())):
        if u.role != "admin" and u.role not in a.destinataires:
            continue
        if u.role == "superviseur" and a.equipe_id is not None and a.equipe_id != u.equipe_id:
            continue
        if lancements is not None and a.lancement_id is not None and a.lancement_id not in lancements:
            continue
        if agents is not None and a.agent_id is not None and a.lancement_id is None and a.agent_id not in agents:
            continue
        if campagnes is not None and a.cle.startswith("donnees:") and int(a.cle.split(":")[1]) not in campagnes:
            continue
        res.append(a)
    return res


def derniere_donnee(db: Session) -> datetime | None:
    return db.scalar(select(func.max(ImportLot.charge_le)).where(ImportLot.statut == "charge"))


def temps_par_statut(db: Session, agent_ids: list[int], jour: date, now: datetime) -> dict[int, dict[str, float]]:
    """D-05 : temps passé aujourd'hui dans chaque statut (en minutes)."""
    from ..models import StatutAgentHisto

    debut = datetime.combine(jour, datetime.min.time())
    res: dict[int, dict[str, float]] = {a: {} for a in agent_ids}
    if not agent_ids:
        return res
    for h in db.scalars(select(StatutAgentHisto).where(StatutAgentHisto.utilisateur_id.in_(agent_ids),
                                                       (StatutAgentHisto.fin.is_(None)) | (StatutAgentHisto.fin >= debut))):
        d = max(h.debut, debut)
        f = h.fin or now
        if f > d:
            res[h.utilisateur_id][h.statut] = res[h.utilisateur_id].get(h.statut, 0) + (f - d).total_seconds() / 60
    return res
