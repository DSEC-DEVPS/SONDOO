"""Chantier 3 : règles de cohérence entre questions, commentaires par question et par réponse."""
import copy
from datetime import datetime, timedelta

import pytest
from sqlalchemy import select

from app.engine.questionnaire import analyser_regles, questions_manquantes, valider_definition, violations
from app.models import Campagne, Controle, Entree, JustificationCoherence, QuestionnaireVersion, Reponse
from app.services import file_appel
from app.services.constitution import version_publiee

from .conftest import connecter
from .test_supervision import REPONSES, _agent, _lancement_valide


def _q(code, type_="oui_non", **k):
    q = {"code": code, "type": type_, "texte": {"fr": code}}
    if type_ == "oui_non":
        q["options"] = [{"valeur": "Oui", "libelle": "Oui"}, {"valeur": "Non", "libelle": "Non"}]
    q.update(k)
    return q


def _regle(code, niveau, si, alors):
    return {"code": code, "niveau": niveau, "si": si, "alors": alors, "message": {"fr": f"message {code}"}}


SI_OUI = {"question": "Q1", "op": "eq", "valeur": "Oui"}


def _def(*regles, questions=None):
    return {"sections": [{"titre": "S", "questions": questions or [_q("Q1"), _q("Q2"), _q("Q3", "nps")]}],
            "regles": list(regles)}


def test_violations_ne_portent_que_sur_les_questions_repondues_et_visibles():
    d = _def(_regle("R1", "bloquante", SI_OUI, {"question": "Q2", "op": "eq", "valeur": "Oui"}))
    assert violations(d, {"Q1": {"valeur": "Oui"}}) == []  # Q2 pas encore répondue : rien à dire
    v = violations(d, {"Q1": {"valeur": "Oui"}, "Q2": {"valeur": "Non"}})
    assert [x["code"] for x in v] == ["R1"] and v[0]["questions"] == ["Q1", "Q2"]
    assert violations(d, {"Q1": {"valeur": "Non"}, "Q2": {"valeur": "Non"}}) == []
    # Une question masquée par sa condition ne déclenche pas de règle
    d["sections"][0]["questions"][1]["condition"] = {"question": "Q3", "op": "gte", "valeur": 5}
    assert violations(d, {"Q1": {"valeur": "Oui"}, "Q2": {"valeur": "Non"}, "Q3": {"valeur": "2"}}) == []


def test_commentaire_obligatoire_d_une_reponse():
    q2 = _q("Q2")
    q2["options"][1].update(commentaire="obligatoire", invite={"fr": "Pourquoi ?"})
    q1 = _q("Q1")
    q1["options"][1].update(commentaire="demande", invite={"fr": "Précisez si possible"})
    d = _def(questions=[q1, q2])
    assert questions_manquantes(d, {"Q1": {"valeur": "Non"}, "Q2": {"valeur": "Oui"}}) == []  # « demandé » ne bloque pas
    assert questions_manquantes(d, {"Q1": {"valeur": "Oui"}, "Q2": {"valeur": "Non"}}) == ["Q2"]
    assert questions_manquantes(d, {"Q1": {"valeur": "Oui"}, "Q2": {"valeur": "Non", "commentaires_choix": {"Non": "  "}}}) == ["Q2"]
    assert questions_manquantes(d, {"Q1": {"valeur": "Oui"},
                                    "Q2": {"valeur": "Non", "commentaires_choix": {"Non": "Il attend un technicien"}}}) == []
    q2["options"][0]["commentaire"] = "toujours"
    assert any("commentaire de réponse inconnu" in e for e in valider_definition(_def(questions=[q1, q2])))


