"""Module F : indicateurs (11.1), axes d'analyse (11.2), suivi COPC, verbatims, agrégats mensuels."""
import calendar
import re
import statistics
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..engine.questionnaire import AUTRE, questions as questions_de
from ..models import (
    STATUTS_FINAUX,
    CalculetteLigne,
    Campagne,
    Entree,
    IndicateurMensuel,
    Lancement,
    QuestionnaireVersion,
    Reponse,
    StatutAgentHisto,
    SuiviClient,
    Tentative,
    Utilisateur,
)

CONTACT = ("sondee", "refus", "hors_cible")
FINAUX = tuple(s for s in STATUTS_FINAUX if s != "annulee")
AXES_DONNEES = ("service", "site", "groupe", "conseiller", "motif", "canal")


@dataclass
class Filtres:
    debut: date
    fin: date
    campagne_id: int | None = None
    lancement_id: int | None = None
    ligne: str | None = None
    service: str | None = None
    site: str | None = None
    groupe: str | None = None
    conseiller: str | None = None
    motif: str | None = None
    canal: str | None = None
    agent_id: int | None = None
    agents_autorises: set[int] | None = None  # superviseur : son équipe ; agent : lui-même (section 2)
    # Site : lancements des campagnes du site et lancements qu'il traite ; None : tous (vision globale)
    lancements_autorises: set[int] | None = None
    campagnes_autorisees: set[int] | None = None
    agents_du_site: set[int] | None = None

    def precedente(self) -> "Filtres":
        duree = (self.fin - self.debut).days + 1
        return Filtres(**{**self.__dict__, "debut": self.debut - timedelta(days=duree), "fin": self.debut - timedelta(days=1)})


@dataclass
class Lot:
    """Les entrées terminées qui répondent aux filtres, avec ce qu'il faut pour calculer les indicateurs."""

    entrees: list[Entree]
    agent_final: dict[int, int | None]
    campagnes: dict[int, Campagne] = field(default_factory=dict)
    lancements: dict[int, Lancement] = field(default_factory=dict)


def _bornes(f: Filtres) -> tuple[datetime, datetime]:
    return datetime.combine(f.debut, datetime.min.time()), datetime.combine(f.fin + timedelta(days=1), datetime.min.time())


def charger(db: Session, f: Filtres) -> Lot:
    debut, fin = _bornes(f)
    stmt = (select(Entree, Lancement).join(Lancement, Lancement.id == Entree.lancement_id)
            .where(Entree.statut.in_(FINAUX), Entree.final_le >= debut, Entree.final_le < fin))
    if f.campagne_id:
        stmt = stmt.where(Lancement.campagne_id == f.campagne_id)
    if f.lancement_id:
        stmt = stmt.where(Entree.lancement_id == f.lancement_id)
    if f.ligne:
        stmt = stmt.where(Entree.ligne == f.ligne)
    if f.lancements_autorises is not None:
        stmt = stmt.where(Entree.lancement_id.in_(f.lancements_autorises or {-1}))
    rows = db.execute(stmt).all()
    lancements = {l.id: l for _, l in rows}
    entrees = []
    for e, _ in rows:
        d = e.donnees or {}
        if any(getattr(f, a) and (d.get(a) or "").strip().upper() != getattr(f, a).strip().upper() for a in AXES_DONNEES):
            continue
        entrees.append(e)
    agent_final = _agents_finaux(db, [e.id for e in entrees])
    if f.agent_id or f.agents_autorises is not None:
        entrees = [e for e in entrees if (not f.agent_id or agent_final.get(e.id) == f.agent_id)
                   and (f.agents_autorises is None or agent_final.get(e.id) in f.agents_autorises)]
    campagnes = {c.id: c for c in db.scalars(select(Campagne))}
    return Lot(entrees, agent_final, campagnes, lancements)


