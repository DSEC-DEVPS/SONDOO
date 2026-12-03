"""Causes d'insatisfaction : badges par indicateur, analyse par entrée et par indicateur, arborescence, export, droits."""
import io

from openpyxl import load_workbook
from sqlalchemy import select

from app.models import AnalyseCause, Entree, Reponse

from .conftest import connecter
from .test_reporting import _jeu


def _entrees(client, g, **params):
    return client.get("/api/causes/a-analyser", headers=g, params=params).json()


def _par_categorie(r, cat):
    return [x for x in r["lignes"] if cat in x["alarmes"].values()]


def test_a_analyser_badges_et_analyse_sans_arborescence(client, db):
    lid, campagne = _jeu(client, db)
    g = connecter(client, "gestionnaire")
    r = _entrees(client, g)
    # Jeu : un très insatisfait (CSAT 1), un insatisfait (CSAT 2), un FCR « Non » ; pas de NPS dans ce questionnaire
    assert r["compteurs"] == {"tres_insatisfait": 1, "insatisfait": 1, "detracteur": 0, "non_resolu": 1}
    assert r["total"] == 3 and r["pages"] == 1
    # Filtre par badge, et les badges restent calculés sur les autres filtres
    f = _entrees(client, g, categorie="non_resolu")
    assert f["total"] == 1 and f["lignes"][0]["fcr"] == "Non" and f["compteurs"] == r["compteurs"]
    assert _entrees(client, g, lancement_id=lid)["total"] == 3
    assert _entrees(client, g, du="2020-01-01", au="2020-01-31")["compteurs"] == {k: 0 for k in r["compteurs"]}

    tres = _par_categorie(r, "tres_insatisfait")[0]
    eid = tres["entree_id"]
    detail = client.get(f"/api/causes/entrees/{eid}", headers=g).json()
    assert [i["indicateur"] for i in detail["indicateurs"]] == ["DSAT"]
    assert detail["indicateurs"][0]["libelle"] == "Client très insatisfait" and detail["indicateurs"][0]["arbre"] == []
    # Sans arborescence : commentaire seul, obligatoire
    url = f"/api/causes/entrees/{eid}/analyses"
    assert client.post(url, headers=g, json={"indicateur": "DSAT", "commentaire": "  "}).status_code == 400
    assert client.post(url, headers=g, json={"indicateur": "FCR", "commentaire": "x"}).status_code == 400  # FCR « Oui »
    ok = client.post(url, headers=g, json={"indicateur": "DSAT", "commentaire": "Facture erronée", "action": "Rappelé"})
    assert ok.status_code == 200
    assert client.post(url, headers=g, json={"indicateur": "DSAT", "commentaire": "bis"}).status_code == 409
    r2 = _entrees(client, g)
    assert r2["compteurs"]["tres_insatisfait"] == 0 and r2["total"] == 2
    a = db.get(AnalyseCause, ok.json()["id"])
    assert (a.valeur, a.commentaire, a.action, a.niveau1) == ("Très insatisfait", "Facture erronée", "Rappelé", None)


def test_deux_indicateurs_d_une_meme_entree_s_analysent_separement(client, db):
    _jeu(client, db)
    g = connecter(client, "gestionnaire")
    insat = _par_categorie(_entrees(client, g), "insatisfait")[0]
    # On rend aussi ce client « non résolu » : il porte alors deux indicateurs alarmants
    rep = db.scalar(select(Reponse).where(Reponse.entree_id == insat["entree_id"], Reponse.question == "Q2"))
    rep.valeur = "Non"
    db.commit()
    r = _entrees(client, g)
    ligne = next(x for x in r["lignes"] if x["entree_id"] == insat["entree_id"])
    assert ligne["restants"] == ["DSAT", "FCR"] and r["compteurs"]["non_resolu"] == 2
    url = f"/api/causes/entrees/{insat['entree_id']}/analyses"
    assert client.post(url, headers=g, json={"indicateur": "DSAT", "commentaire": "Accueil"}).status_code == 200
    r = _entrees(client, g, categorie="non_resolu")
    ligne = next(x for x in r["lignes"] if x["entree_id"] == insat["entree_id"])
    assert ligne["restants"] == ["FCR"]  # toujours à analyser côté FCR
    assert _entrees(client, g, categorie="insatisfait")["total"] == 0


