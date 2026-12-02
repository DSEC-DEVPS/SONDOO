"""Fichiers produits par SONDOO : exports Excel ou CSV (F-04), rapport mensuel (F-05), téléchargés depuis l'outil."""
import csv
import io
import os
import uuid
from datetime import date, datetime, timedelta
from pathlib import Path

from openpyxl import Workbook
from openpyxl.cell import WriteOnlyCell
from openpyxl.styles import Font
from openpyxl.utils import get_column_letter
from sqlalchemy.orm import Session

from ..config import get_settings
from ..models import Fichier

LIGNES_MAX_FEUILLE = 1_048_575  # limite d'une feuille Excel, en-tête compris


FORMULE = ("=", "+", "-", "@", "\t", "\r")  # un texte saisi ne doit jamais devenir une formule à l'ouverture


def _cellule(v):
    if isinstance(v, (dict, list)):
        return str(v)
    return v


def _cellule_xlsx(ws, v):
    v = _cellule(v)
    if isinstance(v, str) and v.startswith(FORMULE):
        c = WriteOnlyCell(ws, value=v)
        c.data_type = "s"  # gardé comme texte, pas comme formule
        return c
    return v


def _texte_csv(v):
    v = _cellule(v)
    return "'" + v if isinstance(v, str) and v.startswith(FORMULE) else v


def classeur(feuilles: dict[str, tuple[list[str], list[list]]]) -> tuple[bytes, dict[str, int]]:
    """Classeur .xlsx ; au-delà d'un million de lignes, les données continuent sur une feuille suivante (3.3).

    Renvoie le contenu et le nombre de lignes écrites par feuille d'origine, pour le contrôle avant suppression.
    """
    wb = Workbook(write_only=True)
    ecrites: dict[str, int] = {}
    for nom, (entetes, lignes) in feuilles.items():
        ecrites[nom] = 0
        morceaux = [lignes[i:i + LIGNES_MAX_FEUILLE] for i in range(0, len(lignes), LIGNES_MAX_FEUILLE)] or [[]]
        for k, morceau in enumerate(morceaux):
            titre = (nom if k == 0 else f"{nom} ({k + 1})")[:31]
            ws = wb.create_sheet(titre)
            ws.freeze_panes = "A2"  # en-tête toujours visible
            for i, h in enumerate(entetes, start=1):
                ws.column_dimensions[get_column_letter(i)].width = min(max(len(str(h)), 10) + 2, 45)
            gras = []
            for h in entetes:
                c = WriteOnlyCell(ws, value=h)
                c.font = Font(bold=True)
                gras.append(c)
            ws.append(gras)
            for l in morceau:
                ws.append([_cellule_xlsx(ws, v) for v in l])
                ecrites[nom] += 1
    tampon = io.BytesIO()
    wb.save(tampon)
    return tampon.getvalue(), ecrites


def fichier_csv(entetes: list[str], lignes: list[list]) -> bytes:
    tampon = io.StringIO()
    w = csv.writer(tampon, delimiter=";")
    w.writerow(entetes)
    for l in lignes:
        w.writerow(["" if v is None else _texte_csv(v) for v in l])
    return tampon.getvalue().encode("utf-8-sig")  # BOM : Excel ouvre le fichier avec les accents


def enregistrer(db: Session, type_: str, nom: str, contenu: bytes, auteur: int | None, details: dict,
                jours: int | None = None) -> Fichier:
    dossier = Path(get_settings().dossier_fichiers) / type_
    dossier.mkdir(parents=True, exist_ok=True)
    chemin = dossier / f"{uuid.uuid4().hex}_{nom}"
    chemin.write_bytes(contenu)
    f = Fichier(type=type_, nom=nom, chemin=str(chemin), taille=len(contenu), cree_par=auteur, details=details,
                expire_le=datetime.now() + timedelta(days=jours) if jours else None)
    db.add(f)
    db.commit()
    return f


def purger_expires(db: Session) -> int:
    """Un export reste téléchargeable 30 jours (paramètre), puis son fichier est effacé ; le journal reste."""
    from sqlalchemy import select

    n = 0
    for f in db.scalars(select(Fichier).where(Fichier.expire_le < datetime.now(), Fichier.chemin != "")):
        try:
            os.remove(f.chemin)
        except FileNotFoundError:
            pass
        f.chemin = ""
        n += 1
    db.commit()
    return n


def pourcent(v):
    return None if v is None else round(100 * v, 1)


COLONNES_INDICATEURS = [
    ("finales", "Entrées terminées", None), ("sondees", "Sondées", None), ("joignabilite", "Joignabilité (%)", pourcent),
    ("completion", "Complétion (%)", pourcent), ("reussite", "Réussite (%)", pourcent), ("taux_refus", "Refus (%)", pourcent),
    ("tentatives_par_sonde", "Tentatives par sondé", None), ("delai_median_jours", "Délai ticket → sondage (jours)", None),
    ("csat", "CSAT (%)", pourcent), ("dsat", "DSAT (%)", pourcent), ("nps", "NPS", None), ("fcr", "FCR (%)", pourcent),
]


def tableau_indicateurs(premiere: str, cle: str, lignes: list[dict]) -> tuple[list[str], list[list]]:
    entetes = [premiere] + [libelle for _, libelle, _ in COLONNES_INDICATEURS]
    return entetes, [[l[cle]] + [(fn(l[k]) if fn else l[k]) for k, _, fn in COLONNES_INDICATEURS] for l in lignes]


def rapport_mensuel(db: Session, mois: str, auteur: int | None = None) -> Fichier:
    """F-05 : synthèse par campagne, suivi COPC, détail par ligne et par agent, verbatims du mois."""
    import calendar

    from . import reporting as r

    annee, m = map(int, mois.split("-"))
    f = r.Filtres(date(annee, m, 1), date(annee, m, calendar.monthrange(annee, m)[1]))
    feuilles = {
        "Synthèse": tableau_indicateurs("Campagne", "valeur", r.par_dimension(db, f, "campagne")),
        "Par ligne": tableau_indicateurs("Ligne", "valeur", r.par_dimension(db, f, "ligne")),
    }
    copc = r.copc(db, mois)
    feuilles["Suivi COPC"] = (["Campagne", "Ligne", "Objectif mensuel", "Sondés", "Atteinte (%)", "Projection fin de mois"],
                              [[x["campagne"], x["ligne"], x["objectif"], x["sondes"], pourcent(x["atteinte"]), x["projection"]] for x in copc])
    prod = r.productivite(db, f)
    feuilles["Agents"] = (["Agent", "Tentatives", "Sondés", "Heures de présence", "Sondés par heure", "Durée moyenne (s)", "Issues signalées"],
                          [[p["agent"], p["tentatives"], p["sondes"], p["heures_presence"], p["sondes_par_heure"], p["duree_moyenne_s"], p["signalees"]] for p in prod])
    verb = r.verbatims(db, f, limite=5000)
    feuilles["Verbatims"] = (["Date", "Campagne", "Ligne", "Question", "Verbatim", "CSAT", "NPS", "FCR"],
                             [[v["date"], v["campagne"], v["ligne"], v["question"], v["texte"], v["csat"], v["nps"], v["fcr"]] for v in verb])
    contenu, _ = classeur(feuilles)
    return enregistrer(db, "rapport_mensuel", f"SONDOO_rapport_{mois}.xlsx", contenu, auteur, {"mois": mois})