def _agents_finaux(db: Session, ids: list[int]) -> dict[int, int | None]:
    """Agent sondeur d'une entrée : celui qui a saisi sa dernière issue."""
    res: dict[int, int | None] = {}
    for i in range(0, len(ids), 2000):
        for eid, agent in db.execute(select(Tentative.entree_id, Tentative.agent_id).where(
                Tentative.entree_id.in_(ids[i:i + 2000]), Tentative.issue.is_not(None)).order_by(Tentative.id)):
            res[eid] = agent
    return res


def _en_lots(ids: list[int], taille: int = 2000):
    for i in range(0, len(ids), taille):
        yield ids[i:i + taille]


class _Definitions:
    """Questions des versions de questionnaire, mises en cache : code → question, et questions d'indicateur."""

    def __init__(self, db: Session):
        self.db = db
        self.cache: dict[int, dict] = {}

    def __call__(self, version_id: int | None) -> dict:
        if version_id not in self.cache:
            v = self.db.get(QuestionnaireVersion, version_id) if version_id else None
            qs = {q["code"]: q for q in questions_de(v.definition)} if v else {}
            ind = {}
            for q in qs.values():
                if q.get("indicateur") and q["indicateur"] not in ind:
                    ind[q["indicateur"]] = q
            self.cache[version_id] = {"questions": qs, "indicateurs": ind}
        return self.cache[version_id]


def rang(question: dict, valeur) -> int | None:
    for o in question.get("options") or []:
        if o.get("valeur") == valeur:
            return o.get("rang")
    return None


def libelle(question: dict, valeur) -> str | None:
    for o in question.get("options") or []:
        if o.get("valeur") == valeur:
            return o.get("libelle")
    return None


def _date_ticket(e: Entree) -> datetime | None:
    t = (e.donnees or {}).get("date_ticket")
    try:
        return datetime.strptime(t, "%d/%m/%Y") if t else None
    except ValueError:
        return None


def compteurs(db: Session, entrees: list[Entree], defs: _Definitions | None = None) -> dict:
    """Compteurs bruts (additifs : ils s'agrègent par mois et se recombinent)."""
    defs = defs or _Definitions(db)
    c = defaultdict(int)
    ids = [e.id for e in entrees]
    sondees = [e for e in entrees if e.statut == "sondee"]
    for e in entrees:
        c["finales"] += 1
        c["contact"] += e.statut in CONTACT
        c["sondees"] += e.statut == "sondee"
        c["refus"] += e.statut == "refus"
    for lot in _en_lots(ids):
        c["tentatives"] += db.scalar(select(func.count()).select_from(Tentative).where(
            Tentative.entree_id.in_(lot), Tentative.issue.is_not(None))) or 0
    reponses: dict[int, dict[str, object]] = defaultdict(dict)
    for lot in _en_lots([e.id for e in sondees]):
        for r in db.scalars(select(Reponse).where(Reponse.entree_id.in_(lot))):
            reponses[r.entree_id][r.question] = r.valeur
    delais = []
    for e in sondees:
        ind = defs(e.questionnaire_version_id)["indicateurs"]
        rep = reponses.get(e.id, {})
        if (q := ind.get("CSAT")) and (rg := rang(q, rep.get(q["code"]))) is not None:
            c["csat_reponses"] += 1
            c["csat_favorables"] += rg >= 4
            c["dsat_defavorables"] += rg <= 2  # DSAT : Insatisfait et Très insatisfait (rangs 1 et 2)
        if (q := ind.get("NPS")) and rep.get(q["code"]) not in (None, ""):
            try:
                note = int(rep[q["code"]])
                c["nps_reponses"] += 1
                c["nps_promoteurs"] += note >= 9
                c["nps_detracteurs"] += note <= 6
            except (TypeError, ValueError):
                pass
        if (q := ind.get("FCR")) and rep.get(q["code"]) not in (None, ""):
            c["fcr_reponses"] += 1
            c["fcr_oui"] += rep[q["code"]] == "Oui"
        if (t := _date_ticket(e)) and e.final_le:
            delais.append((e.final_le - t).total_seconds() / 86400)
    c["delai_median_jours"] = round(statistics.median(delais), 1) if delais else None
    return dict(c)


