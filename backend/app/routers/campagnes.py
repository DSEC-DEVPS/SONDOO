"""Fiche de campagne, calculette COPC, correspondances (4.1) et questionnaires (module B)."""
from datetime import date, datetime, timedelta

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from ..db import get_db
from ..engine import quotas as q
from ..engine.questionnaire import valider_definition
from ..models import (
    CalculetteLigne,
    Campagne,
    CorrespondanceLigne,
    Entree,
    HistoriqueParametre,
    Lancement,
    ParametreQuota,
    Questionnaire,
    QuestionnaireVersion,
    Utilisateur,
)
from ..security import PILOTAGE, SUIVI, exiger, utilisateur_courant
from ..services.audit import journaliser, parametre
from ..services.constitution import groupes_inconnus

router = APIRouter(prefix="/api/campagnes", tags=["campagnes"])
pilotage = exiger(*PILOTAGE)


def _c(c: Campagne) -> dict:
    return {"id": c.id, "nom": c.nom, "type": c.type, "actif": c.actif, "delai_exclusion_jours": c.delai_exclusion_jours,
            "max_tentatives": c.max_tentatives, "delais_tentatives_min": c.delais_tentatives_min,
            "heure_debut": c.heure_debut, "heure_fin": c.heure_fin, "jours_appel": c.jours_appel,
            "delai_traitement_h": c.delai_traitement_h, "reservation_min": c.reservation_min, "filtres": c.filtres}


def _campagne(db: Session, cid: int) -> Campagne:
    c = db.get(Campagne, cid)
    if c is None:
        raise HTTPException(404, "Campagne introuvable.")
    return c


def _historiser(db: Session, c: Campagne, objet: str, avant, apres, u: Utilisateur):
    db.add(HistoriqueParametre(campagne_id=c.id, objet=objet, avant=avant, apres=apres, auteur_id=u.id))
    journaliser(db, u.id, f"campagne.{objet}", f"campagne:{c.id}", avant={"v": avant}, apres={"v": apres})


@router.get("")
def lister(db: Session = Depends(get_db), _=Depends(utilisateur_courant)):
    return [_c(c) for c in db.scalars(select(Campagne).order_by(Campagne.id))]


@router.get("/{cid}")
def fiche(cid: int, db: Session = Depends(get_db), _=Depends(exiger(*SUIVI))):
    c = _campagne(db, cid)
    pq = db.get(ParametreQuota, cid)
    return {**_c(c), "parametres_quota": {"capacite": pq.capacite, "plancher_abandon": pq.plancher_abandon,
                                          "plancher_avec_sortie": pq.plancher_avec_sortie, "volume_oe": pq.volume_oe}
            if pq else None}


class FicheIn(BaseModel):
    nom: str
    actif: bool = True
    delai_exclusion_jours: int
    max_tentatives: int
    delais_tentatives_min: list[int]
    heure_debut: int
    heure_fin: int
    jours_appel: list[int]
    delai_traitement_h: int
    reservation_min: int = 15
    filtres: dict = {}


@router.put("/{cid}")
def modifier_fiche(cid: int, data: FicheIn, db: Session = Depends(get_db), u: Utilisateur = Depends(pilotage)):
    c = _campagne(db, cid)
    if data.delai_exclusion_jours != c.delai_exclusion_jours and u.role not in ("responsable", "admin"):
        raise HTTPException(403, "Seul le responsable des campagnes peut modifier le délai d'exclusion.")
    if not (0 <= data.heure_debut < data.heure_fin <= 24) or data.max_tentatives < 1 or not data.delais_tentatives_min:
        raise HTTPException(400, "Paramètres d'appel incohérents.")
    avant = _c(c)
    for k, v in data.model_dump().items():
        setattr(c, k, v)
    _historiser(db, c, "fiche", avant, _c(c), u)
    db.commit()
    return _c(c)


# --- Calculette COPC (A-02) --------------------------------------------------


