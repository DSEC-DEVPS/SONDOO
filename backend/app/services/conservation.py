"""Archivage et libération de l'outil (3.3) : export Excel à la demande, puis suppression si on le souhaite.

Rien n'est supprimé tant que le nombre de lignes exportées n'est pas égal au nombre de lignes en base.
Restent toujours dans SONDOO : les lignes de DEJA SONDE plus récentes que le plus long délai d'exclusion,
les numéros PERMANENT et les indicateurs mensuels agrégés.
"""
import io
import zipfile
from datetime import date, datetime, timedelta

from sqlalchemy import delete, func, select, update
from sqlalchemy.orm import Session

from ..models import (
    TABLES_SOURCES,
    SrcGenerique,
    TypeSource,
    Alerte,
    Campagne,
    AnalyseCause,
    Candidat,
    Controle,
    DejaSonde,
    Entree,
    Fichier,
    Lancement,
    NumeroPermanent,
    Quota,
    JustificationCoherence,
    Reponse,
    Signalement,
    Tentative,
)
from . import fichiers, reporting
from .audit import journaliser, parametre

COLONNES_DATE_SOURCE = {"creation": "cree_le", "cloture": "modifie_le", "digital": "cree_le", "email": "cree_le",
                        "dimelo": "created_at", "svi": "date_debut"}
MODES = ("exporter", "exporter_liberer")


class ErreurConservation(Exception):
    pass


def _ligne_objet(o, colonnes: list[str]) -> list:
    return [getattr(o, c) for c in colonnes]


def _colonnes(modele, sauf: tuple = ()) -> list[str]:
    return [c.name for c in modele.__table__.columns if c.name not in sauf]


def _lancements(db: Session, campagnes: list[int], debut: date, fin: date) -> list[Lancement]:
    return list(db.scalars(select(Lancement).where(Lancement.campagne_id.in_(campagnes), Lancement.date_reference >= debut,
                                                   Lancement.date_reference <= fin).order_by(Lancement.id)))


def apercu(db: Session, campagnes: list[int], debut: date, fin: date) -> dict:
    """Ce que l'export contiendra, avant de le lancer."""
    lancements = _lancements(db, campagnes, debut, fin)
    ouverts = [l.id for l in lancements if l.statut in ("calcule", "valide")]
    ids = [l.id for l in lancements]
    entrees = db.scalar(select(func.count()).select_from(Entree).where(Entree.lancement_id.in_(ids))) if ids else 0
    toutes = {c.id for c in db.scalars(select(Campagne))} <= set(campagnes)
    return {"lancements": len(lancements), "entrees": entrees, "lancements_ouverts": ouverts,
            "sources_supprimables": toutes}