def taux(c: dict) -> dict:
    """Indicateurs de la section 11.1, calculés à partir des compteurs."""
    def div(a, b):
        return c.get(a, 0) / c[b] if c.get(b) else None

    nps = None
    if c.get("nps_reponses"):
        nps = round(100 * (c.get("nps_promoteurs", 0) - c.get("nps_detracteurs", 0)) / c["nps_reponses"])
    return {
        "finales": c.get("finales", 0), "sondees": c.get("sondees", 0),
        "joignabilite": div("contact", "finales"), "completion": div("sondees", "contact"),
        "reussite": div("sondees", "finales"), "taux_refus": div("refus", "contact"),
        "tentatives_par_sonde": round(c["tentatives"] / c["sondees"], 2) if c.get("sondees") else None,
        "delai_median_jours": c.get("delai_median_jours"),
        "csat": div("csat_favorables", "csat_reponses"), "nps": nps, "fcr": div("fcr_oui", "fcr_reponses"),
        # DSAT : même dénominateur que le CSAT ; inconnu pour les mois agrégés avant son introduction
        "dsat": None if c.get("dsat_inconnu") else div("dsat_defavorables", "csat_reponses"),
        "csat_reponses": c.get("csat_reponses", 0), "nps_reponses": c.get("nps_reponses", 0),
        "fcr_reponses": c.get("fcr_reponses", 0), "contact": c.get("contact", 0),
    }


def synthese(db: Session, f: Filtres, lot: "Lot | None" = None) -> dict:
    """F-01 : indicateurs de la période et de la période précédente, pour la comparaison."""
    actuel = taux(compteurs(db, (lot or charger(db, f)).entrees))
    precedent = taux(compteurs(db, charger(db, f.precedente()).entrees))
    p = f.precedente()
    return {"periode": {"debut": f.debut, "fin": f.fin}, "precedente": {"debut": p.debut, "fin": p.fin},
            "indicateurs": actuel, "indicateurs_precedents": precedent}


def serie_jours(db: Session, f: Filtres, lot: "Lot | None" = None) -> list[dict]:
    lot = lot or charger(db, f)
    defs = _Definitions(db)
    par_jour: dict[date, list[Entree]] = defaultdict(list)
    for e in lot.entrees:
        par_jour[e.final_le.date()].append(e)
    res = []
    j = f.debut
    while j <= f.fin:
        res.append({"jour": j, "debut": j, "fin": j, **taux(compteurs(db, par_jour.get(j, []), defs))})
        j += timedelta(days=1)
    return res


def serie_semaines(db: Session, f: Filtres, lot: "Lot | None" = None) -> list[dict]:
    """Semaine par semaine (du lundi au dimanche, bornée à la période) : plus lisible quand les sondages d'un jour
    sont peu nombreux."""
    lot = lot or charger(db, f)
    defs = _Definitions(db)
    par_semaine: dict[date, list[Entree]] = defaultdict(list)
    for e in lot.entrees:
        j = e.final_le.date()
        par_semaine[j - timedelta(days=j.weekday())].append(e)
    res = []
    lundi = f.debut - timedelta(days=f.debut.weekday())
    while lundi <= f.fin:
        debut, fin = max(lundi, f.debut), min(lundi + timedelta(days=6), f.fin)
        res.append({"jour": debut, "debut": debut, "fin": fin, **taux(compteurs(db, par_semaine.get(lundi, []), defs))})
        lundi += timedelta(days=7)
    return res


def _cle_dimension(lot: Lot, e: Entree, dim: str) -> str:
    if dim == "campagne":
        return lot.campagnes[lot.lancements[e.lancement_id].campagne_id].nom
    if dim == "ligne":
        return e.ligne
    if dim == "lancement":
        l = lot.lancements[e.lancement_id]
        return f"#{l.id} {lot.campagnes[l.campagne_id].nom} du {l.date_reference:%d/%m/%Y}"
    return (e.donnees or {}).get(dim) or "(non renseigné)"