def test_validation_des_regles():
    erreurs = valider_definition(_def(
        _regle("R1", "bloquante", SI_OUI, {"question": "ZZ", "op": "eq", "valeur": "x"}),
        _regle("R1", "grave", SI_OUI, {"question": "Q2", "op": "eq", "valeur": "Oui"}),
        {"code": "R3", "si": SI_OUI, "alors": {}, "message": {"fr": ""}}))
    texte = " ".join(erreurs)
    assert "ZZ" in texte and "utilisé deux fois" in texte and "niveau inconnu" in texte
    assert "« alors » est vide" in texte and "message affiché à l'agent est vide" in texte


def test_detection_des_contradictions():
    oui2 = {"question": "Q2", "op": "eq", "valeur": "Oui"}
    non2 = {"question": "Q2", "op": "eq", "valeur": "Non"}
    # R1 et R2 rendent « Q1 = Oui » impossible
    a = analyser_regles(_def(_regle("R1", "bloquante", SI_OUI, oui2), _regle("R2", "bloquante", SI_OUI, non2)))
    assert a["erreurs"] == [] and any("Q1 : la réponse « Oui » est impossible" in x for x in a["avertissements"])
    # Plus aucune combinaison possible : erreur, la publication est refusée
    a = analyser_regles(_def(_regle("R1", "bloquante", SI_OUI, oui2), _regle("R2", "bloquante", SI_OUI, non2),
                             _regle("R3", "bloquante", {"question": "Q1", "op": "eq", "valeur": "Non"}, oui2),
                             _regle("R4", "bloquante", {"question": "Q1", "op": "eq", "valeur": "Non"}, non2)))
    assert a["erreurs"] and "se contredisent" in a["erreurs"][0]
    # Règle qui ne se déclenche jamais ; règle toujours violée
    a = analyser_regles(_def(_regle("R1", "avertissement", {"question": "Q3", "op": "gte", "valeur": 11}, oui2),
                             _regle("R2", "avertissement", SI_OUI, {"question": "Q1", "op": "eq", "valeur": "Non"})))
    assert any("R1 : la condition « si » n'est jamais vraie" in x for x in a["avertissements"])
    assert any("R2 : quand « si » est vrai, « alors » ne peut jamais l'être" in x for x in a["avertissements"])
    # Les avertissements ne rendent pas de réponse « impossible »
    a = analyser_regles(_def(_regle("R1", "avertissement", SI_OUI, oui2), _regle("R2", "avertissement", SI_OUI, non2)))
    assert not any("impossible" in x for x in a["avertissements"])
    # Texte libre : non analysable, seulement vérifié pendant la saisie
    a = analyser_regles(_def(_regle("R1", "bloquante", SI_OUI, {"question": "Q4", "op": "repondu"}),
                             questions=[_q("Q1"), _q("Q4", "texte")]))
    assert a["notes"] and "Q4" in a["notes"][0]


def test_exemples_proposes_en_brouillon_et_valides(client, db):
    """Les exemples « à valider métier » sont dans un brouillon ; les versions publiées n'ont pas changé."""
    for type_ in ("chaud", "oe", "dimelo"):
        c = db.scalar(select(Campagne).where(Campagne.type == type_))
        publiee = version_publiee(db, c.id)
        assert not publiee.definition.get("regles")
        brouillon = db.scalar(select(QuestionnaireVersion).where(
            QuestionnaireVersion.questionnaire_id == publiee.questionnaire_id, QuestionnaireVersion.statut == "brouillon"))
        assert brouillon.definition["regles"] and all(r["a_valider_metier"] for r in brouillon.definition["regles"])
        assert valider_definition(brouillon.definition) == [] and analyser_regles(brouillon.definition)["erreurs"] == []
    # Le seed ne repropose rien au démarrage suivant
    from app.seed_questionnaires import proposer_regles_exemple
    avant = db.query(QuestionnaireVersion).count()
    proposer_regles_exemple(db)
    assert db.query(QuestionnaireVersion).count() == avant


def _froid_avec_regles(db, *regles):
    c = db.scalar(select(Campagne).where(Campagne.type == "froid"))
    v = version_publiee(db, c.id)
    d = copy.deepcopy(v.definition)
    d["regles"] = list(regles)
    v.definition = d
    db.commit()


