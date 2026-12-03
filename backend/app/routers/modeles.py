"""Modèles de campagne : catalogue, brouillon, publication et aperçu à blanc (sans rien enregistrer)."""
import copy
import random
from datetime import date, datetime

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..db import get_db
from ..engine import pipeline as pl
from ..models import Campagne, ModeleCampagne, ModeleVersion, Utilisateur
from ..security import permission
from ..services import constitution as cons
from ..services import modeles as mod
from ..services import perimetre
from ..services import sources
from ..services.audit import journaliser

router = APIRouter(prefix="/api/modeles", tags=["modèles de campagne"])
gestion = permission("modeles.gerer")
lecture = permission("modeles.consulter")

DEFINITION_VIDE = {
    "sources": [], "completude": {"mode": "chaque"}, "date_par_defaut": "veille", "jointure": None, "champs": {},
    "decoupage": {"type": "regles", "regles": [], "defaut": {"ligne": "Toutes"}}, "filtres": [],
    "donnees": {"date_ticket": {"date_jj": {"colonnes": []}}},
    "dedoublonnage": "numero", "unicite": "numero", "dimensionnement": {"strategie": "volume"}, "bases": None,
    "entonnoir": {"chargement": "Lignes chargées pour la date", "detail_chargement": True, "selection": "Après sélection"},
    "parametres": [],
}


def _v(v: ModeleVersion | None) -> dict | None:
    if v is None:
        return None
    return {"id": v.id, "numero": v.numero, "statut": v.statut, "definition": v.definition, "commentaire": v.commentaire,
            "cree_le": v.cree_le, "publiee_le": v.publiee_le}


def _m(db: Session, m: ModeleCampagne, detail: bool = False) -> dict:
    publiee = mod.version_publiee(db, m.id)
    brouillon = db.scalar(select(ModeleVersion).where(ModeleVersion.modele_id == m.id, ModeleVersion.statut == "brouillon"))
    campagnes = [{"id": c.id, "nom": c.nom, "actif": c.actif} for c in
                 db.scalars(select(Campagne).where(Campagne.modele_id == m.id).order_by(Campagne.nom))]
    d = {"id": m.id, "code": m.code, "nom": m.nom, "description": m.description, "systeme": m.systeme, "actif": m.actif,
         "publiee": _v(publiee) if detail else ({"id": publiee.id, "numero": publiee.numero} if publiee else None),
         "brouillon": _v(brouillon) if detail else ({"id": brouillon.id, "numero": brouillon.numero} if brouillon else None),
         "campagnes": campagnes,
         "capacites": mod.capacites(publiee.definition) if publiee else None}
    if detail:
        d["versions"] = [{"id": v.id, "numero": v.numero, "statut": v.statut, "commentaire": v.commentaire,
                          "cree_le": v.cree_le, "publiee_le": v.publiee_le} for v in
                         db.scalars(select(ModeleVersion).where(ModeleVersion.modele_id == m.id).order_by(ModeleVersion.numero.desc()))]
    return d


def _modele(db: Session, mid: int) -> ModeleCampagne:
    m = db.get(ModeleCampagne, mid)
    if m is None:
        raise HTTPException(404, "Modèle introuvable.")
    return m


def _version(db: Session, vid: int) -> ModeleVersion:
    v = db.get(ModeleVersion, vid)
    if v is None:
        raise HTTPException(404, "Version introuvable.")
    return v


@router.get("/catalogue")
def catalogue(db: Session = Depends(get_db), _=Depends(lecture)):
    """Ce que l'éditeur propose : sources et leurs colonnes, stratégies, opérateurs, types de paramètres."""
    src = []
    for t in sources.catalogue(db, actifs=False):
        libelles = sources.correspondances(db, t.code) if t.systeme else {}
        src.append({"code": t.code, "nom": t.nom, "systeme": t.systeme, "actif": t.actif,
                    "colonnes": [{**c, "libelle": libelles.get(c["cle"], c["libelle"])} for c in t.colonnes or []],
                    "colonnes_date": t.colonnes_date or []})
    return {"sources": src, "strategies": [{"code": k, "libelle": v} for k, v in mod.STRATEGIES.items()],
            "operateurs": list(pl.OPERATEURS), "types_parametre": list(mod.TYPES_PARAMETRE)}


@router.get("")
def lister(db: Session = Depends(get_db), _=Depends(lecture)):
    return [_m(db, m) for m in db.scalars(select(ModeleCampagne).order_by(ModeleCampagne.systeme.desc(), ModeleCampagne.id))]


