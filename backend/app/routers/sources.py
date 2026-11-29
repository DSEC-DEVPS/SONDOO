import re
from datetime import datetime

import pandas as pd
from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from pydantic import BaseModel
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from ..db import get_db
from ..models import (
    TABLES_SOURCES,
    TYPES_SOURCE,
    CorrespondanceColonne,
    ImportLot,
    ModeleCampagne,
    ModeleVersion,
    SrcGenerique,
    TypeSource,
    Utilisateur,
)
from ..security import exiger
from ..services import sources
from ..services.audit import dossier_partage, journaliser

router = APIRouter(prefix="/api/sources", tags=["données sources"])
acces = exiger("admin", "gestionnaire", "responsable")


def _lot(l: ImportLot) -> dict:
    return {"id": l.id, "nom_fichier": l.nom_fichier, "type_source": l.type_source, "origine": l.origine,
            "statut": l.statut, "charge_le": l.charge_le, "lignes_lues": l.lignes_lues, "nouvelles": l.nouvelles,
            "deja_presentes": l.deja_presentes, "rejetees": l.rejetees, "erreurs": l.erreurs}


@router.get("/lots")
def lots(db: Session = Depends(get_db), _=Depends(acces)):
    return [_lot(l) for l in db.scalars(select(ImportLot).order_by(ImportLot.id.desc()).limit(200))]


@router.post("/televerser")
async def televerser(fichier: UploadFile = File(...), type_source: str | None = Form(None),
                     db: Session = Depends(get_db), u: Utilisateur = Depends(acces)):
    if type_source:
        ts = db.get(TypeSource, type_source)
        if ts is None or not ts.actif:
            raise HTTPException(400, "Source inconnue ou désactivée.")
    lot = sources.charger(db, fichier.filename, await fichier.read(), "televersement", u.id, type_source or None)
    return _lot(lot)


@router.post("/scruter")
def scruter(db: Session = Depends(get_db), _=Depends(exiger("admin", "gestionnaire", "responsable"))):
    """Lecture immédiate du dossier partagé (en plus de la lecture planifiée)."""
    return [_lot(l) for l in sources.scruter_dossier(db, dossier_partage(db)["chemin"])]


@router.get("/volumes")
def volumes(db: Session = Depends(get_db), _=Depends(acces)):
    """Nombre de lignes par source et par jour (14 derniers jours), pour le contrôle de complétude."""
    res = {}
    colonnes_date = {"creation": "cree_le", "cloture": "modifie_le", "digital": "cree_le", "email": "cree_le",
                     "dimelo": "created_at", "svi": "date_debut"}
    for t, table in TABLES_SOURCES.items():
        col = getattr(table, colonnes_date[t])
        total = db.scalar(select(func.count()).select_from(table))
        jours = db.execute(select(func.date(col), func.count()).group_by(func.date(col))
                           .order_by(func.date(col).desc()).limit(14)).all()
        res[t] = {"total": total, "par_jour": [{"jour": str(j), "lignes": n} for j, n in jours if j]}
    for ts in db.scalars(select(TypeSource).where(TypeSource.systeme.is_(False))):
        base = select(SrcGenerique).where(SrcGenerique.type_source == ts.code).subquery()
        total = db.scalar(select(func.count()).select_from(base))
        jour = func.date(base.c.date_ref)
        jours = db.execute(select(jour, func.count()).group_by(jour).order_by(jour.desc()).limit(14)).all()
        res[ts.code] = {"total": total, "par_jour": [{"jour": str(j), "lignes": n} for j, n in jours if j]}
    return res


class Correspondance(BaseModel):
    colonne: str
    libelle_export: str


@router.get("/correspondances/{type_source}")
def lire_correspondances(type_source: str, db: Session = Depends(get_db), _=Depends(acces)):
    if type_source not in TYPES_SOURCE:
        raise HTTPException(404, "Type de source inconnu.")
    return [{"colonne": c, "libelle_export": l, "defaut": sources.COLONNES_DEFAUT[type_source][c]}
            for c, l in sources.correspondances(db, type_source).items()]