def exporter(db: Session, campagnes: list[int], debut: date, fin: date, mode: str, auteur: int) -> Fichier:
    if mode not in MODES:
        raise ErreurConservation("Mode inconnu.")
    if debut > fin:
        raise ErreurConservation("La date de début doit précéder la date de fin.")
    if not campagnes:
        raise ErreurConservation("Choisissez au moins une campagne.")
    lancements = _lancements(db, campagnes, debut, fin)
    ouverts = [l.id for l in lancements if l.statut in ("calcule", "valide")]
    if mode == "exporter_liberer" and ouverts:
        raise ErreurConservation("Des lancements de la période sont encore ouverts (#" + ", #".join(map(str, ouverts))
                                 + ") : clôturez-les ou annulez-les avant de libérer l'outil.")
    noms = {c.id: c.nom for c in db.scalars(select(Campagne))}
    zip_tampon = io.BytesIO()
    attendu: dict[str, int] = {}
    ecrit: dict[str, int] = {}
    # Un mois libéré garde ses indicateurs : on les fige avant toute suppression
    mois = sorted({f"{d.year:04d}-{d.month:02d}" for d in (debut + timedelta(days=i) for i in range((fin - debut).days + 1))})
    for m in mois:
        reporting.actualiser_mois(db, m)

    with zipfile.ZipFile(zip_tampon, "w", zipfile.ZIP_DEFLATED) as z:
        c_entree = _colonnes(Entree)
        c_tent = _colonnes(Tentative)
        c_rep = _colonnes(Reponse)
        c_quota = _colonnes(Quota)
        c_just = _colonnes(JustificationCoherence)
        c_cause = _colonnes(AnalyseCause)
        for l in lancements:
            entrees = list(db.scalars(select(Entree).where(Entree.lancement_id == l.id).order_by(Entree.id)))
            ids = [e.id for e in entrees]
            feuilles = {}
            # Une feuille par base (par ex. ABANDON, AVEC SORTIE, GLOBALE au SVI)
            bases: dict[str, list[Entree]] = {}
            for e in entrees:
                base = (e.donnees or {}).get("base") or "Base"
                bases.setdefault(base, []).append(e)
            for base, es in (bases or {"Base": []}).items():
                feuilles[base] = (c_entree, [_ligne_objet(e, c_entree) for e in es])
            tents = list(db.scalars(select(Tentative).where(Tentative.entree_id.in_(ids)).order_by(Tentative.id))) if ids else []
            reps = list(db.scalars(select(Reponse).where(Reponse.entree_id.in_(ids)).order_by(Reponse.id))) if ids else []
            quotas = list(db.scalars(select(Quota).where(Quota.lancement_id == l.id).order_by(Quota.ordre)))
            feuilles["Tentatives"] = (c_tent, [_ligne_objet(t, c_tent) for t in tents])
            feuilles["Réponses"] = (c_rep, [_ligne_objet(r, c_rep) for r in reps])
            justifs = list(db.scalars(select(JustificationCoherence).where(JustificationCoherence.entree_id.in_(ids))
                                      .order_by(JustificationCoherence.id))) if ids else []
            if justifs:
                feuilles["Justifications"] = (c_just, [_ligne_objet(j, c_just) for j in justifs])
            causes = list(db.scalars(select(AnalyseCause).where(AnalyseCause.entree_id.in_(ids))
                                     .order_by(AnalyseCause.id))) if ids else []
            if causes:
                feuilles["Analyses de causes"] = (c_cause, [_ligne_objet(a, c_cause) for a in causes])
            feuilles["Grille de quotas"] = (c_quota, [_ligne_objet(q, c_quota) for q in quotas])
            contenu, n = fichiers.classeur(feuilles)
            nom = f"lancements/lancement_{l.id}_{noms[l.campagne_id]}_{l.date_reference:%Y%m%d}.xlsx"
            z.writestr(nom, contenu)
            attendu[f"entree:{l.id}"] = len(entrees)
            ecrit[f"entree:{l.id}"] = sum(v for k, v in n.items()
                                          if k not in ("Tentatives", "Réponses", "Grille de quotas", "Justifications",
                                                       "Analyses de causes"))
            attendu[f"tentative:{l.id}"], ecrit[f"tentative:{l.id}"] = len(tents), n["Tentatives"]
            attendu[f"reponse:{l.id}"], ecrit[f"reponse:{l.id}"] = len(reps), n["Réponses"]

        c_ds = _colonnes(DejaSonde)
        for cid in campagnes:
            lignes = list(db.scalars(select(DejaSonde).where(DejaSonde.campagne_id == cid, DejaSonde.date >= debut,
                                                             DejaSonde.date <= fin).order_by(DejaSonde.id)))
            contenu, n = fichiers.classeur({"DEJA SONDE": (c_ds, [_ligne_objet(d, c_ds) for d in lignes])})
            z.writestr(f"deja_sonde/DEJA_SONDE_{noms[cid]}.xlsx", contenu)
            attendu[f"deja_sonde:{cid}"], ecrit[f"deja_sonde:{cid}"] = len(lignes), n["DEJA SONDE"]

        sources_supprimables = {c.id for c in db.scalars(select(Campagne))} <= set(campagnes)
        b0, b1 = datetime.combine(debut, datetime.min.time()), datetime.combine(fin + timedelta(days=1), datetime.min.time())
        for type_, table in TABLES_SOURCES.items():
            colonne = getattr(table, COLONNES_DATE_SOURCE[type_])
            cols = _colonnes(table)
            lignes = list(db.scalars(select(table).where(colonne >= b0, colonne < b1).order_by(table.id)))
            contenu, n = fichiers.classeur({type_: (cols, [_ligne_objet(s, cols) for s in lignes])})
            z.writestr(f"sources/source_{type_}.xlsx", contenu)
            attendu[f"source:{type_}"], ecrit[f"source:{type_}"] = len(lignes), n[type_]
        # Sources déclarées : une colonne par colonne déclarée, sous son libellé
        for ts in db.scalars(select(TypeSource).where(TypeSource.systeme.is_(False)).order_by(TypeSource.code)):
            cles = [c["cle"] for c in ts.colonnes or []]
            entetes = ["id", "lot_id", "numero", "motif_rejet_numero", "date_ref", *[c["libelle"] for c in ts.colonnes or []]]
            lignes = list(db.scalars(select(SrcGenerique).where(SrcGenerique.type_source == ts.code, SrcGenerique.date_ref >= b0,
                                                                SrcGenerique.date_ref < b1).order_by(SrcGenerique.id)))
            rangs = [[o.id, o.lot_id, o.numero, o.motif_rejet_numero, o.date_ref, *[(o.valeurs or {}).get(k) for k in cles]]
                     for o in lignes]
            feuille = ts.code[:31]
            contenu, n = fichiers.classeur({feuille: (entetes, rangs)})
            z.writestr(f"sources/source_{ts.code}.xlsx", contenu)
            attendu[f"source:{ts.code}"], ecrit[f"source:{ts.code}"] = len(lignes), n[feuille]

    ecarts = {k: (attendu[k], ecrit.get(k)) for k in attendu if attendu[k] != ecrit.get(k)}
    details = {"campagnes": [noms[c] for c in campagnes], "debut": debut.isoformat(), "fin": fin.isoformat(), "mode": mode,
               "lancements": len(lancements), "lignes": sum(attendu.values()), "controle": "ok" if not ecarts else "ecart",
               "ecarts": {k: list(v) for k, v in ecarts.items()}, "supprime": False,
               "sources_supprimees": False}
    if mode == "exporter_liberer" and not ecarts:
        details["supprime"] = True
        details["sources_supprimees"] = sources_supprimables
        details["conserves"] = _supprimer(db, lancements, campagnes, debut, fin, sources_supprimables)
    nom = f"SONDOO_export_{date.today():%Y%m%d}_{debut:%Y%m%d}-{fin:%Y%m%d}.zip"
    f = fichiers.enregistrer(db, "archive", nom, zip_tampon.getvalue(), auteur, details,
                             jours=parametre(db, "conservation")["exports_jours"])
    journaliser(db, auteur, "conservation.export", f"fichier:{f.id}", apres=details)
    if ecarts and mode == "exporter_liberer":
        journaliser(db, auteur, "conservation.suppression_annulee", f"fichier:{f.id}", apres={"ecarts": details["ecarts"]})
        db.add(Alerte(cle=f"conservation:{f.id}", type="conservation", niveau="danger", destinataires=["admin"],
                 message=f"Export du {date.today():%d/%m/%Y} : le nombre de lignes exportées ne correspond pas à la base, "
                         "la suppression a été annulée."))
    db.commit()
    return f


