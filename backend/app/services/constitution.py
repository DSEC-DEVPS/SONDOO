"""Module A : lancement, nettoyage, exclusion, quotas et validation d'une base (sections 4 et 5)."""
import random
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta

from sqlalchemy import func, insert, select
from sqlalchemy.orm import Session

from ..engine import pipeline as pl
from ..engine import quotas as q
from ..models import (
    STATUTS_FINAUX,
    CalculetteLigne,
    Campagne,
    Candidat,
    CorrespondanceLigne,
    DejaSonde,
    Entree,
    Lancement,
    NumeroPermanent,
    ParametreQuota,
    Questionnaire,
    QuestionnaireVersion,
    Quota,
)
from . import modeles as mod
from .audit import journaliser


class ErreurLancement(Exception):
    pass


def _cle(v: str | None) -> str:
    return (v or "").strip().upper()


def numeros_exclus(db: Session, campagne: Campagne, jour: date, delai: int) -> tuple[set[str], set[str]]:
    """(DEJA SONDE de la campagne de moins de `delai` jours, numéros PERMANENT actifs)."""
    limite = jour - timedelta(days=delai)
    deja = set(db.scalars(select(DejaSonde.numero).where(
        DejaSonde.campagne_id == campagne.id, DejaSonde.retire.is_(False), DejaSonde.date > limite)))
    permanents = set(db.scalars(select(NumeroPermanent.numero).where(NumeroPermanent.statut == "actif")))
    return deja, permanents


def definition_lancement(db: Session, lancement: Lancement) -> dict:
    """Définition du modèle figée au calcul ; à défaut (lancement d'avant les modèles), celle de la campagne."""
    d = ((lancement.instantane or {}).get("modele") or {}).get("definition")
    if d:
        return d
    return mod.definition_campagne(db, lancement.campagne)[0]


def version_publiee(db: Session, campagne_id: int, base: str | None = None) -> QuestionnaireVersion | None:
    """Version publiée du questionnaire de la base ; à défaut, celle du questionnaire sans base."""
    stmt = (select(QuestionnaireVersion).join(Questionnaire, Questionnaire.id == QuestionnaireVersion.questionnaire_id)
            .where(Questionnaire.campagne_id == campagne_id, QuestionnaireVersion.statut == "publie")
            .order_by(QuestionnaireVersion.publiee_le.desc()).limit(1))
    if base:
        v = db.scalar(stmt.where(Questionnaire.base == base))
        if v:
            return v
    return db.scalar(stmt.where(Questionnaire.base.is_(None)))


def calculette(db: Session, campagne_id: int) -> list[CalculetteLigne]:
    return list(db.scalars(select(CalculetteLigne).where(CalculetteLigne.campagne_id == campagne_id)
                           .order_by(CalculetteLigne.ordre, CalculetteLigne.id)))


def _planchers(pq: ParametreQuota | None) -> dict[str, int]:
    """Planchers par ligne ; les deux colonnes d'origine du SVI restent lues si la ligne n'a pas de valeur."""
    if pq is None:
        return {}
    res = {}
    if pq.plancher_abandon is not None:
        res[q.ABANDON] = pq.plancher_abandon
    if pq.plancher_avec_sortie is not None:
        res[q.AVEC_SORTIE] = pq.plancher_avec_sortie
    res.update({k: v for k, v in (pq.planchers or {}).items() if v is not None})
    return res


def _instantane(db: Session, campagne: Campagne, definition: dict, version) -> dict:
    pq = db.get(ParametreQuota, campagne.id)
    return {
        "modele": {"id": version.modele_id, "version_id": version.id, "numero": version.numero, "definition": definition},
        "reglages": mod.reglages(campagne, definition),
        "delai_exclusion_jours": campagne.delai_exclusion_jours,
        "calculette": [
            {"ligne": l.ligne, "volume_a_sonder": l.volume_a_sonder, "volume_reel": l.volume_reel,
             "volume_journalier": l.volume_journalier, "volume_mensuel_majore": l.volume_mensuel_majore,
             "volume_journalier_majore": l.volume_journalier_majore, "echantillon": q.echantillon(l.volume_journalier_majore)}
            for l in calculette(db, campagne.id)
        ],
        "parametres_quota": {"capacite": pq.capacite if pq else None, "plancher_abandon": pq.plancher_abandon if pq else None,
                             "plancher_avec_sortie": pq.plancher_avec_sortie if pq else None,
                             "volume_oe": pq.volume_oe if pq else None, "planchers": _planchers(pq)},
        "correspondances": [
            {"origine": c.origine, "valeur_source": c.valeur_source, "action": c.action, "ligne": c.ligne}
            for c in db.scalars(select(CorrespondanceLigne).where(CorrespondanceLigne.campagne_id == campagne.id))
        ],
        "filtres": campagne.filtres or {},
        "parametres_appel": {"max_tentatives": campagne.max_tentatives, "delais_tentatives_min": campagne.delais_tentatives_min,
                             "heure_debut": campagne.heure_debut, "heure_fin": campagne.heure_fin,
                             "delai_traitement_h": campagne.delai_traitement_h},
    }


