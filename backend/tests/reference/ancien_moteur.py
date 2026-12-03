"""Copie figée du moteur de sélection et de quotas d'avant les modèles de campagne (référence de non-régression).

Ne pas modifier : sert à vérifier que les 5 modèles livrés reproduisent exactement l'ancien comportement.
"""
import re
from collections import Counter
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.engine.quotas import ABANDON, AVEC_SORTIE, classer_svi
from app.models import (
    SrcDimeloIntervention,
    SrcSviAppel,
    SrcTicketCloture,
    SrcTicketCreation,
    SrcTicketDigital,
    SrcTicketEmail,
)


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


def _cle(v: str | None) -> str:
    return (v or "").strip().upper()


def periode(jour: date, jours: int = 1) -> tuple[datetime, datetime]:
    debut = datetime.combine(jour, datetime.min.time())
    return debut, debut + timedelta(days=jours)


def _entre(db: Session, table, colonne, jour: date, jours: int = 1):
    debut, fin = periode(jour, jours)
    return list(db.scalars(select(table).where(colonne >= debut, colonne < fin)))


def _jj(d: datetime | None) -> str | None:
    return d.strftime("%d/%m/%Y") if d else None


def _donnees_crm(t) -> dict:
    d = t.modifie_le or t.cree_le
    return {"numero_case": t.numero_case, "service": t.service, "site": t.site, "motif": t.motif,
            "groupe": t.groupe_traitement, "conseiller": t.cree_par, "date_ticket": _jj(d), "canal": "Appel"}


def _date_cloture():
    return func.coalesce(SrcTicketCloture.modifie_le, SrcTicketCloture.cree_le)


# --- Complétude (3.2) ------------------------------------------------------------


def completude(db: Session, type_campagne: str, jour: date) -> list[str]:
    def compte(table, colonne, jours=1):
        debut, fin = periode(jour, jours)
        return db.scalar(select(func.count()).select_from(table).where(colonne >= debut, colonne < fin))

    j = f"{jour:%d/%m/%Y}"
    alertes = []
    if type_campagne == "froid":
        if not compte(SrcTicketCloture, _date_cloture()):
            alertes.append(f"Aucune clôture chargée pour le {j}.")
        if not compte(SrcTicketCreation, SrcTicketCreation.cree_le):
            alertes.append(f"Aucune création chargée pour le {j} (groupes FO).")
    elif type_campagne == "chaud" and not compte(SrcTicketCreation, SrcTicketCreation.cree_le):
        alertes.append(f"Aucune création chargée pour le {j}.")
    elif type_campagne == "svi" and not compte(SrcSviAppel, SrcSviAppel.date_debut):
        alertes.append(f"Aucun export SVI chargé pour le {j}.")
    elif type_campagne == "dimelo":
        if not compte(SrcTicketDigital, SrcTicketDigital.cree_le) and not compte(SrcTicketEmail, SrcTicketEmail.cree_le):
            alertes.append(f"Aucun ticket digital ni e-mail chargé pour le {j}.")
    elif type_campagne == "oe" and not compte(SrcTicketCreation, SrcTicketCreation.cree_le, 7):
        alertes.append(f"Aucune création chargée pour la semaine du {j}.")
    return alertes


# --- À froid -----------------------------------------------------------------


def froid(db: Session, inst: dict, jour: date):
    corr = {(c["origine"], _cle(c["valeur_source"])): c for c in inst["correspondances"]}
    groupes_fo = {g for (o, g) in corr if o == "creation"}
    filtre = (inst.get("filtres") or {}).get("exclure_motif") or {}
    groupes_filtre = {_cle(g) for g in filtre.get("groupes", [])}
    texte_filtre = _cle(filtre.get("texte"))
    clotures = _entre(db, SrcTicketCloture, _date_cloture(), jour)
    creations = _entre(db, SrcTicketCreation, SrcTicketCreation.cree_le, jour)
    entonnoir = [{"etape": "Lignes chargées pour la date", "lignes": len(clotures) + len(creations),
                  "detail": {"clôtures": len(clotures), "créations": len(creations)}}]
    rejets: Counter = Counter()
    non_rattaches: Counter = Counter()
    retenus = []
    for origine, tickets in (("cloture", clotures), ("creation", creations)):
        for t in tickets:
            g = _cle(t.groupe_traitement)
            m = corr.get((origine, g))
            if m is None:
                if origine == "cloture" and g not in groupes_fo:
                    non_rattaches[t.groupe_traitement or "(vide)"] += 1
                else:
                    rejets["groupe hors campagne"] += 1
                continue
            if m["action"] == "ecarter":
                rejets["groupe écarté"] += 1
                continue
            if g in groupes_filtre and texte_filtre and texte_filtre in _cle(t.motif):
                rejets[f"motif « {filtre.get('texte')} »"] += 1
                continue
            ligne = m["ligne"] if m["action"] == "ligne" else (t.groupe_traitement or "").strip()
            retenus.append(Retenu(t.numero, t.motif_rejet_numero, t.modifie_le or t.cree_le, ligne,
                                  f"{origine}:{t.id}", _donnees_crm(t), tout_prendre=m["action"] == "tout_prendre"))
    entonnoir.append({"etape": "Après filtre des groupes", "lignes": len(retenus), "rejets": dict(rejets)})
    blocages = [
        f"Le groupe « {g} » ({n} tickets) n'est rattaché à aucun KCRP : rattachez-le, ou marquez-le « tout prendre » ou « écarter »."
        for g, n in sorted(non_rattaches.items())
    ]
    return retenus, entonnoir, blocages


