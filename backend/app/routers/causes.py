"""Causes d'insatisfaction : clients à analyser (badges par indicateur), analyses, export, arborescence des causes."""
from datetime import date, datetime

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import Response
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..db import get_db
from ..models import AnalyseCause, Campagne, CauseOption, Entree, Lancement, Utilisateur
from ..security import a as a_droit, permission, utilisateur_courant
from ..services import causes as c, fichiers, perimetre
from ..services.audit import journaliser
from . import reporting as rep
from .lancements import masquer

router = APIRouter(prefix="/api/causes", tags=["causes d'insatisfaction"])
analystes = permission("causes.analyser")
parametreurs = permission("causes.parametrer")
TAILLE = 10


def _un_des(*codes: str):
    """Au moins un de ces droits (l'analyste consulte aussi les analyses)."""

    def _dep(u: Utilisateur = Depends(utilisateur_courant), db: Session = Depends(get_db)) -> Utilisateur:
        if not any(a_droit(db, u, x) for x in codes):
            raise HTTPException(403, "Action non autorisée pour votre profil.")
        return u

    _dep.permissions = codes
    return _dep


lecteurs = _un_des("causes.consulter", "causes.analyser")
tous = _un_des("causes.consulter", "causes.analyser", "causes.arborescence", "causes.parametrer")
# L'onglet Arborescence ne s'affiche qu'avec ce droit ; le droit de paramétrage ajoute les actions
voir_arbre = permission("causes.arborescence")


def _filtres(db: Session, u: Utilisateur, campagne_id: int | None, lancement_id: int | None, du: date | None,
             au: date | None):
    return rep.filtres(u, db, du or c.DEBUT_TOUT, au or date.today(), campagne_id, lancement_id)


