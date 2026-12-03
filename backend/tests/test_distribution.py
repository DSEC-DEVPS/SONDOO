"""Distribution des lancements en lots d'équipe, portefeuilles, comptes et équipes par site."""
from collections import Counter

from sqlalchemy import select

from app.models import Campagne, Entree, Utilisateur

from .conftest import connecter
from .test_sites import HIER, _donnees_maxit, _organisation, _ouvrir


def _lancement_as(client, db, volume=20):
    """Lancement Max It de 20 entrées, confié au site Appel sortant (exécutant par défaut)."""
    org = _organisation(client, db)
    _donnees_maxit(client, db)
    g = connecter(client, "gestionnaire")
    c = db.scalar(select(Campagne).where(Campagne.nom == "Max It (exemple)"))
    _ouvrir(db, c.id)
    l = client.post("/api/lancements", headers=g, json={"campagne_id": c.id, "volume": volume, "date_reference": HIER.isoformat()}).json()
    assert client.post(f"/api/lancements/{l['id']}/valider", headers=g).status_code == 200
    return org, l["id"]


def _creer(client, adm, login, role, site, equipe=None):
    r = client.post("/api/admin/utilisateurs", headers=adm, json={
        "login": login, "nom": login, "role": role, "site_id": site, "equipe_id": equipe, "mot_de_passe": "Sondoo2026!"})
    assert r.status_code == 200, r.text
    return r.json()["id"]


def _sans_changement_mdp(db):
    db.query(Utilisateur).update({"doit_changer_mdp": False})
    db.commit()


