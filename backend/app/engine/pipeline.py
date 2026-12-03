"""Moteur générique de sélection d'un modèle de campagne (5.4), sans accès à la base.

Un modèle décrit le déroulé d'un lancement en étapes :

1. sources et fenêtre de dates ;
2. jointure facultative avec une autre source (la ligne la plus récente, repli sur la valeur d'origine) ;
3. champs calculés (premier non vide, constante selon la source, normalisation des libellés) ;
4. découpage en lignes : table de correspondance, ou règles ordonnées « si … alors ligne X » avec un défaut
   (ligne fixe, valeur d'un champ, ou valeur cherchée dans les lignes de la calculette) ;
5. filtres « exclure si » ou « garder si », chacun avec son motif de rejet ;
6. données du ticket conservées sur l'entrée (variables du questionnaire).

Le nettoyage commun (numéros, dédoublonnage, DEJA SONDE, PERMANENT) et le dimensionnement suivent, dans
`services/constitution.py`. Ce module ne connaît aucun type de campagne : tout vient de la définition.
"""
import re
from collections import Counter
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from typing import Any


class ErreurDefinition(ValueError):
    pass


@dataclass
class Enregistrement:
    """Une ligne d'une source, quelle qu'elle soit (table du système ou source déclarée)."""

    source: str
    id: int
    numero: str | None
    motif_rejet: str | None
    champs: dict[str, Any]


@dataclass
class Retenu:
    numero: str | None
    motif_rejet: str | None
    date: datetime | None
    ligne: str
    source_ref: str
    donnees: dict = field(default_factory=dict)
    tout_prendre: bool = False
    cle: str | None = None  # clé du dédoublonnage (5.2) ; par défaut le numéro


@dataclass
class Contexte:
    """Ce que la campagne apporte au modèle : ses réglages, sa calculette et sa table de correspondance."""

    reglages: dict[str, Any]
    lignes_calculette: list[str]
    correspondances: list[dict]


def cle(v: Any) -> str:
    return ("" if v is None else str(v)).strip().upper()


def _vide(v: Any) -> bool:
    return v is None or (isinstance(v, str) and v == "") or v == [] or v == {}


def jj(d: Any) -> str | None:
    return d.strftime("%d/%m/%Y") if isinstance(d, (datetime, date)) else None


# --- Valeurs et conditions ------------------------------------------------------------


def valeur_parametre(v: Any, reglages: dict) -> Any:
    if isinstance(v, dict) and "param" in v:
        return reglages.get(v["param"])
    return v


class Lecture:
    """Accès aux champs d'un enregistrement : colonnes de la source, champs calculés, ligne jointe."""

    def __init__(self, e: Enregistrement, jointe: Enregistrement | None = None):
        self.e = e
        self.jointe = jointe
        self.calcules: dict[str, Any] = {"_source": e.source}

    def champ(self, nom: str) -> Any:
        if nom in self.calcules:
            return self.calcules[nom]
        return self.e.champs.get(nom)


def evaluer(expr: Any, lec: Lecture, reglages: dict) -> Any:
    """Expression d'un champ calculé ou d'une donnée du ticket."""
    if not isinstance(expr, dict):
        return expr
    if "valeur" in expr:
        return valeur_parametre(expr["valeur"], reglages)
    if "colonne" in expr:
        return lec.e.champs.get(expr["colonne"])
    if "colonnes" in expr:
        for c in expr["colonnes"]:
            v = lec.e.champs.get(c)
            if not _vide(v):
                return v
        return None
    if "champ" in expr:
        return lec.champ(expr["champ"])
    if "jointe" in expr:
        return lec.jointe.champs.get(expr["jointe"]) if lec.jointe else None
    if "selon_source" in expr:
        return expr["selon_source"].get(lec.e.source)
    if "premier_non_vide" in expr:
        for x in expr["premier_non_vide"]:
            v = evaluer(x, lec, reglages)
            if not _vide(v):
                return v
        return None
    if "date_jj" in expr:
        return jj(evaluer(expr["date_jj"], lec, reglages))
    raise ErreurDefinition(f"Expression inconnue : {expr}")