R_BLOQUANTE = _regle("R1", "bloquante", {"question": "Q2", "op": "eq", "valeur": "Oui"},
                     {"question": "Q3", "op": "eq", "valeur": "Oui"})
R_AVERT = _regle("R2", "avertissement", {"question": "Q1", "op": "eq", "valeur": "Satisfait"},
                 {"question": "Q3", "op": "eq", "valeur": "Oui"})


def _en_appel(db, agent, now):
    e = file_appel.servir_suivant(db, agent, now=now)
    file_appel.j_appelle(db, e, agent)
    file_appel.sauvegarder(db, e, agent, REPONSES, None, None)  # Q2 = Oui, Q3 = Non
    return e


def test_le_serveur_revérifie_les_regles(client, db):
    lid = _lancement_valide(client, db)
    _froid_avec_regles(db, R_BLOQUANTE)
    a1 = _agent(db, "agent1")
    now = datetime.now()
    e = _en_appel(db, a1, now)
    with pytest.raises(file_appel.ErreurFile, match="Réponses incohérentes : message R1"):
        file_appel.enregistrer_issue(db, e, a1, "sonde", now=now + timedelta(minutes=5))
    db.rollback()
    # L'agent corrige : l'issue passe
    file_appel.sauvegarder(db, e, a1, {"Q3": {"valeur": "Oui"}}, None, None)
    assert file_appel.enregistrer_issue(db, e, a1, "sonde", now=now + timedelta(minutes=5)) == "sondee"
    # Les autres issues ne sont pas concernées par les règles
    e2 = _en_appel(db, a1, now)
    assert file_appel.enregistrer_issue(db, e2, a1, "refus", now=now + timedelta(minutes=1)) == "refus"
    assert lid


def test_avertissement_justifie_garde_et_mis_en_relecture(client, db):
    _lancement_valide(client, db)
    _froid_avec_regles(db, R_AVERT)
    a1 = _agent(db, "agent1")
    now = datetime.now()
    e = _en_appel(db, a1, now)  # Q1 = Satisfait, Q3 = Non
    h = connecter(client, "agent1")
    r = client.post(f"/api/agent/entrees/{e.id}/issue", headers=h, json={"issue": "sonde"})
    assert r.status_code == 409 and "Justifiez" in r.json()["detail"] and "R2" in r.json()["detail"]
    r = client.post(f"/api/agent/entrees/{e.id}/issue", headers=h, json={"issue": "sonde", "justifications": {"R2": "ok"}})
    assert r.status_code == 409  # justification trop courte
    r = client.post(f"/api/agent/entrees/{e.id}/issue", headers=h, json={
        "issue": "sonde", "justifications": {"R2": "Satisfait du conseiller, pas de la résolution"}})
    assert r.status_code == 200, r.text
    j = db.scalar(select(JustificationCoherence).where(JustificationCoherence.entree_id == e.id))
    assert j.regle == "R2" and j.questions == ["Q1", "Q3"] and j.agent_id == a1.id and j.message == "message R2"
    c = db.scalar(select(Controle).where(Controle.entree_id == e.id, Controle.type == "relecture"))
    assert c.raison == "incoherence" and c.statut == "a_controler"
    # La fiche de l'entrée montre la justification
    g = connecter(client, "gestionnaire")
    fiche = client.get(f"/api/lancements/entrees/{e.id}", headers=g).json()
    assert fiche["justifications"][0]["justification"].startswith("Satisfait du conseiller")


def test_commentaire_de_reponse_enregistre(client, db):
    _lancement_valide(client, db)
    a1 = _agent(db, "agent1")
    e = _en_appel(db, a1, datetime.now())
    file_appel.sauvegarder(db, e, a1, {"Q3": {"valeur": "Non", "commentaires_choix": {"Non": "Rappelé deux fois", "x": " "}}},
                           None, None)
    r = db.scalar(select(Reponse).where(Reponse.entree_id == e.id, Reponse.question == "Q3"))
    assert r.commentaires_choix == {"Non": "Rappelé deux fois"}
    assert file_appel.reponses_dict(db, e.id)["Q3"]["commentaires_choix"] == {"Non": "Rappelé deux fois"}


