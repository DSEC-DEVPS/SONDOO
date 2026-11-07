"""Sélection des tickets propre à chaque campagne (5.4), avant le nettoyage commun.

Chaque fonction renvoie la liste des tickets retenus, l'étape de l'entonnoir avec ses rejets, et les blocages.
"""
import re
from collections import Counter
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..engine.quotas import ABANDON, AVEC_SORTIE, classer_svi
from ..models import (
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
