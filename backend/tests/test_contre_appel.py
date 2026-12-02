"""Contre-appel simplifié, lien avec la relecture, lancements clôturés visibles en supervision."""
from datetime import datetime, timedelta

from sqlalchemy import select

from app.models import Controle, Lancement

from .conftest import connecter
from .test_supervision import REPONSES, _agent, _appel, _lancement_valide


def _sondes(client, db, n=3):
    lid = _lancement_valide(client, db, n=10)
    a1 = _agent(db, "agent1")
    es = [_appel(db, a1, "sonde", 200, datetime.now(), REPONSES) for _ in range(n)]
    return lid, es


def _ca(db, e):
    return db.scalar(select(Controle).where(Controle.entree_id == e.id, Controle.type == "contre_appel"))


def _rel(db, e):
    return db.scalar(select(Controle).where(Controle.entree_id == e.id, Controle.type == "relecture"))


def test_trois_reponses_au_contre_appel_et_essais_parametrables(client, db):
    lid, es = _sondes(client, db)
    sup = connecter(client, "superviseur")
    assert client.post("/api/supervision/contre-appels", headers=sup, json={"lancement_id": lid, "nombre": 3}).json()["tires"] == 3
    cas = client.get("/api/supervision/controles", headers=sup, params={"type": "contre_appel"}).json()
    assert {c["statut_libelle"] for c in cas} == {"À contre-appeler"} and all(c["essais_max"] == 2 for c in cas)
    url = lambda c: f"/api/supervision/controles/{c['id']}"  # noqa: E731
    c1, c2, c3 = cas
    # 1) Confirmé : fin
    assert client.post(url(c1), headers=sup, json={"statut": "confirme"}).json()["statut"] == "confirme"
    assert client.post(url(c1), headers=sup, json={"statut": "rappeler"}).status_code == 409  # terminé
    # 2) À rappeler : un essai, l'heure demandée est gardée ; au 2e essai (paramètre), « Client injoignable »
    plus_tard = (datetime.now() + timedelta(hours=3)).replace(microsecond=0)
    r = client.post(url(c2), headers=sup, json={"statut": "rappeler", "commentaire": "Rappeler après 17 h",
                                                 "rappel_a": plus_tard.isoformat()}).json()
    assert r["statut"] == "a_controler" and r["essais"] == 1
    db.expire_all()
    assert db.get(Controle, c2["id"]).rappel_a == plus_tard
    assert any(c["id"] == c2["id"] for c in client.get("/api/supervision/controles", headers=sup).json())  # reste à traiter
    r = client.post(url(c2), headers=sup, json={"statut": "rappeler"}).json()
    assert r["statut"] == "injoignable" and r["essais"] == 2
    # Le paramètre change : 3 essais
    adm = connecter(client, "admin", "Admin123!")
    assert client.put("/api/admin/parametres/controle", headers=adm,
                      json={"valeur": {"taux_relecture": 0.05, "contre_appel_essais": 3}}).status_code == 200
    assert client.put("/api/admin/parametres/controle", headers=adm,
                      json={"valeur": {"taux_relecture": 0.05, "contre_appel_essais": 9}}).status_code == 400
    client.post(url(c3), headers=sup, json={"statut": "rappeler"})
    assert client.post(url(c3), headers=sup, json={"statut": "rappeler"}).json()["statut"] == "a_controler"
    # 3) Non confirmé : commentaire obligatoire ; la relecture passe en anomalie à traiter
    assert client.post(url(c3), headers=sup, json={"statut": "non_confirme"}).status_code == 400
    assert client.post(url(c3), headers=sup, json={"statut": "non_confirme", "commentaire": "Jamais appelé"}).json()["effets"] == ["anomalie_ouverte"]
    db.expire_all()
    e3 = next(e for e in es if e.id == c3["entree_id"])
    rel = _rel(db, e3)
    assert rel.statut == "a_verifier" and "Jamais appelé" in rel.commentaire
    # « injoignable » n'est plus un résultat qu'on choisit à la main
    assert client.post(url(c1), headers=sup, json={"statut": "injoignable"}).status_code == 400