@router.put("/correspondances/{type_source}")
def ecrire_correspondances(type_source: str, data: list[Correspondance], db: Session = Depends(get_db),
                           u: Utilisateur = Depends(exiger("admin", "responsable"))):
    if type_source not in TYPES_SOURCE:
        raise HTTPException(404, "Type de source inconnu.")
    avant = sources.correspondances(db, type_source)
    db.execute(delete(CorrespondanceColonne).where(CorrespondanceColonne.type_source == type_source))
    for c in data:
        if c.colonne in sources.COLONNES_DEFAUT[type_source]:
            db.add(CorrespondanceColonne(type_source=type_source, colonne=c.colonne, libelle_export=c.libelle_export))
    journaliser(db, u.id, "sources.correspondance", f"source:{type_source}", avant=avant,
                apres={c.colonne: c.libelle_export for c in data})
    db.commit()
    return lire_correspondances(type_source, db)


# --- Catalogue des sources (déclaration sans code) ---------------------------------------------

gestion = exiger("admin", "responsable")
_CODE = re.compile(r"^[a-z][a-z0-9_]{1,29}$")
_CLE = re.compile(r"^[a-z_][a-z0-9_]*$")


def _utilisations(db: Session) -> dict[str, list[str]]:
    """Modèles (version publiée ou brouillon) qui utilisent chaque source."""
    res: dict[str, list[str]] = {}
    for m, v in db.execute(select(ModeleCampagne, ModeleVersion).join(ModeleVersion, ModeleVersion.modele_id == ModeleCampagne.id)
                           .where(ModeleVersion.statut.in_(("publie", "brouillon")))):
        d = v.definition or {}
        codes = {s.get("source") for s in d.get("sources") or []} | ({d["jointure"]["source"]} if d.get("jointure") else set())
        for c in codes:
            if m.nom not in res.setdefault(c, []):
                res[c].append(m.nom)
    return res


def _ts(db: Session, t: TypeSource, utilisations: dict | None = None) -> dict:
    colonnes = t.colonnes or []
    if t.systeme:
        libelles = sources.correspondances(db, t.code)
        colonnes = [{**c, "libelle": libelles.get(c["cle"], c["libelle"])} for c in colonnes]
        signature = t.signature
    else:
        signature = t.signature
    return {"code": t.code, "nom": t.nom, "description": t.description, "systeme": t.systeme, "actif": t.actif,
            "colonnes": colonnes, "colonne_numero": t.colonne_numero, "colonnes_date": t.colonnes_date or [],
            "signature": signature, "mots_nom_fichier": t.mots_nom_fichier or [],
            "utilisee_par": (utilisations or {}).get(t.code, [])}


@router.get("/types")
def types(db: Session = Depends(get_db), _=Depends(acces)):
    u = _utilisations(db)
    return [_ts(db, t, u) for t in sources.catalogue(db, actifs=False)]


class ColonneIn(BaseModel):
    cle: str
    libelle: str
    type: str = "texte"


class TypeSourceIn(BaseModel):
    code: str | None = None
    nom: str
    description: str | None = None
    colonnes: list[ColonneIn]
    colonne_numero: str | None = None
    colonnes_date: list[str]
    signature: list[str]
    mots_nom_fichier: list[str] = []


