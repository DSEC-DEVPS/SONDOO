"""Chargement des exports dans les tables de sources (section 3)."""
import hashlib
import io
import json
import re
from datetime import date, datetime
from pathlib import Path

import pandas as pd
from sqlalchemy import insert, select
from sqlalchemy.orm import Session

from ..engine.numeros import ReglesNumero, normaliser
from ..models import TABLES_SOURCES, CorrespondanceColonne, DejaSonde, ImportLot, NumeroPermanent
from .audit import parametre

# Colonne de table → libellé de l'export (valeurs initiales, modifiables dans l'écran de paramétrage)
COLONNES_DEFAUT: dict[str, dict[str, str]] = {
    "creation": {
        "numero_case": "Numéro du case", "numero": "Numéro Appelant", "cree_le": "Créé le",
        "modifie_le": "Modifier le", "groupe_traitement": "Groupe de traitement de l'agent", "service": "Service",
        "site": "Site", "motif": "Motif", "cree_par": "Créé par",
    },
    "digital": {
        "numero_case": "Numéro du case", "numero": "Lignes du clients", "cree_le": "Créé le (Case)",
        "id_conversation": "ID Conversation", "canal_social": "Canal Social", "source": "Source",
        "groupe_traitement": "Groupe de traitement de l'agent", "motif": "Motif",
    },
    "email": {
        "numero_case": "Numéro du case", "numero": "Lignes du clients", "cree_le": "Créé le (Case)",
        "id_conversation": "ID de la conversation DIMELO", "canal_social": "Canal Social", "source": "Source",
        "groupe_traitement": "Groupe de traitement de l'agent", "motif": "Motif",
    },
    "dimelo": {
        "ident": "id", "content_thread_id": "content_thread_id", "source_type": "source_type",
        "source_name": "source_name", "created_at": "created_at",
    },
    "svi": {
        "interaction_id": "INTERACTION_ID", "numero": "SOURCE_ADDRESS", "numero_col": "NUMERO", "service": "SERVICE",
        "dim_attribute_1": "DIM_ATTRIBUTE_1", "dim_attribute_2": "DIM_ATTRIBUTE_2", "date_debut": "DATE_DEBUT",
    },
}
COLONNES_DEFAUT["cloture"] = dict(COLONNES_DEFAUT["creation"])

COLONNES_DATE = {"cree_le", "modifie_le", "created_at", "date_debut"}

# Colonnes qui suffisent à reconnaître un export
SIGNATURES = [
    ("svi", {"INTERACTION_ID", "SOURCE_ADDRESS", "DIM_ATTRIBUTE_1"}),
    ("dimelo", {"content_thread_id", "source_type"}),
    ("email", {"ID de la conversation DIMELO", "Canal Social"}),
    ("digital", {"ID Conversation", "Canal Social"}),
    ("creation|cloture", {"Numéro Appelant", "Groupe de traitement de l'agent"}),
]

_SUFFIXE = re.compile(r"\s*\(Connecté (?:à|de)\)\s*\([^)]*\)\s*$", re.IGNORECASE)
_ESPACES = re.compile(r"\s+")


class ErreurChargement(Exception):
    pass


def libelle_court(entete: str) -> str:
    return _ESPACES.sub(" ", _SUFFIXE.sub("", str(entete))).strip().lower()


def lire_fichier(nom: str, contenu: bytes) -> pd.DataFrame:
    ext = Path(nom).suffix.lower()
    if ext in (".xlsx", ".xlsm", ".xls"):
        df = pd.read_excel(io.BytesIO(contenu), dtype=str)
    elif ext in (".csv", ".txt"):
        for enc in ("utf-8-sig", "cp1252"):
            try:
                df = pd.read_csv(io.BytesIO(contenu), dtype=str, sep=None, engine="python", encoding=enc)
                break
            except UnicodeDecodeError:
                continue
        else:
            raise ErreurChargement("Encodage du fichier non reconnu.")
    else:
        raise ErreurChargement(f"Format non pris en charge : {ext}")
    df.columns = [str(c).strip() for c in df.columns]
    return df


def reconnaitre(nom: str, colonnes: list[str]) -> str:
    courtes = {libelle_court(c) for c in colonnes}
    for type_source, requis in SIGNATURES:
        if all(libelle_court(r) in courtes for r in requis):
            if type_source != "creation|cloture":
                return type_source
            n = nom.lower()
            if "clot" in n or "clôt" in n:
                return "cloture"
            if "crea" in n or "créa" in n:
                return "creation"
            raise ErreurChargement(
                "Créations et clôtures ont les mêmes en-têtes : le nom du fichier doit contenir « creation » ou "
                "« cloture » (ou choisissez le type au chargement)."
            )
    raise ErreurChargement("Colonnes non reconnues : ce fichier ne correspond à aucun type d'export connu.")


