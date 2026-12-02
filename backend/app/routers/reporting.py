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
from ..security import a as a_droit, permission
from ..services import conservation, fichiers, perimetre, sondages_complets
from ..services import reporting as r
from ..services.audit import journaliser

router = APIRouter(prefix="/api/reporting", tags=["reporting"])
lecteurs = permission("reporting.consulter")
pilotage = permission("reporting.clients")


def _anonyme(db: Session, u: Utilisateur) -> bool:
    """Numéros retirés des verbatims pour qui ne les voit pas ; l'agent garde ceux de ses propres sondages."""
    return u.role != "agent" and not a_droit(db, u, "reporting.voir_numeros")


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
    # Périmètre du site (section 2) : ses campagnes et les lancements qu'il traite
    f.lancements_autorises = perimetre.lancements_visibles(db, u)
    f.campagnes_autorisees = perimetre.campagnes_visibles(db, u)
    f.agents_du_site = perimetre.agents_du_site(db, u) if u.role not in ("agent", "superviseur") else None
    return f


@router.get("/axes")
def axes(f: r.Filtres = Depends(filtres), db: Session = Depends(get_db), u: Utilisateur = Depends(lecteurs)):
    """Listes des filtres en cascade, calculées sur les entrées du périmètre (voir services.reporting.axes)."""
    return r.axes(db, f, agent_impose=u.role == "agent")


@router.get("/synthese")
def synthese(f: r.Filtres = Depends(filtres), db: Session = Depends(get_db)):
    return r.synthese(db, f)


@router.get("/serie")
def serie(pas: str = "jour", f: r.Filtres = Depends(filtres), db: Session = Depends(get_db)):
    if pas == "mois":
        if f.agent_id or f.agents_autorises is not None or any(getattr(f, a) for a in (*r.AXES_DONNEES, "ligne", "lancement_id")):
            raise HTTPException(400, "La série mensuelle ne se filtre que par campagne (elle repose sur les agrégats mensuels).")
        return r.serie_mois(db, f"{f.debut:%Y-%m}", f"{f.fin:%Y-%m}", f.campagne_id, f.campagnes_autorisees)
    if (f.fin - f.debut).days > 366:
        raise HTTPException(400, "Une série jour par jour ou semaine par semaine porte sur un an au plus.")
    return r.serie_semaines(db, f) if pas == "semaine" else r.serie_jours(db, f)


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
def copc(mois: str | None = None, campagne_id: int | None = None, db: Session = Depends(get_db),
         u: Utilisateur = Depends(lecteurs)):
    return r.copc(db, _mois(mois), campagne_id, campagnes=perimetre.campagnes_visibles(db, u))


@router.get("/productivite")
def productivite(f: r.Filtres = Depends(filtres), db: Session = Depends(get_db)):
    return r.productivite(db, f)


@router.get("/verbatims")
def verbatims(recherche: str | None = None, note: str | None = None, f: r.Filtres = Depends(filtres),
              db: Session = Depends(get_db), u: Utilisateur = Depends(lecteurs)):
    return r.verbatims(db, f, recherche, note, anonyme=_anonyme(db, u))


# --- Export de n'importe quel tableau (F-04) -------------------------------------------


@router.get("/export")
def exporter(vue: str, format: str = "xlsx", dim: str = "campagne", mois: str | None = None, recherche: str | None = None,
             note: str | None = None, pas: str = "jour", controles_termines: bool = False, f: r.Filtres = Depends(filtres),
             db: Session = Depends(get_db), u: Utilisateur = Depends(lecteurs)):
    if vue == "sondages_complets":
        return _sondages_complets(f, db, u, format, controles_termines)
    if vue == "tout":
        return _tout(f, db, u, format, recherche, note)
    if vue == "dimension":
        if dim not in DIMENSIONS:
            raise HTTPException(400, "Axe inconnu.")
        entetes, lignes = fichiers.tableau_indicateurs(dim.capitalize(), "valeur", r.par_dimension(db, f, dim))
    elif vue == "serie":
        data = serie(pas, f, db)
        cle = "mois" if pas == "mois" else "jour"
        entetes, lignes = fichiers.tableau_indicateurs("Mois" if pas == "mois" else "Jour", cle, data)
    elif vue == "copc":
        data = r.copc(db, _mois(mois), f.campagne_id, campagnes=f.campagnes_autorisees)
        entetes = ["Campagne", "Ligne", "Objectif mensuel", "Sondés du mois", "Atteinte (%)", "Projection fin de mois", "Atteinte projetée (%)"]
        lignes = [[x["campagne"], x["ligne"], x["objectif"], x["sondes"], fichiers.pourcent(x["atteinte"]), x["projection"],
                   fichiers.pourcent(x["atteinte_projetee"])] for x in data]
    elif vue == "productivite":
        data = r.productivite(db, f)
        entetes = ["Agent", "Tentatives", "Sondés", "Heures de présence", "Sondés par heure", "Durée moyenne déclarée (s)", "Issues signalées"]
        lignes = [[p["agent"], p["tentatives"], p["sondes"], p["heures_presence"], p["sondes_par_heure"], p["duree_moyenne_s"], p["signalees"]] for p in data]
    elif vue == "verbatims":
        data = r.verbatims(db, f, recherche, note, anonyme=_anonyme(db, u), limite=100_000)
        entetes = ["Date", "Campagne", "Ligne", "Question", "Verbatim", "CSAT", "NPS", "FCR", "Agent"]
        lignes = [[v["date"], v["campagne"], v["ligne"], v["question"], v["texte"], v["csat"], v["nps"], v["fcr"], v["agent"]] for v in data]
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