class LigneCalculette(BaseModel):
    ligne: str
    volume_a_sonder: float | None = None
    volume_reel: float | None = None
    volume_journalier: float | None = None
    volume_mensuel_majore: float | None = None
    volume_journalier_majore: float


def _taux_observes(db: Session, cid: int) -> dict[str, float]:
    """5.11 : sondées ÷ entrées arrivées à un statut final, sur 30 jours (annulées exclues)."""
    depuis = datetime.now() - timedelta(days=parametre(db, "majoration")["jours_observation"])
    rows = db.execute(select(Entree.ligne, Entree.statut, func.count()).join(Lancement, Lancement.id == Entree.lancement_id)
                      .where(Lancement.campagne_id == cid, Entree.final_le >= depuis, Entree.statut != "annulee")
                      .group_by(Entree.ligne, Entree.statut)).all()
    finales: dict[str, int] = {}
    sondees: dict[str, int] = {}
    for ligne, statut, n in rows:
        finales[ligne] = finales.get(ligne, 0) + n
        if statut == "sondee":
            sondees[ligne] = sondees.get(ligne, 0) + n
    return {l: sondees.get(l, 0) / n for l, n in finales.items() if n}


@router.get("/{cid}/calculette")
def lire_calculette(cid: int, db: Session = Depends(get_db), _=Depends(exiger(*SUIVI))):
    _campagne(db, cid)
    observes = _taux_observes(db, cid)
    ecart = parametre(db, "majoration")["ecart_signale"]
    lignes = []
    for l in db.scalars(select(CalculetteLigne).where(CalculetteLigne.campagne_id == cid)
                        .order_by(CalculetteLigne.ordre, CalculetteLigne.id)):
        prevu = (l.volume_reel / l.volume_mensuel_majore) if l.volume_reel and l.volume_mensuel_majore else None
        obs = observes.get(l.ligne)
        conseil = round(l.volume_reel / obs) if obs and l.volume_reel else None
        lignes.append({
            "id": l.id, "ligne": l.ligne, "volume_a_sonder": l.volume_a_sonder, "volume_reel": l.volume_reel,
            "volume_journalier": l.volume_journalier, "volume_mensuel_majore": l.volume_mensuel_majore,
            "volume_journalier_majore": l.volume_journalier_majore, "echantillon": q.echantillon(l.volume_journalier_majore),
            "taux_prevu": prevu, "taux_observe": obs, "vmm_conseille": conseil,
            "signale": bool(prevu is not None and obs is not None and abs(prevu - obs) > ecart),
            "modifie_le": l.modifie_le,
        })
    return lignes


@router.put("/{cid}/calculette")
def ecrire_calculette(cid: int, data: list[LigneCalculette], db: Session = Depends(get_db),
                      u: Utilisateur = Depends(pilotage)):
    c = _campagne(db, cid)
    noms = [l.ligne.strip() for l in data]
    if len(set(noms)) != len(noms) or any(not n for n in noms):
        raise HTTPException(400, "Chaque ligne doit avoir un nom unique.")
    existantes = {l.ligne: l for l in db.scalars(select(CalculetteLigne).where(CalculetteLigne.campagne_id == cid))}
    now = datetime.now()
    for i, d in enumerate(data):
        l = existantes.pop(d.ligne.strip(), None)
        valeurs = d.model_dump(exclude={"ligne"})
        if l is None:
            l = CalculetteLigne(campagne_id=cid, ligne=d.ligne.strip())
            db.add(l)
            avant = None
        else:
            avant = {k: getattr(l, k) for k in valeurs}
        l.ordre = i
        if avant != valeurs:
            for k, v in valeurs.items():
                setattr(l, k, v)
            l.modifie_par, l.modifie_le = u.id, now
            _historiser(db, c, f"calculette:{l.ligne}", avant, valeurs, u)
    for l in existantes.values():
        _historiser(db, c, f"calculette:{l.ligne}", {"supprimee": True}, None, u)
        db.delete(l)
    db.commit()
    return lire_calculette(cid, db)


