"""Export « Sondages complets » : une ligne par client sondé, une feuille par questionnaire.

Chaque ligne réunit le contexte de l'entrée, le déroulé des appels, les réponses (libellés, précision, commentaires),
les corrections du superviseur (valeur de l'agent et motif), les justifications de cohérence, la relecture et le
contre-appel. Les numéros sont masqués pour qui n'a pas le droit de les voir.
"""
from collections import defaultdict
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..engine.numeros import formater_paires
from ..engine.questionnaire import AUTRE, questions as questions_de
from .audit import parametre
from ..libelles import ISSUES, RAISONS_CONTROLE, statut_controle
from .reporting import anonymiser
from ..models import (
    Campagne,
    Controle,
    Entree,
    JustificationCoherence,
    Lancement,
    Questionnaire,
    QuestionnaireVersion,
    Reponse,
    Tentative,
    Utilisateur,
)

CONTEXTE = ["Entrée", "Campagne", "Lancement", "Date du lancement", "Ligne de quota", "Numéro"]
COL_NUMERO = CONTEXTE.index("Numéro")
DEROULE = ["Sondé le", "Agent sondeur", "Appels passés", "Premier appel", "Durée de l'appel sondé (min)",
           "Historique des appels", "Région", "Langue", "Version du questionnaire"]
CONTROLES = ["État des contrôles", "Justifications de cohérence", "Relecture", "Raison de la relecture", "Relu par",
             "Relu le", "Commentaire de relecture", "Suite de l'anomalie", "Contre-appel", "Contre-appel : essais",
             "Contre-appel demandé pour une anomalie", "Contre-appel par", "Commentaire du contre-appel"]

EN_COURS = {"relecture": ("a_controler", "a_verifier"), "contre_appel": ("a_controler",)}
RESULTATS = {"conforme": "conforme", "corrige": "corrigé", "anomalie_close": "anomalie close",
             "confirme": "confirmé par le client", "non_confirme": "non confirmé par le client",
             "injoignable": "client injoignable au contre-appel"}


def etat_controles(rel: Controle | None, ca: Controle | None) -> str:
    """Résumé lisible : aucun contrôle, contrôle en cours, ou terminé avec ses résultats."""
    if rel is None and ca is None:
        return "Aucun contrôle"
    if any(c is not None and c.statut in EN_COURS[c.type] for c in (rel, ca)):
        return "Contrôle en cours"
    return "Terminé : " + ", ".join(RESULTATS.get(c.statut, c.statut) for c in (ca, rel) if c is not None)


def en_cours(rel: Controle | None, ca: Controle | None) -> bool:
    return etat_controles(rel, ca) == "Contrôle en cours"


def _lots(ids: list[int], taille: int = 1000):
    for i in range(0, len(ids), taille):
        yield ids[i:i + taille]


def _libelle_valeur(q: dict | None, valeur, precision: str | None) -> str:
    if valeur in (None, "", []):
        return ""
    valeurs = valeur if isinstance(valeur, list) else [valeur]
    options = {o.get("valeur"): o.get("libelle") for o in (q or {}).get("options") or []}
    textes = []
    for v in valeurs:
        if v == AUTRE:
            textes.append(f"Autre : {precision}" if precision else "Autre")
        else:
            textes.append(str(options.get(v, v)))
    return " ; ".join(textes)


def _masquer(numero: str, voir: bool) -> str:
    return formater_paires(numero) if voir else f"{numero[:2]} •• •• {numero[-2:]}"


def _nom_feuille(nom: str, pris: set[str]) -> str:
    for c in "[]:*?/\\":
        nom = nom.replace(c, " ")
    base = nom[:31]
    k = 2
    while base in pris:
        suffixe = f" ({k})"
        base = nom[:31 - len(suffixe)] + suffixe
        k += 1
    pris.add(base)
    return base