def normaliser_libelle(v: Any, regle: dict, reglages: dict) -> Any:
    """Un même libellé s'écrit différemment selon la source (« Facebook » au CRM, « facebook » chez Dimelo)."""
    if v is None:
        return None
    texte = str(v)
    renommer = {cle(k): x for k, x in (valeur_parametre(regle.get("renommer"), reglages) or {}).items()}
    c = cle(texte)
    if c in renommer:
        return renommer[c]
    synonymes = {cle(k): x for k, x in (regle.get("synonymes") or {}).items()}
    if c in synonymes:
        return synonymes[c]
    if regle.get("majuscule_initiale"):
        t = texte.strip()
        return t[:1].upper() + t[1:]
    return texte


def _mot(motif: str) -> re.Pattern:
    return re.compile(rf"(?<![A-Z0-9]){re.escape(motif.upper())}(?![A-Z0-9])")


OPERATEURS = ("egal", "different", "dans", "hors", "contient", "contient_mot", "commence_par", "vide", "non_vide")


def condition(cond: dict | None, lec: Lecture, reglages: dict) -> bool:
    """Comparaisons sans tenir compte de la casse ni des espaces autour. Une valeur attendue vide ne retient rien."""
    if not cond:
        return True
    if "tous" in cond:
        return all(condition(c, lec, reglages) for c in cond["tous"])
    if "un_parmi" in cond:
        return any(condition(c, lec, reglages) for c in cond["un_parmi"])
    if "non" in cond:
        return not condition(cond["non"], lec, reglages)
    op = cond.get("op", "egal")
    if op not in OPERATEURS:
        raise ErreurDefinition(f"Opérateur inconnu : {op}")
    v = lec.champ(cond["champ"])
    if op == "vide":
        return _vide(v)
    if op == "non_vide":
        return not _vide(v)
    attendu = valeur_parametre(cond.get("valeur"), reglages)
    if op in ("dans", "hors"):
        liste = {cle(x) for x in (attendu or [])}
        return (cle(v) in liste) == (op == "dans") if liste or op == "dans" else True
    if op in ("egal", "different"):
        return (cle(v) == cle(attendu)) == (op == "egal")
    if _vide(attendu):
        return False
    if op == "contient":
        return cle(attendu) in cle(v)
    if op == "contient_mot":
        return bool(_mot(str(attendu)).search(("" if v is None else str(v)).upper()))
    if op == "commence_par":
        return cle(v).startswith(cle(attendu))
    return False


def gabarit(texte: str, valeurs: dict) -> str:
    """« {service} {site} » : chaque champ est pris sans les espaces autour, un champ absent vaut une chaîne vide."""
    return re.sub(r"\{(\w+)\}", lambda m: ("" if valeurs.get(m.group(1)) is None else str(valeurs[m.group(1)])).strip(),
                  texte)


def libelle(texte: str, reglages: dict, extra: dict | None = None) -> str:
    """Libellé d'étape ou de rejet : « motif « {fo_texte} » » avec les réglages de la campagne."""
    valeurs = {**{k: (", ".join(map(str, v)) if isinstance(v, list) else v) for k, v in reglages.items()}, **(extra or {})}
    return re.sub(r"\{(\w+)\}", lambda m: str(valeurs.get(m.group(1), "")), texte)


# --- Découpage en lignes ---------------------------------------------------------------


@dataclass
class Placement:
    ligne: str | None = None
    base: str | None = None
    tout_prendre: bool = False
    rejet: str | None = None
    bloquant: str | None = None  # valeur qui bloque le lancement (groupe sans KCRP)