def test_droit_sur_les_regles_et_publication(client, db):
    g = connecter(client, "gestionnaire")
    resp = connecter(client, "responsable")
    chaud = db.scalar(select(Campagne).where(Campagne.type == "chaud"))
    qst = client.get(f"/api/campagnes/{chaud.id}/questionnaires", headers=g).json()[0]
    b = next(v for v in qst["versions"] if v["statut"] == "brouillon")
    url = f"/api/campagnes/{chaud.id}/questionnaires/versions/{b['id']}"
    d = copy.deepcopy(b["definition"])
    d["sections"][0]["questions"][0]["texte"]["fr"] = "Texte retouché"
    assert client.put(url, headers=g, json={"definition": d}).status_code == 200  # règles inchangées : permis
    d["regles"] = d["regles"][:1]
    r = client.put(url, headers=g, json={"definition": d})
    assert r.status_code == 403 and "règles de cohérence" in r.json()["detail"]
    # Le responsable a le droit ; une contradiction totale empêche la publication
    q1 = {"question": "Q2", "op": "eq", "valeur": "Oui"}
    d["regles"] = [_regle("X1", "bloquante", {"question": "Q2", "op": "repondu"}, q1),
                   _regle("X2", "bloquante", {"question": "Q2", "op": "repondu"}, {"question": "Q2", "op": "eq", "valeur": "Non"})]
    assert client.put(url, headers=resp, json={"definition": d}).status_code == 200
    analyse = client.post(f"/api/campagnes/{chaud.id}/questionnaires/analyser-regles", headers=g, json={"definition": d}).json()
    assert analyse["structure"] == [] and analyse["erreurs"]
    r = client.post(url + "/publier", headers=resp)
    assert r.status_code == 400 and "se contredisent" in r.json()["detail"]
    d["regles"] = b["definition"]["regles"]
    assert client.put(url, headers=resp, json={"definition": d}).status_code == 200
    assert client.post(url + "/publier", headers=resp).json()["statut"] == "publie"



def test_correction_superviseur_sans_contradiction_bloquante(client, db):
    _lancement_valide(client, db)
    _froid_avec_regles(db, R_BLOQUANTE)
    a1 = _agent(db, "agent1")
    now = datetime.now()
    e = _en_appel(db, a1, now)
    file_appel.sauvegarder(db, e, a1, {"Q3": {"valeur": "Oui"}}, None, None)
    file_appel.enregistrer_issue(db, e, a1, "sonde", now=now + timedelta(minutes=5))
    sup = connecter(client, "superviseur")
    url = f"/api/supervision/entrees/{e.id}/reponses/Q3"
    r = client.put(url, headers=sup, json={"valeur": "Non", "motif": "Réécoute"})
    assert r.status_code == 400 and "Correction incohérente" in r.json()["detail"]
    assert client.put(f"/api/supervision/entrees/{e.id}/reponses/Q2", headers=sup,
                      json={"valeur": "Non", "motif": "Réécoute"}).status_code == 200


# --- Conditions combinées (ET / OU imbriqués) ---------------------------------------------

def _q1_q4():
    echelle = lambda code, libelles: {"code": code, "type": "echelle", "texte": {"fr": code}, "obligatoire": True,  # noqa: E731
                                      "options": [{"valeur": v, "libelle": v} for v in libelles]}
    q1 = echelle("Q1", ["Très satisfait", "Satisfait", "NSP", "Insatisfait", "Très insatisfait"])
    q4 = echelle("Q4", ["Très bonne", "Bonne", "NSP", "Mauvaise", "Très mauvaise"])
    return [q1, _q("Q2"), q4]


