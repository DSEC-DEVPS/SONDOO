"""Corrections issues de la relecture indépendante du code."""
import io
from datetime import datetime, timedelta

from openpyxl import load_workbook
from sqlalchemy import select

from app.engine.questionnaire import valider_definition, violations
from app.models import Entree, Reponse, Site, Utilisateur
from app.services import file_appel
from app.services.fichiers import classeur, fichier_csv

from .conftest import connecter
from .test_coherence import _def, _en_appel, _froid_avec_regles, _q, _regle
from .test_supervision import REPONSES, _agent, _appel, _lancement_valide


def test_un_non_admin_ne_cree_pas_d_administrateur(client, db):
    adm = connecter(client, "admin", "Admin123!")
    assert client.put("/api/droits/profils/responsable/permissions/admin.utilisateurs", headers=adm,
                      json={"accorde": True}).status_code == 200
    # La matrice elle-même ne se délègue pas
    assert client.put("/api/droits/profils/responsable/permissions/admin.droits", headers=adm,
                      json={"accorde": True}).status_code == 400
    r = connecter(client, "responsable")
    corps = {"login": "pirate", "nom": "x", "role": "admin", "mot_de_passe": "Sondoo2026!"}
    assert client.post("/api/admin/utilisateurs", headers=r, json=corps).status_code == 403
    moi = db.scalar(select(Utilisateur).where(Utilisateur.login == "responsable"))
    corps = {"login": "responsable", "nom": moi.nom, "role": "admin"}
    assert client.put(f"/api/admin/utilisateurs/{moi.id}", headers=r, json=corps).status_code == 403
    admin = db.scalar(select(Utilisateur).where(Utilisateur.role == "admin"))
    assert client.put(f"/api/admin/utilisateurs/{admin.id}", headers=r,
                      json={"login": admin.login, "nom": "x", "role": "admin", "actif": False}).status_code == 403
    # Il crée toujours des comptes ordinaires
    corps = {"login": "agent9", "nom": "Agent 9", "role": "agent", "mot_de_passe": "Sondoo2026!"}
    assert client.post("/api/admin/utilisateurs", headers=r, json=corps).status_code == 200


def test_cellules_jamais_formules():
    contenu, _ = classeur({"x": (["a"], [['=HYPERLINK("http://x","y")'], ["+1"], ["texte"], [-3]])})
    ws = load_workbook(io.BytesIO(contenu)).active
    cellules = [c for (c,) in ws.iter_rows(min_row=2)]
    assert cellules[0].data_type == "s" and cellules[0].value.startswith("=HYPERLINK")
    assert cellules[1].data_type == "s" and cellules[3].value == -3
    assert fichier_csv(["a"], [["=1+1"]]).decode("utf-8-sig").splitlines()[1] == "'=1+1"


def test_export_numeros_dans_les_textes_suivent_le_droit(client, db):
    lid = _lancement_valide(client, db)
    a1 = _agent(db, "agent1")
    e = _en_appel(db, a1, datetime.now() - timedelta(hours=1))
    file_appel.sauvegarder(db, e, a1, {"Q7": {"valeur": "Rappeler au 07 12 34 56 78 svp"}}, None, None)
    file_appel.enregistrer_issue(db, e, a1, "sonde", now=datetime.now())
    lect = connecter(client, "lecteur")
    r = client.get("/api/reporting/export", headers=lect, params={"vue": "sondages_complets", "lancement_id": lid})
    lignes = list(load_workbook(io.BytesIO(r.content)).worksheets[0].iter_rows(values_only=True))
    assert "07 12 34 56 78" in " ".join(str(v) for v in lignes[1] if v)  # en clair par défaut
    adm = connecter(client, "admin", "Admin123!")
    client.put("/api/droits/profils/lecteur/permissions/reporting.voir_numeros", headers=adm, json={"accorde": False})
    lect = connecter(client, "lecteur")
    r = client.get("/api/reporting/export", headers=lect, params={"vue": "sondages_complets", "lancement_id": lid})
    assert r.status_code == 200, r.text
    lignes = list(load_workbook(io.BytesIO(r.content)).worksheets[0].iter_rows(values_only=True))
    texte = " ".join(str(v) for v in lignes[1] if v)
    assert "07 12 34 56 78" not in texte and "56 78" not in texte and "•• •• •• ••" in texte