def _resultat(res: dict, lec: Lecture, ctx: Contexte) -> Placement:
    p = Placement(base=res.get("base"), tout_prendre=bool(res.get("tout_prendre")))
    if "calculette" in res:
        lignes = {cle(l): l for l in ctx.lignes_calculette}
        valeurs = {**lec.e.champs, **lec.calcules}
        trouvee = lignes.get(cle(gabarit(res["calculette"], valeurs)))
        if trouvee is None:
            p.rejet = res.get("rejet") or "hors grille"
        p.ligne = trouvee
    elif "champ" in res:
        v = lec.champ(res["champ"])
        if _vide(v):
            p.rejet = res.get("rejet") or "valeur absente"
        p.ligne = None if _vide(v) else str(v)
    else:
        p.ligne = res.get("ligne")
    return p


def placer(dec: dict, lec: Lecture, ctx: Contexte, reglages: dict, corr_index: dict, autres_index: dict) -> Placement:
    if dec.get("type") == "correspondance":
        brut = lec.champ(dec["champ"])
        g = cle(brut)
        m = corr_index.get((lec.e.source, g))
        if m is None:
            politique = (dec.get("inconnue") or {}).get(lec.e.source, "rejeter")
            if politique == "bloquer" and g not in autres_index.get(lec.e.source, set()):
                return Placement(bloquant=brut or "(vide)")
            return Placement(rejet=dec.get("rejet_inconnue") or "valeur hors campagne")
        if m["action"] == "ecarter":
            return Placement(rejet=dec.get("rejet_ecartee") or "valeur écartée")
        if m["action"] == "tout_prendre":
            return Placement(ligne=("" if brut is None else str(brut)).strip(), tout_prendre=True)
        return Placement(ligne=m["ligne"])
    for r in dec.get("regles", []):
        if condition(r.get("si"), lec, reglages):
            return _resultat(r, lec, ctx)
    return _resultat(dec.get("defaut") or {}, lec, ctx)


def lignes_fixes(dec: dict) -> list[str]:
    """Lignes connues d'avance (« ligne » fixe) : affichées dans la grille même sans client."""
    res = []
    for r in [*dec.get("regles", []), dec.get("defaut") or {}]:
        if r.get("ligne") and "calculette" not in r and "champ" not in r and r["ligne"] not in res:
            res.append(r["ligne"])
    return res


def base_de_ligne(definition: dict, ligne: str) -> str | None:
    """Base d'une ligne de quota (B-09) : chaque base a son questionnaire. Aucune base si le modèle n'en a pas."""
    bases = definition.get("bases")
    if not bases:
        return None
    return (bases.get("par_ligne") or {}).get(ligne, bases.get("defaut"))


# --- Sélection ---------------------------------------------------------------------------


def fenetre(jour: date, jours: int) -> tuple[datetime, datetime]:
    debut = datetime.combine(jour, datetime.min.time())
    return debut, debut + timedelta(days=jours)


def _date_recence(e: Enregistrement, colonnes: list[str]) -> datetime | None:
    for c in colonnes:
        v = e.champs.get(c)
        if v:
            return v
    return None