def _nettoyer(db: Session, campagne: Campagne, inst: dict, retenus: list[pl.Retenu], entonnoir: list) -> list[dict]:
    """5.1 à 5.3, communs à toutes les campagnes : numéros valides, dédoublonnage, DEJA SONDE, PERMANENT."""
    valides = []
    motifs_num: Counter = Counter()
    for r in retenus:
        if r.numero:
            valides.append(r)
        else:
            motifs_num[r.motif_rejet or "numéro absent"] += 1
    entonnoir.append({"etape": "Numéros valides", "lignes": len(valides), "rejets": dict(motifs_num)})
    # 5.2 : un client par clé (le numéro, ou le numéro par source selon le modèle) ; on garde le ticket le plus récent
    par_cle: dict[str, pl.Retenu] = {}
    for r in valides:
        cle = r.cle or r.numero
        actuel = par_cle.get(cle)
        if actuel is None or (r.date or datetime.min) > (actuel.date or datetime.min):
            par_cle[cle] = r
    entonnoir.append({"etape": "Après dédoublonnage", "lignes": len(par_cle),
                      "rejets": {"doublons": len(valides) - len(par_cle)}})
    deja, permanents = numeros_exclus(db, campagne, date.today(), inst["delai_exclusion_jours"])
    apres_deja = [r for r in par_cle.values() if r.numero not in deja]
    eligibles = [r for r in apres_deja if r.numero not in permanents]
    entonnoir.append({"etape": f"Après DEJA SONDE ({inst['delai_exclusion_jours']} jours)", "lignes": len(apres_deja),
                      "rejets": {"déjà sondés": len(par_cle) - len(apres_deja)}})
    entonnoir.append({"etape": "Après numéros PERMANENT", "lignes": len(eligibles),
                      "rejets": {"PERMANENT": len(apres_deja) - len(eligibles)}})
    return [{"ligne": r.ligne, "numero": r.numero, "source_ref": r.source_ref, "donnees": r.donnees,
             "tout_prendre": r.tout_prendre} for r in sorted(eligibles, key=lambda r: (r.numero, r.source_ref))]


@dataclass
class ResultatQuotas:
    lignes: list[q.LigneQuota]
    capacite: int | None = None
    blocages: list[str] = field(default_factory=list)
    alertes: list[str] = field(default_factory=list)


def _service_site(ligne: str) -> tuple[str, str]:
    service, _, site = ligne.rpartition(" ")
    return service, site


