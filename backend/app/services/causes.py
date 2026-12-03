"""Causes d'insatisfaction : repérer les clients dont un indicateur est alarmant, analyser la cause par indicateur.

- Un client sondé est à analyser dès qu'un indicateur est alarmant : CSAT 1 (très insatisfait) ou 2 (insatisfait),
  NPS de 0 à 6 (détracteur), FCR « Non » (non résolu au 1er contact).
- L'analyse porte sur un indicateur d'une entrée (DSAT, NPS ou FCR) : un client à la fois en DSAT et en FCR « Non »
  a deux analyses indépendantes.
- L'arborescence des causes est propre à une campagne et à un indicateur, sur 5 niveaux de listes liées ; les
  libellés choisis sont recopiés sur l'analyse.
"""
from collections import defaultdict
from datetime import date, datetime

from fastapi import HTTPException
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from ..models import AnalyseCause, CauseOption, Reponse, Utilisateur
from . import reporting
from .audit import journaliser

INDICATEURS = ("DSAT", "NPS", "FCR")
NIVEAUX = 5

# Catégorie alarmante → indicateur analysé et libellé du badge
CATEGORIES = {
    "tres_insatisfait": ("DSAT", "Client très insatisfait"),
    "insatisfait": ("DSAT", "Client insatisfait"),
    "detracteur": ("NPS", "Détracteur"),
    "non_resolu": ("FCR", "Non résolu au 1er contact"),
}
LIBELLES_INDICATEURS = {"DSAT": "DSAT (CSAT 1 ou 2)", "NPS": "NPS détracteur (0 à 6)", "FCR": "FCR non résolu"}
DEBUT_TOUT = date(2000, 1, 1)


def alarmes(notes: dict) -> dict[str, tuple[str, str]]:
    """Indicateur → (catégorie, réponse du client) pour chaque valeur alarmante."""
    res = {}
    if "CSAT" in notes and notes["CSAT"][0] in (1, 2):
        res["DSAT"] = ("tres_insatisfait" if notes["CSAT"][0] == 1 else "insatisfait", notes["CSAT"][1])
    if "NPS" in notes and notes["NPS"][0] <= 6:
        res["NPS"] = ("detracteur", notes["NPS"][1])
    if "FCR" in notes and notes["FCR"][0] == "Non":
        res["FCR"] = ("non_resolu", notes["FCR"][1])
    return res


def _verbatim(q: dict, r: Reponse) -> list[str]:
    textes = []
    if q.get("type") == "texte" and r.valeur:
        textes.append(str(r.valeur))
    if r.commentaire:
        textes.append(r.commentaire)
    if r.precision:
        textes.append(f"Autre : {r.precision}")
    choisies = r.valeur if isinstance(r.valeur, list) else [r.valeur]
    textes += [t.strip() for v, t in (r.commentaires_choix or {}).items() if (t or "").strip() and v in choisies]
    return textes


def clients(db: Session, f: reporting.Filtres) -> list[dict]:
    """Clients sondés du périmètre et des filtres ayant au moins un indicateur alarmant, avec leurs analyses."""
    lot = reporting.charger(db, f)
    sondees = {e.id: e for e in lot.entrees if e.statut == "sondee"}
    defs = reporting._Definitions(db)
    reponses: dict[int, list[Reponse]] = defaultdict(list)
    for ids in reporting._en_lots(list(sondees)):
        for r in db.scalars(select(Reponse).where(Reponse.entree_id.in_(ids))):
            reponses[r.entree_id].append(r)
    analyses: dict[int, dict[str, AnalyseCause]] = defaultdict(dict)
    for ids in reporting._en_lots(list(sondees)):
        for a in db.scalars(select(AnalyseCause).where(AnalyseCause.entree_id.in_(ids))):
            analyses[a.entree_id][a.indicateur] = a
    noms = {u.id: u.nom for u in db.scalars(select(Utilisateur))}
    res = []
    for eid, e in sondees.items():
        d = defs(e.questionnaire_version_id)
        rs = reponses.get(eid, [])
        notes = reporting.notes_indicateurs(d["indicateurs"], {r.question: r.valeur for r in rs})
        al = alarmes(notes)
        if not al and not analyses.get(eid):
            continue
        textes = [t for r in rs for t in _verbatim(d["questions"].get(r.question, {}), r)]
        l = lot.lancements[e.lancement_id]
        res.append({"entree": e, "lancement": l, "campagne": lot.campagnes[l.campagne_id], "alarmes": al, "notes": notes,
                    "analyses": analyses.get(eid, {}), "verbatim": " · ".join(textes),
                    "agent": noms.get(lot.agent_final.get(eid))})
    res.sort(key=lambda x: (x["entree"].final_le or datetime.min, x["entree"].id), reverse=True)
    return res