# --- À chaud -----------------------------------------------------------------


def chaud(db: Session, inst: dict, jour: date):
    lignes = {_cle(l["ligne"]): l["ligne"] for l in inst["calculette"]}
    creations = _entre(db, SrcTicketCreation, SrcTicketCreation.cree_le, jour)
    entonnoir = [{"etape": "Créations chargées pour la date", "lignes": len(creations)}]
    rejets: Counter = Counter()
    retenus = []
    for t in creations:
        ligne = lignes.get(_cle(f"{(t.service or '').strip()} {(t.site or '').strip()}"))
        if ligne is None:
            rejets["service × site hors grille"] += 1
            continue
        retenus.append(Retenu(t.numero, t.motif_rejet_numero, t.cree_le, ligne, f"creation:{t.id}", _donnees_crm(t)))
    entonnoir.append({"etape": "Après filtre service × site", "lignes": len(retenus), "rejets": dict(rejets)})
    return retenus, entonnoir, []


# --- SVI ---------------------------------------------------------------------


def svi(db: Session, inst: dict, jour: date):
    services = {_cle(l["ligne"]): l["ligne"] for l in inst["calculette"]}
    appels = _entre(db, SrcSviAppel, SrcSviAppel.date_debut, jour)
    entonnoir = [{"etape": "Appels SVI chargés pour la date", "lignes": len(appels)}]
    rejets: Counter = Counter()
    bases: Counter = Counter()
    retenus = []
    for a in appels:
        base = classer_svi(a.dim_attribute_1, a.dim_attribute_2)
        if base == "GLOBALE":
            ligne = services.get(_cle(a.service))
            if ligne is None:
                rejets["service hors grille"] += 1
                continue
        else:
            ligne = base
        bases[base] += 1
        retenus.append(Retenu(a.numero, a.motif_rejet_numero, a.date_debut, ligne, f"svi:{a.id}",
                              {"service": a.service, "base": base, "date_ticket": _jj(a.date_debut),
                               "numero_appele": a.numero_col, "canal": "Serveur vocal", "interaction": a.interaction_id}))
    entonnoir.append({"etape": "Après identification des bases", "lignes": len(retenus), "rejets": dict(rejets),
                      "detail": dict(bases)})
    return retenus, entonnoir, []


# --- Dimelo ------------------------------------------------------------------


CANAUX = {"FACEBOOK": "Facebook", "MESSENGER": "Messenger", "TWITTER": "Twitter", "X": "Twitter", "INSTAGRAM": "Instagram",
          "WHATSAPP": "WhatsApp", "DIMELO_SDK": "WhatsApp", "EMAIL": "E-mail", "E-MAIL": "E-mail", "MAIL": "E-mail"}


def nom_canal(canal: str, renommer: dict[str, str]) -> str:
    """Un même canal s'écrit différemment selon la source (« Facebook » au CRM, « facebook » chez Dimelo)."""
    cle = _cle(canal)
    if cle in renommer:
        return renommer[cle]
    return CANAUX.get(cle) or canal.strip()[:1].upper() + canal.strip()[1:]