def _quotas(definition: dict, inst: dict, candidats: list[dict]) -> ResultatQuotas:
    """Dimensionnement (5.5 à 5.9) selon la stratégie du modèle."""
    dispo = Counter(c["ligne"] for c in candidats)
    echantillons = {l["ligne"]: l["echantillon"] for l in inst["calculette"]}
    pq = inst["parametres_quota"]
    dim = definition.get("dimensionnement") or {}
    strategie = dim.get("strategie")
    if strategie == "echantillon":
        tout = {c["ligne"] for c in candidats if c["tout_prendre"]}
        return ResultatQuotas(q.quotas_froid(echantillons, dispo, tout_prendre=tout))
    if strategie == "tous":
        # Pas de calculette : tous les clients éligibles (5.5)
        return ResultatQuotas([q.LigneQuota(l, 0, n, n, tout_prendre=True) for l, n in sorted(dispo.items())])
    if strategie == "volume":
        fixes = pl.lignes_fixes(definition.get("decoupage") or {})
        lignes = fixes + [l for l in sorted(dispo) if l not in fixes]
        volume = pq.get("volume_oe")
        if not volume:
            return ResultatQuotas([q.LigneQuota(l, 0, dispo[l], 0) for l in lignes],
                                  blocages=["Indiquez le volume du lancement (nombre de clients à tirer)."])
        total = sum(dispo[l] for l in lignes)
        alertes = [f"Seulement {total} clients disponibles pour un volume de {volume}."] if total < volume else []
        if len(lignes) == 1:
            parts = {lignes[0]: min(volume, dispo[lignes[0]])}
        else:
            cible = min(volume, total)
            parts = q.plafonner(q.plus_forts_restes({l: cible * dispo[l] / total if total else 0.0 for l in lignes}, cible),
                                dict(dispo), poids={l: float(dispo[l]) for l in lignes})
        return ResultatQuotas([q.LigneQuota(l, 0, dispo[l], parts.get(l, 0)) for l in lignes], alertes=alertes)
    if strategie not in mod.AVEC_CAPACITE:
        return ResultatQuotas([], blocages=[f"Stratégie de dimensionnement inconnue : {strategie}."])
    capacite = pq.get("capacite")
    if not capacite:
        return ResultatQuotas([q.LigneQuota(l, e, dispo[l], 0) for l, e in echantillons.items()],
                              blocages=["La capacité journalière n'est pas renseignée dans les paramètres de quota."])
    alertes = []
    total = sum(dispo.values())
    if total < capacite:
        alertes.append(f"Seulement {total} clients disponibles pour une capacité de {capacite} : la base les prend tous.")
        capacite = total
    try:
        if strategie == "capacite_prorata":
            ech = {_service_site(l): e for l, e in echantillons.items()}
            eff = {_service_site(l): dispo[l] for l in echantillons}
            # Un échantillon supérieur au disponible est d'abord ramené au disponible
            ech_dispo = {k: min(e, eff[k]) for k, e in ech.items()}
            lignes = q.quotas_chaud(ech_dispo, eff, capacite, sites_repartis=tuple(dim.get("sous_groupes_repartis") or ()),
                                    disponibles=eff)
            for l in lignes:
                l.echantillon = ech[_service_site(l.ligne)]
        else:
            ech_dispo = {s: min(e, dispo[s]) for s, e in echantillons.items()}
            a_plancher = list(dim.get("planchers") or [])
            planchers = pq.get("planchers") or {}
            lignes = q.quotas_planchers(ech_dispo, {s: dispo[s] for s in echantillons}, {k: dispo[k] for k in a_plancher},
                                        capacite, {k: planchers.get(k) or 0 for k in a_plancher})
            for l in lignes:
                l.echantillon = echantillons.get(l.ligne, 0)
    except q.ErreurQuota as e:
        return ResultatQuotas([q.LigneQuota(l, ech_, dispo[l], 0) for l, ech_ in echantillons.items()], capacite,
                              blocages=[str(e)], alertes=alertes)
    manque = capacite - sum(l.quota_calcule for l in lignes)
    if manque > 0:
        alertes.append(f"{manque} clients n'ont pas pu être placés faute de stock : ajustez la grille.")
    return ResultatQuotas(lignes, capacite, alertes=alertes)


def selectionner(db: Session, definition: dict, instantane: dict, jour: date):
    """Étapes propres au modèle : lecture des sources, jointure, découpage, filtres (5.4)."""
    ctx = pl.Contexte(reglages=instantane.get("reglages") or {},
                      lignes_calculette=[l["ligne"] for l in instantane["calculette"]],
                      correspondances=instantane["correspondances"])
    enregs, jointes = mod.lire(db, definition, jour)
    return pl.selectionner(definition, ctx, enregs, jointes, jour)