def par_dimension(db: Session, f: Filtres, dim: str, lot: "Lot | None" = None) -> list[dict]:
    lot = lot or charger(db, f)
    defs = _Definitions(db)
    groupes: dict[str, list[Entree]] = defaultdict(list)
    if dim == "agent":
        noms = {u.id: u.nom for u in db.scalars(select(Utilisateur))}
        for e in lot.entrees:
            groupes[noms.get(lot.agent_final.get(e.id), "(sans agent)")].append(e)
    else:
        for e in lot.entrees:
            groupes[_cle_dimension(lot, e, dim)].append(e)
    lignes = [{"valeur": k, **taux(compteurs(db, v, defs))} for k, v in groupes.items()]
    return sorted(lignes, key=lambda x: -x["finales"])


# --- Suivi COPC (F-02) --------------------------------------------------------------


def _jours_ouvres(c: Campagne, debut: date, fin: date) -> int:
    jours = set(c.jours_appel or [0, 1, 2, 3, 4])
    return sum(1 for i in range((fin - debut).days + 1) if (debut + timedelta(days=i)).weekday() in jours)


def copc(db: Session, mois: str, campagne_id: int | None = None, aujourdhui: date | None = None,
         campagnes: set[int] | None = None) -> list[dict]:
    """Atteinte de l'objectif mensuel par ligne (sondés du mois ÷ volume réel à sonder) et projection de fin de mois."""
    aujourdhui = aujourdhui or date.today()
    annee, m = map(int, mois.split("-"))
    debut = date(annee, m, 1)
    fin = date(annee, m, calendar.monthrange(annee, m)[1])
    actualiser_mois(db, mois)
    reel = {(i.campagne_id, i.ligne): i for i in db.scalars(select(IndicateurMensuel).where(IndicateurMensuel.mois == mois))}
    res = []
    stmt = select(Campagne).where(Campagne.actif.is_(True)).order_by(Campagne.id)
    if campagne_id:
        stmt = stmt.where(Campagne.id == campagne_id)
    if campagnes is not None:
        stmt = stmt.where(Campagne.id.in_(campagnes or {-1}))
    for c in db.scalars(stmt):
        ecoules = _jours_ouvres(c, debut, min(aujourdhui, fin)) if aujourdhui >= debut else 0
        total = _jours_ouvres(c, debut, fin)
        lignes = {l.ligne: l for l in db.scalars(select(CalculetteLigne).where(CalculetteLigne.campagne_id == c.id)
                                                 .order_by(CalculetteLigne.ordre))}
        noms = list(lignes) + sorted({lg for (cid, lg) in reel if cid == c.id and lg not in lignes})
        for nom in noms:
            i = reel.get((c.id, nom))
            sondes = i.sondees if i else 0
            objectif = lignes[nom].volume_reel if nom in lignes else None
            projection = round(sondes / ecoules * total) if ecoules else None
            res.append({"campagne": c.nom, "campagne_id": c.id, "ligne": nom, "objectif": objectif, "sondes": sondes,
                        "atteinte": sondes / objectif if objectif else None, "projection": projection,
                        "atteinte_projetee": projection / objectif if objectif and projection is not None else None,
                        "jours_ecoules": ecoules, "jours_du_mois": total})
    return res


# --- Agrégats mensuels (3.3) ----------------------------------------------------------


