"""Chantier 6 : vocabulaire unique, suite des anomalies, signalements séparés des alertes automatiques."""
from datetime import datetime

from sqlalchemy import select

from app.models import Controle, Signalement, Tentative

from .conftest import connecter
from .test_supervision import REPONSES, _agent, _appel, _lancement_valide


def _relecture(db, e):
    return db.scalar(select(Controle).where(Controle.entree_id == e.id, Controle.type == "relecture"))


def test_cycle_d_une_anomalie(client, db):
    _lancement_valide(client, db)
    a1 = _agent(db, "agent1")
    sup = connecter(client, "superviseur")
    e1 = _appel(db, a1, "sonde", 30, datetime.now(), REPONSES)  # trop court : en relecture
    e2 = _appel(db, a1, "sonde", 25, datetime.now(), REPONSES)
    c1, c2 = _relecture(db, e1), _relecture(db, e2)
    url1, url2 = f"/api/supervision/controles/{c1.id}", f"/api/supervision/controles/{c2.id}"
    # Une anomalie ne se clôt pas avant d'avoir été relevée ; elle demande une description
    assert client.post(url1, headers=sup, json={"statut": "anomalie_close", "commentaire": "x"}).status_code == 409
    assert client.post(url1, headers=sup, json={"statut": "a_verifier"}).status_code == 400
    r = client.post(url1, headers=sup, json={"statut": "a_verifier", "commentaire": "Q1 douteuse, à réécouter"})
    assert r.json()["statut_libelle"] == "Anomalie à traiter"
    client.post(url2, headers=sup, json={"statut": "a_verifier", "commentaire": "Durée suspecte"})
    # Suite 1 : correction d'une réponse → Corrigé, l'anomalie et la correction restent lisibles
    assert client.put(f"/api/supervision/entrees/{e1.id}/reponses/Q1", headers=sup,
                      json={"valeur": "Insatisfait", "motif": "Réécoute faite"}).status_code == 200
    db.expire_all()
    c1 = db.get(Controle, c1.id)
    assert c1.statut == "corrige" and c1.commentaire == "Q1 douteuse, à réécouter" and c1.suivi == "Q1 corrigée : Réécoute faite"
    # Suite 2 : clôture sans correction, commentaire obligatoire
    assert client.post(url2, headers=sup, json={"statut": "anomalie_close"}).status_code == 400
    assert client.post(url2, headers=sup, json={"statut": "anomalie_close", "commentaire": "Client bref, réponses confirmées"}).status_code == 200
    db.expire_all()
    c2 = db.get(Controle, c2.id)
    assert c2.statut == "anomalie_close" and c2.commentaire == "Durée suspecte" and c2.suivi.startswith("Client bref")
    # Plus rien ne se note sur un contrôle clos
    assert client.post(url2, headers=sup, json={"statut": "conforme"}).status_code == 409
    # Liste unifiée : « à traiter » ne montre plus rien ; « tous » montre les deux avec leurs libellés
    assert client.get("/api/supervision/controles", headers=sup).json() == []
    tous = client.get("/api/supervision/controles", headers=sup, params={"statut": "tous"}).json()
    assert {x["statut_libelle"] for x in tous} == {"Corrigé", "Anomalie close"}
    assert all(x["raison_libelle"] == "Questionnaire anormalement court" for x in tous)
    cpt = client.get("/api/supervision/controles/compteurs", headers=sup).json()
    assert cpt["compteurs"]["relecture"]["corrige"] == 1 and cpt["compteurs"]["relecture"]["anomalie_close"] == 1
    assert cpt["libelles"]["relecture"]["a_controler"] == "Non relu"
    assert cpt["libelles"]["contre_appel"]["injoignable"] == "Client injoignable"