def suivant(restants: list[dict], toutes: list[dict], courant: int) -> int | None:
    """Client à analyser qui suit `courant` dans l'ordre de la liste (ou le premier si `courant` n'y figure plus)."""
    ordre = [x["entree"].id for x in toutes]
    ids = [x["entree"].id for x in restants if x["entree"].id != courant]
    if courant not in ordre:
        return ids[0] if ids else None
    rang = ordre.index(courant)
    apres = [i for i in ids if ordre.index(i) > rang]
    return (apres or ids or [None])[0]


def a_analyser(lignes: list[dict]) -> tuple[list[dict], dict[str, int]]:
    """Clients ayant encore un indicateur alarmant sans analyse, et le nombre de clients par catégorie (badges)."""
    restants, compteurs = [], {k: 0 for k in CATEGORIES}
    for x in lignes:
        reste = {ind: cat for ind, (cat, _) in x["alarmes"].items() if ind not in x["analyses"]}
        if reste:
            x["restants"] = reste
            restants.append(x)
            for cat in reste.values():
                compteurs[cat] += 1
    return restants, compteurs


# --- Arborescence --------------------------------------------------------------------------


def options(db: Session, campagne_id: int, indicateur: str) -> list[CauseOption]:
    return list(db.scalars(select(CauseOption).where(CauseOption.campagne_id == campagne_id,
                                                     CauseOption.indicateur == indicateur)
                           .order_by(CauseOption.niveau, CauseOption.ordre, CauseOption.id)))


def arbre(db: Session, campagne_id: int, indicateur: str) -> list[dict]:
    noeuds = {o.id: {"id": o.id, "libelle": o.libelle, "niveau": o.niveau, "enfants": []}
              for o in options(db, campagne_id, indicateur)}
    racines = []
    for o in options(db, campagne_id, indicateur):
        (noeuds[o.parent_id]["enfants"] if o.parent_id in noeuds else racines).append(noeuds[o.id])
    return racines


def descendants(db: Session, o: CauseOption) -> list[int]:
    tous = options(db, o.campagne_id, o.indicateur)
    enfants = defaultdict(list)
    for x in tous:
        enfants[x.parent_id].append(x.id)
    res, pile = [], [o.id]
    while pile:
        i = pile.pop()
        res.append(i)
        pile += enfants[i]
    return res


def profondeur(db: Session, o: CauseOption) -> int:
    """Nombre de niveaux de la branche qui part de o (1 si o n'a pas de sous-option)."""
    tous = options(db, o.campagne_id, o.indicateur)
    enfants = defaultdict(list)
    for x in tous:
        enfants[x.parent_id].append(x)

    def p(x: CauseOption) -> int:
        return 1 + max((p(e) for e in enfants[x.id]), default=0)

    return p(o)


def deplacer(db: Session, o: CauseOption, parent: CauseOption | None) -> int:
    """Place o (et sa branche) sous parent, ou au niveau 1. Refuse une boucle et le dépassement du dernier niveau ;
    recalcule le niveau de toute la branche. Renvoie le nombre d'options déplacées."""
    if parent is not None:
        if parent.campagne_id != o.campagne_id or parent.indicateur != o.indicateur:
            raise HTTPException(400, "On ne déplace une option que dans sa propre arborescence.")
        if parent.id in descendants(db, o):
            raise HTTPException(400, "Une option ne peut pas aller sous elle-même ni sous une de ses sous-options.")
    nouveau = (parent.niveau + 1) if parent else 1
    if nouveau + profondeur(db, o) - 1 > NIVEAUX:
        raise HTTPException(400, f"Ce déplacement dépasserait le niveau {NIVEAUX}.")
    cible = parent.id if parent else None
    if any(x.libelle.casefold() == o.libelle.casefold() and x.id != o.id and x.parent_id == cible
           for x in options(db, o.campagne_id, o.indicateur)):
        raise HTTPException(409, f"« {o.libelle} » existe déjà à cet endroit.")
    ecart = nouveau - o.niveau
    ids = descendants(db, o)
    for x in options(db, o.campagne_id, o.indicateur):
        if x.id in ids:
            x.niveau += ecart
    freres = [x.ordre for x in options(db, o.campagne_id, o.indicateur) if x.parent_id == cible and x.id != o.id]
    o.parent_id, o.ordre = cible, max(freres, default=0) + 1
    return len(ids)


