"""Chantier 4 : export « Sondages complets »."""
import io
from datetime import datetime, timedelta

from openpyxl import load_workbook
from sqlalchemy import select

from app.models import Controle, Entree
from app.services import file_appel

from .conftest import connecter
from .test_coherence import R_AVERT, _en_appel, _froid_avec_regles
from .test_supervision import _agent, _lancement_valide

URL = "/api/reporting/export?vue=sondages_complets"


def _classeur(r):
    assert r.status_code == 200, r.text
    return load_workbook(io.BytesIO(r.content))


def _feuille(wb):
    ws = wb.worksheets[1]  # la première feuille décrit l'export
    lignes = list(ws.iter_rows(values_only=True))
    return lignes[0], [dict(zip(lignes[0], l)) for l in lignes[1:]]


def _deux_sondes(client, db):
    lid = _lancement_valide(client, db)
    _froid_avec_regles(db, R_AVERT)
    a1 = _agent(db, "agent1")
    now = datetime.now() - timedelta(hours=1)
    # 1) une entrée sans réponse (pas exportée), puis un sondé avec incohérence justifiée et commentaire de réponse
    e1 = file_appel.servir_suivant(db, a1, now=now)
    file_appel.j_appelle(db, e1, a1)
    file_appel.enregistrer_issue(db, e1, a1, "pas_de_reponse", now=now)
    e2 = _en_appel(db, a1, now)  # Q1 Satisfait, Q3 Non
    file_appel.sauvegarder(db, e2, a1, {"Q2": {"valeur": "Oui", "commentaire": "Client pressé",
                                               "commentaires_choix": {"Oui": "Résolu par SMS"}}}, None, None)
    file_appel.enregistrer_issue(db, e2, a1, "sonde", now=now + timedelta(minutes=4),
                                 justifications={"R2": "Satisfait de l'accueil seulement"})
    # 2) un refus : pas exporté
    e3 = _en_appel(db, a1, now)
    file_appel.enregistrer_issue(db, e3, a1, "refus", now=now + timedelta(minutes=1))
    # 3) sondé sans incohérence, puis corrigé par le superviseur
    e4 = _en_appel(db, a1, now)
    file_appel.sauvegarder(db, e4, a1, {"Q1": {"valeur": "Très satisfait"}, "Q3": {"valeur": "Oui"}}, None, None)
    file_appel.enregistrer_issue(db, e4, a1, "sonde", now=now + timedelta(minutes=5))
    sup = connecter(client, "superviseur")
    assert client.put(f"/api/supervision/entrees/{e4.id}/reponses/Q1", headers=sup,
                      json={"valeur": "Insatisfait", "motif": "Réécoute de l'appel"}).status_code == 200
    return lid, e2, e4


def test_export_complet(client, db):
    lid, e2, e4 = _deux_sondes(client, db)
    g = connecter(client, "gestionnaire")
    wb = _classeur(client.get(f"{URL}&lancement_id={lid}", headers=g))
    assert [w.title for w in wb.worksheets] == ["Export", "À froid · Backoffice"]
    entetes, lignes = _feuille(wb)
    assert [l["Entrée"] for l in lignes] == [e2.id, e4.id]  # sondés seulement
    for h in ("Campagne", "Ligne de quota", "Numéro", "Agent sondeur", "Historique des appels",
              "Q2 · commentaire de la réponse", "Q2 · commentaire", "Q1 · saisie de l'agent avant correction",
              "Q1 · motif de la correction", "Justifications de cohérence", "Relecture", "Contre-appel"):
        assert h in entetes, h
    assert any(h.startswith("Q1 · ") and "satisfait" in h.lower() for h in entetes)  # libellé de la question
    titre_q1 = next(h for h in entetes if h.startswith("Q1 · ") and "avant" not in h and "motif" not in h)
    l2, l4 = lignes
    assert l2[titre_q1] == "Satisfait" and l2["Q2 · commentaire"] == "Client pressé"
    assert l2["Q2 · commentaire de la réponse"] == "Oui : Résolu par SMS"
    assert l2["Justifications de cohérence"] == "R2 (Q1, Q3) : Satisfait de l'accueil seulement"
    assert l2["Relecture"] == "Non relu" and l2["Raison de la relecture"] == "Incohérence justifiée par l'agent"
    assert l2["Appels passés"] == 1 and "Sondé (Agent" in l2["Historique des appels"] or "Sondé (" in l2["Historique des appels"]
    assert l2["Numéro"].replace(" ", "") == db.get(Entree, e2.id).numero  # en clair pour le gestionnaire
    assert l4[titre_q1] == "Insatisfait" and l4["Q1 · saisie de l'agent avant correction"] == "Très satisfait"
    assert l4["Q1 · motif de la correction"] == "Réécoute de l'appel" and l4["Relecture"] == "Corrigé"
    assert l4["Relu par"]