def calculer(db: Session, campagne: Campagne, jour: date, utilisateur_id: int | None, graine: int | None = None,
             forcer: bool = False, capacite: int | None = None, volume: int | None = None) -> Lancement:
    """A-05 à A-07. `capacite` et `volume` modifient les paramètres de quota pour ce lancement seulement (5.6)."""
    try:
        definition, version = mod.definition_campagne(db, campagne)
    except mod.ErreurModele as e:
        raise ErreurLancement(str(e))
    alertes = mod.completude(db, definition, jour)
    if alertes and not forcer:
        raise ErreurLancement(" ".join(alertes) + " Chargez les données ou relancez en forçant le calcul.")
    instantane = _instantane(db, campagne, definition, version)
    ajustes = {}
    if capacite is not None:
        ajustes["capacite"] = capacite
    if volume is not None:
        ajustes["volume_oe"] = volume
    if ajustes:
        instantane["parametres_quota_campagne"] = dict(instantane["parametres_quota"])
        instantane["parametres_quota"].update(ajustes)
    from .perimetre import site_executant_propose
    lancement = Lancement(campagne_id=campagne.id, date_reference=jour, statut="calcule",
                          graine=graine if graine is not None else random.randrange(1, 2**31 - 1),
                          instantane=instantane, cree_par=utilisateur_id, alertes=alertes,
                          site_executant_id=site_executant_propose(db, campagne), equipes=[])
    db.add(lancement)
    db.flush()
    retenus, entonnoir, blocages = selectionner(db, definition, instantane, jour)
    candidats = _nettoyer(db, campagne, instantane, retenus, entonnoir)
    res = _quotas(definition, instantane, candidats)
    lancement.entonnoir = entonnoir
    lancement.blocages = blocages + res.blocages
    lancement.alertes = alertes + res.alertes
    lancement.instantane = {**instantane, "capacite_effective": res.capacite}
    # Insertion groupée, dans l'ordre des candidats : le tirage les relit par identifiant (A-13)
    lignes_candidats = [{"lancement_id": lancement.id, "ligne": c["ligne"], "numero": c["numero"],
                         "source_ref": c["source_ref"], "donnees": c["donnees"]} for c in candidats]
    for i in range(0, len(lignes_candidats), 5000):
        db.execute(insert(Candidat), lignes_candidats[i:i + 5000])
    objectifs = {l["ligne"]: l["volume_reel"] for l in instantane["calculette"]}
    for i, l in enumerate(res.lignes):
        db.add(Quota(lancement_id=lancement.id, ligne=l.ligne, ordre=i, echantillon=l.echantillon,
                     disponible=l.disponible, quota_calcule=l.quota_calcule,
                     quota_final=l.disponible if l.tout_prendre else l.quota_calcule,
                     tout_prendre=l.tout_prendre, objectif_mensuel=objectifs.get(l.ligne)))
    journaliser(db, utilisateur_id, "lancement.calcul", f"lancement:{lancement.id}",
                apres={"campagne": campagne.nom, "date_reference": jour.isoformat(), "graine": lancement.graine,
                       "parametres_du_jour": ajustes or None})
    db.commit()
    return lancement


def grille(db: Session, lancement: Lancement) -> list[dict]:
    """Grille de quotas avec l'avancement du mois (5.10)."""
    lignes = list(db.scalars(select(Quota).where(Quota.lancement_id == lancement.id).order_by(Quota.ordre)))
    debut_mois = date.today().replace(day=1)
    sondes_mois = dict(db.execute(
        select(Entree.ligne, func.count()).join(Lancement, Lancement.id == Entree.lancement_id)
        .where(Lancement.campagne_id == lancement.campagne_id, Entree.statut == "sondee",
               Entree.final_le >= datetime.combine(debut_mois, datetime.min.time()))
        .group_by(Entree.ligne)).all())
    return [
        {"id": l.id, "ligne": l.ligne, "echantillon": l.echantillon, "disponible": l.disponible,
         "quota_calcule": l.quota_calcule, "quota_final": l.quota_final, "tout_prendre": l.tout_prendre,
         "sondes": l.sondes, "objectif_mensuel": l.objectif_mensuel, "sondes_mois": sondes_mois.get(l.ligne, 0)}
        for l in lignes
    ]


def capacite(db: Session, lancement: Lancement) -> int | None:
    """Stratégies avec capacité : somme des quotas = capacité (5.10). Ailleurs, pas de capacité à atteindre."""
    strategie = (definition_lancement(db, lancement).get("dimensionnement") or {}).get("strategie")
    if strategie in mod.AVEC_CAPACITE:
        inst = lancement.instantane or {}
        return inst.get("capacite_effective", (inst.get("parametres_quota") or {}).get("capacite"))
    return None


def erreurs_grille(db: Session, lancement: Lancement) -> list[str]:
    return q.controler_ajustement(grille(db, lancement), capacite(db, lancement))


def ajuster(db: Session, lancement: Lancement, quota_id: int, valeur: int, utilisateur_id: int,
            commentaire: str | None) -> list[str]:
    if lancement.statut != "calcule":
        raise ErreurLancement("La grille ne peut plus être modifiée : le lancement est validé.")
    l = db.get(Quota, quota_id)
    if l is None or l.lancement_id != lancement.id:
        raise ErreurLancement("Ligne de quota introuvable.")
    if valeur < 0:
        raise ErreurLancement("Le quota ne peut pas être négatif.")
    avant = l.quota_final
    l.quota_final = valeur
    l.ajuste_par = utilisateur_id
    journaliser(db, utilisateur_id, "quota.ajustement", f"lancement:{lancement.id}/ligne:{l.ligne}",
                avant={"quota_final": avant}, apres={"quota_final": valeur}, commentaire=commentaire)
    db.commit()
    return erreurs_grille(db, lancement)