def test_arborescence_quatre_niveaux_copie_et_suppression(client, db):
    lid, campagne = _jeu(client, db)
    g = connecter(client, "gestionnaire")
    opt = lambda parent, libelle, ind="DSAT": client.post("/api/causes/options", headers=g, json={
        "campagne_id": campagne.id, "indicateur": ind, "parent_id": parent, "libelle": libelle})
    n1 = opt(None, "Réseau").json()["id"]
    n2 = opt(n1, "Couverture").json()["id"]
    n3 = opt(n2, "Zone rurale").json()["id"]
    n4 = opt(n3, "Pas d'antenne").json()["id"]
    n5 = opt(n4, "Village isolé").json()["id"]
    assert opt(n5, "Trop profond").status_code == 400  # 5 niveaux au plus
    assert opt(None, "réseau").status_code == 409  # même libellé au même niveau
    autre = opt(None, "Facturation").json()["id"]
    arbre = client.get("/api/causes/arborescence", headers=g, params={"campagne_id": campagne.id, "indicateur": "DSAT"}).json()
    assert [x["libelle"] for x in arbre] == ["Réseau", "Facturation"] and arbre[0]["enfants"][0]["enfants"][0]["niveau"] == 3

    eid = _par_categorie(_entrees(client, g), "tres_insatisfait")[0]["entree_id"]
    url = f"/api/causes/entrees/{eid}/analyses"
    base = {"indicateur": "DSAT", "commentaire": "Pas de réseau au village"}
    assert client.post(url, headers=g, json={**base, "options": []}).status_code == 400  # l'arborescence existe
    assert client.post(url, headers=g, json={**base, "options": [n1, n2, n3, n4]}).status_code == 400  # pas jusqu'au bout
    assert client.post(url, headers=g, json={**base, "options": [n1, n3]}).status_code == 400  # incohérent
    assert client.post(url, headers=g, json={**base, "options": [autre]}).status_code == 200  # feuille au niveau 1
    a = db.scalar(select(AnalyseCause).where(AnalyseCause.entree_id == eid))
    # Modification : chemin complet, auteur de la modification
    m = client.put(f"/api/causes/analyses/{a.id}", headers=g, json={**base, "options": [n1, n2, n3, n4, n5]})
    assert m.status_code == 200
    db.refresh(a)
    assert [a.niveau1, a.niveau2, a.niveau3, a.niveau4, a.niveau5] == ["Réseau", "Couverture", "Zone rurale", "Pas d'antenne",
                                                                        "Village isolé"]
    assert a.modifie_par is not None

    # Renommer ou supprimer l'arborescence ne change pas l'analyse
    assert client.patch(f"/api/causes/options/{n2}", headers=g, json={"libelle": "Couverture réseau"}).status_code == 200
    assert client.delete(f"/api/causes/options/{n1}", headers=g).json() == {"supprimees": 5}
    db.refresh(a)
    assert a.niveau2 == "Couverture"
    # Copie vers le FCR, refusée si la cible n'est pas vide
    copie = {"source_campagne_id": campagne.id, "source_indicateur": "DSAT", "campagne_id": campagne.id, "indicateur": "FCR"}
    assert client.post("/api/causes/arborescence/copier", headers=g, json=copie).json() == {"copiees": 1}
    assert client.post("/api/causes/arborescence/copier", headers=g, json=copie).status_code == 409


def test_analysees_export_et_droits(client, db):
    lid, campagne = _jeu(client, db)
    g = connecter(client, "gestionnaire")
    for x in _entrees(client, g)["lignes"]:
        ind = x["restants"][0]
        client.post(f"/api/causes/entrees/{x['entree_id']}/analyses", headers=g,
                    json={"indicateur": ind, "commentaire": f"Cause {ind}"})
    r = client.get("/api/causes/analysees", headers=g).json()
    assert r["total"] == 3 and r["compteurs"] == {"DSAT": 2, "NPS": 0, "FCR": 1}
    f = client.get("/api/causes/analysees", headers=g, params={"indicateur": "FCR"}).json()
    assert f["total"] == 1 and f["lignes"][0]["analyse"]["commentaire"] == "Cause FCR" and f["compteurs"] == r["compteurs"]
    x = client.get("/api/causes/analysees/export", headers=g)
    ws = load_workbook(io.BytesIO(x.content)).active
    assert ws.title == "Analyses de causes" and ws.max_row == 4 and ws["G1"].value == "Indicateur"

    # Lecteur : consulte et exporte, n'analyse pas, ne paramètre pas
    lec = connecter(client, "lecteur")
    assert client.get("/api/causes/analysees", headers=lec).json()["total"] == 3
    assert client.get("/api/causes/analysees/export", headers=lec).status_code == 200
    assert client.get("/api/causes/a-analyser", headers=lec).status_code == 403
    assert client.post("/api/causes/options", headers=lec, json={"campagne_id": campagne.id, "indicateur": "DSAT",
                                                                 "libelle": "x"}).status_code == 403
    # Responsable : analyse mais ne paramètre pas ; superviseur et agent : rien
    resp = connecter(client, "responsable")
    assert client.get("/api/causes/a-analyser", headers=resp).status_code == 200
    assert client.post("/api/causes/options", headers=resp, json={"campagne_id": campagne.id, "indicateur": "DSAT",
                                                                  "libelle": "x"}).status_code == 403
    for login in ("superviseur", "agent1"):
        assert client.get("/api/causes/analysees", headers=connecter(client, login)).status_code == 403
    # Les droits se règlent dans la matrice : retirer « Consulter » au lecteur lui ferme l'onglet
    adm = connecter(client, "admin", "Admin123!")
    client.put("/api/droits/profils/lecteur/permissions/causes.consulter", headers=adm, json={"accorde": False})
    assert client.get("/api/causes/analysees", headers=connecter(client, "lecteur")).status_code == 403
    # Une entrée non sondée ne s'analyse pas
    non = db.scalar(select(Entree).where(Entree.lancement_id == lid, Entree.statut != "sondee"))
    assert client.get(f"/api/causes/entrees/{non.id}", headers=g).status_code == 400