def _page(lignes: list, page: int):
    pages = max(1, -(-len(lignes) // TAILLE))
    page = max(1, min(page, pages))
    return lignes[(page - 1) * TAILLE: page * TAILLE], {"total": len(lignes), "page": page, "pages": pages, "taille": TAILLE}


def _client(db: Session, u: Utilisateur, x: dict) -> dict:
    e, l = x["entree"], x["lancement"]
    n = x["notes"]
    return {"entree_id": e.id, "date": e.final_le, "campagne": x["campagne"].nom, "campagne_id": l.campagne_id,
            "lancement_id": l.id, "ligne": e.ligne, "numero": masquer(db, e.numero, u), "agent": x["agent"],
            "csat": n.get("CSAT", (None, None))[1], "nps": n.get("NPS", (None, None))[1], "fcr": n.get("FCR", (None, None))[1],
            "alarmes": {ind: cat for ind, (cat, _) in x["alarmes"].items()}, "verbatim": x["verbatim"][:300]}


@router.get("/filtres")
def filtres(db: Session = Depends(get_db), u: Utilisateur = Depends(tous)):
    """Campagnes et lancements proposés dans les filtres : ceux du périmètre seulement."""
    camp = perimetre.campagnes_visibles(db, u)
    lanc = perimetre.lancements_visibles(db, u)
    cs = select(Campagne).order_by(Campagne.nom)
    if camp is not None:
        cs = cs.where(Campagne.id.in_(camp or {-1}))
    ls = select(Lancement).where(Lancement.statut.in_(("valide", "cloture"))).order_by(Lancement.id.desc())
    if lanc is not None:
        ls = ls.where(Lancement.id.in_(lanc or {-1}))
    gerees = perimetre.campagnes_gerees(db, u)
    parametre = a_droit(db, u, "causes.parametrer")
    return {"campagnes": [{"id": x.id, "nom": x.nom, "gere": parametre and (gerees is None or x.id in gerees)}
                          for x in db.scalars(cs)],
            "lancements": [{"id": x.id, "campagne_id": x.campagne_id, "date_reference": x.date_reference, "statut": x.statut}
                           for x in db.scalars(ls)],
            "categories": {k: v[1] for k, v in c.CATEGORIES.items()}, "indicateurs": c.LIBELLES_INDICATEURS}


@router.get("/a-analyser")
def a_analyser(campagne_id: int | None = None, lancement_id: int | None = None, du: date | None = None,
               au: date | None = None, categorie: str | None = None, page: int = 1, db: Session = Depends(get_db),
               u: Utilisateur = Depends(analystes)):
    """Clients ayant un indicateur alarmant pas encore analysé. Les badges suivent les filtres, pas la catégorie."""
    if categorie and categorie not in c.CATEGORIES:
        raise HTTPException(400, "Catégorie inconnue.")
    restants, compteurs = c.a_analyser(c.clients(db, _filtres(db, u, campagne_id, lancement_id, du, au)))
    if categorie:
        restants = [x for x in restants if categorie in x["restants"].values()]
    lignes, pagination = _page(restants, page)
    return {**pagination, "compteurs": compteurs,
            "lignes": [{**_client(db, u, x), "restants": sorted(x["restants"])} for x in lignes]}


@router.get("/a-analyser/suivant")
def suivant(apres: int, campagne_id: int | None = None, lancement_id: int | None = None, du: date | None = None,
            au: date | None = None, categorie: str | None = None, db: Session = Depends(get_db),
            u: Utilisateur = Depends(analystes)):
    """Client suivant à analyser, dans l'ordre et avec les filtres de la liste d'où l'on vient."""
    toutes = c.clients(db, _filtres(db, u, campagne_id, lancement_id, du, au))
    restants, _ = c.a_analyser(toutes)
    if categorie:
        restants = [x for x in restants if categorie in x["restants"].values()]
    return {"entree_id": c.suivant(restants, toutes, apres), "restants": len([x for x in restants if x["entree"].id != apres])}


def _analyse(a: AnalyseCause, noms: dict) -> dict:
    return {"id": a.id, "indicateur": a.indicateur, "valeur": a.valeur,
            "causes": [n for n in (a.niveau1, a.niveau2, a.niveau3, a.niveau4, a.niveau5) if n],
            "commentaire": a.commentaire, "action": a.action, "auteur": noms.get(a.auteur_id), "cree_le": a.cree_le,
            "modifie_par": noms.get(a.modifie_par), "modifie_le": a.modifie_le}


def _analysees(db: Session, u: Utilisateur, campagne_id, lancement_id, du, au, indicateur) -> list[tuple[dict, AnalyseCause]]:
    if indicateur and indicateur not in c.INDICATEURS:
        raise HTTPException(400, "Indicateur inconnu.")
    res = []
    for x in c.clients(db, _filtres(db, u, campagne_id, lancement_id, du, au)):
        for ind, a in x["analyses"].items():
            if not indicateur or ind == indicateur:
                res.append((x, a))
    res.sort(key=lambda p: (p[1].modifie_le or p[1].cree_le, p[1].id), reverse=True)
    return res


@router.get("/analysees")
def analysees(campagne_id: int | None = None, lancement_id: int | None = None, du: date | None = None,
              au: date | None = None, indicateur: str | None = None, page: int = 1, db: Session = Depends(get_db),
              u: Utilisateur = Depends(lecteurs)):
    tout = _analysees(db, u, campagne_id, lancement_id, du, au, None)
    # Les compteurs suivent les autres filtres, pas l'indicateur choisi
    compteurs = {ind: sum(1 for _, a in tout if a.indicateur == ind) for ind in c.INDICATEURS}
    if indicateur:
        tout = [(x, a) for x, a in tout if a.indicateur == _indicateur(indicateur)]
    lignes, pagination = _page(tout, page)
    noms = {x.id: x.nom for x in db.scalars(select(Utilisateur))}
    return {**pagination, "compteurs": compteurs,
            "lignes": [{**_client(db, u, x), "analyse": _analyse(a, noms)} for x, a in lignes]}


@router.get("/analysees/export")
def exporter(campagne_id: int | None = None, lancement_id: int | None = None, du: date | None = None,
             au: date | None = None, indicateur: str | None = None, db: Session = Depends(get_db),
             u: Utilisateur = Depends(lecteurs)):
    noms = {x.id: x.nom for x in db.scalars(select(Utilisateur))}
    entetes = ["Date du sondage", "Campagne", "Lancement", "Ligne", "Numéro", "Agent sondeur", "Indicateur",
               "Réponse du client", "Cause niveau 1", "Cause niveau 2", "Cause niveau 3", "Cause niveau 4", "Cause niveau 5",
               "Commentaire",
               "Action menée auprès du client", "Analysé par", "Analysé le", "Modifié par", "Modifié le", "Verbatim"]
    lignes = []
    for x, a in _analysees(db, u, campagne_id, lancement_id, du, au, indicateur):
        e = x["entree"]
        lignes.append([e.final_le, x["campagne"].nom, f"#{x['lancement'].id}", e.ligne, masquer(db, e.numero, u), x["agent"],
                       a.indicateur, a.valeur, a.niveau1, a.niveau2, a.niveau3, a.niveau4, a.niveau5, a.commentaire, a.action,
                       noms.get(a.auteur_id), a.cree_le, noms.get(a.modifie_par), a.modifie_le, x["verbatim"]])
    contenu, _ = fichiers.classeur({"Analyses de causes": (entetes, lignes)})
    journaliser(db, u.id, "cause.exporter", "causes", apres={"lignes": len(lignes), "indicateur": indicateur,
                                                             "campagne_id": campagne_id, "lancement_id": lancement_id})
    db.commit()
    nom = f"SONDOO_causes_insatisfaction_{date.today():%Y%m%d}.xlsx"
    return Response(contenu, media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition": f'attachment; filename="{nom}"'})


# --- Une entrée ----------------------------------------------------------------------------


def _entree(db: Session, u: Utilisateur, eid: int) -> dict:
    e = db.get(Entree, eid)
    if e is None:
        raise HTTPException(404, "Entrée introuvable.")
    l = db.get(Lancement, e.lancement_id)
    visibles = perimetre.lancements_visibles(db, u)
    if visibles is not None and l.id not in visibles:
        raise HTTPException(403, "Ce client relève d'un lancement hors de votre périmètre.")
    if e.statut != "sondee":
        raise HTTPException(400, "Seul un client sondé peut être analysé.")
    f = rep.filtres(u, db, c.DEBUT_TOUT, date.today(), None, l.id)
    x = next((y for y in c.clients(db, f) if y["entree"].id == eid), None)
    if x is None:
        raise HTTPException(400, "Ce client n'a aucun indicateur alarmant.")
    return x


@router.get("/entrees/{eid}")
def entree(eid: int, db: Session = Depends(get_db), u: Utilisateur = Depends(lecteurs)):
    """Indicateurs alarmants du client, analyses déjà faites et arborescences à proposer."""
    x = _entree(db, u, eid)
    noms = {y.id: y.nom for y in db.scalars(select(Utilisateur))}
    cid = x["lancement"].campagne_id
    indicateurs = sorted(set(x["alarmes"]) | set(x["analyses"]))
    return {**_client(db, u, x), "indicateurs": [
        {"indicateur": ind, "categorie": x["alarmes"].get(ind, (None,))[0],
         "libelle": c.CATEGORIES[x["alarmes"][ind][0]][1] if ind in x["alarmes"] else c.LIBELLES_INDICATEURS[ind],
         "valeur": x["alarmes"][ind][1] if ind in x["alarmes"] else x["analyses"][ind].valeur,
         "analyse": _analyse(x["analyses"][ind], noms) if ind in x["analyses"] else None,
         "arbre": c.arbre(db, cid, ind)} for ind in indicateurs]}


class AnalyseIn(BaseModel):
    indicateur: str
    options: list[int] = []
    commentaire: str
    action: str | None = None


@router.post("/entrees/{eid}/analyses")
def analyser(eid: int, data: AnalyseIn, db: Session = Depends(get_db), u: Utilisateur = Depends(analystes)):
    x = _entree(db, u, eid)
    if data.indicateur not in x["alarmes"]:
        raise HTTPException(400, "Cet indicateur n'est pas alarmant pour ce client.")
    if data.indicateur in x["analyses"]:
        raise HTTPException(409, "Cet indicateur a déjà été analysé : modifiez l'analyse existante.")
    a = c.enregistrer(db, u, eid, x["lancement"].campagne_id, data.indicateur, x["alarmes"][data.indicateur][1],
                      data.options, data.commentaire, data.action)
    db.commit()
    return {"id": a.id}


@router.put("/analyses/{aid}")
def modifier(aid: int, data: AnalyseIn, db: Session = Depends(get_db), u: Utilisateur = Depends(analystes)):
    a = db.get(AnalyseCause, aid)
    if a is None:
        raise HTTPException(404, "Analyse introuvable.")
    x = _entree(db, u, a.entree_id)
    c.enregistrer(db, u, a.entree_id, x["lancement"].campagne_id, a.indicateur, a.valeur, data.options, data.commentaire,
                  data.action, existante=a)
    db.commit()
    return {"id": a.id}


# --- Arborescence --------------------------------------------------------------------------


def _campagne(db: Session, u: Utilisateur, cid: int, gestion: bool) -> Campagne:
    camp = db.get(Campagne, cid)
    if camp is None:
        raise HTTPException(404, "Campagne introuvable.")
    perimetre.verifier_campagne(db, u, camp, gestion=gestion)
    return camp


def _indicateur(ind: str) -> str:
    if ind not in c.INDICATEURS:
        raise HTTPException(400, "Indicateur inconnu : DSAT, NPS ou FCR.")
    return ind


@router.get("/arborescence")
def arborescence(campagne_id: int, indicateur: str, db: Session = Depends(get_db), u: Utilisateur = Depends(voir_arbre)):
    _campagne(db, u, campagne_id, gestion=False)
    return c.arbre(db, campagne_id, _indicateur(indicateur))


@router.get("/arborescences")
def arborescences(db: Session = Depends(get_db), u: Utilisateur = Depends(voir_arbre)):
    """Arborescences existantes du périmètre (pour « Copier depuis… ») avec leur nombre d'options."""
    visibles = perimetre.campagnes_visibles(db, u)
    stmt = (select(CauseOption.campagne_id, CauseOption.indicateur, func.count()).group_by(CauseOption.campagne_id,
                                                                                         CauseOption.indicateur))
    noms = {x.id: x.nom for x in db.scalars(select(Campagne))}
    return [{"campagne_id": cid, "campagne": noms.get(cid), "indicateur": ind, "options": n}
            for cid, ind, n in db.execute(stmt) if visibles is None or cid in visibles]


class OptionIn(BaseModel):
    campagne_id: int
    indicateur: str
    parent_id: int | None = None
    libelle: str


def _libelle(db: Session, campagne_id: int, indicateur: str, parent_id: int | None, libelle: str, sauf: int | None = None):
    libelle = (libelle or "").strip()
    if not libelle:
        raise HTTPException(400, "Le libellé est obligatoire.")
    freres = [o for o in c.options(db, campagne_id, indicateur) if o.parent_id == parent_id and o.id != sauf]
    if any(o.libelle.casefold() == libelle.casefold() for o in freres):
        raise HTTPException(409, f"« {libelle} » existe déjà à ce niveau.")
    return libelle[:200], freres


@router.post("/options")
def ajouter_option(data: OptionIn, db: Session = Depends(get_db), u: Utilisateur = Depends(parametreurs)):
    _campagne(db, u, data.campagne_id, gestion=True)
    ind = _indicateur(data.indicateur)
    niveau = 1
    if data.parent_id is not None:
        p = db.get(CauseOption, data.parent_id)
        if p is None or p.campagne_id != data.campagne_id or p.indicateur != ind:
            raise HTTPException(400, "Option parente introuvable dans cette arborescence.")
        if p.niveau >= c.NIVEAUX:
            raise HTTPException(400, f"L'arborescence a {c.NIVEAUX} niveaux au plus.")
        niveau = p.niveau + 1
    libelle, freres = _libelle(db, data.campagne_id, ind, data.parent_id, data.libelle)
    o = CauseOption(campagne_id=data.campagne_id, indicateur=ind, parent_id=data.parent_id, niveau=niveau, libelle=libelle,
                    ordre=max((x.ordre for x in freres), default=0) + 1)
    db.add(o)
    db.flush()
    journaliser(db, u.id, "cause.option.ajouter", f"campagne:{data.campagne_id}",
                apres={"indicateur": ind, "niveau": niveau, "libelle": libelle})
    db.commit()
    return {"id": o.id, "niveau": niveau}


class RenommerIn(BaseModel):
    libelle: str


@router.patch("/options/{oid}")
def renommer_option(oid: int, data: RenommerIn, db: Session = Depends(get_db), u: Utilisateur = Depends(parametreurs)):
    o = db.get(CauseOption, oid)
    if o is None:
        raise HTTPException(404, "Option introuvable.")
    _campagne(db, u, o.campagne_id, gestion=True)
    libelle, _ = _libelle(db, o.campagne_id, o.indicateur, o.parent_id, data.libelle, sauf=o.id)
    journaliser(db, u.id, "cause.option.renommer", f"campagne:{o.campagne_id}", avant={"libelle": o.libelle},
                apres={"libelle": libelle})
    o.libelle = libelle
    db.commit()
    return {"ok": True}


@router.delete("/options/{oid}")
def supprimer_option(oid: int, db: Session = Depends(get_db), u: Utilisateur = Depends(parametreurs)):
    """Supprime l'option et celles qui en dépendent. Les analyses déjà faites gardent leurs libellés."""
    o = db.get(CauseOption, oid)
    if o is None:
        raise HTTPException(404, "Option introuvable.")
    _campagne(db, u, o.campagne_id, gestion=True)
    cid, avant = o.campagne_id, {"indicateur": o.indicateur, "niveau": o.niveau, "libelle": o.libelle}
    n = c.supprimer_option(db, o)
    journaliser(db, u.id, "cause.option.supprimer", f"campagne:{cid}", avant={**avant, "options": n})
    db.commit()
    return {"supprimees": n}


class DeplacerIn(BaseModel):
    parent_id: int | None = None


@router.put("/options/{oid}/deplacer")
def deplacer_option(oid: int, data: DeplacerIn, db: Session = Depends(get_db), u: Utilisateur = Depends(parametreurs)):
    """Glisser-déposer : l'option et sa branche passent sous une autre option, ou au niveau 1."""
    o = db.get(CauseOption, oid)
    if o is None:
        raise HTTPException(404, "Option introuvable.")
    _campagne(db, u, o.campagne_id, gestion=True)
    parent = db.get(CauseOption, data.parent_id) if data.parent_id is not None else None
    if data.parent_id is not None and parent is None:
        raise HTTPException(404, "Option de destination introuvable.")
    avant = {"parent_id": o.parent_id, "niveau": o.niveau}
    n = c.deplacer(db, o, parent)
    journaliser(db, u.id, "cause.option.deplacer", f"campagne:{o.campagne_id}", avant={"libelle": o.libelle, **avant},
                apres={"parent_id": o.parent_id, "niveau": o.niveau, "options": n})
    db.commit()
    return {"deplacees": n, "niveau": o.niveau}


class CopieIn(BaseModel):
    source_campagne_id: int
    source_indicateur: str
    campagne_id: int
    indicateur: str


@router.post("/arborescence/copier")
def copier(data: CopieIn, db: Session = Depends(get_db), u: Utilisateur = Depends(parametreurs)):
    _campagne(db, u, data.source_campagne_id, gestion=False)
    _campagne(db, u, data.campagne_id, gestion=True)
    n = c.copier(db, (data.source_campagne_id, _indicateur(data.source_indicateur)),
                 (data.campagne_id, _indicateur(data.indicateur)))
    journaliser(db, u.id, "cause.arborescence.copier", f"campagne:{data.campagne_id}",
                apres={"indicateur": data.indicateur, "source": f"{data.source_campagne_id}/{data.source_indicateur}",
                       "options": n})
    db.commit()
    return {"copiees": n}
