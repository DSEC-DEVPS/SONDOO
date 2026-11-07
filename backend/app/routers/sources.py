from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from pydantic import BaseModel
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from ..config import get_settings
from ..db import get_db
from ..models import TABLES_SOURCES, TYPES_SOURCE, CorrespondanceColonne, ImportLot, Utilisateur
from ..security import exiger
from ..services import sources
from ..services.audit import journaliser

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
    if type_source and type_source not in TYPES_SOURCE:
        raise HTTPException(400, "Type de source inconnu.")
    lot = sources.charger(db, fichier.filename, await fichier.read(), "televersement", u.id, type_source or None)
    return _lot(lot)


@router.post("/scruter")
def scruter(db: Session = Depends(get_db), _=Depends(exiger("admin", "gestionnaire", "responsable"))):
    """Lecture immédiate du dossier partagé (en plus de la lecture planifiée)."""
    return [_lot(l) for l in sources.scruter_dossier(db, get_settings().dossier_partage)]


@router.get("/volumes")
def volumes(db: Session = Depends(get_db), _=Depends(acces)):
    """Nombre de lignes par table et par jour (14 derniers jours), pour le contrôle de complétude."""
    res = {}
    colonnes_date = {"creation": "cree_le", "cloture": "modifie_le", "digital": "cree_le", "email": "cree_le",
                     "dimelo": "created_at", "svi": "date_debut"}
    for t, table in TABLES_SOURCES.items():
        col = getattr(table, colonnes_date[t])
        total = db.scalar(select(func.count()).select_from(table))
        jours = db.execute(select(func.date(col), func.count()).group_by(func.date(col))
                           .order_by(func.date(col).desc()).limit(14)).all()
        res[t] = {"total": total, "par_jour": [{"jour": str(j), "lignes": n} for j, n in jours if j]}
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