def actualiser_mois(db: Session, mois: str) -> int:
    """Recalcule les compteurs du mois depuis les entrées encore présentes. Un mois déjà libéré garde ses agrégats."""
    annee, m = map(int, mois.split("-"))
    f = Filtres(date(annee, m, 1), date(annee, m, calendar.monthrange(annee, m)[1]))
    lot = charger(db, f)
    if not lot.entrees:
        return 0
    defs = _Definitions(db)
    groupes: dict[tuple[int, str], list[Entree]] = defaultdict(list)
    for e in lot.entrees:
        groupes[(lot.lancements[e.lancement_id].campagne_id, e.ligne)].append(e)
    existants = {(i.campagne_id, i.ligne): i for i in db.scalars(select(IndicateurMensuel).where(IndicateurMensuel.mois == mois))}
    objectifs = {(l.campagne_id, l.ligne): l.volume_reel for l in db.scalars(select(CalculetteLigne))}
    champs = ("finales", "contact", "sondees", "refus", "tentatives", "csat_favorables", "csat_reponses", "nps_promoteurs",
              "nps_detracteurs", "nps_reponses", "fcr_oui", "fcr_reponses", "dsat_defavorables")
    for cle, entrees in groupes.items():
        c = compteurs(db, entrees, defs)
        i = existants.get(cle) or IndicateurMensuel(mois=mois, campagne_id=cle[0], ligne=cle[1])
        for k in champs:
            setattr(i, k, c.get(k, 0))
        i.objectif, i.calcule_le = objectifs.get(cle), datetime.now()
        db.add(i)
    db.commit()
    return len(groupes)


def serie_mois(db: Session, debut: str, fin: str, campagne_id: int | None = None,
               campagnes: set[int] | None = None) -> list[dict]:
    """F-01, mois par mois : lue dans les agrégats, donc disponible même après la libération de l'outil."""
    mois = []
    a, m = map(int, debut.split("-"))
    while f"{a:04d}-{m:02d}" <= fin:
        mois.append(f"{a:04d}-{m:02d}")
        a, m = (a + 1, 1) if m == 12 else (a, m + 1)
    res = []
    for x in mois:
        actualiser_mois(db, x)
        stmt = select(IndicateurMensuel).where(IndicateurMensuel.mois == x)
        if campagne_id:
            stmt = stmt.where(IndicateurMensuel.campagne_id == campagne_id)
        if campagnes is not None:
            stmt = stmt.where(IndicateurMensuel.campagne_id.in_(campagnes or {-1}))
        total: dict = defaultdict(int)
        for i in db.scalars(stmt):
            for k in ("finales", "contact", "sondees", "refus", "tentatives", "csat_favorables", "csat_reponses",
                      "nps_promoteurs", "nps_detracteurs", "nps_reponses", "fcr_oui", "fcr_reponses"):
                total[k] += getattr(i, k)
            if i.dsat_defavorables is None:  # mois agrégé avant le DSAT et dont les entrées sont purgées
                total["dsat_inconnu"] += i.csat_reponses
            else:
                total["dsat_defavorables"] += i.dsat_defavorables
        res.append({"mois": x, **taux(total)})
    return res


# --- Productivité des agents (11.1) ------------------------------------------------------


def productivite(db: Session, f: Filtres) -> list[dict]:
    debut, fin = _bornes(f)
    agents = db.scalars(select(Utilisateur).where(Utilisateur.role == "agent").order_by(Utilisateur.nom))
    res = []
    now = datetime.now()
    for a in agents:
        if f.agent_id and a.id != f.agent_id or f.agents_autorises is not None and a.id not in f.agents_autorises:
            continue
        stmt_t = select(Tentative).where(Tentative.agent_id == a.id, Tentative.fin >= debut, Tentative.fin < fin,
                                         Tentative.issue.is_not(None))
        if f.lancements_autorises is not None:
            # Site : ses agents, et ceux d'autres sites sur les lancements de ses campagnes
            stmt_t = stmt_t.join(Entree, Entree.id == Tentative.entree_id).where(
                Entree.lancement_id.in_(f.lancements_autorises or {-1}))
        tentatives = list(db.scalars(stmt_t))
        if f.agents_du_site is not None and a.id not in f.agents_du_site and not tentatives:
            continue
        presence = 0.0
        for h in db.scalars(select(StatutAgentHisto).where(
                StatutAgentHisto.utilisateur_id == a.id, StatutAgentHisto.statut.in_(("disponible", "en_appel")),
                StatutAgentHisto.debut < fin, (StatutAgentHisto.fin.is_(None)) | (StatutAgentHisto.fin > debut))):
            presence += max((min(h.fin or now, fin) - max(h.debut, debut)).total_seconds(), 0)
        sondes = [t for t in tentatives if t.issue == "sonde"]
        if not tentatives and not presence:
            continue
        heures = presence / 3600
        res.append({"agent_id": a.id, "agent": a.nom, "tentatives": len(tentatives), "sondes": len(sondes),
                    "heures_presence": round(heures, 1), "sondes_par_heure": round(len(sondes) / heures, 2) if heures >= 0.1 else None,
                    "duree_moyenne_s": round(sum((t.fin - t.debut).total_seconds() for t in sondes) / len(sondes)) if sondes else None,
                    "signalees": sum(t.signalee for t in tentatives)})
    return res