def tirage(db: Session, lancement: Lancement, quotas: list[Quota]):
    """Tirage aléatoire reproductible : mêmes candidats, mêmes quotas, même graine → mêmes clients (A-13)."""
    rng = random.Random(lancement.graine)
    candidats = defaultdict(list)
    for c in db.scalars(select(Candidat).where(Candidat.lancement_id == lancement.id).order_by(Candidat.id)):
        candidats[c.ligne].append(c)
    for l in quotas:
        pool = candidats.get(l.ligne, [])
        tires = pool if l.tout_prendre else rng.sample(pool, min(l.quota_final, len(pool)))
        for c in tires:
            yield l, c, rng.random()


def rejouer(db: Session, lancement: Lancement) -> dict:
    """A-13 : refait le tirage à l'identique et le compare aux entrées créées à la validation."""
    if lancement.statut not in ("valide", "cloture", "annule") or lancement.valide_le is None:
        raise ErreurLancement("Seul un lancement validé peut être rejoué.")
    quotas = list(db.scalars(select(Quota).where(Quota.lancement_id == lancement.id).order_by(Quota.ordre)))
    rejoue = Counter((l.ligne, c.numero) for l, c, _ in tirage(db, lancement, quotas))
    reel = Counter(db.execute(select(Entree.ligne, Entree.numero).where(Entree.lancement_id == lancement.id)).all())
    absents = sum((reel - rejoue).values())  # entrées réelles que le rejeu ne retrouve pas
    ecartes = sum((rejoue - reel).values())  # tirés au rejeu, écartés à la validation (DEJA SONDE ou PERMANENT entre-temps)
    return {"identique": absents == 0, "tires": sum(rejoue.values()), "entrees": sum(reel.values()),
            "absents_du_rejeu": absents, "ecartes_a_la_validation": ecartes, "graine": lancement.graine,
            "parametres": {k: lancement.instantane.get(k) for k in ("parametres_quota", "delai_exclusion_jours")}}


def preparer_lancements_du_jour(db: Session) -> list[Lancement]:
    """A-11 : prépare le lancement de la veille dès que ses données sont chargées. La validation reste humaine."""
    hier = date.today() - timedelta(days=1)
    prepares = []
    for c in db.scalars(select(Campagne).where(Campagne.actif.is_(True))):
        definition = mod.definition_ou_none(db, c)
        if definition is None or not mod.capacites(definition)["preparation_auto"] or not (c.filtres or {}).get("preparation_auto"):
            continue
        existe = db.scalar(select(Lancement.id).where(Lancement.campagne_id == c.id, Lancement.date_reference == hier,
                                                      Lancement.statut != "annule").limit(1))
        if existe or mod.completude(db, definition, hier):
            continue
        prepares.append(calculer(db, c, hier, None))
    return prepares