@router.get("/{mid}")
def fiche(mid: int, db: Session = Depends(get_db), _=Depends(lecture)):
    return _m(db, _modele(db, mid), detail=True)


class ModeleIn(BaseModel):
    nom: str
    description: str | None = None
    copie_de: int | None = None


@router.post("")
def creer(data: ModeleIn, db: Session = Depends(get_db), u: Utilisateur = Depends(gestion)):
    """Nouveau modèle, vide ou copié d'un autre (sa version publiée, sinon son brouillon), en brouillon."""
    nom = data.nom.strip()
    if not nom:
        raise HTTPException(400, "Donnez un nom au modèle.")
    if db.scalar(select(ModeleCampagne).where(ModeleCampagne.nom == nom)):
        raise HTTPException(409, "Un modèle porte déjà ce nom.")
    definition = copy.deepcopy(DEFINITION_VIDE)
    if data.copie_de:
        source = _modele(db, data.copie_de)
        v = mod.version_publiee(db, source.id) or db.scalar(
            select(ModeleVersion).where(ModeleVersion.modele_id == source.id).order_by(ModeleVersion.numero.desc()).limit(1))
        if v:
            definition = copy.deepcopy(v.definition)
    base = "".join(ch if ch.isalnum() else "_" for ch in nom.lower())[:30].strip("_") or "modele"
    code, k = base, 2
    while db.scalar(select(ModeleCampagne).where(ModeleCampagne.code == code)):
        code, k = f"{base[:27]}_{k}", k + 1
    m = ModeleCampagne(code=code, nom=nom, description=data.description, systeme=False, cree_par=u.id)
    db.add(m)
    db.flush()
    db.add(ModeleVersion(modele_id=m.id, numero=1, statut="brouillon", definition=definition, cree_par=u.id,
                         commentaire=f"Copie de « {db.get(ModeleCampagne, data.copie_de).nom} »" if data.copie_de else None))
    journaliser(db, u.id, "modele.creation", f"modele:{m.id}", apres={"nom": nom, "copie_de": data.copie_de})
    db.commit()
    return _m(db, m, detail=True)


class ModeleMaj(BaseModel):
    nom: str
    description: str | None = None
    actif: bool = True


@router.put("/{mid}")
def modifier(mid: int, data: ModeleMaj, db: Session = Depends(get_db), u: Utilisateur = Depends(gestion)):
    m = _modele(db, mid)
    if db.scalar(select(ModeleCampagne).where(ModeleCampagne.nom == data.nom.strip(), ModeleCampagne.id != mid)):
        raise HTTPException(409, "Un modèle porte déjà ce nom.")
    if not data.actif and db.scalar(select(Campagne).where(Campagne.modele_id == mid, Campagne.actif.is_(True)).limit(1)):
        raise HTTPException(409, "Des campagnes actives utilisent ce modèle : désactivez-les ou changez leur modèle d'abord.")
    avant = {"nom": m.nom, "description": m.description, "actif": m.actif}
    m.nom, m.description, m.actif = data.nom.strip(), data.description, data.actif
    journaliser(db, u.id, "modele.modification", f"modele:{mid}", avant=avant, apres=data.model_dump())
    db.commit()
    return _m(db, m, detail=True)


@router.post("/{mid}/brouillon")
def nouveau_brouillon(mid: int, db: Session = Depends(get_db), u: Utilisateur = Depends(gestion)):
    m = _modele(db, mid)
    if db.scalar(select(ModeleVersion).where(ModeleVersion.modele_id == mid, ModeleVersion.statut == "brouillon")):
        raise HTTPException(409, "Un brouillon est déjà en cours pour ce modèle.")
    publiee = mod.version_publiee(db, mid)
    numero = (db.scalar(select(func.max(ModeleVersion.numero)).where(ModeleVersion.modele_id == mid)) or 0) + 1
    v = ModeleVersion(modele_id=mid, numero=numero, statut="brouillon",
                      definition=copy.deepcopy(publiee.definition if publiee else DEFINITION_VIDE), cree_par=u.id)
    db.add(v)
    db.commit()
    return _m(db, m, detail=True)


class DefinitionIn(BaseModel):
    definition: dict
    commentaire: str | None = None