def test_numeros_masques_perimetre_et_droits(client, db):
    lid, e2, _ = _deux_sondes(client, db)
    lecteur = connecter(client, "lecteur")
    _, lignes = _feuille(_classeur(client.get(f"{URL}&lancement_id={lid}", headers=lecteur)))
    assert lignes[0]["Numéro"].replace(" ", "") == db.get(Entree, e2.id).numero  # en clair par défaut, comme à l'écran
    adm = connecter(client, "admin", "Admin123!")
    client.put("/api/droits/profils/lecteur/permissions/reporting.voir_numeros", headers=adm, json={"accorde": False})
    _, lignes = _feuille(_classeur(client.get(f"{URL}&lancement_id={lid}", headers=connecter(client, "lecteur"))))
    assert "••" in lignes[0]["Numéro"]  # masqué si l'administrateur retire le droit
    # Un agent n'exporte pas les sondages complets ; le CSV n'est pas proposé
    assert client.get(URL, headers=connecter(client, "agent1")).status_code == 403
    assert client.get(URL + "&format=csv", headers=connecter(client, "gestionnaire")).status_code == 400
    # Filtre de dates : rien avant le lancement
    hier = (datetime.now() - timedelta(days=3)).date()
    _, lignes = _feuille(_classeur(client.get(f"{URL}&fin={hier}", headers=connecter(client, "gestionnaire"))))
    assert lignes == []
    # Le droit se retire dans la matrice : export refusé
    adm = connecter(client, "admin", "Admin123!")
    assert client.put("/api/droits/profils/lecteur/permissions/reporting.sondages_complets", headers=adm,
                      json={"accorde": False}).status_code == 200
    assert client.get(URL, headers=connecter(client, "lecteur")).status_code == 403
    # L'export est journalisé
    from app.models import JournalAudit
    assert db.scalar(select(JournalAudit).where(JournalAudit.action == "export.sondages_complets"))
    assert db.scalar(select(Controle).where(Controle.entree_id == e2.id))


def test_etat_des_controles_et_option_termines(client, db):
    lid, e2, e4 = _deux_sondes(client, db)
    g = connecter(client, "gestionnaire")
    wb = _classeur(client.get(f"{URL}&lancement_id={lid}", headers=g))
    info = dict(wb.worksheets[0].iter_rows(min_row=2, values_only=True))
    assert info["Sondages du périmètre"] == 2 and info["Dont contrôles encore en cours"] == 1 and "Attention" in info
    assert info["Exporté le"] and info["Exporté par"]
    _, lignes = _feuille(wb)
    etats = {l["Entrée"]: l["État des contrôles"] for l in lignes}
    assert etats == {e2.id: "Contrôle en cours", e4.id: "Terminé : corrigé"}
    # Seulement les contrôles terminés : la photo définitive
    wb = _classeur(client.get(f"{URL}&lancement_id={lid}&controles_termines=true", headers=g))
    info = dict(wb.worksheets[0].iter_rows(min_row=2, values_only=True))
    assert info["Sondages exportés"] == 1 and "Attention" not in info
    _, lignes = _feuille(wb)
    assert [l["Entrée"] for l in lignes] == [e4.id]
    # Contre-appel : essais et lien avec l'anomalie apparaissent
    sup = connecter(client, "superviseur")
    rel = db.scalar(select(Controle).where(Controle.entree_id == e2.id, Controle.type == "relecture"))
    client.post(f"/api/supervision/controles/{rel.id}", headers=sup, json={"statut": "a_verifier", "commentaire": "Doute"})
    client.post(f"/api/supervision/controles/{rel.id}/contre-appel", headers=sup)
    ca = db.scalar(select(Controle).where(Controle.entree_id == e2.id, Controle.type == "contre_appel"))
    client.post(f"/api/supervision/controles/{ca.id}", headers=sup, json={"statut": "rappeler"})
    client.post(f"/api/supervision/controles/{ca.id}", headers=sup, json={"statut": "rappeler"})
    _, lignes = _feuille(_classeur(client.get(f"{URL}&lancement_id={lid}", headers=g)))
    l2 = next(l for l in lignes if l["Entrée"] == e2.id)
    assert l2["Contre-appel"] == "Client injoignable" and l2["Contre-appel : essais"] == "2/2"
    assert l2["Contre-appel demandé pour une anomalie"] == "Oui" and l2["État des contrôles"] == "Contrôle en cours"