def selectionner(definition: dict, ctx: Contexte, enregistrements: dict[str, list[Enregistrement]],
                 jointes: dict[str, Enregistrement], jour: date) -> tuple[list[Retenu], list[dict], list[str]]:
    """Renvoie les tickets retenus, les deux étapes de l'entonnoir propres au modèle et les blocages."""
    reglages = ctx.reglages
    sources = definition["sources"]
    ent = definition.get("entonnoir") or {}
    jours_max = max((s.get("fenetre") or {}).get("jours", 1) for s in sources)
    extra = {"debut": f"{jour:%d/%m}", "fin": f"{jour + timedelta(days=jours_max - 1):%d/%m}", "jour": f"{jour:%d/%m/%Y}"}
    total = sum(len(enregistrements.get(s["source"], [])) for s in sources)
    etape1 = {"etape": libelle(ent.get("chargement") or "Lignes chargées pour la date", reglages, extra), "lignes": total}
    if ent.get("detail_chargement"):
        etape1["detail"] = {s.get("libelle") or s["source"]: len(enregistrements.get(s["source"], [])) for s in sources}
    entonnoir = [etape1]

    dec = definition.get("decoupage") or {"regles": [], "defaut": {"ligne": "Toutes"}}
    corr_index: dict = {}
    for c in ctx.correspondances:
        corr_index[(c["origine"], cle(c["valeur_source"]))] = c
    autres_index = {s["source"]: {g for (o, g) in corr_index if o != s["source"]} for s in sources}
    jointure = definition.get("jointure")
    champs = definition.get("champs") or {}
    filtres = definition.get("filtres") or []
    donnees_def = definition.get("donnees") or {}
    dedoublonnage = definition.get("dedoublonnage", "numero")

    rejets: Counter = Counter()
    bloquants: Counter = Counter()
    bases: Counter = Counter()
    jointes_trouvees = 0
    retenus: list[Retenu] = []
    for s in sources:
        recence = s.get("recence") or (s.get("fenetre") or {}).get("colonnes") or []
        for e in enregistrements.get(s["source"], []):
            jointe = None
            if jointure and e.source in (jointure.get("pour") or [x["source"] for x in sources]):
                jointe = jointes.get(str(e.champs.get(jointure["colonne"]) or ""))
                jointes_trouvees += jointe is not None
            lec = Lecture(e, jointe)
            for nom, expr in champs.items():
                v = evaluer(expr, lec, reglages)
                if isinstance(expr, dict) and expr.get("normaliser"):
                    v = normaliser_libelle(v, expr["normaliser"], reglages)
                lec.calcules[nom] = v
            p = placer(dec, lec, ctx, reglages, corr_index, autres_index)
            if p.bloquant is not None:
                bloquants[p.bloquant] += 1
                continue
            if p.rejet:
                rejets[libelle(p.rejet, reglages)] += 1
                continue
            lec.calcules["_ligne"], lec.calcules["_base"] = p.ligne, p.base
            exclu = None
            for f in filtres:
                ok = condition(f.get("si"), lec, reglages)
                if (f.get("action", "exclure") == "exclure") == ok:
                    exclu = libelle(f.get("rejet") or "filtre", reglages)
                    break
            if exclu:
                rejets[exclu] += 1
                continue
            if p.base:
                bases[p.base] += 1
            donnees = {k: evaluer(x, lec, reglages) for k, x in donnees_def.items()}
            retenus.append(Retenu(
                e.numero, e.motif_rejet, _date_recence(e, recence), p.ligne, f"{e.source}:{e.id}", donnees,
                tout_prendre=p.tout_prendre, cle=f"{e.source}:{e.numero}" if dedoublonnage == "source_numero" else None))

    etape2 = {"etape": libelle(ent.get("selection") or "Après sélection", reglages, extra), "lignes": len(retenus)}
    rejets_non_nuls = {k: n for k, n in rejets.items() if n}
    if rejets_non_nuls:
        etape2["rejets"] = rejets_non_nuls
    if ent.get("detail_selection") == "base":
        etape2["detail"] = dict(bases)
    elif ent.get("detail_selection") == "jointure" and jointure:
        etape2["detail"] = {jointure.get("libelle_trouve") or "avec ligne jointe": jointes_trouvees,
                            jointure.get("libelle_absent") or "valeur d'origine conservée": len(retenus) - jointes_trouvees}
    entonnoir.append(etape2)
    modele_blocage = dec.get("blocage") or "La valeur « {valeur} » ({n} lignes) n'est rattachée à aucune ligne de quota."
    blocages = [libelle(modele_blocage, reglages, {"valeur": g, "n": n}) for g, n in sorted(bloquants.items())]
    return retenus, entonnoir, blocages
