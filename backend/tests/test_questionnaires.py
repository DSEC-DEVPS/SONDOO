"""Lot 2 : questionnaires complets (module B) et critères de recette de la section 16."""
from sqlalchemy import select

from app.engine.questionnaire import AUTRE, questions_manquantes, questions_visibles, valider_definition
from app.models import Campagne, Questionnaire, QuestionnaireVersion
from app.seed_questionnaires import CHAUD, DIMELO, QUESTIONNAIRES, _svi
from app.engine.pipeline import base_de_ligne
from app.modeles_systeme import FROID, SVI
from app.services.constitution import version_publiee

from .conftest import connecter


def test_questionnaires_fournis_valides():
    for _, nom, _, definition in QUESTIONNAIRES:
        assert valider_definition(definition) == [], nom


def test_six_questionnaires_publies(client, db):
    publies = db.execute(select(Questionnaire.nom, Campagne.type).join(Campagne).join(
        QuestionnaireVersion, QuestionnaireVersion.questionnaire_id == Questionnaire.id)
        .where(QuestionnaireVersion.statut == "publie")).all()
    types = {t for _, t in publies}
    assert types == {"froid", "chaud", "dimelo", "oe", "svi"}
    assert len(publies) == 7  # Backoffice + chaud, OE, Dimelo, SVI ×3


def test_conditions_releves_metier():
    # Effort client au chaud seulement si la demande est résolue
    codes = lambda d, r: [q["code"] for q in questions_visibles(d, r)]
    assert "Q4" not in codes(CHAUD, {"Q2": {"valeur": "Non"}})
    assert "Q4" in codes(CHAUD, {"Q2": {"valeur": "Oui"}})
    # Motif d'insatisfaction si le client n'est pas satisfait
    assert "Q1b" in codes(DIMELO, {"Q1": {"valeur": "Très insatisfait"}})
    assert "Q1b" not in codes(DIMELO, {"Q1": {"valeur": "Satisfait"}})
    # SVI : motif de transfert seulement si transféré ; « qu'est-ce qui est compliqué » si non compris
    g = _svi("GLOBALE")
    assert "Q7" not in codes(g, {"Q7a": {"valeur": "Non"}}) and "Q7" in codes(g, {"Q7a": {"valeur": "Oui"}})
    assert "Q6b" in codes(g, {"Q6": {"valeur": "Non"}})
    assert "Q5" not in codes(_svi("ABANDON"), {}) and "Q7a" not in codes(_svi("AVEC SORTIE"), {})


def test_autre_exige_une_precision():
    d = {"sections": [{"questions": [{"code": "M", "type": "liste", "obligatoire": True, "avec_autre": True,
                                      "options": [{"valeur": "A", "libelle": "A"}]}]}]}
    assert questions_manquantes(d, {"M": {"valeur": AUTRE}}) == ["M"]
    assert questions_manquantes(d, {"M": {"valeur": AUTRE, "precision": "facture de juin"}}) == []
    assert questions_manquantes(d, {"M": {"valeur": "A"}}) == []


def test_base_svi():
    # La base d'une ligne vient du modèle de la campagne (SVI : ABANDON, AVEC SORTIE, GLOBALE ; froid : aucune)
    assert base_de_ligne(SVI, "ABANDON") == "ABANDON"
    assert base_de_ligne(SVI, "7400") == "GLOBALE"
    assert base_de_ligne(FROID, "EXPERT_N3") is None


def test_version_par_base(client, db):
    svi = db.scalar(select(Campagne).where(Campagne.type == "svi"))
    for base in ("ABANDON", "AVEC SORTIE", "GLOBALE"):
        v = version_publiee(db, svi.id, base)
        assert db.get(Questionnaire, v.questionnaire_id).base == base


