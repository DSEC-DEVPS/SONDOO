"""Règles critiques (ENF-12) : les exemples chiffrés du cahier des charges servent de jeux de test."""
import pytest

from app.engine import numeros, quotas
from app.engine.questionnaire import questions_manquantes, questions_visibles, valider_definition


# --- 5.1 Normalisation -------------------------------------------------------

@pytest.mark.parametrize("brut", ["0022376123456", "+223 76 12 34 56", "76123456", "76123456.0", 76123456.0, "76-12.34.56"])
def test_meme_client(brut):
    assert numeros.normaliser(brut) == ("76123456", None)


@pytest.mark.parametrize("brut", ["7612345", "761234567", "abc", "0022376123"])
def test_format_invalide(brut):
    assert numeros.normaliser(brut) == (None, numeros.MOTIF_FORMAT)


@pytest.mark.parametrize("brut", ["16123456", "36123456", "46123456", "56123456", "66123456",
                                  "86123456", "89123456", "95123456", "99123456", "90111010"])
def test_plage_exclue(brut):
    assert numeros.normaliser(brut) == (None, numeros.MOTIF_PLAGE)


def test_plages_autorisees():
    assert numeros.normaliser("90111011")[0] == "90111011"
    assert numeros.normaliser("94123456")[0] == "94123456"
    assert numeros.normaliser("20123456")[0] == "20123456"


def test_formater_paires():
    assert numeros.formater_paires("76123456") == "76 12 34 56"


# --- 5.5 Échantillon de la calculette du froid -------------------------------

CALCULETTE_FROID = {
    "BACK OFFICE_CM": 164.0, "BACK OFFICE_Résidentiel": 106.0, "BACK OFFICE_TCC": 53.5, "Plateau_7444": 52.6,
    "BACK OFFICE HV": 51.3, "BO 7414 TCC": 48.8, "BO 7414 CM": 48.4, "BO_SAV B2B": 47.7, "EXPERT_N3": 46.1,
}


def test_echantillons_froid():
    e = {k: quotas.echantillon(v) for k, v in CALCULETTE_FROID.items()}
    assert e == {"BACK OFFICE_CM": 164, "BACK OFFICE_Résidentiel": 106, "BACK OFFICE_TCC": 54, "Plateau_7444": 53,
                 "BACK OFFICE HV": 51, "BO 7414 TCC": 49, "BO 7414 CM": 48, "BO_SAV B2B": 48, "EXPERT_N3": 46}
    assert sum(e.values()) == 619


def test_quotas_froid_plafond_au_disponible():
    e = {k: quotas.echantillon(v) for k, v in CALCULETTE_FROID.items()}
    dispo = {k: 1000 for k in e} | {"EXPERT_N3": 20}
    lignes = {l.ligne: l for l in quotas.quotas_froid(e, dispo, tout_prendre={"SAV DEDIE B2B"})}
    assert lignes["BACK OFFICE_CM"].quota_calcule == 164
    assert lignes["EXPERT_N3"].quota_calcule == 20
    assert lignes["SAV DEDIE B2B"].tout_prendre and lignes["SAV DEDIE B2B"].quota_calcule == 0


# --- 5.8 À chaud --------------------------------------------------------------

ECH_CHAUD = {("7400", "HV"): 36, ("7400", "CM"): 35, ("7400", "TCC"): 37, ("37070", "CM"): 38, ("37070", "TCC"): 37,
             ("37171", "CM"): 96, ("37171", "TCC"): 27, ("7414", "CM"): 29, ("7414", "TCC"): 32}
# Brut du jour reproduisant les parts de la procédure (7400 = 73,39 %, CM = 50,17 %…)
EFF_CHAUD = {("7400", "CM"): 3682, ("7400", "TCC"): 3657, ("37070", "CM"): 799, ("37070", "TCC"): 794,
             ("37171", "CM"): 128, ("37171", "TCC"): 127, ("7414", "CM"): 407, ("7414", "TCC"): 405}


def test_quotas_chaud_exemple_procedure():
    lignes = {l.ligne: l.quota_calcule for l in quotas.quotas_chaud(ECH_CHAUD, EFF_CHAUD, 700)}
    assert lignes["7400 HV"] == 36
    assert lignes["7400 CM"] == 158
    assert lignes["7400 TCC"] == 159
    assert lignes["37070 CM"] == 65
    assert lignes["37070 TCC"] == 63
    assert lignes["37171 CM"] == 100
    assert lignes["37171 TCC"] == 31
    assert lignes["7414 CM"] == 43
    assert lignes["7414 TCC"] == 45
    assert sum(lignes.values()) == 700