def correspondances(db: Session, type_source: str) -> dict[str, str]:
    m = dict(COLONNES_DEFAUT[type_source])
    for c in db.scalars(select(CorrespondanceColonne).where(CorrespondanceColonne.type_source == type_source)):
        m[c.colonne] = c.libelle_export
    return m


def _texte(v) -> str | None:
    if v is None or (isinstance(v, float) and v != v):
        return None
    t = _ESPACES.sub(" ", str(v)).strip()
    return t or None


def _date(v: str | None) -> datetime | None:
    if not v:
        return None
    try:
        d = pd.to_datetime(v, dayfirst=not re.match(r"^\d{4}-", v), errors="coerce")
    except (ValueError, TypeError):
        return None
    return None if pd.isna(d) else d.to_pydatetime().replace(tzinfo=None)


def _dates(serie: pd.Series) -> list[datetime | None]:
    """Analyse une colonne de dates : format ISO (exports Excel) ou jour/mois/année (exports CSV du CRM)."""
    texte = serie.astype("string").str.strip()
    iso = texte.str.match(r"^\d{4}-", na=False)
    res = pd.Series(pd.NaT, index=serie.index, dtype="datetime64[ns]")
    if iso.any():
        res[iso] = pd.to_datetime(texte[iso], format="ISO8601", errors="coerce")
    if (~iso).any():
        res[~iso] = pd.to_datetime(texte[~iso], dayfirst=True, format="mixed", errors="coerce")
    return [None if pd.isna(d) else d.to_pydatetime() for d in res]