def test_regle_non_contournee_par_une_reponse_vide():
    d = _def(_regle("R1", "bloquante", {"question": "Q1", "op": "eq", "valeur": "Oui"}, {"question": "Q2", "op": "repondu"}))
    reps = {"Q1": {"valeur": "Oui"}}
    assert violations(d, reps) == []  # pendant la saisie, on attend la réponse à Q2
    assert [v["code"] for v in violations(d, reps, final=True)] == ["R1"]  # à « Sondé », Q2 vide ne passe pas
    assert violations(d, {**reps, "Q2": {"valeur": "Non"}}, final=True) == []


def test_valeur_de_regle_absente_des_reponses():
    d = _def(_regle("R1", "bloquante", {"question": "Q1", "op": "eq", "valeur": "Peut-être"}, {"question": "Q2", "op": "repondu"}))
    assert any("n'est plus une réponse possible" in e for e in valider_definition(d))
    d = _def(_regle("R" * 41, "bloquante", {"question": "Q1", "op": "eq", "valeur": "Oui"}, {"question": "Q2", "op": "repondu"}))
    assert any("40 caractères" in e for e in valider_definition(d))


def test_server_refuse_sonde_si_reponse_alors_vide(client, db):
    _lancement_valide(client, db)
    _froid_avec_regles(db, _regle("R9", "bloquante", {"question": "Q1", "op": "eq", "valeur": "Satisfait"},
                                  {"question": "Q7", "op": "repondu"}))
    a1 = _agent(db, "agent1")
    e = _en_appel(db, a1, datetime.now())
    try:
        file_appel.enregistrer_issue(db, e, a1, "sonde", now=datetime.now() + timedelta(minutes=5))
        assert False, "l'issue aurait dû être refusée"
    except file_appel.ErreurFile as err:
        assert "message R9" in str(err)


def test_correction_partielle_et_complete(client, db):
    _lancement_valide(client, db)
    a1 = _agent(db, "agent1")
    e = _appel(db, a1, "sonde", 200, datetime.now(), {**REPONSES, "Q2": {"valeur": "Oui", "commentaire": "Note agent",
                                                                          "commentaires_choix": {"Oui": "via SMS"}}})
    sup = connecter(client, "superviseur")
    url = f"/api/supervision/entrees/{e.id}/reponses/Q2"
    assert client.put(url, headers=sup, json={"valeur": "Non", "motif": "Réécoute"}).status_code == 200
    db.expire_all()
    r = db.scalar(select(Reponse).where(Reponse.entree_id == e.id, Reponse.question == "Q2"))
    assert r.commentaire == "Note agent"  # non envoyé : gardé
    assert r.commentaires_choix is None  # le commentaire de « Oui » ne suit pas « Non »
    assert r.ancienne_valeur["commentaires_choix"] == {"Oui": "via SMS"}


def test_relire_et_clients_restent_dans_le_perimetre(client, db):
    lid = _lancement_valide(client, db)
    a1 = _agent(db, "agent1")
    e = _appel(db, a1, "sonde", 200, datetime.now(), REPONSES)
    # Un superviseur d'une autre équipe ne met pas l'entrée en relecture
    adm = connecter(client, "admin", "Admin123!")
    r = client.post("/api/admin/equipes", headers=adm, json={"nom": "Autre équipe", "site_id": db.scalar(select(Site.id).limit(1))})
    assert r.status_code == 200, r.text
    eq = r.json()["id"]
    client.post("/api/admin/utilisateurs", headers=adm, json={"login": "sup2", "nom": "Sup 2", "role": "superviseur",
                                                              "equipe_id": eq, "mot_de_passe": "Sondoo2026!"})
    db.query(Utilisateur).filter(Utilisateur.login == "sup2").update({"doit_changer_mdp": False})
    db.commit()
    assert client.post(f"/api/supervision/entrees/{e.id}/relire", headers=connecter(client, "sup2")).status_code == 403
    assert client.post(f"/api/supervision/entrees/{e.id}/relire", headers=connecter(client, "superviseur")).status_code == 200
    assert lid and db.get(Entree, e.id)
