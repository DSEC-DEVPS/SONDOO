"""Sites : campagnes gérées par un site, lancements traités par un autre, vision globale, file d'appel par équipe."""
from datetime import date, timedelta

from sqlalchemy import select

from app.exemple_max_it import installer
from app.models import Campagne, Entree, Lancement, Site, Utilisateur

from .conftest import connecter
from .test_sources_declarees import _csv, _ligne

HIER = date.today() - timedelta(days=1)


def _organisation(client, db):
    """Siège (vision globale), Appel sortant (exécutant par défaut, 2 équipes), Kayes (site ordinaire, 1 équipe)."""
    adm = connecter(client, "admin", "Admin123!")
    siege = db.scalar(select(Site).where(Site.nom == "Siège"))
    as_ = client.post("/api/admin/sites", headers=adm, json={"nom": "Appel sortant", "executant_defaut": True}).json()
    kayes = client.post("/api/admin/sites", headers=adm, json={"nom": "Kayes"}).json()
    db.expire_all()
    assert db.get(Site, siege.id).executant_defaut is False  # un seul site exécutant par défaut
    eq = {}
    for nom, site in (("AS1", as_["id"]), ("AS2", as_["id"]), ("Kayes", kayes["id"])):
        r = client.post("/api/admin/equipes", headers=adm, json={"nom": f"Équipe {nom}", "site_id": site})
        assert r.status_code == 200, r.text
        eq[nom] = r.json()["id"]
    comptes = [("resp_kayes", "responsable", kayes["id"], None), ("resp_as", "responsable", as_["id"], None),
               ("agent_as1", "agent", as_["id"], eq["AS1"]), ("agent_as2", "agent", as_["id"], eq["AS2"]),
               ("agent_kayes", "agent", kayes["id"], eq["Kayes"])]
    for login, role, site, equipe in comptes:
        r = client.post("/api/admin/utilisateurs", headers=adm, json={
            "login": login, "nom": login, "role": role, "site_id": site, "equipe_id": equipe, "mot_de_passe": "Sondoo2026!"})
        assert r.status_code == 200, r.text
    db.query(Utilisateur).filter(Utilisateur.login.in_([c[0] for c in comptes])).update({"doit_changer_mdp": False})
    db.commit()
    # Une équipe ne peut pas avoir l'équipe d'un autre site
    r = client.post("/api/admin/utilisateurs", headers=adm, json={
        "login": "x", "nom": "x", "role": "agent", "site_id": kayes["id"], "equipe_id": eq["AS1"], "mot_de_passe": "Sondoo2026!"})
    assert r.status_code == 400
    return adm, siege.id, as_["id"], kayes["id"], eq


def _donnees_maxit(client, db):
    installer(db, None)  # déclare la source et le modèle (campagne exemple au Siège)
    g = connecter(client, "gestionnaire")
    lignes = [_ligne(i, f"760001{i:02d}", canal="USSD") for i in range(1, 31)]
    assert client.post("/api/sources/televerser", headers=g, files={"fichier": ("maxit.csv", _csv(lignes))}).json()["statut"] == "charge"


def _ouvrir(db, cid):
    c = db.get(Campagne, cid)
    c.heure_debut, c.heure_fin, c.jours_appel = 0, 24, list(range(7))
    db.commit()


def _questionnaire(client, h, cid):
    from app.exemple_max_it import QUESTIONNAIRE
    client.post(f"/api/campagnes/{cid}/questionnaires", headers=h, json={"nom": "Q"})
    v = client.get(f"/api/campagnes/{cid}/questionnaires", headers=h).json()[0]["versions"][0]
    client.put(f"/api/campagnes/{cid}/questionnaires/versions/{v['id']}", headers=h, json={"definition": QUESTIONNAIRE})
    assert client.post(f"/api/campagnes/{cid}/questionnaires/versions/{v['id']}/publier", headers=h).status_code == 200