def construire(db: Session, entrees: list[Entree], voir_numeros: bool, seulement_termines: bool = False,
               bilan: dict | None = None) -> dict[str, tuple[list[str], list[list]]]:
    """Feuilles du classeur ; seules les entrées sondées sont gardées. seulement_termines : sans les sondages dont
    un contrôle est en cours. bilan (facultatif) reçoit les comptes : sondés, exportés, contrôles en cours."""
    entrees = sorted((e for e in entrees if e.statut == "sondee"), key=lambda e: (e.final_le or datetime.min, e.id))
    bilan = bilan if bilan is not None else {}
    bilan.update(sondes=len(entrees), exportes=0, en_cours=0)
    if not entrees:
        return {"Sondages complets": (CONTEXTE + DEROULE + CONTROLES, [])}
    ids = [e.id for e in entrees]
    reponses: dict[int, dict[str, Reponse]] = defaultdict(dict)
    tentatives: dict[int, list[Tentative]] = defaultdict(list)
    justifs: dict[int, list[JustificationCoherence]] = defaultdict(list)
    controles: dict[int, dict[str, Controle]] = defaultdict(dict)
    for lot in _lots(ids):
        for r in db.scalars(select(Reponse).where(Reponse.entree_id.in_(lot))):
            reponses[r.entree_id][r.question] = r
        for t in db.scalars(select(Tentative).where(Tentative.entree_id.in_(lot)).order_by(Tentative.debut, Tentative.id)):
            tentatives[t.entree_id].append(t)
        for j in db.scalars(select(JustificationCoherence).where(JustificationCoherence.entree_id.in_(lot))
                            .order_by(JustificationCoherence.id)):
            justifs[j.entree_id].append(j)
        for c in db.scalars(select(Controle).where(Controle.entree_id.in_(lot))):
            controles[c.entree_id][c.type] = c
    bilan["en_cours"] = sum(en_cours(controles[e.id].get("relecture"), controles[e.id].get("contre_appel")) for e in entrees)
    if seulement_termines:
        entrees = [e for e in entrees if not en_cours(controles[e.id].get("relecture"), controles[e.id].get("contre_appel"))]
    bilan["exportes"] = len(entrees)
    if not entrees:
        return {"Sondages complets": (CONTEXTE + DEROULE + CONTROLES, [])}
    noms = dict(db.execute(select(Utilisateur.id, Utilisateur.nom)).all())
    essais_max = int((parametre(db, "controle") or {}).get("contre_appel_essais", 2))
    lancements = {l.id: l for l in db.scalars(select(Lancement).where(Lancement.id.in_({e.lancement_id for e in entrees})))}
    campagnes = {c.id: c for c in db.scalars(select(Campagne))}
    versions = {v.id: v for v in db.scalars(select(QuestionnaireVersion).where(
        QuestionnaireVersion.id.in_({e.questionnaire_version_id for e in entrees if e.questionnaire_version_id})))}
    questionnaires = {q.id: q for q in db.scalars(select(Questionnaire).where(
        Questionnaire.id.in_({v.questionnaire_id for v in versions.values()})))}

    # Regroupement par questionnaire : les versions successives partagent une feuille
    groupes: dict[int | None, list[Entree]] = defaultdict(list)
    for e in entrees:
        v = versions.get(e.questionnaire_version_id)
        groupes[v.questionnaire_id if v else None].append(e)

    feuilles: dict[str, tuple[list[str], list[list]]] = {}
    pris: set[str] = set()
    for qid, lot in groupes.items():
        # Questions : ordre de la version la plus récente, puis celles retirées entre-temps
        vs = sorted({versions[e.questionnaire_version_id] for e in lot if e.questionnaire_version_id in versions},
                    key=lambda v: -v.numero)
        qs: dict[str, dict] = {}
        for v in vs:
            for q in questions_de(v.definition):
                qs.setdefault(q["code"], q)
        cles_donnees = list(dict.fromkeys(k for e in lot for k in (e.donnees or {})))
        # Colonnes optionnelles : seulement si elles servent dans cette feuille
        avec = defaultdict(set)
        for e in lot:
            for code, r in reponses[e.id].items():
                if r.precision:
                    avec["precision"].add(code)
                if r.commentaire:
                    avec["commentaire"].add(code)
                if any((t or "").strip() for t in (r.commentaires_choix or {}).values()):
                    avec["choix"].add(code)
                if r.ancienne_valeur is not None:
                    avec["correction"].add(code)
        codes = list(qs) + sorted({c for e in lot for c in reponses[e.id]} - set(qs))
        entetes_q, colonnes_q = [], []
        for code in codes:
            q = qs.get(code)
            titre = f"{code} · {(q or {}).get('texte', {}).get('fr', '') or code}"
            entetes_q.append(titre)
            colonnes_q.append((code, "valeur"))
            for genre, suffixe in (("precision", "précision"), ("choix", "commentaire de la réponse"),
                                   ("commentaire", "commentaire"), ("correction", "saisie de l'agent avant correction"),
                                   ("correction_motif", "motif de la correction")):
                if code in avec["correction" if genre == "correction_motif" else genre]:
                    entetes_q.append(f"{code} · {suffixe}")
                    colonnes_q.append((code, genre))

        entetes = CONTEXTE + cles_donnees + DEROULE + entetes_q + CONTROLES
        lignes = []
        for e in lot:
            l = lancements[e.lancement_id]
            ts = tentatives[e.id]
            sonde = next((t for t in reversed(ts) if t.issue == "sonde"), None)
            ctx = e.contexte or {}
            ligne = [e.id, campagnes[l.campagne_id].nom if l.campagne_id in campagnes else "", l.id, l.date_reference,
                     e.ligne, _masquer(e.numero, voir_numeros)]
            ligne += [(e.donnees or {}).get(k) for k in cles_donnees]
            ligne += [
                e.final_le,
                noms.get(sonde.agent_id) if sonde else None,
                len([t for t in ts if t.issue]),
                ts[0].debut if ts else None,
                round((sonde.fin - sonde.debut).total_seconds() / 60, 1) if sonde and sonde.fin else None,
                " | ".join(f"{t.debut:%d/%m %H:%M} {ISSUES.get(t.issue, t.issue or 'en cours')} ({noms.get(t.agent_id, '?')})"
                           + (f" — signalé : {t.motif_signalement}" if t.signalee else "")
                           + (f" — note : {t.note}" if t.note else "") for t in ts),
                ctx.get("region"), ctx.get("langue"),
                versions[e.questionnaire_version_id].numero if e.questionnaire_version_id in versions else None,
            ]
            reps = reponses[e.id]
            for code, genre in colonnes_q:
                r = reps.get(code)
                q = qs.get(code)
                if r is None:
                    ligne.append(None)
                elif genre == "valeur":
                    ligne.append(_libelle_valeur(q, r.valeur, r.precision))
                elif genre == "precision":
                    ligne.append(r.precision)
                elif genre == "commentaire":
                    ligne.append(r.commentaire)
                elif genre == "choix":
                    ligne.append(" | ".join(f"{_libelle_valeur(q, v, None)} : {t}" for v, t in (r.commentaires_choix or {}).items()
                                            if (t or "").strip()) or None)
                elif genre == "correction":
                    av = r.ancienne_valeur or None
                    ligne.append(_libelle_valeur(q, av.get("valeur"), av.get("precision")) if av else None)
                else:
                    ligne.append(r.motif_correction if r.ancienne_valeur is not None else None)
            rel = controles[e.id].get("relecture")
            ca = controles[e.id].get("contre_appel")
            ligne += [
                etat_controles(rel, ca),
                " | ".join(f"{j.regle} ({', '.join(j.questions or [])}) : {j.justification}" for j in justifs[e.id]) or None,
                statut_controle("relecture", rel.statut) if rel else None,
                RAISONS_CONTROLE.get(rel.raison, rel.raison) if rel else None,
                noms.get(rel.controle_par) if rel and rel.controle_par else None,
                rel.controle_le if rel else None,
                rel.commentaire if rel else None,
                rel.suivi if rel else None,
                statut_controle("contre_appel", ca.statut) if ca else None,
                f"{ca.essais or 0}/{essais_max}" if ca else None,
                "Oui" if ca and ca.relecture_id else None,
                noms.get(ca.controle_par) if ca and ca.controle_par else None,
                ca.commentaire if ca else None,
            ]
            if not voir_numeros:  # numéros cités dans les textes libres : masqués comme dans les verbatims
                ligne = [anonymiser(v) if isinstance(v, str) and i != COL_NUMERO else v for i, v in enumerate(ligne)]
            lignes.append(ligne)
        q = questionnaires.get(qid)
        camp = campagnes.get(q.campagne_id) if q else None
        titre = f"{camp.nom} · {q.nom}" if q and camp and camp.nom != q.nom else (q.nom if q else "Sans questionnaire")
        if q and q.base:
            titre += f" · {q.base}"
        feuilles[_nom_feuille(titre, pris)] = (entetes, lignes)
    return feuilles