def dimelo(db: Session, inst: dict, jour: date):
    renommer = {_cle(k): v for k, v in ((inst.get("filtres") or {}).get("renommer_canaux") or {"dimelo_sdk": "WhatsApp"}).items()}
    digital = _entre(db, SrcTicketDigital, SrcTicketDigital.cree_le, jour)
    email = _entre(db, SrcTicketEmail, SrcTicketEmail.cree_le, jour)
    entonnoir = [{"etape": "Tickets chargés pour la date", "lignes": len(digital) + len(email),
                  "detail": {"digital": len(digital), "e-mail": len(email)}}]
    fils = {t.id_conversation for t in digital + email if t.id_conversation}
    interventions: dict[str, SrcDimeloIntervention] = {}
    fils_tries = sorted(fils)
    for k in range(0, len(fils_tries), 1000):
        for iv in db.scalars(select(SrcDimeloIntervention).where(
                SrcDimeloIntervention.content_thread_id.in_(fils_tries[k:k + 1000]))):
            actuelle = interventions.get(iv.content_thread_id)
            if actuelle is None or (iv.created_at or datetime.min) > (actuelle.created_at or datetime.min):
                interventions[iv.content_thread_id] = iv
    jointes = 0
    retenus = []
    for origine, tickets in (("digital", digital), ("email", email)):
        for t in tickets:
            iv = interventions.get(t.id_conversation or "")
            jointes += iv is not None
            # Si Dimelo ne renvoie rien, la valeur du CRM est conservée (5.4)
            canal = (iv.source_type if iv and iv.source_type else t.canal_social) or ("E-mail" if origine == "email" else "Digital")
            canal = nom_canal(canal, renommer)
            source = (iv.source_name if iv and iv.source_name else t.source) or None
            retenus.append(Retenu(t.numero, t.motif_rejet_numero, t.cree_le, canal, f"{origine}:{t.id}",
                                  {"numero_case": t.numero_case, "motif": t.motif, "groupe": t.groupe_traitement,
                                   "canal": canal, "source": source, "date_ticket": _jj(t.cree_le),
                                   "conversation": t.id_conversation},
                                  tout_prendre=True, cle=f"{origine}:{t.numero}"))
    entonnoir.append({"etape": "Après jointure Dimelo", "lignes": len(retenus),
                      "detail": {"avec intervention Dimelo": jointes, "valeur du CRM conservée": len(retenus) - jointes}})
    return retenus, entonnoir, []


# --- Orange Energie ------------------------------------------------------------


def oe(db: Session, inst: dict, jour: date):
    motif = (inst.get("filtres") or {}).get("motif_contient") or "OE"
    motif_re = re.compile(rf"(?<![A-Z0-9]){re.escape(motif.upper())}(?![A-Z0-9])")
    creations = _entre(db, SrcTicketCreation, SrcTicketCreation.cree_le, jour, 7)
    fin = jour + timedelta(days=6)
    entonnoir = [{"etape": f"Créations du {jour:%d/%m} au {fin:%d/%m}", "lignes": len(creations)}]
    retenus = [Retenu(t.numero, t.motif_rejet_numero, t.cree_le, "OE", f"creation:{t.id}", _donnees_crm(t))
               for t in creations if motif_re.search((t.motif or "").upper())]
    entonnoir.append({"etape": f"Motif contenant « {motif} »", "lignes": len(retenus),
                      "rejets": {"autre motif": len(creations) - len(retenus)}})
    return retenus, entonnoir, []


SELECTIONS = {"froid": froid, "chaud": chaud, "svi": svi, "dimelo": dimelo, "oe": oe}
BASES = (ABANDON, AVEC_SORTIE)


# --- Quotas (copie de services/constitution.py) ---
from app.engine import quotas as q
@dataclass
class ResultatQuotas:
    lignes: list[q.LigneQuota]
    capacite: int | None = None
    blocages: list[str] = field(default_factory=list)
    alertes: list[str] = field(default_factory=list)


def _service_site(ligne: str) -> tuple[str, str]:
    service, _, site = ligne.rpartition(" ")
    return service, site


