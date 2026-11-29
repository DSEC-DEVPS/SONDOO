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
from ..models import TABLES_SOURCES, CorrespondanceColonne, DejaSonde, ImportLot, NumeroPermanent, SrcGenerique, TypeSource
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

TYPES_COLONNE = ("texte", "date", "nombre", "numero")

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


def catalogue(db: Session, actifs: bool = True) -> list[TypeSource]:
    stmt = select(TypeSource).order_by(TypeSource.ordre, TypeSource.nom)
    if actifs:
        stmt = stmt.where(TypeSource.actif.is_(True))
    return list(db.scalars(stmt))


def reconnaitre(db: Session, nom: str, colonnes: list[str]) -> str:
    """Source d'un fichier d'après ses en-têtes : la signature la plus précise l'emporte (une source déclarée qui
    reprend les en-têtes du CRM et en ajoute passe donc avant les créations). À égalité, le nom du fichier départage."""
    courtes = {libelle_court(c) for c in colonnes}
    candidates = [t for t in catalogue(db) if t.signature and all(libelle_court(x) in courtes for x in t.signature)]
    if not candidates:
        raise ErreurChargement("Colonnes non reconnues : ce fichier ne correspond à aucune source du catalogue.")
    meilleure = max(len(t.signature) for t in candidates)
    ex_aequo = [t for t in candidates if len(t.signature) == meilleure]
    if len(ex_aequo) == 1:
        return ex_aequo[0].code
    n = nom.lower()
    par_nom = [t for t in ex_aequo if any(m.lower() in n for m in t.mots_nom_fichier or [])]
    if len(par_nom) == 1:
        return par_nom[0].code
    mots = " ou ".join(f"« {t.mots_nom_fichier[0]} »" for t in ex_aequo if t.mots_nom_fichier)
    raise ErreurChargement(
        f"{' et '.join(t.nom for t in ex_aequo)} ont les mêmes en-têtes : "
        + (f"le nom du fichier doit contenir {mots} " if mots else "")
        + "(ou choisissez le type au chargement)."
    )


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
        type_source = type_force or reconnaitre(db, nom, list(df.columns))
        lot.type_source = type_source
        if type_source in TABLES_SOURCES:
            _inserer(db, lot, df, type_source)
        else:
            ts = db.get(TypeSource, type_source)
            if ts is None or not ts.actif:
                raise ErreurChargement("Source inconnue ou désactivée.")
            _inserer_generique(db, lot, df, ts)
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


def _entetes(df: pd.DataFrame, libelles: dict[str, str]) -> tuple[dict[str, str], list[str]]:
    """Colonne déclarée → en-tête du fichier (libellé exact, sinon sans le suffixe « (Connecté à) » ni la casse)."""
    index_entetes = {libelle_court(c): c for c in df.columns}
    entetes, manquantes = {}, []
    for colonne, libelle in libelles.items():
        entete = libelle if libelle in df.columns else index_entetes.get(libelle_court(libelle))
        if entete is None:
            manquantes.append(libelle)
        else:
            entetes[colonne] = entete
    return entetes, manquantes


def _inserer_generique(db: Session, lot: ImportLot, df: pd.DataFrame, ts: TypeSource) -> None:
    """Source déclarée : mêmes règles que les sources du système (numéro normalisé, dates, empreinte de ligne)."""
    entetes, manquantes = _entetes(df, {c["cle"]: c["libelle"] for c in ts.colonnes or []})
    if ts.colonne_numero and ts.colonne_numero not in entetes:
        libelle = next(c["libelle"] for c in ts.colonnes if c["cle"] == ts.colonne_numero)
        raise ErreurChargement(f"Colonne du numéro introuvable : « {libelle} ».")
    regles = ReglesNumero.depuis_parametres(parametre(db, "regles_numero"))
    types = {c["cle"]: c.get("type", "texte") for c in ts.colonnes or []}
    typees = set(entetes.values())
    dates = {c: _dates(df[entetes[c]]) for c, t in types.items() if t == "date" and c in entetes}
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
        h = empreinte_ligne({"__source__": ts.code, **valeurs})
        if h in lignes:
            continue
        declarees: dict = {}
        for colonne, entete in entetes.items():
            v = valeurs.get(entete)
            if colonne in dates:
                d = dates[colonne][i]
                if v and d is None:
                    rejetees += 1
                    if len(erreurs) < 20:
                        erreurs.append(f"Ligne {i + 2} : date illisible « {v} » ({entete}).")
                declarees[colonne] = d.isoformat(sep=" ") if d else None
            else:
                declarees[colonne] = v
        ligne = {"empreinte": h, "lot_id": lot.id, "type_source": ts.code, "valeurs": declarees,
                 "autres": {k: v for k, v in valeurs.items() if k not in typees}}
        if ts.colonne_numero:
            ligne["numero_brut"] = declarees.get(ts.colonne_numero)
            ligne["numero"], ligne["motif_rejet_numero"] = normaliser(ligne["numero_brut"], regles)
        date_ref = None
        for c in ts.colonnes_date or []:
            if c in dates and dates[c][i] is not None:
                date_ref = dates[c][i]
                break
        ligne["date_ref"] = date_ref
        lignes[h] = ligne
    lot.lignes_lues = len(df)
    deja = set()
    cles = list(lignes)
    for i in range(0, len(cles), 2000):
        deja.update(db.scalars(select(SrcGenerique.empreinte).where(SrcGenerique.empreinte.in_(cles[i:i + 2000]))))
    nouvelles = [l for h, l in lignes.items() if h not in deja]
    for i in range(0, len(nouvelles), 5000):
        db.execute(insert(SrcGenerique), nouvelles[i:i + 5000])
    lot.nouvelles = len(nouvelles)
    lot.deja_presentes = len(df) - len(nouvelles)
    lot.rejetees = rejetees
    infos = []
    if manquantes:
        infos.append("Colonnes absentes de l'export : " + ", ".join(manquantes))
    sans_date = sum(1 for l in nouvelles if l["date_ref"] is None)
    if sans_date:
        infos.append(f"{sans_date} lignes sans date de référence : elles ne seront retenues par aucun lancement.")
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