# --- Verbatims (F-03) ------------------------------------------------------------------

_NUMERO = re.compile(r"(?:\+?\d{1,3}[\s.-]?)?(?:\d[\s.-]?){7,}\d")  # 8 chiffres ou plus, indicatif compris


def anonymiser(texte: str | None) -> str | None:
    """Section 11 : le lecteur ne voit jamais de numéro, même cité dans un verbatim."""
    return _NUMERO.sub("•• •• •• ••", texte) if texte else texte


# Filtres des verbatims : un choix par indicateur (l'ancien « insatisfaits / satisfaits » vise le CSAT)
FILTRES_VERBATIMS = {
    "csat_insatisfaits": ("CSAT", lambda n: n is not None and n <= 2),
    "csat_satisfaits": ("CSAT", lambda n: n is not None and n >= 4),
    "nps_detracteurs": ("NPS", lambda n: n is not None and n <= 6),
    "nps_promoteurs": ("NPS", lambda n: n is not None and n >= 9),
    "fcr_non": ("FCR", lambda v: v == "Non"),
    "fcr_oui": ("FCR", lambda v: v == "Oui"),
}
FILTRES_VERBATIMS["insatisfaits"] = FILTRES_VERBATIMS["csat_insatisfaits"]
FILTRES_VERBATIMS["satisfaits"] = FILTRES_VERBATIMS["csat_satisfaits"]


def categorie_nps(note: int) -> str:
    return "promoteur" if note >= 9 else "passif" if note >= 7 else "détracteur"


def notes_indicateurs(indicateurs: dict, valeurs: dict) -> dict:
    """Réponse du client à chaque question d'indicateur de son questionnaire : valeur de filtre et libellé affiché."""
    res = {}
    if (q := indicateurs.get("CSAT")) and valeurs.get(q["code"]) not in (None, ""):
        v = valeurs[q["code"]]
        res["CSAT"] = (rang(q, v), libelle(q, v) or str(v))
    if (q := indicateurs.get("NPS")) and valeurs.get(q["code"]) not in (None, ""):
        try:
            n = int(valeurs[q["code"]])
            res["NPS"] = (n, f"{n} · {categorie_nps(n)}")
        except (TypeError, ValueError):
            pass
    if (q := indicateurs.get("FCR")) and valeurs.get(q["code"]) not in (None, ""):
        v = valeurs[q["code"]]
        res["FCR"] = (v, libelle(q, v) or str(v))
    return res


def _sens(notes: dict) -> int:
    """Couleur du verbatim : CSAT (1-2 négatif, 4-5 positif), à défaut NPS (détracteur, promoteur)."""
    if "CSAT" in notes and notes["CSAT"][0] is not None:
        r = notes["CSAT"][0]
        return -1 if r <= 2 else 1 if r >= 4 else 0
    if "NPS" in notes:
        n = notes["NPS"][0]
        return -1 if n <= 6 else 1 if n >= 9 else 0
    return 0


