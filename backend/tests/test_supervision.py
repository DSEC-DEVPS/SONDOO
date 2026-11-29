"""Lot 4 : alertes (10.3), contrôles (8.1, 10.4), signalements (D-10), portefeuilles (7.1)."""
from datetime import datetime, timedelta

from sqlalchemy import select

from app.models import Alerte, Controle, Entree, Reponse, Tentative, Utilisateur
from app.services import file_appel, surveillance

from .conftest import connecter
from .test_parcours_froid import _csv, _ligne, _ouvrir_heures

REPONSES = {"Q1": {"valeur": "Satisfait"}, "Q2": {"valeur": "Oui"}, "Q3": {"valeur": "Non"}, "Q4": {"valeur": "Bonne"},
            "Q5": {"valeur": "Court"}, "Q6": {"valeur": "Facile"}}


def _lancement_valide(client, db, n=40):
    g = connecter(client, "gestionnaire")
    campagne = _ouvrir_heures(db)
    client.post("/api/sources/televerser", headers=g, files={"fichier": (
        "clotures.csv", _csv([_ligne(f"C{i}", f"7600{i:04d}", "BACKOFFICE_CM") for i in range(n)]))})
    client.post("/api/sources/televerser", headers=g, files={"fichier": (
        "creations.csv", _csv([_ligne("F1", "76999999", "Plateau_7444")]))})
    l = client.post("/api/lancements", headers=g, json={"campagne_id": campagne.id}).json()
    assert client.post(f"/api/lancements/{l['id']}/valider", headers=g).status_code == 200
    return l["id"]


def _agent(db, login):
    return db.scalar(select(Utilisateur).where(Utilisateur.login == login))


def _appel(db, agent, issue, duree_s, now, reponses=None):
    e = file_appel.servir_suivant(db, agent, now=now)
    file_appel.j_appelle(db, e, agent)
    t = file_appel.tentative_ouverte(db, e)
    t.debut = now
    db.commit()
    if reponses:
        file_appel.sauvegarder(db, e, agent, reponses, None, None)
    file_appel.enregistrer_issue(db, e, agent, issue, now=now + timedelta(seconds=duree_s))
    return e


def test_questionnaire_court_mis_en_relecture_et_correction(client, db):
    _lancement_valide(client, db)
    a1 = _agent(db, "agent1")
    now = datetime.now()
    e = _appel(db, a1, "sonde", 30, now, REPONSES)  # « Sondé » en 30 s : trop rapide
    c = db.scalar(select(Controle).where(Controle.entree_id == e.id))
    assert c.raison == "questionnaire_court" and c.statut == "a_controler"
    sup = connecter(client, "superviseur")
    liste = client.get("/api/supervision/controles", headers=sup).json()
    assert [x["entree_id"] for x in liste] == [e.id]
    # « À vérifier » demande une explication
    assert client.post(f"/api/supervision/controles/{c.id}", headers=sup, json={"statut": "a_verifier"}).status_code == 400
    # Correction : motif obligatoire, l'ancienne valeur reste visible
    url = f"/api/supervision/entrees/{e.id}/reponses/Q1"
    assert client.put(url, headers=sup, json={"valeur": "Insatisfait", "motif": " "}).status_code == 400
    assert client.put(url, headers=sup, json={"valeur": "Insatisfait", "motif": "Le client a corrigé en fin d'appel"}).status_code == 200
    client.put(url, headers=sup, json={"valeur": "Très insatisfait", "motif": "Réécoute"})
    db.expire_all()
    r = db.scalar(select(Reponse).where(Reponse.entree_id == e.id, Reponse.question == "Q1"))
    assert r.valeur == "Très insatisfait" and r.ancienne_valeur["valeur"] == "Satisfait"
    assert db.get(Controle, c.id).statut == "corrige"
    fiche = client.get(f"/api/lancements/entrees/{e.id}", headers=sup).json()
    q1 = next(x for x in fiche["reponses"] if x["question"] == "Q1")
    assert q1["ancienne_valeur"]["valeur"] == "Satisfait" and fiche["questionnaire"]


def test_echantillon_de_relecture(db):
    class Faux:
        id, agent_id, signalee = 1, 1, False

    rng = __import__("random").Random(1)
    tires = sum(1 for _ in range(2000) if surveillance.apres_sondage(db, Faux(), Faux(), rng))
    db.rollback()
    assert 60 < tires < 140  # environ 5 % (paramètre)