class ParametresQuotaIn(BaseModel):
    capacite: int | None = None
    plancher_abandon: int | None = None
    plancher_avec_sortie: int | None = None
    volume_oe: int | None = None


@router.put("/{cid}/parametres-quota")
def ecrire_parametres_quota(cid: int, data: ParametresQuotaIn, db: Session = Depends(get_db),
                            u: Utilisateur = Depends(pilotage)):
    c = _campagne(db, cid)
    pq = db.get(ParametreQuota, cid) or ParametreQuota(campagne_id=cid)
    avant = {k: getattr(pq, k, None) for k in data.model_dump()}
    for k, v in data.model_dump().items():
        setattr(pq, k, v)
    db.merge(pq)
    _historiser(db, c, "parametres_quota", avant, data.model_dump(), u)
    db.commit()
    return data


@router.get("/{cid}/historique")
def historique(cid: int, db: Session = Depends(get_db), _=Depends(exiger(*SUIVI))):
    rows = db.execute(select(HistoriqueParametre, Utilisateur.nom).outerjoin(Utilisateur, Utilisateur.id == HistoriqueParametre.auteur_id)
                      .where(HistoriqueParametre.campagne_id == cid).order_by(HistoriqueParametre.id.desc()).limit(200))
    return [{"objet": h.objet, "avant": h.avant, "apres": h.apres, "auteur": nom, "date": h.date} for h, nom in rows]


# --- Correspondances (A-04) --------------------------------------------------


class CorrespondanceIn(BaseModel):
    origine: str = "cloture"
    valeur_source: str
    action: str = "ligne"
    ligne: str | None = None


@router.get("/{cid}/correspondances")
def lire_correspondances(cid: int, jour: date | None = None, db: Session = Depends(get_db), _=Depends(exiger(*SUIVI))):
    _campagne(db, cid)
    corr = [{"id": c.id, "origine": c.origine, "valeur_source": c.valeur_source, "action": c.action, "ligne": c.ligne}
            for c in db.scalars(select(CorrespondanceLigne).where(CorrespondanceLigne.campagne_id == cid)
                                .order_by(CorrespondanceLigne.origine, CorrespondanceLigne.valeur_source))]
    jour = jour or (date.today() - timedelta(days=1))
    return {"correspondances": corr, "groupes_sans_correspondance": groupes_inconnus(db, cid, jour)}


@router.put("/{cid}/correspondances")
def ecrire_correspondances(cid: int, data: list[CorrespondanceIn], db: Session = Depends(get_db),
                           u: Utilisateur = Depends(pilotage)):
    c = _campagne(db, cid)
    lignes_calc = set(db.scalars(select(CalculetteLigne.ligne).where(CalculetteLigne.campagne_id == cid)))
    vus = set()
    for d in data:
        if d.action not in ("ligne", "tout_prendre", "ecarter") or d.origine not in ("cloture", "creation"):
            raise HTTPException(400, f"Correspondance invalide pour « {d.valeur_source} ».")
        if d.action == "ligne" and d.ligne not in lignes_calc:
            raise HTTPException(400, f"« {d.valeur_source} » : la ligne « {d.ligne} » n'existe pas dans la calculette.")
        cle = (d.origine, d.valeur_source.strip().upper())
        if cle in vus:
            raise HTTPException(400, f"« {d.valeur_source} » apparaît deux fois.")
        vus.add(cle)
    avant = lire_correspondances(cid, db=db)["correspondances"]
    db.execute(delete(CorrespondanceLigne).where(CorrespondanceLigne.campagne_id == cid))
    for d in data:
        db.add(CorrespondanceLigne(campagne_id=cid, origine=d.origine, valeur_source=d.valeur_source.strip(),
                                   action=d.action, ligne=d.ligne if d.action == "ligne" else None))
    _historiser(db, c, "correspondances", avant, [d.model_dump() for d in data], u)
    db.commit()
    return lire_correspondances(cid, db=db)


# --- Questionnaires (module B) -----------------------------------------------