def _verifier_type(db: Session, data: TypeSourceIn, code: str, existant: TypeSource | None) -> list[str]:
    erreurs = []
    if not data.nom.strip():
        erreurs.append("Donnez un nom à la source.")
    elif db.scalar(select(TypeSource).where(TypeSource.nom == data.nom.strip(), TypeSource.code != code)):
        erreurs.append("Une source porte déjà ce nom.")
    cles, libelles = set(), set()
    for c in data.colonnes:
        if not _CLE.match(c.cle):
            erreurs.append(f"Nom interne invalide : « {c.cle} » (minuscules, chiffres et _, sans accent).")
        if c.cle in cles:
            erreurs.append(f"Le nom interne « {c.cle} » est utilisé deux fois.")
        if not c.libelle.strip():
            erreurs.append(f"La colonne « {c.cle} » n'a pas de libellé.")
        if sources.libelle_court(c.libelle) in libelles:
            erreurs.append(f"Le libellé « {c.libelle} » est utilisé deux fois.")
        if c.type not in sources.TYPES_COLONNE:
            erreurs.append(f"Type inconnu pour « {c.cle} ».")
        cles.add(c.cle)
        libelles.add(sources.libelle_court(c.libelle))
    if not data.colonnes:
        erreurs.append("Déclarez au moins une colonne.")
    types_ = {c.cle: c.type for c in data.colonnes}
    if data.colonne_numero is not None and types_.get(data.colonne_numero) != "numero":
        erreurs.append("La colonne du numéro client doit être une colonne de type « numéro ».")
    if not data.colonnes_date or any(types_.get(c) != "date" for c in data.colonnes_date):
        erreurs.append("Choisissez la ou les colonnes de date qui donnent la date de référence d'une ligne.")
    if not data.signature or any(sources.libelle_court(x) not in libelles for x in data.signature):
        erreurs.append("La reconnaissance du fichier repose sur des libellés de colonnes déclarées : choisissez-en au moins un.")
    if existant is not None:
        # Les colonnes déjà utilisées par un modèle ou déjà chargées ne peuvent pas disparaître
        retirees = {c["cle"] for c in existant.colonnes or []} - cles
        if retirees and db.scalar(select(func.count()).select_from(SrcGenerique).where(SrcGenerique.type_source == code)):
            erreurs.append("Des lignes de cette source sont déjà chargées : on peut ajouter des colonnes, pas en retirer "
                           f"({', '.join(sorted(retirees))}).")
    sig = {sources.libelle_court(x) for x in data.signature}
    for t in sources.catalogue(db):
        if t.code != code and {sources.libelle_court(x) for x in t.signature or []} == sig and not data.mots_nom_fichier:
            erreurs.append(f"La source « {t.nom} » se reconnaît aux mêmes en-têtes : ajoutez un en-tête à la signature, "
                           "ou des mots du nom de fichier pour les départager.")
    return erreurs


@router.post("/types")
def declarer(data: TypeSourceIn, db: Session = Depends(get_db), u: Utilisateur = Depends(gestion)):
    code = (data.code or "").strip().lower() or re.sub(r"[^a-z0-9]+", "_", _sans_accents(data.nom).lower()).strip("_")[:30]
    if not _CODE.match(code):
        raise HTTPException(400, "Code invalide : minuscules, chiffres et _, 2 à 30 caractères, commençant par une lettre.")
    if db.get(TypeSource, code):
        raise HTTPException(409, f"Le code « {code} » est déjà pris.")
    erreurs = _verifier_type(db, data, code, None)
    if erreurs:
        raise HTTPException(400, " ".join(dict.fromkeys(erreurs)))
    t = TypeSource(code=code, nom=data.nom.strip(), description=data.description, systeme=False, actif=True,
                   colonnes=[c.model_dump() for c in data.colonnes], colonne_numero=data.colonne_numero,
                   colonnes_date=data.colonnes_date, signature=data.signature,
                   mots_nom_fichier=[m.strip() for m in data.mots_nom_fichier if m.strip()], cree_par=u.id)
    db.add(t)
    journaliser(db, u.id, "source.declaration", f"source:{code}", apres=_ts(db, t))
    db.commit()
    return _ts(db, t, _utilisations(db))