def verbatims(db: Session, f: Filtres, recherche: str | None = None, note: str | None = None, anonyme: bool = False,
              limite: int = 500) -> list[dict]:
    lot = charger(db, f)
    defs = _Definitions(db)
    sondees = {e.id: e for e in lot.entrees if e.statut == "sondee"}
    noms = {u.id: u.nom for u in db.scalars(select(Utilisateur))}
    mots = [m for m in (recherche or "").lower().split() if m]
    filtre = FILTRES_VERBATIMS.get(note or "")
    res = []
    reponses: dict[int, list[Reponse]] = defaultdict(list)
    for lot_ids in _en_lots(list(sondees)):
        for r in db.scalars(select(Reponse).where(Reponse.entree_id.in_(lot_ids))):
            reponses[r.entree_id].append(r)
    for eid, rs in reponses.items():
        e = sondees[eid]
        d = defs(e.questionnaire_version_id)
        notes = notes_indicateurs(d["indicateurs"], {r.question: r.valeur for r in rs})
        if filtre and not (filtre[0] in notes and filtre[1](notes[filtre[0]][0])):
            continue  # sans réponse à l'indicateur filtré, le verbatim n'est pas retenu
        for r in rs:
            q = d["questions"].get(r.question, {})
            intitule = f"{r.question} · {(q.get('texte') or {}).get('fr', '')}"
            textes = []  # (texte, question affichée)
            if q.get("type") == "texte" and r.valeur:
                textes.append((str(r.valeur), intitule))
            if r.precision and (r.valeur == AUTRE or (isinstance(r.valeur, list) and AUTRE in r.valeur)):
                textes.append((f"Autre : {r.precision}", intitule))
            if r.commentaire:
                textes.append((r.commentaire, intitule))
            # Commentaire demandé sur une réponse précise (« Commentaire sur « Non » »)
            choisies = r.valeur if isinstance(r.valeur, list) else [r.valeur]
            for v, t in (r.commentaires_choix or {}).items():
                if (t or "").strip() and v in choisies:
                    textes.append((t.strip(), f"{intitule} · sur « {libelle(q, v) or v} »"))
            for t, question in textes:
                if mots and not all(m in t.lower() for m in mots):
                    continue
                l = lot.lancements[e.lancement_id]
                res.append({"entree_id": None if anonyme else e.id, "date": e.final_le, "campagne": lot.campagnes[l.campagne_id].nom,
                            "ligne": e.ligne, "question": question,
                            "texte": anonymiser(t) if anonyme else t,
                            "csat": notes.get("CSAT", (None, None))[1], "rang": notes.get("CSAT", (None, None))[0],
                            "nps": notes.get("NPS", (None, None))[1], "fcr": notes.get("FCR", (None, None))[1],
                            "sens": _sens(notes),
                            "agent": noms.get(lot.agent_final.get(e.id))})
    res.sort(key=lambda x: x["date"], reverse=True)
    return res[:limite]


# --- Clients très insatisfaits (F-06) ------------------------------------------------------


def verifier_insatisfaction(db: Session, e: Entree) -> SuiviClient | None:
    """Note de satisfaction au plus bas (rang 1) ou NPS de 0 à 3 : remonté au gestionnaire pour action."""
    d = _Definitions(db)(e.questionnaire_version_id)["indicateurs"]
    valeurs = {r.question: r.valeur for r in db.scalars(select(Reponse).where(Reponse.entree_id == e.id))}
    motifs = []
    if (q := d.get("CSAT")) and rang(q, valeurs.get(q["code"])) == 1:
        motifs.append(f"{q['code']} : {valeurs[q['code']]}")
    if (q := d.get("NPS")) and valeurs.get(q["code"]) not in (None, ""):
        try:
            if int(valeurs[q["code"]]) <= 3:
                motifs.append(f"{q['code']} : NPS {valeurs[q['code']]}")
        except (TypeError, ValueError):
            pass
    if not motifs or db.scalar(select(SuiviClient).where(SuiviClient.entree_id == e.id)):
        return None
    s = SuiviClient(entree_id=e.id, motif=" ; ".join(motifs))
    db.add(s)
    return s