def supprimer_option(db: Session, o: CauseOption) -> int:
    ids = descendants(db, o)
    # Des enfants vers le parent, pour respecter la clé étrangère
    for i in reversed(ids):
        db.execute(delete(CauseOption).where(CauseOption.id == i))
    return len(ids)


def copier(db: Session, source: tuple[int, str], cible: tuple[int, str]) -> int:
    if options(db, *cible):
        raise HTTPException(409, "Cette arborescence n'est pas vide : supprimez ses options avant de copier.")
    nouveaux: dict[int, int] = {}
    src = options(db, *source)
    if not src:
        raise HTTPException(400, "L'arborescence source est vide.")
    for o in src:  # trié par niveau : le parent est toujours copié avant ses enfants
        n = CauseOption(campagne_id=cible[0], indicateur=cible[1], parent_id=nouveaux.get(o.parent_id), niveau=o.niveau,
                        libelle=o.libelle, ordre=o.ordre)
        db.add(n)
        db.flush()
        nouveaux[o.id] = n.id
    return len(src)


# --- Analyse -------------------------------------------------------------------------------


def chemin(db: Session, campagne_id: int, indicateur: str, ids: list[int]) -> list[str]:
    """Libellés du chemin choisi, vérifié : niveaux successifs, de la racine jusqu'à une option sans suite."""
    tous = {o.id: o for o in options(db, campagne_id, indicateur)}
    if not tous:
        if ids:
            raise HTTPException(400, "Cette campagne n'a pas d'arborescence pour cet indicateur.")
        return []
    if not ids:
        raise HTTPException(400, "Choisissez la cause dans les listes.")
    parent = None
    libelles = []
    for i in ids:
        o = tous.get(i)
        if o is None or o.parent_id != parent:
            raise HTTPException(400, "Le choix des causes est incohérent : rechargez la page.")
        libelles.append(o.libelle)
        parent = o.id
    if any(o.parent_id == parent for o in tous.values()):
        raise HTTPException(400, f"Précisez la cause jusqu'au dernier niveau (niveau {len(ids) + 1}).")
    return libelles


def enregistrer(db: Session, u: Utilisateur, entree_id: int, campagne_id: int, indicateur: str, valeur: str | None,
                ids: list[int], commentaire: str, action: str | None, existante: AnalyseCause | None = None) -> AnalyseCause:
    if not (commentaire or "").strip():
        raise HTTPException(400, "Le commentaire de l'analyse est obligatoire.")
    libelles = chemin(db, campagne_id, indicateur, ids) + [None] * NIVEAUX
    champs = {**{f"niveau{k + 1}": libelles[k] for k in range(NIVEAUX)},
              "commentaire": commentaire.strip(), "action": (action or "").strip()[:500] or None}
    if existante is None:
        a = AnalyseCause(entree_id=entree_id, indicateur=indicateur, valeur=(valeur or "")[:100] or None,
                         auteur_id=u.id, **champs)
        db.add(a)
        db.flush()
        journaliser(db, u.id, "cause.analyser", f"entree:{entree_id}", apres={"indicateur": indicateur, **champs})
        return a
    avant = {k: getattr(existante, k) for k in champs}
    for k, v in champs.items():
        setattr(existante, k, v)
    existante.modifie_par, existante.modifie_le = u.id, datetime.now()
    journaliser(db, u.id, "cause.modifier", f"entree:{entree_id}", avant={"indicateur": indicateur, **avant},
                apres={"indicateur": indicateur, **champs})
    return existante