LIBELLES_DIMENSIONS = {"campagne": "Campagne", "lancement": "Lancement", "ligne": "Ligne", "service": "Service", "site": "Site",
                       "groupe": "Groupe", "conseiller": "Conseiller", "motif": "Motif", "canal": "Canal", "agent": "Agent"}


def _filtres_appliques(db: Session, f: r.Filtres) -> list[list]:
    lignes = [["Période", f"du {f.debut:%d/%m/%Y} au {f.fin:%d/%m/%Y}"]]
    p = f.precedente()
    lignes.append(["Période de comparaison", f"du {p.debut:%d/%m/%Y} au {p.fin:%d/%m/%Y}"])
    if f.campagne_id:
        c = db.get(Campagne, f.campagne_id)
        lignes.append(["Campagne", c.nom if c else f.campagne_id])
    if f.lancement_id:
        lignes.append(["Lancement", f"#{f.lancement_id}"])
    if f.agent_id:
        a = db.get(Utilisateur, f.agent_id)
        lignes.append(["Agent sondeur", a.nom if a else f.agent_id])
    for cle in ("ligne", *r.AXES_DONNEES):
        if getattr(f, cle):
            lignes.append([LIBELLES_DIMENSIONS.get(cle, cle.capitalize()), getattr(f, cle)])
    return lignes