@router.put("/versions/{vid}")
def enregistrer(vid: int, data: DefinitionIn, db: Session = Depends(get_db), u: Utilisateur = Depends(gestion)):
    """Un brouillon s'enregistre même incomplet ; les erreurs sont renvoyées et bloquent seulement la publication."""
    v = _version(db, vid)
    if v.statut != "brouillon":
        raise HTTPException(409, "Seul un brouillon se modifie : créez un nouveau brouillon.")
    v.definition, v.commentaire = data.definition, data.commentaire
    db.commit()
    return {**_v(v), "erreurs": mod.verifier(db, data.definition)}


@router.get("/versions/{vid}/verifier")
def verifier(vid: int, db: Session = Depends(get_db), _=Depends(lecture)):
    return {"erreurs": mod.verifier(db, _version(db, vid).definition)}


@router.post("/versions/{vid}/publier")
def publier(vid: int, db: Session = Depends(get_db), u: Utilisateur = Depends(gestion)):
    """La version publiée sert aux lancements calculés ensuite ; ceux déjà calculés gardent leur définition."""
    v = _version(db, vid)
    if v.statut != "brouillon":
        raise HTTPException(409, "Seul un brouillon se publie.")
    erreurs = mod.verifier(db, v.definition)
    if erreurs:
        raise HTTPException(400, "Le modèle n'est pas cohérent : " + " ".join(erreurs))
    for ancienne in db.scalars(select(ModeleVersion).where(ModeleVersion.modele_id == v.modele_id,
                                                           ModeleVersion.statut == "publie")):
        ancienne.statut = "archive"
    v.statut, v.publiee_par, v.publiee_le = "publie", u.id, datetime.now()
    journaliser(db, u.id, "modele.publication", f"modele:{v.modele_id}/version:{v.numero}", apres={"version": v.numero})
    db.commit()
    return _m(db, _modele(db, v.modele_id), detail=True)


@router.delete("/versions/{vid}")
def abandonner(vid: int, db: Session = Depends(get_db), u: Utilisateur = Depends(gestion)):
    v = _version(db, vid)
    if v.statut != "brouillon":
        raise HTTPException(409, "Seul un brouillon s'abandonne.")
    if not mod.version_publiee(db, v.modele_id):
        raise HTTPException(409, "C'est la seule version de ce modèle : modifiez-la plutôt.")
    db.delete(v)
    db.commit()
    return {"ok": True}


class ApercuIn(BaseModel):
    version_id: int
    campagne_id: int
    date_reference: date | None = None
    capacite: int | None = None
    volume: int | None = None


@router.post("/apercu")
def apercu(data: ApercuIn, db: Session = Depends(get_db), u: Utilisateur = Depends(lecture)):
    """Fait tourner une version (brouillon compris) sur les données d'une campagne et d'une date, sans rien créer."""
    v = _version(db, data.version_id)
    c = db.get(Campagne, data.campagne_id)
    if c is None:
        raise HTTPException(404, "Campagne introuvable.")
    perimetre.verifier_campagne(db, u, c)
    definition = v.definition
    erreurs = mod.verifier(db, definition)
    if erreurs:
        return {"erreurs": erreurs}
    jour = data.date_reference or mod.date_par_defaut(definition)
    inst = cons._instantane(db, c, definition, v)
    if data.capacite is not None:
        inst["parametres_quota"]["capacite"] = data.capacite
    if data.volume is not None:
        inst["parametres_quota"]["volume_oe"] = data.volume
    try:
        retenus, entonnoir, blocages = cons.selectionner(db, definition, inst, jour)
        candidats = cons._nettoyer(db, c, inst, retenus, entonnoir)
        res = cons._quotas(definition, inst, candidats)
    except (pl.ErreurDefinition, mod.ErreurModele, KeyError, TypeError) as e:
        db.rollback()
        return {"erreurs": [f"Le modèle ne s'exécute pas : {e}"]}
    db.rollback()  # aucune écriture : on referme la transaction de lecture
    exemples = random.Random(0).sample(candidats, min(10, len(candidats)))
    return {
        "erreurs": [], "date_reference": jour, "completude": mod.completude(db, definition, jour),
        "entonnoir": entonnoir, "blocages": blocages + res.blocages, "alertes": res.alertes, "capacite": res.capacite,
        "grille": [{"ligne": l.ligne, "echantillon": l.echantillon, "disponible": l.disponible,
                    "quota_calcule": l.quota_calcule, "tout_prendre": l.tout_prendre} for l in res.lignes],
        "exemples": [{"ligne": x["ligne"], "numero": f"{x['numero'][:2]} •• •• {x['numero'][-2:]}", "donnees": x["donnees"]}
                     for x in exemples],
        "reglages": inst["reglages"], "capacites": mod.capacites(definition),
    }
