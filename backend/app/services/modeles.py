"""Modèles de campagne : lecture des sources, réglages des campagnes, capacités et contrôle d'une définition."""
import copy
import re
from datetime import date, datetime, timedelta
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..engine.pipeline import OPERATEURS, Enregistrement, fenetre, lignes_fixes
from ..models import TABLES_SOURCES, Campagne, ModeleCampagne, ModeleVersion, SrcGenerique, TypeSource

STRATEGIES = {
    "echantillon": "Calculette COPC : échantillon de chaque ligne, plafonné au disponible",
    "capacite_prorata": "Calculette COPC et capacité : reste de la capacité réparti au prorata (groupe × sous-groupe)",
    "capacite_planchers": "Calculette COPC et capacité : lignes à plancher servies d'abord, puis le reste au prorata",
    "tous": "Tous les clients éligibles",
    "volume": "Volume choisi au lancement",
}
AVEC_CALCULETTE = ("echantillon", "capacite_prorata", "capacite_planchers")
AVEC_CAPACITE = ("capacite_prorata", "capacite_planchers")
TYPES_PARAMETRE = ("texte", "liste", "nombre", "booleen", "renommages")
COLONNES_TECHNIQUES = {"id", "empreinte", "lot_id", "numero_brut", "numero", "motif_rejet_numero", "autres",
                       "type_source", "date_ref", "valeurs"}


class ErreurModele(Exception):
    pass


# --- Définitions et réglages ---------------------------------------------------------------


def version_publiee(db: Session, modele_id: int) -> ModeleVersion | None:
    return db.scalar(select(ModeleVersion).where(ModeleVersion.modele_id == modele_id, ModeleVersion.statut == "publie")
                     .order_by(ModeleVersion.numero.desc()).limit(1))


def definition_campagne(db: Session, campagne: Campagne) -> tuple[dict, ModeleVersion]:
    if campagne.modele_id is None:
        raise ErreurModele(f"La campagne {campagne.nom} n'est rattachée à aucun modèle.")
    v = version_publiee(db, campagne.modele_id)
    if v is None:
        raise ErreurModele(f"Le modèle de la campagne {campagne.nom} n'a pas de version publiée.")
    return v.definition, v


def definition_ou_none(db: Session, campagne: Campagne) -> dict | None:
    try:
        return definition_campagne(db, campagne)[0]
    except ErreurModele:
        return None


def _ancien(filtres: dict, chemin: list[str]) -> Any:
    v: Any = filtres
    for k in chemin:
        if not isinstance(v, dict) or k not in v:
            return None
        v = v[k]
    return v


def reglages(campagne: Campagne, definition: dict) -> dict:
    """Valeurs des paramètres du modèle pour la campagne : réglage saisi, sinon ancien emplacement, sinon défaut."""
    filtres = campagne.filtres or {}
    res = {}
    for p in definition.get("parametres") or []:
        v = filtres.get(p["cle"])
        if v is None and p.get("ancien"):
            v = _ancien(filtres, p["ancien"])
        if v is None or (p.get("type") in ("texte", "renommages") and v in ("", {}) and p.get("defaut")):
            v = copy.deepcopy(p.get("defaut"))
        res[p["cle"]] = v
    return res


def capacites(definition: dict) -> dict:
    """Ce que l'écran doit proposer pour une campagne de ce modèle (calculette, capacité, volume…)."""
    strat = (definition.get("dimensionnement") or {}).get("strategie")
    dec = definition.get("decoupage") or {}
    bases = definition.get("bases")
    return {
        "strategie": strat, "strategie_libelle": STRATEGIES.get(strat, strat),
        "calculette": strat in AVEC_CALCULETTE, "capacite": strat in AVEC_CAPACITE,
        "planchers": list((definition.get("dimensionnement") or {}).get("planchers") or []),
        "volume": strat == "volume", "correspondances": dec.get("type") == "correspondance",
        "origines_correspondance": [s["source"] for s in definition.get("sources", [])] if dec.get("type") == "correspondance" else [],
        "bases": list(bases["liste"]) if bases else None,
        "preparation_auto": strat != "volume",
        "date_par_defaut": definition.get("date_par_defaut", "veille"),
        "jours_fenetre": max(((s.get("fenetre") or {}).get("jours", 1) for s in definition.get("sources", [])), default=1),
        "parametres": definition.get("parametres") or [],
        "variables": sorted((definition.get("donnees") or {}).keys()),
        "sources": [s["source"] for s in definition.get("sources", [])],
    }


def date_par_defaut(definition: dict, aujourdhui: date | None = None) -> date:
    """J-1, ou le lundi de la semaine précédente (A-05)."""
    aujourdhui = aujourdhui or date.today()
    if definition.get("date_par_defaut") == "semaine_precedente":
        return aujourdhui - timedelta(days=aujourdhui.weekday() + 7)
    return aujourdhui - timedelta(days=1)