def _v(v: QuestionnaireVersion) -> dict:
    return {"id": v.id, "numero": v.numero, "statut": v.statut, "definition": v.definition, "cree_le": v.cree_le,
            "publiee_le": v.publiee_le}


@router.get("/{cid}/questionnaires")
def questionnaires(cid: int, db: Session = Depends(get_db), _=Depends(exiger(*SUIVI))):
    res = []
    for qst in db.scalars(select(Questionnaire).where(Questionnaire.campagne_id == cid)):
        versions = db.scalars(select(QuestionnaireVersion).where(QuestionnaireVersion.questionnaire_id == qst.id)
                              .order_by(QuestionnaireVersion.numero.desc()))
        res.append({"id": qst.id, "nom": qst.nom, "base": qst.base, "versions": [_v(v) for v in versions]})
    return res


class DefinitionIn(BaseModel):
    definition: dict


class QuestionnaireIn(BaseModel):
    nom: str
    base: str | None = None


class DuplicationIn(BaseModel):
    campagne_id: int
    nom: str
    base: str | None = None


DEFINITION_VIDE = {
    "accroche": {"fr": "Bonjour, vous avez contacté notre service {service} le {date_ticket} au sujet de « {motif} ».",
                 "bm": ""},
    "consentement": {"fr": "Acceptez-vous de répondre à quelques questions ?", "bm": ""},
    "sections": [{"titre": "Questions", "questions": []}],
    "cloture": {"fr": "Merci pour votre temps et vos réponses.", "bm": ""},
}


def _verifier_base(c: Campagne, base: str | None) -> str | None:
    base = (base or "").strip().upper() or None
    if c.type == "svi" and base not in ("ABANDON", "AVEC SORTIE", "GLOBALE"):
        raise HTTPException(400, "Au SVI, chaque questionnaire porte sur une base : ABANDON, AVEC SORTIE ou GLOBALE.")
    if c.type != "svi" and base:
        raise HTTPException(400, "Seul le SVI a plusieurs bases.")
    return base


def _version(db: Session, cid: int, vid: int) -> QuestionnaireVersion:
    v = db.get(QuestionnaireVersion, vid)
    if v is None or db.get(Questionnaire, v.questionnaire_id).campagne_id != cid:
        raise HTTPException(404, "Version introuvable.")
    return v


@router.post("/{cid}/questionnaires")
def creer_questionnaire(cid: int, data: QuestionnaireIn, db: Session = Depends(get_db), u: Utilisateur = Depends(pilotage)):
    c = _campagne(db, cid)
    qst = Questionnaire(nom=data.nom.strip(), campagne_id=cid, base=_verifier_base(c, data.base))
    db.add(qst)
    db.flush()
    db.add(QuestionnaireVersion(questionnaire_id=qst.id, numero=1, statut="brouillon", definition=DEFINITION_VIDE))
    journaliser(db, u.id, "questionnaire.creation", f"questionnaire:{qst.id}", apres={"nom": qst.nom, "base": qst.base})
    db.commit()
    return {"id": qst.id}


@router.post("/{cid}/questionnaires/{qid}/dupliquer")
def dupliquer(cid: int, qid: int, data: DuplicationIn, db: Session = Depends(get_db), u: Utilisateur = Depends(pilotage)):
    """B-08 : la copie est indépendante de l'original (même règle que pour l'OE, copie du chaud)."""
    source = db.get(Questionnaire, qid)
    if source is None or source.campagne_id != cid:
        raise HTTPException(404, "Questionnaire introuvable.")
    cible = _campagne(db, data.campagne_id)
    versions = list(db.scalars(select(QuestionnaireVersion).where(QuestionnaireVersion.questionnaire_id == qid)
                               .order_by(QuestionnaireVersion.numero.desc())))
    modele = next((v for v in versions if v.statut == "publie"), versions[0] if versions else None)
    copie = Questionnaire(nom=data.nom.strip(), campagne_id=cible.id, base=_verifier_base(cible, data.base))
    db.add(copie)
    db.flush()
    db.add(QuestionnaireVersion(questionnaire_id=copie.id, numero=1, statut="brouillon",
                                definition=modele.definition if modele else DEFINITION_VIDE))
    journaliser(db, u.id, "questionnaire.duplication", f"questionnaire:{copie.id}",
                apres={"source": qid, "version": modele.numero if modele else None, "campagne": cible.id})
    db.commit()
    return {"id": copie.id, "campagne_id": cible.id}