def test_lots_par_equipe_file_et_portefeuilles(client, db):
    (adm, siege, as_id, kayes_id, eq), lid = _lancement_as(client, db)
    ras = connecter(client, "resp_as")
    url = f"/api/lancements/{lid}/distribution"
    # Kayes ne distribue pas un lancement traité par Appel sortant ; une équipe d'un autre site est refusée
    assert client.put(url, headers=connecter(client, "resp_kayes"), json={"lots": [{"equipe_id": eq["Kayes"]}]}).status_code == 403
    assert client.put(url, headers=ras, json={"lots": [{"equipe_id": eq["Kayes"]}]}).status_code == 400
    # Nombres incohérents : refusés
    r = client.put(url, headers=ras, json={"lots": [{"equipe_id": eq["AS1"], "nombre": 5}, {"equipe_id": eq["AS2"], "nombre": 5}]})
    assert r.status_code == 400 and "20" in r.json()["detail"]
    # Parts égales : 10 et 10, avec le même mélange de lignes dans chaque lot
    r = client.put(url, headers=ras, json={"lots": [{"equipe_id": eq["AS1"]}, {"equipe_id": eq["AS2"]}]})
    assert r.status_code == 200, r.text
    assert r.json()["lots"] == {str(eq["AS1"]): 10, str(eq["AS2"]): 10} or r.json()["lots"] == {eq["AS1"]: 10, eq["AS2"]: 10}
    entrees = list(db.scalars(select(Entree).where(Entree.lancement_id == lid)))
    par_ligne = Counter((e.ligne, e.equipe_id) for e in entrees)
    for ligne in {e.ligne for e in entrees}:
        assert abs(par_ligne[(ligne, eq["AS1"])] - par_ligne[(ligne, eq["AS2"])]) <= 1
    # Chaque agent n'est servi que dans le lot de son équipe
    a1 = connecter(client, "agent_as1")
    e1 = client.post("/api/agent/suivant", headers=a1).json()
    assert db.get(Entree, e1["id"]).equipe_id == eq["AS1"]
    e2 = client.post("/api/agent/suivant", headers=connecter(client, "agent_as2")).json()
    assert db.get(Entree, e2["id"]).equipe_id == eq["AS2"]
    # Nombres choisis : 15 / 5 ; ce que tient un agent dont l'entrée change de lot retourne dans la file
    r = client.put(url, headers=ras, json={"lots": [{"equipe_id": eq["AS1"], "nombre": 15}, {"equipe_id": eq["AS2"], "nombre": 5}]})
    assert r.status_code == 200, r.text
    db.expire_all()
    lots = Counter(e.equipe_id for e in db.scalars(select(Entree).where(Entree.lancement_id == lid)))
    assert lots == {eq["AS1"]: 15, eq["AS2"]: 5}
    for e in db.scalars(select(Entree).where(Entree.reservee_par.is_not(None))):
        assert db.get(Utilisateur, e.reservee_par).equipe_id == e.equipe_id
    # Liste du distributeur : le lancement est distribué, avec ses lots
    liste = client.get("/api/lancements/distribution", headers=ras).json()
    ligne = next(x for x in liste["lignes"] if x["id"] == lid)
    assert ligne["distribue"] and {x["equipe"]: x["lot"] for x in ligne["lots"]} == {"Équipe AS1": 15, "Équipe AS2": 5}
    assert client.get("/api/lancements/distribution", headers=ras, params={"etat": "a_distribuer"}).json()["total"] == 0

    # Superviseur d'AS1 : il ne voit que les lancements confiés à son équipe et ne répartit que son lot
    sup1 = _creer(client, adm, "sup_as1", "superviseur", as_id)
    agent3 = _creer(client, adm, "agent_as3", "agent", as_id, eq["AS1"])
    assert client.put(f"/api/admin/equipes/{eq['AS1']}", headers=adm, json={
        "nom": "Équipe AS1", "site_id": as_id, "superviseur_id": sup1}).status_code == 200
    _sans_changement_mdp(db)
    hs = connecter(client, "sup_as1")
    choix = client.get("/api/supervision/lancements/choix", headers=hs).json()
    assert [x["id"] for x in choix["lignes"]] == [lid]
    r = client.post("/api/supervision/portefeuille/repartir", headers=hs, json={"lancement_id": lid})
    assert r.status_code == 200, r.text
    db.expire_all()
    attrib = Counter(e.attribuee_a for e in db.scalars(select(Entree).where(Entree.lancement_id == lid, Entree.attribuee_a.is_not(None))))
    assert set(attrib) <= {db.scalar(select(Utilisateur.id).where(Utilisateur.login == "agent_as1")), agent3}
    assert abs(max(attrib.values()) - min(attrib.values())) <= 1
    assert all(e.equipe_id == eq["AS1"] for e in db.scalars(select(Entree).where(Entree.attribuee_a.is_not(None))))
    # Le lancement réservé à AS2 n'apparaît pas pour lui ; s'il n'est plus distribué, tout le site le voit
    client.put(url, headers=ras, json={"lots": [{"equipe_id": eq["AS2"]}]})
    assert client.get("/api/supervision/lancements/choix", headers=hs).json()["total"] == 0
    assert client.post("/api/supervision/portefeuille/repartir", headers=hs, json={"lancement_id": lid}).status_code == 403
    client.put(url, headers=ras, json={"lots": []})
    db.expire_all()
    assert all(e.equipe_id is None for e in db.scalars(select(Entree).where(Entree.lancement_id == lid)))
    assert client.get("/api/supervision/lancements/choix", headers=hs).json()["total"] == 1


def test_un_superviseur_designe_distribue(client, db):
    (adm, siege, as_id, kayes_id, eq), lid = _lancement_as(client, db)
    sup = _creer(client, adm, "sup_dispatch", "superviseur", as_id)
    _sans_changement_mdp(db)
    hs = connecter(client, "sup_dispatch")
    assert client.get("/api/lancements/distribution", headers=hs).status_code == 403
    client.put(f"/api/droits/utilisateurs/{sup}/permissions/lancements.distribuer", headers=adm, json={"effet": "autoriser", "motif": "Distributeur du site"})
    hs = connecter(client, "sup_dispatch")
    r = client.post("/api/lancements/distribution/en-lot", headers=hs, json={"lancements": [lid], "equipe_id": eq["AS2"]})
    assert r.status_code == 200 and r.json()["entrees"] == 20, r.text