def empreinte_ligne(valeurs: dict[str, str | None]) -> str:
    return hashlib.sha256(json.dumps(valeurs, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def charger(db: Session, nom: str, contenu: bytes, origine: str, utilisateur_id: int | None = None,
            type_force: str | None = None) -> ImportLot:
    """Charge un fichier. Idempotent : même fichier ou lignes déjà présentes → rien n'est ajouté."""
    empreinte_fichier = hashlib.sha256(contenu).hexdigest()
    existant = db.scalar(select(ImportLot).where(ImportLot.empreinte == empreinte_fichier))
    if existant:
        return existant
    lot = ImportLot(nom_fichier=nom, empreinte=empreinte_fichier, origine=origine, statut="charge",
                    charge_par=utilisateur_id)
    db.add(lot)
    db.flush()
    try:
        df = lire_fichier(nom, contenu)
        type_source = type_force or reconnaitre(nom, list(df.columns))
        lot.type_source = type_source
        _inserer(db, lot, df, type_source)
    except ErreurChargement as e:
        lot.statut, lot.erreurs = "rejete", str(e)
    except Exception as e:  # fichier illisible, colonnes inattendues…
        lot.statut, lot.erreurs = "rejete", f"Erreur de lecture : {e}"
    db.commit()
    return lot


def _inserer(db: Session, lot: ImportLot, df: pd.DataFrame, type_source: str) -> None:
    table = TABLES_SOURCES[type_source]
    corr = correspondances(db, type_source)
    index_entetes = {libelle_court(c): c for c in df.columns}
    entetes: dict[str, str] = {}
    manquantes = []
    for colonne, libelle in corr.items():
        entete = libelle if libelle in df.columns else index_entetes.get(libelle_court(libelle))
        if entete is None:
            manquantes.append(libelle)
        else:
            entetes[colonne] = entete
    if "numero" in corr and "numero" not in entetes:
        raise ErreurChargement(f"Colonne du numéro introuvable : « {corr['numero']} ».")
    regles = ReglesNumero.depuis_parametres(parametre(db, "regles_numero"))
    typees = set(entetes.values())
    # Dates analysées par colonne entière (bien plus rapide que valeur par valeur)
    dates = {c: _dates(df[entetes[c]]) for c in COLONNES_DATE & entetes.keys()}
    lignes: dict[str, dict] = {}
    erreurs: list[str] = []
    rejetees = 0
    for i, brut in enumerate(df.to_dict("records")):
        valeurs = {k: _texte(v) for k, v in brut.items()}
        if not any(valeurs.values()):
            continue
        for colonne, serie in dates.items():
            if serie[i] is not None:
                valeurs[entetes[colonne]] = serie[i].isoformat(sep=" ")
        h = empreinte_ligne(valeurs)
        if h in lignes:
            continue
        ligne = {"empreinte": h, "lot_id": lot.id, "autres": {k: v for k, v in valeurs.items() if k not in typees}}
        for colonne, entete in entetes.items():
            v = valeurs.get(entete)
            if colonne == "numero":
                ligne["numero_brut"] = v
                ligne["numero"], ligne["motif_rejet_numero"] = normaliser(v, regles)
            elif colonne in COLONNES_DATE:
                ligne[colonne] = dates[colonne][i]
                if v and ligne[colonne] is None:
                    rejetees += 1
                    if len(erreurs) < 20:
                        erreurs.append(f"Ligne {i + 2} : date illisible « {v} » ({entete}).")
            else:
                ligne[colonne] = v[:255] if v else None
        lignes[h] = ligne
    lot.lignes_lues = len(df)
    deja = set()
    cles = list(lignes)
    for i in range(0, len(cles), 2000):
        deja.update(db.scalars(select(table.empreinte).where(table.empreinte.in_(cles[i:i + 2000]))))
    nouvelles = [l for h, l in lignes.items() if h not in deja]
    for i in range(0, len(nouvelles), 5000):
        db.execute(insert(table), nouvelles[i:i + 5000])
    lot.nouvelles = len(nouvelles)
    lot.deja_presentes = len(df) - len(nouvelles)
    lot.rejetees = rejetees
    infos = []
    if manquantes:
        infos.append("Colonnes absentes de l'export : " + ", ".join(manquantes))
    lot.erreurs = "\n".join(infos + erreurs) or None


def scruter_dossier(db: Session, dossier: str) -> list[ImportLot]:
    """Parcourt le dossier partagé en lecture seule ; un fichier déjà vu (même empreinte) est ignoré."""
    racine = Path(dossier)
    if not racine.is_dir():
        return []
    connus = set(db.scalars(select(ImportLot.empreinte)))
    lots = []
    for f in sorted(racine.rglob("*")):
        if not f.is_file() or f.suffix.lower() not in (".xlsx", ".xls", ".xlsm", ".csv", ".txt") or f.name.startswith("~$"):
            continue
        contenu = f.read_bytes()
        if hashlib.sha256(contenu).hexdigest() in connus:
            continue
        lots.append(charger(db, f.name, contenu, "dossier"))
    return lots


# --- Reprise de l'existant (12) ----------------------------------------------


def _colonne(df: pd.DataFrame, motcle: str) -> str | None:
    for c in df.columns:
        if motcle in c.lower():
            return c
    return None


def reprendre_deja_sonde(db: Session, campagne_id: int, nom: str, contenu: bytes) -> dict:
    df = lire_fichier(nom, contenu)
    col_num = _colonne(df, "num") or df.columns[0]
    col_date = _colonne(df, "date")
    regles = ReglesNumero.depuis_parametres(parametre(db, "regles_numero"))
    ajoutes, rejetes = 0, 0
    lignes = []
    for r in df.to_dict("records"):
        numero, _ = normaliser(r.get(col_num), regles)
        if numero is None:
            rejetes += 1
            continue
        d = _date(_texte(r.get(col_date))) if col_date else None
        lignes.append({"campagne_id": campagne_id, "numero": numero, "date": (d.date() if d else date.today()),
                       "retire": False, "repris": True})
        ajoutes += 1
    for i in range(0, len(lignes), 5000):
        db.execute(insert(DejaSonde), lignes[i:i + 5000])
    db.commit()
    return {"ajoutes": ajoutes, "rejetes": rejetes}


def reprendre_permanents(db: Session, nom: str, contenu: bytes, utilisateur_id: int) -> dict:
    df = lire_fichier(nom, contenu)
    col_num = _colonne(df, "num") or df.columns[0]
    existants = set(db.scalars(select(NumeroPermanent.numero).where(NumeroPermanent.statut == "actif")))
    ajoutes = rejetes = 0
    for r in df.to_dict("records"):
        numero, motif = normaliser(r.get(col_num))
        if numero is None:
            rejetes += 1
            continue
        if numero in existants:
            continue
        existants.add(numero)
        db.add(NumeroPermanent(numero=numero, statut="actif", motif="reprise de l'existant", ajoute_par=utilisateur_id))
        ajoutes += 1
    db.commit()
    return {"ajoutes": ajoutes, "rejetes": rejetes}