@router.put("/{cid}/questionnaires/{qid}")
def renommer(cid: int, qid: int, data: QuestionnaireIn, db: Session = Depends(get_db), u: Utilisateur = Depends(pilotage)):
    qst = db.get(Questionnaire, qid)
    if qst is None or qst.campagne_id != cid:
        raise HTTPException(404, "Questionnaire introuvable.")
    qst.nom, qst.base = data.nom.strip(), _verifier_base(_campagne(db, cid), data.base)
    db.commit()
    return {"id": qst.id, "nom": qst.nom, "base": qst.base}


@router.post("/{cid}/questionnaires/versions/{vid}/archiver")
def archiver(cid: int, vid: int, db: Session = Depends(get_db), u: Utilisateur = Depends(exiger("responsable"))):
    """Les entrées des lancements déjà validés gardent leur version, même archivée."""
    v = _version(db, cid, vid)
    if v.statut != "publie":
        raise HTTPException(409, "Seule une version publiée peut être archivée.")
    v.statut = "archive"
    journaliser(db, u.id, "questionnaire.archivage", f"questionnaire_version:{v.id}", apres={"numero": v.numero})
    db.commit()
    return _v(v)


@router.post("/{cid}/questionnaires/{qid}/brouillon")
def nouveau_brouillon(cid: int, qid: int, db: Session = Depends(get_db), u: Utilisateur = Depends(pilotage)):
    """Modifier un questionnaire publié crée une nouvelle version (6) : on part de la dernière."""
    qst = db.get(Questionnaire, qid)
    derniere = db.scalar(select(QuestionnaireVersion).where(QuestionnaireVersion.questionnaire_id == qid)
                         .order_by(QuestionnaireVersion.numero.desc()).limit(1))
    if derniere is None or qst.campagne_id != cid:
        raise HTTPException(404, "Questionnaire introuvable.")
    if derniere.statut == "brouillon":
        return _v(derniere)
    v = QuestionnaireVersion(questionnaire_id=qid, numero=derniere.numero + 1, statut="brouillon",
                             definition=derniere.definition)
    db.add(v)
    db.commit()
    return _v(v)


@router.put("/{cid}/questionnaires/versions/{vid}")
def modifier_brouillon(cid: int, vid: int, data: DefinitionIn, db: Session = Depends(get_db),
                       u: Utilisateur = Depends(pilotage)):
    v = _version(db, cid, vid)
    if v.statut != "brouillon":
        raise HTTPException(409, "Une version publiée n'est plus modifiable.")
    erreurs = valider_definition(data.definition)
    if erreurs:
        raise HTTPException(400, " ".join(erreurs))
    v.definition = data.definition
    db.commit()
    return _v(v)


@router.post("/{cid}/questionnaires/versions/{vid}/publier")
def publier(cid: int, vid: int, db: Session = Depends(get_db), u: Utilisateur = Depends(exiger("responsable"))):
    v = _version(db, cid, vid)
    if v.statut != "brouillon":
        raise HTTPException(409, "Seul un brouillon peut être publié.")
    erreurs = valider_definition(v.definition)
    if erreurs:
        raise HTTPException(400, " ".join(erreurs))
    for ancienne in db.scalars(select(QuestionnaireVersion).where(
            QuestionnaireVersion.questionnaire_id == v.questionnaire_id, QuestionnaireVersion.statut == "publie")):
        ancienne.statut = "archive"
    v.statut, v.publiee_par, v.publiee_le = "publie", u.id, datetime.now()
    journaliser(db, u.id, "questionnaire.publication", f"questionnaire_version:{v.id}", apres={"numero": v.numero})
    db.commit()
    return _v(v)
