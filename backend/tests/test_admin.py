"""L'administrateur peut tout faire : chaque action réservée à un autre rôle lui est ouverte."""
from datetime import date

from .conftest import connecter
from .test_parcours_froid import _csv, _ligne, _ouvrir_heures
from .test_supervision import REPONSES


def test_admin_peut_tout_faire(client, db):
    adm = connecter(client, "admin", "Admin123!")
    campagne = _ouvrir_heures(db)
    # Pilotage (gestionnaire) : chargement, calcul, ajustement, validation
    client.post("/api/sources/televerser", headers=adm, files={"fichier": (
        "clotures.csv", _csv([_ligne(f"C{i}", f"7600{i:04d}", "BACKOFFICE_CM") for i in range(10)]))})
    client.post("/api/sources/televerser", headers=adm, files={"fichier": ("creations.csv", _csv([_ligne("F1", "76999999", "Plateau_7444")]))})
    l = client.post("/api/lancements", headers=adm, json={"campagne_id": campagne.id})
    assert l.status_code == 200, l.text
    lid = l.json()["id"]
    assert client.post(f"/api/lancements/{lid}/valider", headers=adm).status_code == 200
    # Responsable : délai d'exclusion, publication d'un questionnaire
    fiche = client.get(f"/api/campagnes/{campagne.id}", headers=adm).json()
    fiche.pop("parametres_quota")
    assert client.put(f"/api/campagnes/{campagne.id}", headers=adm, json={**fiche, "delai_exclusion_jours": 40}).status_code == 200
    qst = client.get(f"/api/campagnes/{campagne.id}/questionnaires", headers=adm).json()[0]
    v = client.post(f"/api/campagnes/{campagne.id}/questionnaires/{qst['id']}/brouillon", headers=adm).json()
    assert client.post(f"/api/campagnes/{campagne.id}/questionnaires/versions/{v['id']}/publier", headers=adm).status_code == 200
    # Agent : poste d'appel complet
    e = client.post("/api/agent/suivant", headers=adm).json()
    assert e and e["numero"]
    client.post(f"/api/agent/entrees/{e['id']}/j-appelle", headers=adm)
    client.put(f"/api/agent/entrees/{e['id']}/reponses", headers=adm, json={"reponses": REPONSES})
    assert client.post(f"/api/agent/entrees/{e['id']}/issue", headers=adm, json={"issue": "sonde"}).json()["statut"] == "sondee"
    # Superviseur : correction d'une réponse, contre-appels, portefeuille
    r = client.put(f"/api/supervision/entrees/{e['id']}/reponses/Q1", headers=adm, json={"valeur": "Insatisfait", "motif": "Contrôle"})
    assert r.status_code == 200, r.text
    assert client.post("/api/supervision/contre-appels", headers=adm, json={"lancement_id": lid, "nombre": 1}).json()["tires"] == 1
    agents = client.get("/api/supervision/equipe", headers=adm).json()["agents"]
    assert client.post("/api/supervision/portefeuille", headers=adm,
                       json={"agent_id": agents[0]["id"], "lancement_id": lid, "nombre": 2}).json()["attribuees"] == 2
    # L'admin voit les numéros, les clients insatisfaits, le reporting complet ; il produit le rapport mensuel
    assert "•" not in client.get(f"/api/lancements/{lid}/entrees", headers=adm).json()[0]["numero"]
    assert client.get("/api/reporting/clients", headers=adm).status_code == 200
    assert client.post("/api/reporting/rapports", headers=adm, json={"mois": f"{date.today():%Y-%m}"}).status_code == 200
    # Responsable : annulation d'un lancement
    assert client.post(f"/api/lancements/{lid}/annuler", headers=adm, json={"motif": "test"}).status_code == 200
    # Les autres rôles restent limités
    g = connecter(client, "gestionnaire")
    assert client.post(f"/api/campagnes/{campagne.id}/questionnaires/versions/{v['id']}/publier", headers=g).status_code == 403
    assert client.get("/api/admin/utilisateurs", headers=g).status_code == 403