def test_alertes(client, db):
    lid = _lancement_valide(client, db, n=100)
    a1, a2 = _agent(db, "agent1"), _agent(db, "agent2")
    now = datetime.now().replace(hour=14)
    # Profil atypique : agent1 ne joint personne, agent2 joint presque tout le monde
    for i in range(20):
        e = _appel(db, a1, "pas_de_reponse", 40, now)
        e.prochaine_tentative_a = None  # pour ne pas épuiser la file
        db.commit()
    for i in range(20):
        _appel(db, a2, "sonde" if i % 5 else "pas_de_reponse", 300, now, REPONSES)
    # Une issue « Pas de réponse » saisie en 5 s
    _appel(db, a2, "pas_de_reponse", 5, now)
    # Un rappel échu depuis plus de 30 minutes
    e = db.scalar(select(Entree).where(Entree.lancement_id == lid, Entree.statut == "disponible").limit(1))
    e.statut, e.rappel_a, e.rappel_agent_id = "a_rappeler", now - timedelta(minutes=45), a1.id
    db.commit()
    r = surveillance.calculer_alertes(db, now=now)
    types = {a.type: a for a in db.scalars(select(Alerte).where(Alerte.active.is_(True)))}
    assert {"issues_suspectes", "rappel_en_souffrance"} <= set(types), types
    messages = [a.message for a in db.scalars(select(Alerte).where(Alerte.type == "issues_suspectes"))]
    assert any("Ibrahim Coulibaly" in m and "non-joints" in m for m in messages)
    assert any("Mariam Sangaré" in m and "trop vite" in m for m in messages)
    # Bandeau : le superviseur voit ses alertes, pas le lecteur
    sup = connecter(client, "superviseur")
    assert any(a["type"] == "rappel_en_souffrance" for a in client.get("/api/supervision/alertes", headers=sup).json())
    assert client.get("/api/supervision/alertes", headers=connecter(client, "lecteur")).status_code == 403
    # La cause disparaît : l'alerte est résolue au calcul suivant
    e.statut = "disponible"
    db.commit()
    surveillance.calculer_alertes(db, now=now)
    db.expire_all()
    assert not db.scalar(select(Alerte).where(Alerte.type == "rappel_en_souffrance", Alerte.active.is_(True)))
    assert r["actives"] >= 2


def test_signalement_et_portefeuille(client, db):
    lid = _lancement_valide(client, db)
    a1 = connecter(client, "agent1")
    sup = connecter(client, "superviseur")
    e = client.post("/api/agent/suivant", headers=a1).json()
    assert client.post(f"/api/agent/entrees/{e['id']}/signaler", headers=a1, json={"motif": "autre"}).status_code == 400
    client.post(f"/api/agent/entrees/{e['id']}/signaler", headers=a1,
                json={"motif": "client_mecontent", "commentaire": "Très énervé, demande un rappel du service"})
    s = client.get("/api/supervision/signalements", headers=sup).json()
    assert s[0]["motif"] == "client_mecontent"
    client.post(f"/api/supervision/signalements/{s[0]['id']}/traiter", headers=sup, json={"action": "transmis", "reponse": "Transmis au BO"})
    assert client.get("/api/supervision/signalements", headers=sup).json() == []
    client.post(f"/api/agent/entrees/{e['id']}/liberer", headers=a1)
    # Portefeuille : 5 entrées pour agent2, traitées dans l'ordre de son choix, invisibles pour agent1
    agent2 = _agent(db, "agent2")
    r = client.post("/api/supervision/portefeuille", headers=sup, json={"agent_id": agent2.id, "lancement_id": lid, "nombre": 5})
    assert r.json()["attribuees"] == 5
    a2 = connecter(client, "agent2")
    mes = client.get("/api/agent/portefeuille", headers=a2).json()
    assert len(mes) == 5 and all(x["appelable"] for x in mes)
    choisie = mes[3]["id"]
    assert client.post(f"/api/agent/entrees/{choisie}/prendre", headers=a1).status_code in (403, 409)
    assert client.post(f"/api/agent/entrees/{choisie}/prendre", headers=a2).json()["id"] == choisie
    servies = set()
    for _ in range(40):
        x = client.post("/api/agent/suivant", headers=a1).json()
        if not x:
            break
        servies.add(x["id"])
        client.post(f"/api/agent/entrees/{x['id']}/j-appelle", headers=a1)
        client.post(f"/api/agent/entrees/{x['id']}/issue", headers=a1, json={"issue": "hors_cible"})
    assert not servies & {m["id"] for m in mes}
    assert client.get("/api/supervision/portefeuilles", headers=sup).json()[0]["entrees"] == 5
    # Contre-appels : tirés parmi les entrées terminées « Sondé » ou « Injoignable »
    assert client.post("/api/supervision/contre-appels", headers=sup, json={"lancement_id": lid, "nombre": 3}).json()["tires"] == 0
    rendues = client.post("/api/supervision/portefeuille/retirer", headers=sup, json={"agent_id": agent2.id}).json()
    assert rendues["rendues"] == 5


def test_contre_appel(client, db):
    lid = _lancement_valide(client, db, n=10)
    a1 = _agent(db, "agent1")
    for _ in range(3):
        _appel(db, a1, "sonde", 200, datetime.now(), REPONSES)
    sup = connecter(client, "superviseur")
    assert client.post("/api/supervision/contre-appels", headers=sup, json={"lancement_id": lid, "nombre": 2}).json()["tires"] == 2
    liste = client.get("/api/supervision/controles", headers=sup, params={"type": "contre_appel"}).json()
    assert len(liste) == 2 and liste[0]["numero"]  # le superviseur rappelle : il voit le numéro
    r = client.post(f"/api/supervision/controles/{liste[0]['id']}", headers=sup, json={"statut": "confirme"})
    assert r.status_code == 200
    # Un second tirage ne reprend pas les mêmes entrées
    assert client.post("/api/supervision/contre-appels", headers=sup, json={"lancement_id": lid, "nombre": 5}).json()["tires"] == 1
    temps = client.get("/api/supervision/equipe", headers=sup).json()["agents"]
    assert any(a["temps"] for a in temps)
    assert db.scalar(select(Tentative).limit(1))