AXES_FILTRES = ("campagne_id", "lancement_id", "ligne", *AXES_DONNEES, "agent_id")


def _norm(v) -> str:
    return str(v).strip().upper()


def axes(db: Session, f: Filtres, agent_impose: bool = False) -> dict:
    """Valeurs proposées dans chaque filtre, en cascade : la liste d'un axe est calculée sur les entrées terminées
    qui respectent tous les AUTRES filtres choisis (ex. les conseillers des tickets du lancement choisi, les agents
    qui ont réellement traité ces entrées). Une valeur choisie reste proposée, même si elle ne donne plus rien."""
    base = Filtres(f.debut, f.fin, lancements_autorises=f.lancements_autorises, agents_autorises=f.agents_autorises,
                   agent_id=f.agent_id if agent_impose else None)
    lot = charger(db, base)
    choix = {a: getattr(f, a) for a in AXES_FILTRES if getattr(f, a) not in (None, "") and not (a == "agent_id" and agent_impose)}

    def valeurs(e: Entree) -> dict:
        d = e.donnees or {}
        return {"campagne_id": lot.lancements[e.lancement_id].campagne_id, "lancement_id": e.lancement_id, "ligne": e.ligne,
                **{a: d.get(a) for a in AXES_DONNEES}, "agent_id": lot.agent_final.get(e.id)}

    def egal(a, v, attendu) -> bool:
        if v in (None, ""):
            return False
        return v == attendu if a in ("campagne_id", "lancement_id", "agent_id") else _norm(v) == _norm(attendu)

    lignes = [valeurs(e) for e in lot.entrees]
    comptes: dict[str, dict] = {a: defaultdict(int) for a in AXES_FILTRES}
    for v in lignes:
        for a in AXES_FILTRES:
            # l'entrée compte pour l'axe a si elle respecte tous les autres filtres choisis
            if all(egal(b, v[b], attendu) for b, attendu in choix.items() if b != a) and v[a] not in (None, ""):
                comptes[a][v[a]] += 1
    for a, attendu in choix.items():
        hors_perimetre = (a == "lancement_id" and f.lancements_autorises is not None and attendu not in f.lancements_autorises) \
            or (a == "campagne_id" and f.campagnes_autorisees is not None and attendu not in f.campagnes_autorisees) \
            or (a == "agent_id" and f.agents_autorises is not None and attendu not in f.agents_autorises)
        if not hors_perimetre and not any(egal(a, k, attendu) for k in comptes[a]):
            comptes[a][attendu] += 0  # la valeur choisie reste dans la liste
    res = {a: sorted(comptes[a], key=lambda x: str(x).upper())[:300] for a in AXES_DONNEES}
    res["ligne"] = sorted(comptes["ligne"])
    res["comptes"] = {a: {str(k): n for k, n in comptes[a].items()} for a in AXES_FILTRES}
    campagnes = {c.id: c for c in db.scalars(select(Campagne).where(Campagne.id.in_(set(comptes["campagne_id"]) or {-1})))}
    res["campagnes"] = [{"id": c.id, "nom": c.nom} for c in sorted(campagnes.values(), key=lambda c: c.id)]
    lancs = {l.id: l for l in db.scalars(select(Lancement).where(Lancement.id.in_(set(comptes["lancement_id"]) or {-1})))}
    noms_c = {c.id: c.nom for c in db.scalars(select(Campagne))}
    res["lancements"] = [{"id": l.id, "libelle": f"#{l.id} {noms_c.get(l.campagne_id, '')} du {l.date_reference:%d/%m}"}
                         for l in sorted(lancs.values(), key=lambda l: -l.id)]
    if not agent_impose:
        noms = dict(db.execute(select(Utilisateur.id, Utilisateur.nom).where(
            Utilisateur.id.in_(set(comptes["agent_id"]) or {-1}))).all())
        res["agents"] = [{"id": i, "nom": n} for i, n in sorted(noms.items(), key=lambda x: x[1])]
    return res