def test_contre_appel_injoignable_puis_confirme(client, db):
    lid = _lancement_valide(client, db, n=10)
    a1 = _agent(db, "agent1")
    for _ in range(2):
        _appel(db, a1, "sonde", 200, datetime.now(), REPONSES)
    sup = connecter(client, "superviseur")
    client.post("/api/supervision/contre-appels", headers=sup, json={"lancement_id": lid, "nombre": 2})
    ca = client.get("/api/supervision/controles", headers=sup, params={"type": "contre_appel"}).json()
    assert {x["statut_libelle"] for x in ca} == {"À rappeler"}
    url = f"/api/supervision/controles/{ca[0]['id']}"
    assert client.post(url, headers=sup, json={"statut": "non_confirme"}).status_code == 400  # ce que le client a dit
    assert client.post(url, headers=sup, json={"statut": "injoignable"}).status_code == 200
    assert client.post(url, headers=sup, json={"statut": "confirme"}).status_code == 200  # rappelé plus tard
    assert client.post(url, headers=sup, json={"statut": "injoignable"}).status_code == 409
    # Filtres : par type et par agent
    assert len(client.get("/api/supervision/controles", headers=sup, params={"type": "contre_appel", "statut": "tous",
                                                                             "agent_id": a1.id}).json()) == 2
    assert client.get("/api/supervision/controles", headers=sup, params={"statut": "tous", "agent_id": -5}).json() == []


def test_signalement_traite_avec_un_vrai_formulaire_et_alertes_separees(client, db):
    _lancement_valide(client, db)
    a1h = connecter(client, "agent1")
    sup = connecter(client, "superviseur")
    e = client.post("/api/agent/suivant", headers=a1h).json()
    client.post(f"/api/agent/entrees/{e['id']}/signaler", headers=a1h, json={"motif": "donnees_erronees", "commentaire": "Mauvais numéro de ticket"})
    s = client.get("/api/supervision/signalements", headers=sup).json()[0]
    assert s["motif_libelle"] == "Données du ticket erronées"
    url = f"/api/supervision/signalements/{s['id']}/traiter"
    assert client.post(url, headers=sup, json={"action": "inconnue", "reponse": "fait"}).status_code == 400
    assert client.post(url, headers=sup, json={"action": "donnees_corrigees", "reponse": " "}).status_code == 400
    assert client.post(url, headers=sup, json={"action": "donnees_corrigees", "reponse": "Ticket corrigé dans le CRM"}).status_code == 200
    assert client.post(url, headers=sup, json={"action": "sans_suite", "reponse": "encore"}).status_code == 409
    fiche = client.get(f"/api/lancements/entrees/{e['id']}", headers=sup).json()
    assert fiche["signalements"][0]["action_libelle"] == "Données du ticket corrigées"
    assert fiche["signalements"][0]["traite_par"]
    # Alertes automatiques : une issue trop rapide, sans signalement de l'agent, marquée comme vue
    a1 = _agent(db, "agent1")
    client.post(f"/api/agent/entrees/{e['id']}/liberer", headers=a1h)
    _appel(db, a1, "sonde", 10, datetime.now(), REPONSES)
    auto = client.get("/api/supervision/tentatives-signalees", headers=sup).json()
    assert len(auto) == 1 and "trop rapide" in auto[0]["motif"] and auto[0]["issue_libelle"] == "Sondé"
    assert client.get("/api/supervision/equipe", headers=sup).json()["tentatives_a_voir"] == 1
    assert len(client.get("/api/supervision/signalements", headers=sup, params={"statut": "tous"}).json()) == 1
    assert client.post("/api/supervision/tentatives-signalees/vues", headers=sup, json={"ids": [auto[0]["id"]]}).json()["vues"] == 1
    assert client.get("/api/supervision/tentatives-signalees", headers=sup).json() == []
    vues = client.get("/api/supervision/tentatives-signalees", headers=sup, params={"vues": "oui"}).json()
    assert vues[0]["vue_par"] and db.get(Tentative, auto[0]["id"]).vue_le
    assert db.scalar(select(Signalement).limit(1)).statut == "traite"