def _quotas(type_campagne: str, inst: dict, candidats: list[dict]) -> ResultatQuotas:
    dispo = Counter(c["ligne"] for c in candidats)
    echantillons = {l["ligne"]: l["echantillon"] for l in inst["calculette"]}
    pq = inst["parametres_quota"]
    if type_campagne == "froid":
        tout = {c["ligne"] for c in candidats if c["tout_prendre"]}
        return ResultatQuotas(q.quotas_froid(echantillons, dispo, tout_prendre=tout))
    if type_campagne == "dimelo":
        # Pas de calculette : tous les clients éligibles (5.5)
        return ResultatQuotas([q.LigneQuota(l, 0, n, n, tout_prendre=True) for l, n in sorted(dispo.items())])
    if type_campagne == "oe":
        volume = pq.get("volume_oe")
        if not volume:
            return ResultatQuotas([q.LigneQuota("OE", 0, dispo["OE"], 0)],
                                  blocages=["Indiquez le volume du lancement OE (nombre de clients à tirer)."])
        alertes = [f"Seulement {dispo['OE']} clients disponibles pour un volume de {volume}."] if dispo["OE"] < volume else []
        return ResultatQuotas([q.LigneQuota("OE", 0, dispo["OE"], min(volume, dispo["OE"]))], alertes=alertes)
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
        if type_campagne == "chaud":
            ech = {_service_site(l): e for l, e in echantillons.items()}
            eff = {_service_site(l): dispo[l] for l in echantillons}
            # Un échantillon supérieur au disponible est d'abord ramené au disponible
            ech_dispo = {k: min(e, eff[k]) for k, e in ech.items()}
            lignes = q.quotas_chaud(ech_dispo, eff, capacite, disponibles=eff)
            for l in lignes:
                l.echantillon = ech[_service_site(l.ligne)]
        else:
            ech_dispo = {s: min(e, dispo[s]) for s, e in echantillons.items()}
            lignes = quotas_svi(ech_dispo, {s: dispo[s] for s in echantillons}, dispo[q.ABANDON], dispo[q.AVEC_SORTIE],
                                  capacite, pq.get("plancher_abandon") or 0, pq.get("plancher_avec_sortie") or 0)
            for l in lignes:
                l.echantillon = echantillons.get(l.ligne, 0)
    except q.ErreurQuota as e:
        return ResultatQuotas([q.LigneQuota(l, ech_, dispo[l], 0) for l, ech_ in echantillons.items()], capacite,
                              blocages=[str(e)], alertes=alertes)
    manque = capacite - sum(l.quota_calcule for l in lignes)
    if manque > 0:
        alertes.append(f"{manque} clients n'ont pas pu être placés faute de stock : ajustez la grille.")
    return ResultatQuotas(lignes, capacite, alertes=alertes)



# --- Ancien calcul SVI (copie figée de engine/quotas.py) ---
import math
from app.engine.quotas import ABANDON, AVEC_SORTIE, ErreurQuota, LigneQuota, plafonner, plus_forts_restes

def quotas_svi(echantillons: dict[str, int], effectifs_globale: dict[str, int], effectif_abandon: int,
               effectif_avec_sortie: int, capacite: int, plancher_abandon: int,
               plancher_avec_sortie: int) -> list[LigneQuota]:
    """Réserve ABANDON et AVEC SORTIE (avec plancher), puis répartit le reste entre les services GLOBALE."""
    total_e = sum(echantillons.values())
    reste = capacite - total_e
    if reste < 0:
        raise ErreurQuota(f"La capacité ({capacite}) ne couvre pas les échantillons ({total_e}).")
    total_brut = sum(effectifs_globale.values()) + effectif_abandon + effectif_avec_sortie
    p_ab = effectif_abandon / total_brut if total_brut else 0.0
    p_as = effectif_avec_sortie / total_brut if total_brut else 0.0
    q_ab = max(reste * p_ab, plancher_abandon)
    q_as = max(reste * p_as, plancher_avec_sortie)
    q_ab_i, q_as_i = int(math.floor(q_ab + 0.5)), int(math.floor(q_as + 0.5))
    reste_globale = reste - q_ab_i - q_as_i
    total_globale = sum(effectifs_globale.values())
    reels = {}
    for s, e in echantillons.items():
        p_s = effectifs_globale.get(s, 0) / total_globale if total_globale else 0.0
        reels[s] = e + reste_globale * p_s
    services = plus_forts_restes(reels, capacite - q_ab_i - q_as_i)
    quotas = {ABANDON: q_ab_i, AVEC_SORTIE: q_as_i, **services}
    dispo = {ABANDON: effectif_abandon, AVEC_SORTIE: effectif_avec_sortie, **effectifs_globale}
    poids = {s: float(effectifs_globale.get(s, 0)) for s in echantillons}
    quotas = plafonner(quotas, dispo, poids=poids, fixes={ABANDON, AVEC_SORTIE})
    lignes = [
        LigneQuota(ABANDON, 0, effectif_abandon, quotas[ABANDON], detail={"part_brut": p_ab}),
        LigneQuota(AVEC_SORTIE, 0, effectif_avec_sortie, quotas[AVEC_SORTIE], detail={"part_brut": p_as}),
    ]
    for s, e in echantillons.items():
        lignes.append(LigneQuota(s, e, effectifs_globale.get(s, 0), quotas[s],
                                 detail={"part_brut": effectifs_globale.get(s, 0) / total_globale if total_globale else 0}))
    return lignes