def test_deplacer_une_branche_et_droit_de_l_onglet(client, db):
    lid, campagne = _jeu(client, db)
    g = connecter(client, "gestionnaire")
    opt = lambda parent, libelle: client.post("/api/causes/options", headers=g, json={
        "campagne_id": campagne.id, "indicateur": "FCR", "parent_id": parent, "libelle": libelle}).json()["id"]
    a = opt(None, "A")
    a1 = opt(a, "A1")
    a11 = opt(a1, "A11")
    b = opt(None, "B")
    b1 = opt(b, "B1")
    b11 = opt(b1, "B11")
    b111 = opt(b11, "B111")
    dep = lambda oid, parent: client.put(f"/api/causes/options/{oid}/deplacer", headers=g, json={"parent_id": parent})
    # Sous elle-même ou sous une de ses sous-options : refusé
    assert dep(a, a11).status_code == 400 and dep(a, a).status_code == 400
    # A (3 niveaux) sous B111 (niveau 4) irait jusqu'au niveau 7 : refusé ; sous B1 (niveau 2) : niveaux 3 à 5
    assert dep(a, b111).status_code == 400
    r = dep(a, b1)
    assert r.json() == {"deplacees": 3, "niveau": 3}
    arbre = client.get("/api/causes/arborescence", headers=g, params={"campagne_id": campagne.id, "indicateur": "FCR"}).json()
    b1n = arbre[0]["enfants"][0]
    assert [x["libelle"] for x in arbre] == ["B"] and [x["libelle"] for x in b1n["enfants"]] == ["B11", "A"]
    assert b1n["enfants"][1]["enfants"][0]["enfants"][0] == {"id": a11, "libelle": "A11", "niveau": 5, "enfants": []}
    # Retour au niveau 1
    assert dep(a, None).json() == {"deplacees": 3, "niveau": 1}
    # Même libellé déjà présent à destination : refusé
    opt(b, "A1")
    assert dep(a1, b).status_code == 409

    # L'onglet Arborescence demande son propre droit ; le paramétrage seul ne l'ouvre pas
    params = {"campagne_id": campagne.id, "indicateur": "FCR"}
    assert client.get("/api/causes/arborescence", headers=connecter(client, "responsable"), params=params).status_code == 200
    assert client.get("/api/causes/arborescence", headers=connecter(client, "lecteur"), params=params).status_code == 403
    adm = connecter(client, "admin", "Admin123!")
    client.put("/api/droits/profils/gestionnaire/permissions/causes.arborescence", headers=adm, json={"accorde": False})
    g = connecter(client, "gestionnaire")
    assert client.get("/api/causes/arborescence", headers=g, params=params).status_code == 403
    assert client.post("/api/causes/options", headers=g, json={**params, "libelle": "C"}).status_code == 200


def test_client_suivant(client, db):
    _jeu(client, db)
    g = connecter(client, "gestionnaire")
    ids = [x["entree_id"] for x in _entrees(client, g)["lignes"]]
    assert len(ids) == 3
    s = lambda apres, **p: client.get("/api/causes/a-analyser/suivant", headers=g, params={"apres": apres, **p}).json()
    assert s(ids[0]) == {"entree_id": ids[1], "restants": 2}
    assert s(ids[2]) == {"entree_id": ids[0], "restants": 2}  # au bout de la liste, on repart du début
    # Une fois le client analysé, il sort de la liste ; son suivant reste celui qui le suivait
    client.post(f"/api/causes/entrees/{ids[1]}/analyses", headers=g,
                json={"indicateur": _entrees(client, g)["lignes"][1]["restants"][0], "commentaire": "Vu"})
    assert s(ids[1]) == {"entree_id": ids[2], "restants": 2}
    # Avec le filtre d'un badge, on ne passe qu'aux clients de ce badge
    nr = _entrees(client, g, categorie="non_resolu")["lignes"]
    if nr and nr[0]["entree_id"] != ids[1]:
        assert s(nr[0]["entree_id"], categorie="non_resolu") == {"entree_id": None, "restants": 0}