# --- Lecture des sources -------------------------------------------------------------------


def types_sources(db: Session) -> dict[str, TypeSource]:
    return {t.code: t for t in db.scalars(select(TypeSource))}


def _colonne_date(table, colonnes: list[str]):
    cols = [getattr(table, c) for c in colonnes]
    return cols[0] if len(cols) == 1 else func.coalesce(*cols)


def _champs_systeme(o) -> dict:
    d = dict(o.autres or {})
    for c in o.__table__.columns.keys():
        if c not in COLONNES_TECHNIQUES:
            d[c] = getattr(o, c)
    return d


def _dates_declarees(ts: TypeSource) -> set[str]:
    return {c["cle"] for c in ts.colonnes or [] if c.get("type") == "date"}


def _champs_generique(o: SrcGenerique, dates: set[str]) -> dict:
    d = dict(o.autres or {})
    for k, v in (o.valeurs or {}).items():
        if k in dates and isinstance(v, str):
            try:
                v = datetime.fromisoformat(v)
            except ValueError:
                pass
        d[k] = v
    return d


def lire_source(db: Session, code: str, colonnes_fenetre: list[str] | None, debut: datetime, fin: datetime,
                ts: TypeSource | None = None) -> list[Enregistrement]:
    if code in TABLES_SOURCES:
        table = TABLES_SOURCES[code]
        col = _colonne_date(table, colonnes_fenetre or (ts.colonnes_date if ts else ["cree_le"]))
        rows = db.scalars(select(table).where(col >= debut, col < fin).order_by(table.id))
        return [Enregistrement(code, o.id, o.numero, o.motif_rejet_numero, _champs_systeme(o)) for o in rows]
    ts = ts or db.get(TypeSource, code)
    if ts is None:
        raise ErreurModele(f"Source inconnue : {code}.")
    dates = _dates_declarees(ts)
    rows = db.scalars(select(SrcGenerique).where(SrcGenerique.type_source == code, SrcGenerique.date_ref >= debut,
                                                 SrcGenerique.date_ref < fin).order_by(SrcGenerique.id))
    return [Enregistrement(code, o.id, o.numero, o.motif_rejet_numero, _champs_generique(o, dates)) for o in rows]


def compter_source(db: Session, code: str, colonnes_fenetre: list[str] | None, debut: datetime, fin: datetime) -> int:
    if code in TABLES_SOURCES:
        table = TABLES_SOURCES[code]
        col = _colonne_date(table, colonnes_fenetre or ["cree_le"])
        return db.scalar(select(func.count()).select_from(table).where(col >= debut, col < fin))
    return db.scalar(select(func.count()).select_from(SrcGenerique).where(
        SrcGenerique.type_source == code, SrcGenerique.date_ref >= debut, SrcGenerique.date_ref < fin))


def lire_jointes(db: Session, jointure: dict, cles: set[str], debut: datetime, fin: datetime) -> dict[str, Enregistrement]:
    """Pour chaque valeur de la colonne commune, la ligne la plus récente de la source jointe."""
    code, colonne, recence = jointure["source"], jointure["colonne_jointe"], jointure.get("recence")
    res: dict[str, Enregistrement] = {}

    def garder(k: str, e: Enregistrement):
        actuelle = res.get(k)
        if actuelle is None or ((e.champs.get(recence) if recence else None) or datetime.min) > (
                (actuelle.champs.get(recence) if recence else None) or datetime.min):
            res[k] = e

    if code in TABLES_SOURCES:
        table = TABLES_SOURCES[code]
        triees = sorted(cles)
        for i in range(0, len(triees), 1000):
            for o in db.scalars(select(table).where(getattr(table, colonne).in_(triees[i:i + 1000])).order_by(table.id)):
                garder(str(getattr(o, colonne)), Enregistrement(code, o.id, o.numero, o.motif_rejet_numero, _champs_systeme(o)))
        return res
    ts = db.get(TypeSource, code)
    if ts is None:
        raise ErreurModele(f"Source jointe inconnue : {code}.")
    marge = timedelta(days=jointure.get("jours_avant", 31))
    for e in lire_source(db, code, None, debut - marge, fin + timedelta(days=1), ts):
        k = e.champs.get(colonne)
        if k is not None and str(k) in cles:
            garder(str(k), e)
    return res