def test_sites_de_bout_en_bout(client, db):
    adm, siege, as_id, kayes_id, eq = _organisation(client, db)
    _donnees_maxit(client, db)
    rk = connecter(client, "resp_kayes")
    ras = connecter(client, "resp_as")
    g_siege = connecter(client, "gestionnaire")
    modele = db.scalar(select(Campagne).where(Campagne.nom == "Max It (exemple)")).modele_id

    # Kayes crée sa campagne : elle est gérée par Kayes, et Kayes ne voit pas les campagnes du Siège
    c = client.post("/api/campagnes", headers=rk, json={"nom": "Max It Kayes", "modele_id": modele})
    assert c.status_code == 200, c.text
    cid = c.json()["id"]
    assert c.json()["site_id"] == kayes_id
    assert [x["nom"] for x in client.get("/api/campagnes", headers=rk).json()] == ["Max It Kayes"]
    froid = db.scalar(select(Campagne).where(Campagne.type == "froid")).id
    assert client.get(f"/api/campagnes/{froid}", headers=rk).status_code == 403
    # Le Siège (vision globale) voit tout
    assert len(client.get("/api/campagnes", headers=g_siege).json()) >= 7
    _ouvrir(db, cid)
    _questionnaire(client, rk, cid)

    # Lancement : traité par défaut par Appel sortant
    l = client.post("/api/lancements", headers=rk, json={"campagne_id": cid, "volume": 6, "date_reference": HIER.isoformat()}).json()
    assert l["site_executant_id"] == as_id and l["site_gestionnaire"] == "Kayes"
    assert client.post(f"/api/lancements/{l['id']}/valider", headers=rk).json()["entrees"] == 6
    # Appel sortant voit le lancement et la campagne (en lecture), sans pouvoir la paramétrer
    assert l["id"] in [x["id"] for x in client.get("/api/lancements", headers=ras).json()]
    assert client.get(f"/api/campagnes/{cid}", headers=ras).json()["geree"] is False
    fiche = client.get(f"/api/campagnes/{cid}", headers=ras).json()
    corps = {k: fiche[k] for k in ("nom", "delai_exclusion_jours", "max_tentatives", "delais_tentatives_min", "heure_debut",
                                   "heure_fin", "jours_appel", "delai_traitement_h", "reservation_min", "filtres")}
    assert client.put(f"/api/campagnes/{cid}", headers=ras, json=corps).status_code == 403
    # Kayes ne voit pas les lancements du Siège
    assert all(x["campagne"] == "Max It Kayes" for x in client.get("/api/lancements", headers=rk).json())

    # File d'appel : seuls les agents d'Appel sortant sont servis
    a1, a2, ak = (connecter(client, x) for x in ("agent_as1", "agent_as2", "agent_kayes"))
    assert client.post("/api/agent/suivant", headers=ak).json() is None
    e1 = client.post("/api/agent/suivant", headers=a1).json()
    assert e1 and e1["campagne"] == "Max It Kayes"

    # Kayes ne choisit pas les équipes d'Appel sortant ; Appel sortant restreint à son équipe AS2
    lid = l["id"]
    assert client.put(f"/api/lancements/{lid}/assignation", headers=rk,
                      json={"site_id": as_id, "equipes": [eq["AS2"]]}).status_code == 403
    assert client.put(f"/api/lancements/{lid}/assignation", headers=ras,
                      json={"site_id": kayes_id, "equipes": []}).status_code == 403  # l'exécutant ne change pas le site
    r = client.put(f"/api/lancements/{lid}/assignation", headers=ras, json={"site_id": as_id, "equipes": [eq["AS2"]]})
    assert r.status_code == 200, r.text
    assert r.json()["entrees_liberees"] == 1  # l'entrée réservée par l'agent d'AS1 retourne dans la file
    assert db.get(Entree, e1["id"]).reservee_par is None
    assert client.post("/api/agent/suivant", headers=a1).json() is None
    assert client.post("/api/agent/suivant", headers=a2).json()["campagne"] == "Max It Kayes"

    # Le Siège (vision globale) confie le lancement à Kayes ; choisir ses équipes revient au distributeur de Kayes
    assert client.put(f"/api/lancements/{lid}/assignation", headers=g_siege,
                      json={"site_id": kayes_id, "equipes": [eq["Kayes"]]}).status_code == 403
    r = client.put(f"/api/lancements/{lid}/assignation", headers=g_siege, json={"site_id": kayes_id})
    assert r.status_code == 200, r.text
    r = client.put(f"/api/lancements/{lid}/distribution", headers=rk, json={"lots": [{"equipe_id": eq["Kayes"]}]})
    assert r.status_code == 200, r.text
    assert client.post("/api/agent/suivant", headers=ak).json()["campagne"] == "Max It Kayes"
    # Appel sortant ne traite plus ce lancement : il ne le voit plus
    assert lid not in [x["id"] for x in client.get("/api/lancements", headers=ras).json()]

    # Exception de la campagne : ses lancements vont désormais à Kayes par défaut
    corps = {**corps, "site_executant_id": kayes_id}
    assert client.put(f"/api/campagnes/{cid}", headers=rk, json=corps).status_code == 200
    l2 = client.post("/api/lancements", headers=rk, json={"campagne_id": cid, "volume": 2, "date_reference": HIER.isoformat(),
                                                         "forcer": True}).json()
    assert l2["site_executant_id"] == kayes_id
    # Seul un site à vision globale change le site gestionnaire
    assert client.put(f"/api/campagnes/{cid}", headers=rk, json={**corps, "site_id": as_id}).status_code == 403

    # Libérer l'outil : réservé à la vision globale
    r = client.post("/api/conservation/exporter", headers=rk, json={
        "campagnes": [cid], "debut": HIER.isoformat(), "fin": date.today().isoformat(), "mode": "exporter_liberer"})
    assert r.status_code == 403

    # Garde-fous sur les sites
    r = client.put(f"/api/admin/sites/{as_id}", headers=adm, json={"nom": "Appel sortant", "actif": False, "executant_defaut": True})
    assert r.status_code == 409 and "par défaut" in r.json()["detail"]
    assert client.put(f"/api/admin/sites/{kayes_id}", headers=adm,
                      json={"nom": "Kayes", "actif": False}).status_code == 409
    assert client.put(f"/api/admin/sites/{siege}", headers=adm,
                      json={"nom": "Siège", "vision_globale": False}).status_code == 409  # dernier site à vision globale


