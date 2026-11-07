"""Module F : tableaux de bord, suivi COPC, verbatims, exports (11), et conservation des données (3.3)."""
from datetime import date, datetime, timedelta
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import FileResponse, Response
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db import get_db
from ..models import Campagne, Entree, Fichier, Lancement, SuiviClient, Utilisateur
from ..security import exiger
from ..services import conservation, fichiers
from ..services import reporting as r
from ..services.audit import journaliser

router = APIRouter(prefix="/api/reporting", tags=["reporting"])
lecteurs = exiger("admin", "gestionnaire", "responsable", "superviseur", "agent", "lecteur")
pilotage = exiger("gestionnaire", "responsable")


def filtres(u: Utilisateur = Depends(lecteurs), db: Session = Depends(get_db), debut: date | None = None,
            fin: date | None = None, campagne_id: int | None = None, lancement_id: int | None = None,
            ligne: str | None = None, service: str | None = None, site: str | None = None, groupe: str | None = None,
            conseiller: str | None = None, motif: str | None = None, canal: str | None = None,
            agent_id: int | None = None) -> r.Filtres:
    """Axes d'analyse (11.2) ; le périmètre du rôle est appliqué côté serveur (section 2)."""
    fin = fin or date.today()
    debut = debut or fin - timedelta(days=29)
    if debut > fin:
        raise HTTPException(400, "La date de début doit précéder la date de fin.")
    f = r.Filtres(debut, fin, campagne_id, lancement_id, ligne, service, site, groupe, conseiller, motif, canal, agent_id)
    if u.role == "agent":
        f.agent_id = u.id
    elif u.role == "superviseur":
        f.agents_autorises = set(db.scalars(select(Utilisateur.id).where(
            Utilisateur.role == "agent", Utilisateur.equipe_id == u.equipe_id)))
    return f


@router.get("/axes")
def axes(f: r.Filtres = Depends(filtres), db: Session = Depends(get_db), u: Utilisateur = Depends(lecteurs)):
    res = r.axes(db, f)
    res["campagnes"] = [{"id": c.id, "nom": c.nom} for c in db.scalars(select(Campagne).order_by(Campagne.id))]
    if u.role in ("admin", "gestionnaire", "responsable", "superviseur", "lecteur"):
        stmt = select(Utilisateur).where(Utilisateur.role == "agent").order_by(Utilisateur.nom)
        if f.agents_autorises is not None:
            stmt = stmt.where(Utilisateur.id.in_(f.agents_autorises))
        res["agents"] = [{"id": a.id, "nom": a.nom} for a in db.scalars(stmt)]
    return res


@router.get("/synthese")
def synthese(f: r.Filtres = Depends(filtres), db: Session = Depends(get_db)):
    return r.synthese(db, f)


@router.get("/serie")
def serie(pas: str = "jour", f: r.Filtres = Depends(filtres), db: Session = Depends(get_db)):
    if pas == "mois":
        if f.agent_id or f.agents_autorises is not None or any(getattr(f, a) for a in (*r.AXES_DONNEES, "ligne", "lancement_id")):
            raise HTTPException(400, "La série mensuelle ne se filtre que par campagne (elle repose sur les agrégats mensuels).")
        return r.serie_mois(db, f"{f.debut:%Y-%m}", f"{f.fin:%Y-%m}", f.campagne_id)
    if (f.fin - f.debut).days > 366:
        raise HTTPException(400, "Une série jour par jour porte sur un an au plus.")
    return r.serie_jours(db, f)


DIMENSIONS = ("campagne", "lancement", "ligne", "service", "site", "groupe", "conseiller", "motif", "canal", "agent")


@router.get("/dimension")
def dimension(dim: str = "campagne", f: r.Filtres = Depends(filtres), db: Session = Depends(get_db)):
    if dim not in DIMENSIONS:
        raise HTTPException(400, "Axe inconnu.")
    return r.par_dimension(db, f, dim)


def _mois(mois: str | None) -> str:
    mois = mois or f"{date.today():%Y-%m}"
    try:
        datetime.strptime(mois, "%Y-%m")
    except ValueError:
        raise HTTPException(400, "Mois attendu au format AAAA-MM.")
    return mois