def lire(db: Session, definition: dict, jour: date) -> tuple[dict[str, list[Enregistrement]], dict[str, Enregistrement]]:
    ts = types_sources(db)
    enregs: dict[str, list[Enregistrement]] = {}
    debut_min, fin_max = None, None
    for s in definition["sources"]:
        f = s.get("fenetre") or {}
        debut, fin = fenetre(jour, f.get("jours", 1))
        debut_min = min(debut_min or debut, debut)
        fin_max = max(fin_max or fin, fin)
        enregs[s["source"]] = lire_source(db, s["source"], f.get("colonnes"), debut, fin, ts.get(s["source"]))
    jointes: dict[str, Enregistrement] = {}
    j = definition.get("jointure")
    if j:
        pour = j.get("pour") or [s["source"] for s in definition["sources"]]
        cles = {str(e.champs.get(j["colonne"])) for code in pour for e in enregs.get(code, []) if e.champs.get(j["colonne"])}
        jointes = lire_jointes(db, j, cles, debut_min, fin_max)
    return enregs, jointes


def completude(db: Session, definition: dict, jour: date) -> list[str]:
    """3.2 : données attendues pour la date, déduites des sources et de la fenêtre du modèle."""
    j = f"{jour:%d/%m/%Y}"
    comptes = {}
    for s in definition["sources"]:
        f = s.get("fenetre") or {}
        debut, fin = fenetre(jour, f.get("jours", 1))
        comptes[s["source"]] = compter_source(db, s["source"], f.get("colonnes"), debut, fin)
    regle = definition.get("completude") or {}
    if regle.get("mode") == "une_au_moins":
        if not any(comptes.values()):
            return [(regle.get("message") or "Aucune donnée chargée pour le {jour}.").replace("{jour}", j)]
        return []
    return [(s.get("absence") or f"Aucune ligne « {s.get('libelle') or s['source']} » chargée pour le {{jour}}.").replace("{jour}", j)
            for s in definition["sources"] if not comptes[s["source"]]]


# --- Contrôle d'une définition ---------------------------------------------------------------

_IDENT = re.compile(r"^[a-z_][a-z0-9_]*$")


def _champs_condition(cond: Any) -> list[tuple[str, str]]:
    if not isinstance(cond, dict):
        return []
    for k in ("tous", "un_parmi"):
        if k in cond:
            return [x for c in cond[k] for x in _champs_condition(c)]
    if "non" in cond:
        return _champs_condition(cond["non"])
    return [(cond.get("champ"), cond.get("op", "egal"))]


def _params_utilises(x: Any) -> set[str]:
    if isinstance(x, dict):
        if "param" in x and len(x) == 1:
            return {x["param"]}
        return {p for v in x.values() for p in _params_utilises(v)}
    if isinstance(x, list):
        return {p for v in x for p in _params_utilises(v)}
    if isinstance(x, str):
        return set(re.findall(r"\{(\w+)\}", x))
    return set()