def test_comptes_et_equipes_par_site(client, db):
    adm, siege, as_id, kayes_id, eq = _organisation(client, db)
    _creer(client, adm, "sup_kayes", "superviseur", kayes_id, eq["Kayes"])
    _sans_changement_mdp(db)
    # Liste paginée et filtrée, pour l'administrateur
    p = client.get("/api/admin/utilisateurs/page", headers=adm, params={"site_id": as_id, "taille": 2}).json()
    assert p["total"] == 3 and p["pages"] == 2 and len(p["lignes"]) == 2
    assert client.get("/api/admin/utilisateurs/page", headers=adm, params={"recherche": "kayes"}).json()["total"] == 3
    assert client.get("/api/admin/utilisateurs/page", headers=adm, params={"site_id": as_id, "equipe_id": 0}).json()["total"] == 1
    # Un superviseur de Kayes ne voit que les comptes de Kayes, même en demandant un autre site
    hk = connecter(client, "sup_kayes")
    vus = client.get("/api/admin/utilisateurs/page", headers=hk, params={"site_id": as_id}).json()
    assert vus["total"] == 3 and {u["site_id"] for u in vus["lignes"]} == {kayes_id}
    autre = db.scalar(select(Utilisateur.id).where(Utilisateur.login == "agent_as1"))
    assert client.get(f"/api/admin/utilisateurs/{autre}", headers=hk).status_code == 403
    assert {e["nom"] for e in client.get("/api/admin/equipes", headers=hk).json()} == {"Équipe Kayes"}

    # Gestion des équipes : l'administrateur par défaut ; un responsable seulement s'il reçoit le droit, pour son site
    rk = connecter(client, "resp_kayes")
    corps = {"nom": "Équipe Kayes 2", "site_id": kayes_id}
    assert client.post("/api/admin/equipes", headers=rk, json=corps).status_code == 403
    client.put("/api/droits/profils/responsable/permissions/admin.equipes", headers=adm, json={"accorde": True})
    rk = connecter(client, "resp_kayes")
    assert client.post("/api/admin/equipes", headers=rk, json={"nom": "Équipe X", "site_id": as_id}).status_code == 403
    nouvelle = client.post("/api/admin/equipes", headers=rk, json=corps).json()["id"]
    # Assignation façon QUALITUS : l'agent change d'équipe ; un agent d'un autre site est refusé
    ak = db.scalar(select(Utilisateur.id).where(Utilisateur.login == "agent_kayes"))
    r = client.post(f"/api/admin/equipes/{nouvelle}/assigner", headers=rk, json={"agents": [ak]})
    assert r.status_code == 200 and r.json()["assignes"] == 1 and r.json()["equipe"]["agents"] == 1
    assert client.post(f"/api/admin/equipes/{nouvelle}/assigner", headers=rk, json={"agents": [autre]}).status_code == 400
    agents = client.get("/api/admin/equipes/agents", headers=rk, params={"site_id": as_id}).json()
    assert [a["login"] for a in agents] == ["agent_kayes"] and agents[0]["equipe"] == "Équipe Kayes 2"
    # Le superviseur choisi encadre l'équipe : il y est rattaché, et quitte l'équipe qu'il encadrait
    sk = db.scalar(select(Utilisateur.id).where(Utilisateur.login == "sup_kayes"))
    client.put(f"/api/admin/equipes/{eq['Kayes']}", headers=rk, json={"nom": "Équipe Kayes", "site_id": kayes_id, "superviseur_id": sk})
    r = client.put(f"/api/admin/equipes/{nouvelle}", headers=rk, json={**corps, "superviseur_id": sk})
    assert r.json()["equipes_sans_superviseur"] == ["Équipe Kayes"]
    db.expire_all()
    assert db.get(Utilisateur, sk).equipe_id == nouvelle
    assert client.post("/api/admin/equipes/retirer", headers=rk, json={"agents": [ak]}).json()["retires"] == 1
