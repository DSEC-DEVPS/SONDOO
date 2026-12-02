"""Une question par indicateur, et verbatims avec une colonne et un filtre par indicateur (CSAT, NPS, FCR)."""
from app.engine.questionnaire import valider_definition
from app.services.reporting import FILTRES_VERBATIMS, notes_indicateurs
from tests.test_reporting import _jeu
from tests.conftest import connecter

ECHELLE = [{"valeur": v, "libelle": v, "rang": r} for r, v in
           enumerate(["Très insatisfait", "Insatisfait", "Neutre", "Satisfait", "Très satisfait"], 1)]


def _def(*questions):
    return {"sections": [{"titre": "S", "questions": list(questions)}]}


def test_une_seule_question_par_indicateur():
    q1 = {"code": "Q1", "type": "echelle", "texte": {"fr": "Accueil"}, "options": ECHELLE, "indicateur": "CSAT"}
    q2 = {"code": "Q2", "type": "echelle", "texte": {"fr": "Solution"}, "options": ECHELLE, "indicateur": "CSAT"}
    q3 = {"code": "Q3", "type": "nps", "texte": {"fr": "Recommandation"}, "indicateur": "NPS"}
    erreurs = valider_definition(_def(q1, q2, q3))
    assert erreurs == ["Q2 : l'indicateur CSAT est déjà porté par Q1. "
                       "Une seule question par indicateur : retirez l'indicateur de l'une des deux."]
    q2.pop("indicateur")
    assert valider_definition(_def(q1, q2, q3)) == []


def test_notes_et_filtres_par_indicateur():
    ind = {"CSAT": {"code": "Q1", "options": ECHELLE}, "NPS": {"code": "Q2"},
           "FCR": {"code": "Q3", "options": [{"valeur": "Oui", "libelle": "Oui"}, {"valeur": "Non", "libelle": "Non"}]}}
    n = notes_indicateurs(ind, {"Q1": "Insatisfait", "Q2": "4", "Q3": "Non"})
    assert n == {"CSAT": (2, "Insatisfait"), "NPS": (4, "4 · détracteur"), "FCR": ("Non", "Non")}
    assert notes_indicateurs(ind, {"Q2": "8"}) == {"NPS": (8, "8 · passif")}  # questionnaire ou réponse sans CSAT
    ok = lambda cle, notes: FILTRES_VERBATIMS[cle][0] in notes and FILTRES_VERBATIMS[cle][1](notes[FILTRES_VERBATIMS[cle][0]][0])
    assert ok("csat_insatisfaits", n) and not ok("csat_satisfaits", n)
    assert ok("nps_detracteurs", n) and not ok("nps_promoteurs", n)
    assert ok("fcr_non", n) and not ok("fcr_oui", n)
    sans_csat = notes_indicateurs(ind, {"Q2": "10"})
    assert ok("nps_promoteurs", sans_csat) and not ok("csat_satisfaits", sans_csat)


def test_verbatims_colonnes_et_filtres(client, db):
    _jeu(client, db)
    g = connecter(client, "gestionnaire")
    tous = client.get("/api/reporting/verbatims", headers=g).json()
    assert tous and all({"csat", "nps", "fcr"} <= set(v) for v in tous)
    insat = client.get("/api/reporting/verbatims", headers=g, params={"note": "csat_insatisfaits"}).json()
    assert insat and all(v["rang"] <= 2 for v in insat)
    # L'ancien choix « insatisfaits » donne la même chose
    assert client.get("/api/reporting/verbatims", headers=g, params={"note": "insatisfaits"}).json() == insat
    # Export : une colonne par indicateur
    from openpyxl import load_workbook
    import io
    r = client.get("/api/reporting/export", headers=g, params={"vue": "verbatims"})
    entetes = [c.value for c in load_workbook(io.BytesIO(r.content)).active[1]]
    assert entetes == ["Date", "Campagne", "Ligne", "Question", "Verbatim", "CSAT", "NPS", "FCR", "Agent"]


def test_commentaire_sur_une_reponse_choisie_est_un_verbatim(client, db):
    from sqlalchemy import select
    from app.models import Entree, Reponse
    _jeu(client, db)
    g = connecter(client, "gestionnaire")
    avant = len(client.get("/api/reporting/verbatims", headers=g).json())
    e = db.scalar(select(Entree).where(Entree.statut == "sondee"))
    r = db.scalar(select(Reponse).where(Reponse.entree_id == e.id, Reponse.valeur.is_not(None)))
    r.commentaires_choix = {r.valeur: "Le code n'est jamais arrivé", "autre-valeur-non-choisie": "ignoré"}
    db.commit()
    v = client.get("/api/reporting/verbatims", headers=g, params={"recherche": "jamais arrivé"}).json()
    assert len(v) == 1 and v[0]["texte"] == "Le code n'est jamais arrivé" and "· sur « " in v[0]["question"]
    assert len(client.get("/api/reporting/verbatims", headers=g).json()) == avant + 1  # le commentaire d'un choix non retenu est ignoré