def verifier(db: Session, definition: dict) -> list[str]:
    """Erreurs qui empêchent d'enregistrer ou de publier un modèle (liste vide : cohérent)."""
    erreurs: list[str] = []
    if not isinstance(definition, dict):
        return ["La définition doit être un objet."]
    ts = types_sources(db)
    sources = definition.get("sources") or []
    if not sources:
        erreurs.append("Choisissez au moins une source.")
    colonnes_dispo: set[str] = {"_source", "_ligne", "_base"}
    codes = []
    for s in sources:
        code = s.get("source")
        t = ts.get(code)
        if t is None:
            erreurs.append(f"Source inconnue : {code}.")
            continue
        if not t.actif:
            erreurs.append(f"La source « {t.nom} » est désactivée.")
        if code in codes:
            erreurs.append(f"La source « {t.nom} » est choisie deux fois.")
        codes.append(code)
        cols = {c["cle"] for c in t.colonnes or []}
        colonnes_dispo |= cols
        f = s.get("fenetre") or {}
        if not 1 <= int(f.get("jours", 1) or 0) <= 31:
            erreurs.append(f"Source « {t.nom} » : la fenêtre doit compter de 1 à 31 jours.")
        dates = {c["cle"] for c in t.colonnes or [] if c.get("type") == "date"}
        for c in (f.get("colonnes") or []) + (s.get("recence") or []):
            if c not in dates:
                erreurs.append(f"Source « {t.nom} » : « {c} » n'est pas une colonne de date de cette source.")
        if not t.systeme and f.get("colonnes") and f["colonnes"] != (t.colonnes_date or [])[:len(f["colonnes"])]:
            erreurs.append(f"Source « {t.nom} » : la fenêtre porte sur sa date de référence ({', '.join(t.colonnes_date or [])}).")
    j = definition.get("jointure")
    if j:
        tj = ts.get(j.get("source"))
        if tj is None:
            erreurs.append(f"Source jointe inconnue : {j.get('source')}.")
        else:
            colsj = {c["cle"] for c in tj.colonnes or []}
            if j.get("colonne_jointe") not in colsj:
                erreurs.append(f"Jointure : « {j.get('colonne_jointe')} » n'est pas une colonne de « {tj.nom} ».")
            if j.get("colonne") not in colonnes_dispo:
                erreurs.append(f"Jointure : « {j.get('colonne')} » n'est pas une colonne des sources choisies.")
    for nom in (definition.get("champs") or {}):
        if not _IDENT.match(nom):
            erreurs.append(f"Nom de champ calculé invalide : « {nom} » (minuscules, chiffres et _).")
        colonnes_dispo.add(nom)
    dec = definition.get("decoupage") or {}
    if dec.get("type") == "correspondance":
        if dec.get("champ") not in colonnes_dispo:
            erreurs.append(f"Découpage : « {dec.get('champ')} » n'est pas une colonne des sources choisies.")
    elif dec.get("type", "regles") == "regles":
        for r in [*dec.get("regles", []), dec.get("defaut") or {}]:
            for champ, op in _champs_condition(r.get("si")):
                if champ not in colonnes_dispo:
                    erreurs.append(f"Découpage : la condition porte sur « {champ} », absent des sources.")
                if op not in OPERATEURS:
                    erreurs.append(f"Découpage : opérateur inconnu « {op} ».")
            if not any(k in r for k in ("ligne", "calculette", "champ")):
                erreurs.append("Découpage : chaque règle et le défaut doivent donner une ligne.")
            if "champ" in r and r["champ"] not in colonnes_dispo:
                erreurs.append(f"Découpage : « {r['champ']} » n'est pas une colonne des sources choisies.")
    else:
        erreurs.append(f"Type de découpage inconnu : {dec.get('type')}.")
    for f in definition.get("filtres") or []:
        if f.get("action", "exclure") not in ("exclure", "garder"):
            erreurs.append("Un filtre doit exclure ou garder.")
        for champ, op in _champs_condition(f.get("si")):
            if champ not in colonnes_dispo:
                erreurs.append(f"Filtre « {f.get('rejet') or '?'} » : « {champ} » n'est pas une colonne des sources choisies.")
            if op not in OPERATEURS:
                erreurs.append(f"Filtre « {f.get('rejet') or '?'} » : opérateur inconnu « {op} ».")
    for k in (definition.get("donnees") or {}):
        if not _IDENT.match(k):
            erreurs.append(f"Nom de donnée invalide : « {k} » (minuscules, chiffres et _).")
    strat = (definition.get("dimensionnement") or {}).get("strategie")
    if strat not in STRATEGIES:
        erreurs.append("Choisissez une stratégie de dimensionnement.")
    if strat == "capacite_planchers":
        fixes = lignes_fixes(dec)
        for p in definition["dimensionnement"].get("planchers") or []:
            if p not in fixes:
                erreurs.append(f"La ligne à plancher « {p} » n'est donnée par aucune règle du découpage.")
    if strat == "capacite_prorata" and not (definition["dimensionnement"].get("sous_groupes_repartis")):
        erreurs.append("Indiquez les sous-groupes répartis au prorata (par ex. CM, TCC).")
    if dec.get("type") == "correspondance" and strat not in AVEC_CALCULETTE:
        erreurs.append("Une table de correspondance alimente les lignes de la calculette : choisissez une stratégie COPC.")
    bases = definition.get("bases")
    if bases:
        if not bases.get("liste"):
            erreurs.append("Indiquez les bases (un questionnaire par base).")
        elif bases.get("defaut") not in bases["liste"]:
            erreurs.append("La base par défaut doit faire partie des bases.")
    if definition.get("dedoublonnage", "numero") not in ("numero", "source_numero"):
        erreurs.append("Dédoublonnage inconnu.")
    if definition.get("unicite", "numero") not in ("numero", "numero_ligne"):
        erreurs.append("Règle d'unicité inconnue.")
    if definition.get("date_par_defaut", "veille") not in ("veille", "semaine_precedente"):
        erreurs.append("Date de référence par défaut inconnue.")
    params = {}
    for p in definition.get("parametres") or []:
        if not _IDENT.match(p.get("cle") or ""):
            erreurs.append(f"Nom de paramètre invalide : « {p.get('cle')} » (minuscules, chiffres et _).")
        if p.get("type") not in TYPES_PARAMETRE:
            erreurs.append(f"Paramètre « {p.get('cle')} » : type inconnu.")
        params[p.get("cle")] = p
    reserves = {"debut", "fin", "jour", "valeur", "n"}
    texte_libelles = [definition.get("entonnoir"), [f.get("rejet") for f in definition.get("filtres") or []], dec.get("blocage")]
    for p in _params_utilises([definition.get("filtres"), definition.get("champs"), definition.get("decoupage"), texte_libelles]):
        if p not in params and p not in reserves and p not in colonnes_dispo:
            erreurs.append(f"Le paramètre « {p} » est utilisé mais n'est pas déclaré.")
    return list(dict.fromkeys(erreurs))