def _supprimer(db: Session, lancements: list[Lancement], campagnes: list[int], debut: date, fin: date,
               sources: bool) -> dict:
    """Supprime les données exportées, en gardant ce qui doit toujours rester dans SONDOO."""
    delai_max = db.scalar(select(func.max(Campagne.delai_exclusion_jours))) or 45
    limite = date.today() - timedelta(days=delai_max)
    ids_l = [l.id for l in lancements]
    ids_e = list(db.scalars(select(Entree.id).where(Entree.lancement_id.in_(ids_l)))) if ids_l else []
    gardes_ds = 0
    for lot in reporting._en_lots(ids_e):
        db.execute(delete(Reponse).where(Reponse.entree_id.in_(lot)))
        db.execute(delete(JustificationCoherence).where(JustificationCoherence.entree_id.in_(lot)))
        db.execute(delete(Tentative).where(Tentative.entree_id.in_(lot)))
        db.execute(delete(Controle).where(Controle.entree_id.in_(lot)))
        db.execute(delete(Signalement).where(Signalement.entree_id.in_(lot)))
        db.execute(delete(AnalyseCause).where(AnalyseCause.entree_id.in_(lot)))
        db.execute(update(NumeroPermanent).where(NumeroPermanent.entree_id.in_(lot)).values(entree_id=None))
        # Le DEJA SONDE récent reste, sinon l'exclusion ne fonctionnerait plus ; il perd seulement son lien à l'entrée
        gardes_ds += db.execute(update(DejaSonde).where(DejaSonde.entree_id.in_(lot), DejaSonde.date > limite)
                                .values(entree_id=None, lancement_id=None)).rowcount
    db.execute(delete(DejaSonde).where(DejaSonde.campagne_id.in_(campagnes), DejaSonde.date >= debut, DejaSonde.date <= fin,
                                       DejaSonde.date <= limite))
    if ids_l:
        db.execute(update(DejaSonde).where(DejaSonde.lancement_id.in_(ids_l)).values(lancement_id=None, entree_id=None))
        db.execute(delete(Alerte).where(Alerte.lancement_id.in_(ids_l)))
        for lot in reporting._en_lots(ids_e):
            db.execute(delete(Entree).where(Entree.id.in_(lot)))
        db.execute(delete(Candidat).where(Candidat.lancement_id.in_(ids_l)))
        db.execute(delete(Quota).where(Quota.lancement_id.in_(ids_l)))
        db.execute(delete(Lancement).where(Lancement.id.in_(ids_l)))
    if sources:
        b0, b1 = datetime.combine(debut, datetime.min.time()), datetime.combine(fin + timedelta(days=1), datetime.min.time())
        for type_, table in TABLES_SOURCES.items():
            colonne = getattr(table, COLONNES_DATE_SOURCE[type_])
            db.execute(delete(table).where(colonne >= b0, colonne < b1))
        db.execute(delete(SrcGenerique).where(SrcGenerique.date_ref >= b0, SrcGenerique.date_ref < b1))
    db.commit()
    return {"deja_sonde_gardes": gardes_ds, "delai_exclusion_max": delai_max}