def valider(db: Session, lancement: Lancement, utilisateur_id: int) -> dict:
    """A-09 : en une transaction, crée les entrées, inscrit les numéros au DEJA SONDE et ouvre la file."""
    if lancement.statut != "calcule":
        raise ErreurLancement("Ce lancement n'est pas en attente de validation.")
    if lancement.blocages:
        raise ErreurLancement("Le lancement est bloqué : " + " ".join(lancement.blocages))
    if lancement.site_executant_id is None:
        raise ErreurLancement("Choisissez le site qui traite ce lancement (aucun site exécutant par défaut n'est défini).")
    erreurs = erreurs_grille(db, lancement)
    if erreurs:
        raise ErreurLancement(" ".join(erreurs))
    campagne = lancement.campagne
    definition = definition_lancement(db, lancement)
    par_ligne_unique = definition.get("unicite") == "numero_ligne"
    quotas = list(db.scalars(select(Quota).where(Quota.lancement_id == lancement.id).order_by(Quota.ordre)))
    versions: dict[str | None, QuestionnaireVersion] = {}
    for l in quotas:
        base = pl.base_de_ligne(definition, l.ligne)
        if base not in versions:
            v = version_publiee(db, campagne.id, base)
            if v is None:
                raise ErreurLancement("La campagne n'a pas de questionnaire publié"
                                      + (f" pour la base {base}." if base else "."))
            versions[base] = v
    # Les numéros inscrits depuis le calcul (autre lancement validé, refus) sont écartés
    deja, permanents = numeros_exclus(db, campagne, date.today(), lancement.instantane["delai_exclusion_jours"])
    exclus = deja | permanents
    aujourdhui = date.today()
    total = 0
    pris: set = set()
    par_ligne: Counter = Counter()
    for l, c, alea in tirage(db, lancement, quotas):
        version = versions[pl.base_de_ligne(definition, l.ligne)]
        # Un client par numéro et par ligne si le modèle le prévoit (Dimelo : par canal, 5.2), sinon une seule fois
        cle = (c.numero, l.ligne) if par_ligne_unique else c.numero
        if c.numero in exclus or cle in pris:
            continue
        pris.add(cle)
        e = Entree(lancement_id=lancement.id, quota_id=l.id, ligne=l.ligne, numero=c.numero,
                   source_ref=c.source_ref, donnees=c.donnees, questionnaire_version_id=version.id,
                   statut="disponible", alea=alea)
        db.add(e)
        db.flush()
        db.add(DejaSonde(campagne_id=campagne.id, numero=c.numero, date=aujourdhui, lancement_id=lancement.id,
                         entree_id=e.id))
        par_ligne[l.id] += 1
        total += 1
    for l in quotas:
        if l.tout_prendre:
            l.quota_final = par_ligne[l.id]
    lancement.statut = "valide"
    lancement.valide_par = utilisateur_id
    lancement.valide_le = datetime.now()
    lancement.date_limite = datetime.now() + timedelta(hours=campagne.delai_traitement_h)
    lancement.instantane = {**lancement.instantane,
                            "questionnaires": {b or "": v.id for b, v in versions.items()}}
    journaliser(db, utilisateur_id, "lancement.validation", f"lancement:{lancement.id}", apres={"entrees": total})
    db.commit()
    return {"entrees": total}


def annuler(db: Session, lancement: Lancement, utilisateur_id: int, motif: str | None) -> dict:
    """A-10 : ferme les entrées non traitées et retire leurs numéros du DEJA SONDE."""
    if lancement.statut not in ("calcule", "valide"):
        raise ErreurLancement("Ce lancement ne peut pas être annulé.")
    fermees = 0
    if lancement.statut == "valide":
        entrees = list(db.scalars(select(Entree).where(Entree.lancement_id == lancement.id,
                                                       Entree.statut.not_in(STATUTS_FINAUX))))
        ids = [e.id for e in entrees]
        for e in entrees:
            e.statut, e.final_le, e.reservee_par = "annulee", datetime.now(), None
        if ids:
            db.query(DejaSonde).filter(DejaSonde.entree_id.in_(ids)).update({"retire": True}, synchronize_session=False)
        fermees = len(ids)
    lancement.statut = "annule"
    lancement.cloture_le = datetime.now()
    journaliser(db, utilisateur_id, "lancement.annulation", f"lancement:{lancement.id}",
                apres={"entrees_fermees": fermees}, commentaire=motif)
    db.commit()
    return {"entrees_fermees": fermees}


def valeurs_inconnues(db: Session, campagne: Campagne, jour: date) -> list[str]:
    """Aide au paramétrage A-04 : valeurs présentes à la date, sans correspondance, dans les sources où une valeur
    inconnue bloque le lancement (les clôtures au froid)."""
    definition = mod.definition_ou_none(db, campagne)
    dec = (definition or {}).get("decoupage") or {}
    if dec.get("type") != "correspondance":
        return []
    connus = {_cle(c.valeur_source) for c in db.scalars(select(CorrespondanceLigne).where(
        CorrespondanceLigne.campagne_id == campagne.id))}
    bloquantes = {k for k, v in (dec.get("inconnue") or {}).items() if v == "bloquer"}
    vues = set()
    for s in definition["sources"]:
        if s["source"] not in bloquantes:
            continue
        debut, fin = pl.fenetre(jour, (s.get("fenetre") or {}).get("jours", 1))
        for e in mod.lire_source(db, s["source"], (s.get("fenetre") or {}).get("colonnes"), debut, fin):
            v = e.champs.get(dec["champ"])
            if v and _cle(v) not in connus:
                vues.add(v)
    return sorted(vues)