@router.get("/copc")
def copc(mois: str | None = None, campagne_id: int | None = None, db: Session = Depends(get_db), _=Depends(lecteurs)):
    return r.copc(db, _mois(mois), campagne_id)


@router.get("/productivite")
def productivite(f: r.Filtres = Depends(filtres), db: Session = Depends(get_db)):
    return r.productivite(db, f)


@router.get("/verbatims")
def verbatims(recherche: str | None = None, note: str | None = None, f: r.Filtres = Depends(filtres),
              db: Session = Depends(get_db), u: Utilisateur = Depends(lecteurs)):
    return r.verbatims(db, f, recherche, note, anonyme=u.role == "lecteur")


# --- Export de n'importe quel tableau (F-04) -------------------------------------------


@router.get("/export")
def exporter(vue: str, format: str = "xlsx", dim: str = "campagne", mois: str | None = None, recherche: str | None = None,
             note: str | None = None, pas: str = "jour", f: r.Filtres = Depends(filtres), db: Session = Depends(get_db),
             u: Utilisateur = Depends(lecteurs)):
    if vue == "dimension":
        if dim not in DIMENSIONS:
            raise HTTPException(400, "Axe inconnu.")
        entetes, lignes = fichiers.tableau_indicateurs(dim.capitalize(), "valeur", r.par_dimension(db, f, dim))
    elif vue == "serie":
        data = serie(pas, f, db)
        cle = "mois" if pas == "mois" else "jour"
        entetes, lignes = fichiers.tableau_indicateurs("Mois" if pas == "mois" else "Jour", cle, data)
    elif vue == "copc":
        data = r.copc(db, _mois(mois), f.campagne_id)
        entetes = ["Campagne", "Ligne", "Objectif mensuel", "Sondés du mois", "Atteinte (%)", "Projection fin de mois", "Atteinte projetée (%)"]
        lignes = [[x["campagne"], x["ligne"], x["objectif"], x["sondes"], fichiers.pourcent(x["atteinte"]), x["projection"],
                   fichiers.pourcent(x["atteinte_projetee"])] for x in data]
    elif vue == "productivite":
        data = r.productivite(db, f)
        entetes = ["Agent", "Tentatives", "Sondés", "Heures de présence", "Sondés par heure", "Durée moyenne déclarée (s)", "Issues signalées"]
        lignes = [[p["agent"], p["tentatives"], p["sondes"], p["heures_presence"], p["sondes_par_heure"], p["duree_moyenne_s"], p["signalees"]] for p in data]
    elif vue == "verbatims":
        data = r.verbatims(db, f, recherche, note, anonyme=u.role == "lecteur", limite=100_000)
        entetes = ["Date", "Campagne", "Ligne", "Question", "Verbatim", "Satisfaction", "Agent"]
        lignes = [[v["date"], v["campagne"], v["ligne"], v["question"], v["texte"], v["note"], v["agent"]] for v in data]
    else:
        raise HTTPException(400, "Tableau inconnu.")
    nom = f"SONDOO_{vue}{'_' + dim if vue == 'dimension' else ''}_{f.debut:%Y%m%d}-{f.fin:%Y%m%d}"
    if format == "csv":
        contenu, type_ = fichiers.fichier_csv(entetes, lignes), "text/csv; charset=utf-8"
        nom += ".csv"
    elif format == "xlsx":
        contenu, _ = fichiers.classeur({vue[:31]: (entetes, lignes)})
        type_ = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        nom += ".xlsx"
    else:
        raise HTTPException(400, "Format attendu : xlsx ou csv.")
    return Response(contenu, media_type=type_, headers={"Content-Disposition": f'attachment; filename="{nom}"'})


# --- Clients très insatisfaits (F-06) ---------------------------------------------------