def test_quotas_chaud_capacite_insuffisante():
    with pytest.raises(quotas.ErreurQuota):
        quotas.quotas_chaud(ECH_CHAUD, EFF_CHAUD, 300)


def test_quotas_chaud_redistribue_le_manque():
    dispo = dict(EFF_CHAUD) | {("7400", "HV"): 50, ("37171", "CM"): 98}
    lignes = {l.ligne: l.quota_calcule for l in quotas.quotas_chaud(ECH_CHAUD, EFF_CHAUD, 700, disponibles=dispo)}
    assert lignes["37171 CM"] == 98
    assert sum(lignes.values()) == 700


# --- 5.9 SVI -------------------------------------------------------------------

def test_quotas_svi_exemple_procedure():
    ech = {"7400": 34, "37070": 86, "37171": 80, "7414": 36}
    globale = {"7400": 6365, "37070": 1407, "37171": 222, "7414": 768}
    lignes = {l.ligne: l.quota_calcule for l in quotas.quotas_svi(ech, globale, effectif_abandon=1200,
                                                                    effectif_avec_sortie=37, capacite=500,
                                                                    plancher_abandon=50, plancher_avec_sortie=50)}
    assert lignes["ABANDON"] == 50
    assert lignes["AVEC SORTIE"] == 37  # plancher de 50, ramené aux 37 disponibles
    assert sum(lignes[s] for s in ech) == 413  # les 13 manquants passent aux services GLOBALE
    assert sum(lignes.values()) == 500
    assert lignes["37070"] in (113, 114)


@pytest.mark.parametrize("d1,d2,base", [("none", "none", "ABANDON"), ("PARLER_TELECONSEILLER", "1", "AVEC SORTIE"),
                                        ("", "", "GLOBALE"), ("none", "2", "GLOBALE")])
def test_classer_svi(d1, d2, base):
    assert quotas.classer_svi(d1, d2) == base


# --- 5.10 Ajustement ------------------------------------------------------------

def test_ajustement_refuse_depassement_et_sous_echantillon():
    lignes = [{"ligne": "A", "echantillon": 30, "disponible": 100, "quota_final": 20},
              {"ligne": "B", "echantillon": 10, "disponible": 50, "quota_final": 60}]
    erreurs = quotas.controler_ajustement(lignes, capacite=100)
    assert len(erreurs) == 3
    ok = [{"ligne": "A", "echantillon": 30, "disponible": 100, "quota_final": 60},
          {"ligne": "B", "echantillon": 10, "disponible": 50, "quota_final": 40}]
    assert quotas.controler_ajustement(ok, capacite=100) == []


def test_plus_forts_restes():
    assert quotas.plus_forts_restes({"a": 1.5, "b": 1.5, "c": 1.0}, 4) == {"a": 2, "b": 1, "c": 1}


# --- Questionnaire : logique conditionnelle --------------------------------------

DEF = {"sections": [{"titre": "S", "questions": [
    {"code": "Q1", "type": "echelle", "obligatoire": True,
     "options": [{"valeur": str(i), "libelle": str(i), "rang": i} for i in range(1, 6)]},
    {"code": "Q1b", "type": "texte", "obligatoire": True,
     "condition": {"question": "Q1", "op": "in", "valeurs": ["1", "2"]}},
    {"code": "Q2", "type": "oui_non", "obligatoire": True},
    {"code": "Q3", "type": "echelle", "obligatoire": False, "condition": {"question": "Q2", "op": "eq", "valeur": "Oui"},
     "options": [{"valeur": "F", "libelle": "Facile", "rang": 4}]},
]}]}


def test_condition_affiche_si_remplie():
    assert [q["code"] for q in questions_visibles(DEF, {"Q1": "5"})] == ["Q1", "Q2"]
    assert [q["code"] for q in questions_visibles(DEF, {"Q1": "1", "Q2": "Oui"})] == ["Q1", "Q1b", "Q2", "Q3"]


def test_questions_manquantes():
    assert questions_manquantes(DEF, {}) == ["Q1", "Q2"]
    assert questions_manquantes(DEF, {"Q1": "2", "Q2": "Non"}) == ["Q1b"]
    assert questions_manquantes(DEF, {"Q1": "4", "Q2": "Non"}) == []


def test_valider_definition_detecte_condition_invalide():
    mauvais = {"sections": [{"questions": [{"code": "A", "type": "texte",
                                            "condition": {"question": "Z", "op": "repondu"}}]}]}
    assert valider_definition(mauvais)
    assert valider_definition(DEF) == []