@router.put("/types/{code}")
def modifier_type(code: str, data: TypeSourceIn, db: Session = Depends(get_db), u: Utilisateur = Depends(gestion)):
    t = db.get(TypeSource, code)
    if t is None:
        raise HTTPException(404, "Source inconnue.")
    if t.systeme:
        raise HTTPException(400, "Les sources du système se paramètrent dans « Colonnes des exports ».")
    erreurs = _verifier_type(db, data, code, t)
    if erreurs:
        raise HTTPException(400, " ".join(dict.fromkeys(erreurs)))
    avant = _ts(db, t)
    t.nom, t.description = data.nom.strip(), data.description
    t.colonnes = [c.model_dump() for c in data.colonnes]
    t.colonne_numero, t.colonnes_date, t.signature = data.colonne_numero, data.colonnes_date, data.signature
    t.mots_nom_fichier = [m.strip() for m in data.mots_nom_fichier if m.strip()]
    t.modifie_le = datetime.now()
    journaliser(db, u.id, "source.modification", f"source:{code}", avant=avant, apres=_ts(db, t))
    db.commit()
    return _ts(db, t, _utilisations(db))


class Activation(BaseModel):
    actif: bool


@router.post("/types/{code}/activation")
def activer(code: str, data: Activation, db: Session = Depends(get_db), u: Utilisateur = Depends(gestion)):
    t = db.get(TypeSource, code)
    if t is None:
        raise HTTPException(404, "Source inconnue.")
    if not data.actif:
        if t.systeme:
            raise HTTPException(400, "Une source du système ne se désactive pas.")
        modeles = _utilisations(db).get(code)
        if modeles:
            raise HTTPException(409, f"Source utilisée par : {', '.join(modeles)}. Retirez-la de ces modèles d'abord.")
    t.actif = data.actif
    journaliser(db, u.id, "source.activation" if data.actif else "source.desactivation", f"source:{code}")
    db.commit()
    return _ts(db, t, _utilisations(db))


def _sans_accents(texte: str) -> str:
    import unicodedata
    return "".join(c for c in unicodedata.normalize("NFD", texte) if unicodedata.category(c) != "Mn")


def _deviner_type(serie: pd.Series, entete: str) -> str:
    v = serie.dropna().astype(str).str.strip()
    v = v[v != ""].head(200)
    if v.empty:
        return "texte"
    chiffres = v.str.replace(r"[\s+.\-()]", "", regex=True)
    if re.search(r"num|t[ée]l|appel|mobile|msisdn|ligne", entete, re.I) and (chiffres.str.fullmatch(r"\d{8,13}(0)?").mean() > 0.6):
        return "numero"
    if v.str.match(r"^\d{4}-\d{2}-\d{2}|^\d{1,2}/\d{1,2}/\d{2,4}").mean() > 0.8:
        return "date"
    if v.str.fullmatch(r"-?\d+([.,]\d+)?").mean() > 0.9:
        return "nombre"
    return "texte"


@router.post("/types/analyser")
async def analyser(fichier: UploadFile = File(...), db: Session = Depends(get_db), _=Depends(gestion)):
    """Proposition de déclaration à partir d'un fichier exemple : colonnes, types devinés, source déjà reconnue."""
    contenu = await fichier.read()
    try:
        df = sources.lire_fichier(fichier.filename, contenu)
    except sources.ErreurChargement as e:
        raise HTTPException(400, str(e))
    try:
        reconnue = sources.reconnaitre(db, fichier.filename, list(df.columns))
    except sources.ErreurChargement:
        reconnue = None
    colonnes, cles = [], set()
    for entete in df.columns:
        base = re.sub(r"[^a-z0-9]+", "_", _sans_accents(sources.libelle_court(entete))).strip("_") or "colonne"
        if base[0].isdigit():
            base = f"c_{base}"
        cle, k = base[:50], 2
        while cle in cles:
            cle, k = f"{base[:46]}_{k}", k + 1
        cles.add(cle)
        colonnes.append({"cle": cle, "libelle": entete, "type": _deviner_type(df[entete], entete),
                         "exemples": [str(x) for x in df[entete].dropna().astype(str).head(3)]})
    numero = next((c["cle"] for c in colonnes if c["type"] == "numero"), None)
    dates = [c["cle"] for c in colonnes if c["type"] == "date"][:1]
    return {"lignes": len(df), "deja_reconnue": reconnue, "colonnes": colonnes, "colonne_numero": numero,
            "colonnes_date": dates, "signature": [c["libelle"] for c in colonnes[:3]]}