def test_cycle_de_vie_et_droits(client, db):
    g = connecter(client, "gestionnaire")
    r = connecter(client, "responsable")
    chaud = db.scalar(select(Campagne).where(Campagne.type == "chaud"))
    qst = client.get(f"/api/campagnes/{chaud.id}/questionnaires", headers=g).json()[0]
    publiee = next(v for v in qst["versions"] if v["statut"] == "publie")
    # Les règles d'exemple sont proposées dans un brouillon (v2), jamais publiées d'office
    propose = next(v for v in qst["versions"] if v["statut"] == "brouillon")
    assert propose["numero"] == 2 and all(r["a_valider_metier"] for r in propose["definition"]["regles"])
    assert not publiee["definition"].get("regles")
    # Une version publiée ne peut plus être modifiée
    assert client.put(f"/api/campagnes/{chaud.id}/questionnaires/versions/{publiee['id']}", headers=g,
                      json={"definition": CHAUD}).status_code == 409
    brouillon = client.post(f"/api/campagnes/{chaud.id}/questionnaires/{qst['id']}/brouillon", headers=g).json()
    assert brouillon["id"] == propose["id"]  # le brouillon en cours est repris
    d = brouillon["definition"]
    d["sections"][0]["questions"].append({"code": "Q9", "type": "texte", "texte": {"fr": "Autre chose ?"}})
    assert client.put(f"/api/campagnes/{chaud.id}/questionnaires/versions/{brouillon['id']}", headers=g,
                      json={"definition": d}).status_code == 200
    # Une condition sur une question absente est refusée
    d2 = {**d, "sections": [{"titre": "S", "questions": [{"code": "X", "type": "texte", "texte": {"fr": "x"},
                                                           "condition": {"question": "ZZ", "op": "repondu"}}]}]}
    assert client.put(f"/api/campagnes/{chaud.id}/questionnaires/versions/{brouillon['id']}", headers=g,
                      json={"definition": d2}).status_code == 400
    # Seul le responsable publie
    url = f"/api/campagnes/{chaud.id}/questionnaires/versions/{brouillon['id']}/publier"
    assert client.post(url, headers=g).status_code == 403
    assert client.post(url, headers=r).json()["statut"] == "publie"
    db.expire_all()
    assert db.get(QuestionnaireVersion, publiee["id"]).statut == "archive"
    assert version_publiee(db, chaud.id).id == brouillon["id"]


def test_duplication_independante(client, db):
    g = connecter(client, "gestionnaire")
    chaud = db.scalar(select(Campagne).where(Campagne.type == "chaud"))
    froid = db.scalar(select(Campagne).where(Campagne.type == "froid"))
    qst = client.get(f"/api/campagnes/{chaud.id}/questionnaires", headers=g).json()[0]
    r = client.post(f"/api/campagnes/{chaud.id}/questionnaires/{qst['id']}/dupliquer", headers=g,
                    json={"campagne_id": froid.id, "nom": "Copie test"})
    assert r.status_code == 200
    copies = client.get(f"/api/campagnes/{froid.id}/questionnaires", headers=g).json()
    copie = next(q for q in copies if q["nom"] == "Copie test")
    assert copie["versions"][0]["statut"] == "brouillon"
    assert copie["versions"][0]["definition"] == next(v for v in qst["versions"] if v["statut"] == "publie")["definition"]
    # Au SVI, la base est obligatoire
    svi = db.scalar(select(Campagne).where(Campagne.type == "svi"))
    assert client.post(f"/api/campagnes/{svi.id}/questionnaires", headers=g, json={"nom": "x"}).status_code == 400
    assert client.post(f"/api/campagnes/{svi.id}/questionnaires", headers=g,
                       json={"nom": "x", "base": "ABANDON"}).status_code == 200


def test_referentiels(client):
    g = connecter(client, "gestionnaire")
    listes = client.get("/api/referentiels/listes", headers=g).json()
    assert any(l["nom"].startswith("Motifs de contact SVI") for l in listes)
    r = client.post("/api/referentiels/listes", headers=g, json={
        "nom": "Régions", "valeurs": [{"valeur": "Kayes", "libelle": "Kayes"}, {"valeur": "Kayes", "libelle": "x"}]})
    assert r.status_code == 400  # valeurs en double
    r = client.post("/api/referentiels/echelles", headers=g, json={
        "nom": "Test", "valeurs": [{"valeur": "a", "libelle": "A", "rang": 7}]})
    assert r.status_code == 400  # rang hors 1-5
    biblio = client.get("/api/referentiels/bibliotheque", headers=g).json()
    assert len(biblio) >= 5
    lec = connecter(client, "lecteur")
    assert client.get("/api/referentiels/echelles", headers=lec).status_code == 403