SATISFAIT = {"question": "Q1", "op": "in", "valeurs": ["Très satisfait", "Satisfait"]}
MAUVAISE = {"question": "Q4", "op": "in", "valeurs": ["Mauvaise", "Très mauvaise"]}


def test_regle_combinee_et_ou():
    # Si (Q1 satisfait) ET (Q4 mauvaise OU Q2 = Non), alors avertissement : Q1 doit être « NSP » ou moins (jamais vrai ici)
    si = {"tous": [SATISFAIT, {"un_parmi": [MAUVAISE, {"question": "Q2", "op": "eq", "valeur": "Non"}]}]}
    alors = {"question": "Q1", "op": "not_in", "valeurs": ["Très satisfait", "Satisfait"]}
    d = _def(_regle("R1", "avertissement", si, alors), questions=_q1_q4())
    assert valider_definition(d) == []
    ok = {"Q1": {"valeur": "Satisfait"}, "Q2": {"valeur": "Oui"}, "Q4": {"valeur": "Bonne"}}
    assert violations(d, ok) == []
    assert [v["code"] for v in violations(d, {**ok, "Q4": {"valeur": "Très mauvaise"}})] == ["R1"]
    assert [v["code"] for v in violations(d, {**ok, "Q2": {"valeur": "Non"}})] == ["R1"]
    assert violations(d, {**ok, "Q1": {"valeur": "Insatisfait"}, "Q2": {"valeur": "Non"}}) == []
    assert sorted(violations(d, {**ok, "Q2": {"valeur": "Non"}})[0]["questions"]) == ["Q1", "Q2", "Q4"]


def test_analyse_des_regles_combinees():
    # Bloquante : (Q1 satisfait ET Q4 mauvaise) est interdit ; une 2e règle force Q4 mauvaise quand Q1 satisfait
    r1 = _regle("R1", "bloquante", {"tous": [SATISFAIT, MAUVAISE]}, {"question": "Q2", "op": "eq", "valeur": "Non"})
    r2 = _regle("R2", "bloquante", SATISFAIT, {"un_parmi": [MAUVAISE, {"question": "Q2", "op": "eq", "valeur": "Oui"}]})
    a = analyser_regles(_def(r1, r2, questions=_q1_q4()))
    assert a["erreurs"] == []
    # R1 et R2 ensemble : si Q1 satisfait, Q4 mauvaise impose Q2 = Non, sinon Q2 = Oui ; tout reste possible
    assert not any("impossible" in x for x in a["avertissements"])
    r3 = _regle("R3", "bloquante", SATISFAIT, {"tous": [MAUVAISE, {"question": "Q2", "op": "eq", "valeur": "Oui"}]})
    a = analyser_regles(_def(r1, r3, questions=_q1_q4()))
    # R1 et R3 se contredisent dès que le client est satisfait : la contradiction est montrée dans l'éditeur
    assert a["avertissements"] == ["Q1 : la réponse « Très satisfait, Satisfait » est impossible à cause des règles "
                                   "bloquantes R1, R3."]


def test_imbrication_limitee_et_groupes_vides():
    feuille = {"question": "Q2", "op": "eq", "valeur": "Oui"}
    trop = {"tous": [{"un_parmi": [{"tous": [{"un_parmi": [feuille, feuille]}, feuille]}, feuille]}, feuille]}
    d = _def(_regle("R1", "bloquante", trop, feuille), questions=_q1_q4())
    assert any("plus de 3 niveaux" in e for e in valider_definition(d))
    d = _def(_regle("R1", "bloquante", {"tous": [feuille, {"un_parmi": []}]}, feuille), questions=_q1_q4())
    assert any("groupe vide" in e for e in valider_definition(d))
    ok = {"tous": [{"un_parmi": [{"tous": [feuille, feuille]}, feuille]}, feuille]}  # 3 niveaux : accepté
    assert valider_definition(_def(_regle("R1", "bloquante", ok, feuille), questions=_q1_q4())) == []
