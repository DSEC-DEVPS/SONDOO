"""Liste des lancements filtrée et paginée, filtres limités au périmètre ; entrées d'un lancement paginées."""
from datetime import timedelta

from sqlalchemy import select

from app.models import Campagne, Lancement

from .conftest import connecter
from .test_sites import HIER, _donnees_maxit, _organisation, _ouvrir, _questionnaire


def test_liste_filtres_pagination_et_perimetre(client, db):
    adm, siege, as_id, kayes_id, eq = _organisation(client, db)
    _donnees_maxit(client, db)
    rk = connecter(client, "resp_kayes")
    g = connecter(client, "gestionnaire")
    modele = db.scalar(select(Campagne).where(Campagne.nom == "Max It (exemple)")).modele_id
    cid = client.post("/api/campagnes", headers=rk, json={"nom": "Max It Kayes", "modele_id": modele}).json()["id"]
    _ouvrir(db, cid)
    _questionnaire(client, rk, cid)
    lk = client.post("/api/lancements", headers=rk, json={"campagne_id": cid, "volume": 6, "date_reference": HIER.isoformat()}).json()
    client.post(f"/api/lancements/{lk['id']}/valider", headers=rk)
    # Lancements du Siège, à des dates de référence différentes (copies du même pour aller vite)
    base = db.get(Lancement, lk["id"])
    siege_c = db.scalar(select(Campagne).where(Campagne.nom == "Max It (exemple)"))
    siege_c.site_id = siege
    for i in range(12):
        db.add(Lancement(campagne_id=siege_c.id, date_reference=HIER - timedelta(days=i + 1), statut="cloture" if i % 2 else "calcule",
                         graine=base.graine, site_executant_id=None))
    db.commit()

    # Vision globale : 13 lancements, 10 par page
    p1 = client.get("/api/lancements/page", headers=g, params={"taille": 10}).json()
    assert (p1["total"], p1["pages"], len(p1["lignes"])) == (13, 2, 10)
    p2 = client.get("/api/lancements/page", headers=g, params={"taille": 10, "page": 2}).json()
    assert len(p2["lignes"]) == 3 and not {x["id"] for x in p1["lignes"]} & {x["id"] for x in p2["lignes"]}
    # Intervalle sur la date de référence, bornes comprises
    r = client.get("/api/lancements/page", headers=g, params={"du": (HIER - timedelta(days=3)).isoformat(),
                                                              "au": (HIER - timedelta(days=1)).isoformat()}).json()
    assert r["total"] == 3
    assert client.get("/api/lancements/page", headers=g, params={"statut": "cloture"}).json()["total"] == 6
    # Site : gestionnaire ou exécutant
    assert [x["id"] for x in client.get("/api/lancements/page", headers=g, params={"site_id": kayes_id}).json()["lignes"]] == [lk["id"]]
    assert [x["id"] for x in client.get("/api/lancements/page", headers=g, params={"site_id": as_id}).json()["lignes"]] == [lk["id"]]
    # Choix des filtres : la vision globale voit tous les statuts et sites des lancements
    o = client.get("/api/lancements/filtres", headers=g).json()
    assert set(o["statuts"]) == {"valide", "cloture", "calcule"} and o["vision_globale"] is True
    assert {s["nom"] for s in o["sites"]} == {"Siège", "Kayes", "Appel sortant"}

    # Kayes ne voit que son lancement, et ses filtres ne révèlent rien d'autre
    rk_page = client.get("/api/lancements/page", headers=rk).json()
    assert [x["id"] for x in rk_page["lignes"]] == [lk["id"]]
    assert client.get("/api/lancements/page", headers=rk, params={"site_id": siege}).json()["total"] == 0
    o = client.get("/api/lancements/filtres", headers=rk).json()
    assert o["statuts"] == ["valide"] and o["vision_globale"] is False and {s["nom"] for s in o["sites"]} == {"Kayes", "Appel sortant"}

    # Entrées d'un lancement, page par page
    e1 = client.get(f"/api/lancements/{lk['id']}/entrees/page", headers=rk, params={"taille": 4}).json()
    e2 = client.get(f"/api/lancements/{lk['id']}/entrees/page", headers=rk, params={"taille": 4, "page": 2}).json()
    assert (e1["total"], e1["pages"], len(e1["lignes"]), len(e2["lignes"])) == (6, 2, 4, 2)
    assert [x["id"] for x in e1["lignes"]] < [x["id"] for x in e2["lignes"]]
    # Une page au-delà de la dernière ramène à la dernière
    assert client.get(f"/api/lancements/{lk['id']}/entrees/page", headers=rk, params={"taille": 4, "page": 9}).json()["page"] == 2
    # Hors périmètre : refusé
    autre = db.scalar(select(Lancement).where(Lancement.campagne_id == siege_c.id)).id
    assert client.get(f"/api/lancements/{autre}/entrees/page", headers=rk).status_code == 403