def test_anomalie_tranchee_par_un_contre_appel(client, db):
    lid, es = _sondes(client, db, n=2)
    sup = connecter(client, "superviseur")
    e1, e2 = es
    for e in es:
        client.post(f"/api/supervision/entrees/{e.id}/relire", headers=sup)
    r1, r2 = _rel(db, e1), _rel(db, e2)
    # Pas de contre-appel depuis une relecture qui n'est pas en anomalie
    assert client.post(f"/api/supervision/controles/{r1.id}/contre-appel", headers=sup).status_code == 409
    for r in (r1, r2):
        client.post(f"/api/supervision/controles/{r.id}", headers=sup, json={"statut": "a_verifier", "commentaire": "Durée suspecte"})
        assert client.post(f"/api/supervision/controles/{r.id}/contre-appel", headers=sup).status_code == 200
    db.expire_all()
    ca1, ca2 = _ca(db, e1), _ca(db, e2)
    assert ca1.raison == "anomalie" and ca1.relecture_id == r1.id
    # Le client confirme : l'anomalie est close d'elle-même
    assert client.post(f"/api/supervision/controles/{ca1.id}", headers=sup, json={"statut": "confirme", "commentaire": "Oui, c'était moi"}).json()["effets"] == ["anomalie_close"]
    db.expire_all()
    assert _rel(db, e1).statut == "anomalie_close" and _rel(db, e1).suivi.startswith("Confirmé par le client")
    # Le client ne confirme pas : l'anomalie reste à traiter, avec ce qu'il a dit ; on la corrige ensuite
    client.post(f"/api/supervision/controles/{ca2.id}", headers=sup, json={"statut": "non_confirme", "commentaire": "Note de 2, pas 5"})
    db.expire_all()
    r2 = _rel(db, e2)
    assert r2.statut == "a_verifier" and "Durée suspecte" in r2.commentaire and "Note de 2, pas 5" in r2.commentaire
    assert client.put(f"/api/supervision/entrees/{e2.id}/reponses/Q1", headers=sup,
                      json={"valeur": "Insatisfait", "motif": "Contre-appel"}).status_code == 200
    db.expire_all()
    assert _rel(db, e2).statut == "corrige"
    # Un client déjà contre-appelé ne l'est pas deux fois : le résultat existant sert à trancher
    e3 = _appel(db, _agent(db, "agent1"), "sonde", 200, datetime.now(), REPONSES)
    client.post("/api/supervision/contre-appels", headers=sup, json={"lancement_id": lid, "nombre": 5})
    db.expire_all()
    client.post(f"/api/supervision/controles/{_ca(db, e3).id}", headers=sup, json={"statut": "confirme"})
    client.post(f"/api/supervision/entrees/{e3.id}/relire", headers=sup)
    r3 = _rel(db, e3)
    client.post(f"/api/supervision/controles/{r3.id}", headers=sup, json={"statut": "a_verifier", "commentaire": "Doute"})
    r = client.post(f"/api/supervision/controles/{r3.id}/contre-appel", headers=sup)
    assert r.status_code == 409 and "déjà été contre-appelé" in r.json()["detail"] and "Confirmé" in r.json()["detail"]


def test_lancement_cloture_reste_visible_en_supervision(client, db):
    lid, es = _sondes(client, db, n=2)
    sup = connecter(client, "superviseur")
    client.post("/api/supervision/contre-appels", headers=sup, json={"lancement_id": lid, "nombre": 2})
    l = db.get(Lancement, lid)
    l.statut, l.cloture_le = "cloture", datetime.now()
    db.commit()
    assert client.get("/api/supervision/lancements-ouverts", headers=sup).json() == []
    suivis = client.get("/api/supervision/lancements", headers=sup).json()
    assert [x["id"] for x in suivis] == [lid] and suivis[0]["statut"] == "cloture" and "clôturé le" in suivis[0]["libelle"]
    # Filtres par lancement, contre-appels et résumé fonctionnent après la clôture
    assert len(client.get("/api/supervision/controles", headers=sup, params={"lancement_id": lid, "statut": "tous"}).json()) >= 2
    assert client.get("/api/supervision/signalements", headers=sup, params={"lancement_id": lid, "statut": "tous"}).status_code == 200
    assert client.get("/api/supervision/tentatives-signalees", headers=sup, params={"lancement_id": lid, "vues": "toutes"}).status_code == 200
    res = client.get(f"/api/supervision/lancements/{lid}/resume", headers=sup).json()
    assert res["statut"] == "cloture" and res["controles"]["contre_appel"]["a_controler"] == 2
    # Lancement purgé (plus d'entrées) : il disparaît des filtres
    from app.models import Controle as C, Entree, Reponse, Tentative
    ids = [e.id for e in db.scalars(select(Entree).where(Entree.lancement_id == lid))]
    for m in (C, Reponse, Tentative):
        db.query(m).filter(m.entree_id.in_(ids)).delete()
    db.query(Entree).filter(Entree.id.in_(ids)).delete()
    db.commit()
    assert client.get("/api/supervision/lancements", headers=sup).json() == []
