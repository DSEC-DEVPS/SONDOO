"""Distribution des lancements au sein du site exécutant : lots d'entrées par équipe.

- Le distributeur (droit « Distribuer les lancements ») confie un lancement de son site à une ou plusieurs de ses
  équipes. Chaque équipe reçoit un lot : les entrées encore à traiter sont réparties à parts égales, ou selon les
  nombres choisis, en gardant dans chaque lot la même proportion de chaque ligne.
- Une entrée d'un lot n'est servie qu'aux agents de son équipe, et seul le superviseur de l'équipe la met dans un
  portefeuille. Sans distribution, tout le site pioche dans la même file.
- Redistribuer ne touche pas aux entrées terminées ; ce que tenaient des agents d'une autre équipe retourne dans
  la file.
"""
from collections import Counter, defaultdict

from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..models import STATUTS_FINAUX, Equipe, Entree, Lancement, Utilisateur
from . import perimetre
from .audit import journaliser


def restantes(db: Session, l: Lancement) -> list[Entree]:
    """Entrées encore à traiter, dans un ordre stable (ligne, puis tirage)."""
    return list(db.scalars(select(Entree).where(Entree.lancement_id == l.id, Entree.statut.not_in(STATUTS_FINAUX))
                           .order_by(Entree.ligne, Entree.alea, Entree.id)))


def verifier(db: Session, u: Utilisateur, l: Lancement) -> None:
    """Le distributeur ne distribue que les lancements que son site traite (tous, pour la vision globale)."""
    if l.statut != "valide":
        raise HTTPException(409, "Seul un lancement validé, pas encore clôturé, se distribue.")
    if not perimetre.vision_globale(db, u) and l.site_executant_id != u.site_id:
        raise HTTPException(403, "Ce lancement est traité par un autre site : c'est son distributeur qui le répartit.")


def repartir(entrees: list[Entree], cibles: dict[int, int]) -> dict[int, list[Entree]]:
    """Affecte chaque entrée à l'équipe la plus en retard sur sa part : chaque lot garde le mélange des lignes."""
    lots: dict[int, list[Entree]] = {eq: [] for eq in cibles}
    for e in entrees:
        ouvertes = [eq for eq, n in cibles.items() if len(lots[eq]) < n]
        if not ouvertes:
            break
        eq = min(ouvertes, key=lambda x: (len(lots[x]) / cibles[x], x))
        lots[eq].append(e)
    return lots


def distribuer(db: Session, u: Utilisateur, l: Lancement, lots: list[dict]) -> dict:
    """lots : [{equipe_id, nombre}] ; nombre absent partout = parts égales ; liste vide = tout le site, sans lot."""
    verifier(db, u, l)
    equipes_site = {e.id: e for e in db.scalars(select(Equipe).where(Equipe.site_id == l.site_executant_id))}
    ids = [x["equipe_id"] for x in lots]
    if len(set(ids)) != len(ids):
        raise HTTPException(400, "Une équipe est choisie deux fois.")
    if any(i not in equipes_site for i in ids):
        raise HTTPException(400, "Une équipe choisie n'appartient pas au site qui traite ce lancement.")
    reste = restantes(db, l)
    avant = {"equipes": l.equipes or [], "lots": dict(Counter(e.equipe_id for e in reste if e.equipe_id))}
    if not lots:
        cibles = {}
    elif all(x.get("nombre") is None for x in lots):
        base, surplus = divmod(len(reste), len(lots))
        cibles = {eq: base + (1 if k < surplus else 0) for k, eq in enumerate(ids)}
    else:
        if any(x.get("nombre") is None or x["nombre"] < 0 for x in lots):
            raise HTTPException(400, "Indiquez un nombre d'entrées (zéro ou plus) pour chaque équipe, ou aucun pour des parts égales.")
        cibles = {x["equipe_id"]: int(x["nombre"]) for x in lots}
        if sum(cibles.values()) != len(reste):
            raise HTTPException(400, f"Les lots totalisent {sum(cibles.values())} entrées pour {len(reste)} encore à traiter : "
                                     "ajustez les nombres.")
    affectation = repartir(reste, cibles)
    for e in reste:
        e.equipe_id = None
    for eq, es in affectation.items():
        for e in es:
            e.equipe_id = eq
    l.equipes = sorted(ids)
    db.flush()
    liberees = perimetre.liberer_entrees(db, [l])
    sans_agent = [equipes_site[eq].nom for eq in ids if not db.scalar(select(func.count()).select_from(Utilisateur).where(
        Utilisateur.equipe_id == eq, Utilisateur.role == "agent", Utilisateur.actif.is_(True)))]
    journaliser(db, u.id, "lancement.distribution", f"lancement:{l.id}", avant=avant,
                apres={"equipes": l.equipes, "lots": {str(k): len(v) for k, v in affectation.items()},
                       "entrees_liberees": liberees})
    db.commit()
    return {"lots": {eq: len(es) for eq, es in affectation.items()}, "entrees_liberees": liberees,
            "avertissements": [f"L'équipe {n} n'a aucun agent actif : son lot ne sera pas traité." for n in sans_agent]}


def etat(db: Session, l: Lancement) -> list[dict]:
    """Par équipe retenue : taille du lot, entrées restantes, sondées."""
    if not l.equipes:
        return []
    noms = {e.id: (e.nom, e.superviseur_id) for e in db.scalars(select(Equipe).where(Equipe.id.in_(l.equipes)))}
    sup = {u.id: u.nom for u in db.scalars(select(Utilisateur).where(Utilisateur.id.in_(
        [s for _, s in noms.values() if s] or [-1])))}
    lot, reste, sondees = Counter(), Counter(), Counter()
    for eq, statut, n in db.execute(select(Entree.equipe_id, Entree.statut, func.count()).where(
            Entree.lancement_id == l.id).group_by(Entree.equipe_id, Entree.statut)):
        lot[eq] += n
        if statut not in STATUTS_FINAUX:
            reste[eq] += n
        if statut == "sondee":
            sondees[eq] += n
    return [{"equipe_id": eq, "equipe": noms.get(eq, ("?", None))[0], "superviseur": sup.get(noms.get(eq, (None, None))[1]),
             "lot": lot[eq], "restantes": reste[eq], "sondees": sondees[eq]} for eq in l.equipes]


def repartir_entre_agents(db: Session, l: Lancement, agents: list[Utilisateur], ligne: str | None = None) -> dict[int, int]:
    """Portefeuilles à parts égales : les entrées libres du lot de chaque équipe vont à ses agents, à tour de rôle."""
    par_equipe: dict[int | None, list[Utilisateur]] = defaultdict(list)
    for a in agents:
        if perimetre.agent_peut_traiter(l, a):
            par_equipe[a.equipe_id].append(a)
    res: dict[int, int] = {}
    for eq, membres in par_equipe.items():
        stmt = select(Entree).where(Entree.lancement_id == l.id, Entree.statut.in_(("disponible", "non_joint")),
                                    Entree.attribuee_a.is_(None), Entree.reservee_par.is_(None))
        # Lot de l'équipe ; sans distribution, les entrées sans lot
        stmt = stmt.where(Entree.equipe_id == eq) if l.equipes else stmt.where(Entree.equipe_id.is_(None))
        if ligne:
            stmt = stmt.where(Entree.ligne == ligne)
        for k, e in enumerate(db.scalars(stmt.order_by(Entree.nb_tentatives, Entree.alea))):
            a = membres[k % len(membres)]
            e.attribuee_a = a.id
            res[a.id] = res.get(a.id, 0) + 1
    return res