def test_changement_d_equipe_libere_les_entrees(client, db):
    adm, siege, as_id, kayes_id, eq = _organisation(client, db)
    _donnees_maxit(client, db)
    g = connecter(client, "gestionnaire")
    c = db.scalar(select(Campagne).where(Campagne.nom == "Max It (exemple)"))
    _ouvrir(db, c.id)
    l = client.post("/api/lancements", headers=g, json={"campagne_id": c.id, "volume": 4, "date_reference": HIER.isoformat()}).json()
    client.post(f"/api/lancements/{l['id']}/valider", headers=g)
    client.put(f"/api/lancements/{l['id']}/assignation", headers=g, json={"site_id": as_id})
    assert client.put(f"/api/lancements/{l['id']}/distribution", headers=connecter(client, "resp_as"),
                      json={"lots": [{"equipe_id": eq["AS1"]}]}).status_code == 200
    a1 = connecter(client, "agent_as1")
    e = client.post("/api/agent/suivant", headers=a1).json()
    assert db.get(Entree, e["id"]).reservee_par is not None
    # L'agent passe dans l'équipe AS2, qui ne traite pas ce lancement : son entrée est libérée
    u = db.scalar(select(Utilisateur).where(Utilisateur.login == "agent_as1"))
    r = client.put(f"/api/admin/utilisateurs/{u.id}", headers=adm, json={
        "login": u.login, "nom": u.nom, "role": "agent", "site_id": as_id, "equipe_id": eq["AS2"]})
    assert r.status_code == 200 and r.json()["entrees_liberees"] == 1
    db.expire_all()
    assert db.get(Entree, e["id"]).reservee_par is None


def test_validation_exige_un_site(client, db):
    _donnees_maxit(client, db)
    g = connecter(client, "gestionnaire")
    c = db.scalar(select(Campagne).where(Campagne.nom == "Max It (exemple)"))
    db.query(Site).update({"executant_defaut": False})
    db.commit()
    l = client.post("/api/lancements", headers=g, json={"campagne_id": c.id, "volume": 2, "date_reference": HIER.isoformat()}).json()
    assert l["site_executant_id"] is None
    r = client.post(f"/api/lancements/{l['id']}/valider", headers=g)
    assert r.status_code == 409 and "site" in r.json()["detail"]
    siege = db.scalar(select(Site).where(Site.nom == "Siège"))
    assert client.put(f"/api/lancements/{l['id']}/assignation", headers=g, json={"site_id": siege.id}).status_code == 200
    assert client.post(f"/api/lancements/{l['id']}/valider", headers=g).status_code == 200
    assert db.get(Lancement, l["id"]).site_executant_id == siege.id