def _tout(f: r.Filtres, db: Session, u: Utilisateur, format: str, recherche: str | None, note: str | None):
    """Tout le tableau de bord en un classeur, selon les filtres : synthèse et comparaison, séries, axes, COPC, agents,
    verbatims. Chaque feuille reprend le calcul de son onglet à l'écran."""
    if format != "xlsx":
        raise HTTPException(400, "L'export complet du tableau de bord se fait en Excel (une feuille par tableau).")
    lot = r.charger(db, f)
    feuilles: dict[str, tuple[list[str], list[list]]] = {}
    s = r.synthese(db, f, lot)
    synth = [[libelle, fn(s["indicateurs"][k]) if fn else s["indicateurs"][k],
              fn(s["indicateurs_precedents"][k]) if fn else s["indicateurs_precedents"][k]]
             for k, libelle, fn in fichiers.COLONNES_INDICATEURS]
    for l in synth:
        l.append(round(l[1] - l[2], 1) if isinstance(l[1], (int, float)) and isinstance(l[2], (int, float)) else None)
    feuilles["Filtres"] = (["Filtre", "Valeur"], _filtres_appliques(db, f))
    feuilles["Synthèse"] = (["Indicateur", "Période", "Période précédente", "Écart"], synth)
    if (f.fin - f.debut).days <= 366:
        feuilles["Jour par jour"] = fichiers.tableau_indicateurs("Jour", "jour", r.serie_jours(db, f, lot))
    else:
        feuilles["Jour par jour"] = (["Note"], [["Période de plus d'un an : la série jour par jour n'est pas calculée."]])
    if f.agent_id or f.agents_autorises is not None or any(getattr(f, a) for a in (*r.AXES_DONNEES, "ligne", "lancement_id")):
        feuilles["Mois par mois"] = (["Note"], [["La série mensuelle ne se filtre que par campagne (elle repose sur les "
                                                 "agrégats mensuels) : retirez les autres filtres pour l'obtenir."]])
    else:
        feuilles["Mois par mois"] = fichiers.tableau_indicateurs("Mois", "mois", r.serie_mois(
            db, f"{f.debut:%Y-%m}", f"{f.fin:%Y-%m}", f.campagne_id, f.campagnes_autorisees))
    for dim in DIMENSIONS:
        feuilles[f"Par {LIBELLES_DIMENSIONS[dim].lower()}"] = fichiers.tableau_indicateurs(
            LIBELLES_DIMENSIONS[dim], "valeur", r.par_dimension(db, f, dim, lot))
    mois = f"{f.fin:%Y-%m}"
    copc = r.copc(db, mois, f.campagne_id, campagnes=f.campagnes_autorisees)
    feuilles[f"COPC {mois}"] = (["Campagne", "Ligne", "Objectif mensuel", "Sondés du mois", "Atteinte (%)",
                                 "Projection fin de mois", "Atteinte projetée (%)"],
                                [[x["campagne"], x["ligne"], x["objectif"], x["sondes"], fichiers.pourcent(x["atteinte"]),
                                  x["projection"], fichiers.pourcent(x["atteinte_projetee"])] for x in copc])
    prod = r.productivite(db, f)
    feuilles["Agents"] = (["Agent", "Tentatives", "Sondés", "Heures de présence", "Sondés par heure",
                           "Durée moyenne déclarée (s)", "Issues signalées"],
                          [[p["agent"], p["tentatives"], p["sondes"], p["heures_presence"], p["sondes_par_heure"],
                            p["duree_moyenne_s"], p["signalees"]] for p in prod])
    verb = r.verbatims(db, f, recherche, note, anonyme=_anonyme(db, u), limite=100_000)
    feuilles["Verbatims"] = (["Date", "Campagne", "Ligne", "Question", "Verbatim", "CSAT", "NPS", "FCR", "Agent"],
                             [[v["date"], v["campagne"], v["ligne"], v["question"], v["texte"], v["csat"], v["nps"], v["fcr"], v["agent"]]
                              for v in verb])
    contenu, ecrites = fichiers.classeur(feuilles)
    journaliser(db, u.id, "export.tableau_de_bord", "reporting",
                apres={"debut": str(f.debut), "fin": str(f.fin), "campagne_id": f.campagne_id, "feuilles": len(feuilles)})
    db.commit()
    nom = f"SONDOO_tableau_de_bord_{f.debut:%Y%m%d}-{f.fin:%Y%m%d}.xlsx"
    return Response(contenu, media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition": f'attachment; filename="{nom}"'})


def _sondages_complets(f: r.Filtres, db: Session, u: Utilisateur, format: str, controles_termines: bool = False):
    """Une ligne par client sondé, une feuille par questionnaire (réponses, commentaires, corrections, contrôles)."""
    if not a_droit(db, u, "reporting.sondages_complets"):
        raise HTTPException(403, "Vous n'avez pas le droit d'exporter les sondages complets.")
    if format != "xlsx":
        raise HTTPException(400, "Les sondages complets s'exportent en Excel (une feuille par questionnaire).")
    lot = r.charger(db, f)  # périmètre du rôle et du site déjà appliqué par les filtres
    bilan: dict = {}
    feuilles = sondages_complets.construire(db, lot.entrees, voir_numeros=a_droit(db, u, "reporting.voir_numeros"),
                                            seulement_termines=controles_termines, bilan=bilan)
    # Première feuille : de quoi reconnaître une photo provisoire (contrôles encore en cours au moment de l'export)
    export = [["Exporté le", datetime.now().strftime("%d/%m/%Y à %H:%M")], ["Exporté par", u.nom],
              *_filtres_appliques(db, f)[:1], *_filtres_appliques(db, f)[2:],
              ["Sondages du périmètre", bilan["sondes"]],
              ["Dont contrôles encore en cours", bilan["en_cours"]],
              ["Option", "Seulement les sondages aux contrôles terminés" if controles_termines else "Tous les sondages"],
              ["Sondages exportés", bilan["exportes"]]]
    if bilan["en_cours"] and not controles_termines:
        export.append(["Attention", "Des contrôles sont encore en cours : leurs résultats peuvent encore changer."])
    feuilles = {"Export": (["Information", "Valeur"], export), **feuilles}
    contenu, ecrites = fichiers.classeur(feuilles)
    journaliser(db, u.id, "export.sondages_complets", f"lancement:{f.lancement_id}" if f.lancement_id else "reporting",
                apres={"debut": str(f.debut), "fin": str(f.fin), "campagne_id": f.campagne_id, "lignes": bilan["exportes"],
                       "controles_termines": controles_termines})
    db.commit()
    nom = f"SONDOO_sondages_complets{'_lancement' + str(f.lancement_id) if f.lancement_id else ''}_{f.debut:%Y%m%d}-{f.fin:%Y%m%d}.xlsx"
    return Response(contenu, media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition": f'attachment; filename="{nom}"'})


# --- Clients très insatisfaits (F-06) ---------------------------------------------------


@router.get("/clients")
def clients(statut: str = "ouvert", db: Session = Depends(get_db), u: Utilisateur = Depends(pilotage)):
    stmt = (select(SuiviClient, Entree, Lancement).join(Entree, Entree.id == SuiviClient.entree_id)
            .join(Lancement, Lancement.id == Entree.lancement_id).order_by(SuiviClient.id.desc()).limit(500))
    visibles = perimetre.lancements_visibles(db, u)
    if visibles is not None:
        stmt = stmt.where(Lancement.id.in_(visibles or {-1}))
    if statut != "tous":
        stmt = stmt.where(SuiviClient.statut == statut)
    noms = {c.id: c.nom for c in db.scalars(select(Campagne))}
    voir = a_droit(db, u, "reporting.voir_numeros")
    return [{"id": s.id, "entree_id": e.id, "campagne": noms[l.campagne_id], "ligne": e.ligne, "motif": s.motif,
             "donnees": e.donnees, "numero": e.numero if voir else f"{e.numero[:2]} •• •• {e.numero[-2:]}",
             "date": s.cree_le, "statut": s.statut, "action": s.action}
            for s, e, l in db.execute(stmt)]


class Action(BaseModel):
    action: str


@router.post("/clients/{sid}/traiter")
def traiter_client(sid: int, data: Action, db: Session = Depends(get_db), u: Utilisateur = Depends(pilotage)):
    s = db.get(SuiviClient, sid)
    if s is None:
        raise HTTPException(404, "Introuvable.")
    visibles = perimetre.lancements_visibles(db, u)
    if visibles is not None and db.get(Entree, s.entree_id).lancement_id not in visibles:
        raise HTTPException(403, "Ce client relève d'un lancement hors de votre site.")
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
def rapports(db: Session = Depends(get_db), _=Depends(permission("reporting.rapports"))):
    return [_f(x) for x in db.scalars(select(Fichier).where(Fichier.type == "rapport_mensuel").order_by(Fichier.id.desc()))]


class Mois(BaseModel):
    mois: str


@router.post("/rapports")
def generer_rapport(data: Mois, db: Session = Depends(get_db), u: Utilisateur = Depends(permission("reporting.rapports_generer"))):
    return _f(fichiers.rapport_mensuel(db, _mois(data.mois), u.id))


@router.get("/fichiers/{fid}")
def telecharger(fid: int, db: Session = Depends(get_db), u: Utilisateur = Depends(lecteurs)):
    x = db.get(Fichier, fid)
    if x is None:
        raise HTTPException(404, "Fichier introuvable.")
    requise = {"archive": "conservation.exporter", "rapport_mensuel": "reporting.rapports"}.get(x.type)
    if requise is None or not a_droit(db, u, requise):
        raise HTTPException(403, "Accès refusé.")
    if not x.chemin or not Path(x.chemin).exists():
        raise HTTPException(410, "Ce fichier n'est plus disponible (délai de conservation dépassé).")
    journaliser(db, u.id, "fichier.telechargement", f"fichier:{x.id}")
    db.commit()
    return FileResponse(x.chemin, filename=x.nom)


# --- Conservation des données (3.3) ------------------------------------------------------

conservation_router = APIRouter(prefix="/api/conservation", tags=["conservation"])
gardiens = permission("conservation.exporter")


def _verifier_campagnes(db: Session, u: Utilisateur, campagnes: list[int]) -> None:
    gerees = perimetre.campagnes_gerees(db, u)
    if gerees is not None and not set(campagnes) <= gerees:
        raise HTTPException(403, "Vous n'exportez que les campagnes gérées par votre site.")


@conservation_router.get("/apercu")
def apercu(debut: date, fin: date, campagnes: list[int] = Query(...), db: Session = Depends(get_db),
           u: Utilisateur = Depends(gardiens)):
    _verifier_campagnes(db, u, campagnes)
    return conservation.apercu(db, campagnes, debut, fin)


class ExportIn(BaseModel):
    campagnes: list[int]
    debut: date
    fin: date
    mode: str


@conservation_router.post("/exporter")
def lancer_export(data: ExportIn, db: Session = Depends(get_db), u: Utilisateur = Depends(gardiens)):
    if data.mode == "exporter_liberer" and not a_droit(db, u, "conservation.liberer"):
        raise HTTPException(403, "Libérer l'outil (supprimer les données exportées) n'est pas autorisé pour votre profil.")
    if data.mode == "exporter_liberer" and not perimetre.vision_globale(db, u):
        # La suppression touche des données partagées entre sites (sources, DEJA SONDE) : réservée à la vision globale
        raise HTTPException(403, "Seul un site à vision globale libère l'outil.")
    _verifier_campagnes(db, u, data.campagnes)
    try:
        return _f(conservation.exporter(db, data.campagnes, data.debut, data.fin, data.mode, u.id))
    except conservation.ErreurConservation as e:
        db.rollback()
        raise HTTPException(409, str(e))


@conservation_router.get("/historique")
def historique(db: Session = Depends(get_db), _=Depends(gardiens)):
    return [_f(x) for x in db.scalars(select(Fichier).where(Fichier.type == "archive").order_by(Fichier.id.desc()).limit(200))]