@router.get("/clients")
def clients(statut: str = "ouvert", db: Session = Depends(get_db), _=Depends(pilotage)):
    stmt = (select(SuiviClient, Entree, Lancement).join(Entree, Entree.id == SuiviClient.entree_id)
            .join(Lancement, Lancement.id == Entree.lancement_id).order_by(SuiviClient.id.desc()).limit(500))
    if statut != "tous":
        stmt = stmt.where(SuiviClient.statut == statut)
    noms = {c.id: c.nom for c in db.scalars(select(Campagne))}
    return [{"id": s.id, "entree_id": e.id, "campagne": noms[l.campagne_id], "ligne": e.ligne, "motif": s.motif,
             "donnees": e.donnees, "numero": e.numero, "date": s.cree_le, "statut": s.statut, "action": s.action}
            for s, e, l in db.execute(stmt)]


class Action(BaseModel):
    action: str


@router.post("/clients/{sid}/traiter")
def traiter_client(sid: int, data: Action, db: Session = Depends(get_db), u: Utilisateur = Depends(pilotage)):
    s = db.get(SuiviClient, sid)
    if s is None:
        raise HTTPException(404, "Introuvable.")
    if not data.action.strip():
        raise HTTPException(400, "Indiquez l'action menée.")
    s.statut, s.action, s.traite_par, s.traite_le = "traite", data.action.strip(), u.id, datetime.now()
    journaliser(db, u.id, "client.insatisfait", f"entree:{s.entree_id}", commentaire=s.action)
    db.commit()
    return {"ok": True}


# --- Rapports mensuels (F-05) et fichiers -----------------------------------------------


def _f(x: Fichier) -> dict:
    return {"id": x.id, "type": x.type, "nom": x.nom, "taille": x.taille, "cree_le": x.cree_le, "expire_le": x.expire_le,
            "disponible": bool(x.chemin), "details": x.details}


@router.get("/rapports")
def rapports(db: Session = Depends(get_db), _=Depends(exiger("admin", "gestionnaire", "responsable", "lecteur"))):
    return [_f(x) for x in db.scalars(select(Fichier).where(Fichier.type == "rapport_mensuel").order_by(Fichier.id.desc()))]


class Mois(BaseModel):
    mois: str


@router.post("/rapports")
def generer_rapport(data: Mois, db: Session = Depends(get_db), u: Utilisateur = Depends(exiger("gestionnaire", "responsable"))):
    return _f(fichiers.rapport_mensuel(db, _mois(data.mois), u.id))


@router.get("/fichiers/{fid}")
def telecharger(fid: int, db: Session = Depends(get_db), u: Utilisateur = Depends(lecteurs)):
    x = db.get(Fichier, fid)
    if x is None:
        raise HTTPException(404, "Fichier introuvable.")
    autorises = {"archive": ("admin", "responsable"), "rapport_mensuel": ("admin", "gestionnaire", "responsable", "lecteur")}
    if u.role not in autorises.get(x.type, ()):
        raise HTTPException(403, "Accès refusé.")
    if not x.chemin or not Path(x.chemin).exists():
        raise HTTPException(410, "Ce fichier n'est plus disponible (délai de conservation dépassé).")
    journaliser(db, u.id, "fichier.telechargement", f"fichier:{x.id}")
    db.commit()
    return FileResponse(x.chemin, filename=x.nom)


# --- Conservation des données (3.3) ------------------------------------------------------

conservation_router = APIRouter(prefix="/api/conservation", tags=["conservation"])
gardiens = exiger("admin", "responsable")


@conservation_router.get("/apercu")
def apercu(debut: date, fin: date, campagnes: list[int] = Query(...), db: Session = Depends(get_db), _=Depends(gardiens)):
    return conservation.apercu(db, campagnes, debut, fin)


class ExportIn(BaseModel):
    campagnes: list[int]
    debut: date
    fin: date
    mode: str


@conservation_router.post("/exporter")
def lancer_export(data: ExportIn, db: Session = Depends(get_db), u: Utilisateur = Depends(gardiens)):
    try:
        return _f(conservation.exporter(db, data.campagnes, data.debut, data.fin, data.mode, u.id))
    except conservation.ErreurConservation as e:
        db.rollback()
        raise HTTPException(409, str(e))


@conservation_router.get("/historique")
def historique(db: Session = Depends(get_db), _=Depends(gardiens)):
    return [_f(x) for x in db.scalars(select(Fichier).where(Fichier.type == "archive").order_by(Fichier.id.desc()).limit(200))]
