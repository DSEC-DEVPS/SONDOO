"""Parcours complet du lot 1 : chargement → lancement à froid → validation → appels (critères de recette, 16)."""
from datetime import date, datetime, timedelta

from sqlalchemy import select

from app.models import Campagne, DejaSonde, Entree, NumeroPermanent, SrcTicketCloture
from app.services import file_appel

from .conftest import connecter

HIER = date.today() - timedelta(days=1)
ENTETES = ("Numéro du case;IWS Interaction Id;Numéro Appelant (Connecté à) (Case);Lignes du clients;Créé par;"
           "Description;Créé le;Commentaire de la solution apporte;Groupe de traitement de l'agent;Statut;Sujet;"
           "Catégorie;Motif;Service;Site;Modifier le;Modifier Par;Propriétaire")


def _ligne(case, numero, groupe, motif="Réclamation facture", jour=HIER, heure=10):
    d = f"{jour:%d/%m/%Y} {heure:02d}:15:00"
    return f"{case};;{numero};;Conseiller A;;{d};;{groupe};Clôturé;;;{motif};7400;CM;{d};;"


def _csv(lignes):
    return (ENTETES + "\n" + "\n".join(lignes)).encode("utf-8")


def _ouvrir_heures(db):
    c = db.scalar(select(Campagne).where(Campagne.type == "froid"))
    c.heure_debut, c.heure_fin, c.jours_appel = 0, 24, [0, 1, 2, 3, 4, 5, 6]
    db.commit()
    return c


def test_parcours_complet(client, db):
    g = connecter(client, "gestionnaire")
    campagne = _ouvrir_heures(db)

    clotures = [
        _ligne("C1", "0022376123456", "BACKOFFICE_CM"),
        _ligne("C2", "+223 76 12 34 56", "BACKOFFICE_CM", heure=12),  # même client, plus récent : gardé
        _ligne("C3", "76000001", "BACKOFFICE_CM"),
        _ligne("C4", "76000002", "EXPERT_N3"),
        _ligne("C5", "76000003", "EXPERT_N3"),
        _ligne("C6", "76000004", "SAV DEDIE B2B"),  # tout prendre
        _ligne("C7", "16000005", "EXPERT_N3"),  # plage exclue
        _ligne("C8", "7600", "EXPERT_N3"),  # format invalide
        _ligne("C9", "76000006", "GROUPE_NOUVEAU"),  # non rattaché : bloque
        _ligne("C10", "76000007", "BACKOFFICE_CM"),  # déjà sondé il y a 44 jours : exclu
        _ligne("C11", "76000008", "BACKOFFICE_CM"),  # déjà sondé il y a 46 jours : éligible
        _ligne("C12", "76000009", "BACKOFFICE_CM"),  # PERMANENT
    ]
    creations = [
        _ligne("F1", "76100001", "Plateau_7444"),
        _ligne("F2", "76100002", "Plateau_7444", motif="APPEL DEST. erroné"),  # retiré (5.4)
        _ligne("F3", "76100003", "PLATEAU_CM_7414"),
    ]
    r = client.post("/api/sources/televerser", headers=g, files={"fichier": ("clotures_j-1.csv", _csv(clotures))})
    assert r.status_code == 200 and r.json()["statut"] == "charge", r.text
    assert r.json()["nouvelles"] == 12
    # Recharger le même fichier, ou un export qui chevauche, n'ajoute aucune ligne
    r = client.post("/api/sources/televerser", headers=g, files={"fichier": ("clotures_j-1.csv", _csv(clotures))})
    assert r.json()["nouvelles"] == 12 and db.query(SrcTicketCloture).count() == 12
    r = client.post("/api/sources/televerser", headers=g,
                    files={"fichier": ("clotures_bis.csv", _csv(clotures[:3] + [_ligne("C99", "76000010", "EXPERT_N3")]))})
    assert r.json()["nouvelles"] == 1 and r.json()["deja_presentes"] == 3
    r = client.post("/api/sources/televerser", headers=g, files={"fichier": ("creations_j-1.csv", _csv(creations))})
    assert r.json()["type_source"] == "creation"
    # Un fichier aux en-têtes identiques sans indication du type est rejeté avec un message
    r = client.post("/api/sources/televerser", headers=g, files={"fichier": ("export.csv", _csv(creations[:1]))})
    assert r.json()["statut"] == "rejete"

    db.add_all([DejaSonde(campagne_id=campagne.id, numero="76000007", date=date.today() - timedelta(days=44)),
                DejaSonde(campagne_id=campagne.id, numero="76000008", date=date.today() - timedelta(days=46)),
                NumeroPermanent(numero="76000009", statut="actif", motif="test")])
    db.commit()

    # Le groupe non rattaché bloque la validation
    r = client.post("/api/lancements", headers=g, json={"campagne_id": campagne.id})
    assert r.status_code == 200, r.text
    lancement = r.json()
    assert any("GROUPE_NOUVEAU" in b for b in lancement["blocages"])
    assert client.post(f"/api/lancements/{lancement['id']}/valider", headers=g).status_code == 409

    corr = client.get(f"/api/campagnes/{campagne.id}/correspondances", headers=g).json()
    assert "GROUPE_NOUVEAU" in corr["groupes_sans_correspondance"]
    nouvelles = [{k: c[k] for k in ("origine", "valeur_source", "action", "ligne")} for c in corr["correspondances"]]
    nouvelles.append({"origine": "cloture", "valeur_source": "GROUPE_NOUVEAU", "action": "ecarter", "ligne": None})
    assert client.put(f"/api/campagnes/{campagne.id}/correspondances", headers=g, json=nouvelles).status_code == 200

    r = client.post("/api/lancements", headers=g, json={"campagne_id": campagne.id})
    lancement = r.json()
    assert lancement["blocages"] == []
    detail = client.get(f"/api/lancements/{lancement['id']}", headers=g).json()
    grille = {l["ligne"]: l for l in detail["grille"]}
    # BACKOFFICE_CM : 76123456 (dédoublonné), 76000001, 76000008 → 3 disponibles, quota = min(164, 3)
    assert grille["BACK OFFICE_CM"]["disponible"] == 3 and grille["BACK OFFICE_CM"]["quota_final"] == 3
    assert grille["EXPERT_N3"]["disponible"] == 3  # 76000002, 76000003, 76000010
    assert grille["SAV DEDIE B2B"]["tout_prendre"]
    assert grille["Plateau_7444"]["disponible"] == 1  # F2 retiré par le filtre « APPEL DEST. »
    assert grille["BO 7414 CM"]["disponible"] == 1
    etapes = {e["etape"]: e for e in detail["entonnoir"]}
    assert etapes["Numéros valides"]["rejets"] == {"plage exclue": 1, "format invalide": 1}

    # Ajustement refusé au-dessus du disponible
    q_cm = grille["BACK OFFICE_CM"]
    r = client.put(f"/api/lancements/{lancement['id']}/quotas/{q_cm['id']}", headers=g, json={"quota_final": 10})
    assert r.json()["erreurs_grille"]
    client.put(f"/api/lancements/{lancement['id']}/quotas/{q_cm['id']}", headers=g, json={"quota_final": 3})

    r = client.post(f"/api/lancements/{lancement['id']}/valider", headers=g)
    assert r.status_code == 200, r.text
    total = r.json()["entrees"]
    assert total == 3 + 3 + 1 + 1 + 1  # CM, EXPERT, SAV DEDIE, Plateau_7444, BO 7414 CM
    inscrits = set(db.scalars(select(DejaSonde.numero).where(DejaSonde.lancement_id == lancement["id"])))
    assert "76123456" in inscrits and "76000007" not in inscrits and "76000009" not in inscrits

    # --- Poste agent -----------------------------------------------------------------
    a1 = connecter(client, "agent1")
    a2 = connecter(client, "agent2")
    e1 = client.post("/api/agent/suivant", headers=a1).json()
    e2 = client.post("/api/agent/suivant", headers=a2).json()
    assert e1 and e2 and e1["id"] != e2["id"]
    # Les issues restent inactives tant que « J'appelle » n'a pas été cliqué
    r = client.post(f"/api/agent/entrees/{e1['id']}/issue", headers=a1, json={"issue": "pas_de_reponse"})
    assert r.status_code == 409
    # « Sondé » impossible tant qu'une question obligatoire est vide
    client.post(f"/api/agent/entrees/{e1['id']}/j-appelle", headers=a1)
    r = client.post(f"/api/agent/entrees/{e1['id']}/issue", headers=a1, json={"issue": "sonde"})
    assert r.status_code == 409 and "Q1" in r.json()["detail"]
    reponses = {"Q1": {"valeur": "Satisfait"}, "Q2": {"valeur": "Oui"}, "Q3": {"valeur": "Non"},
                "Q4": {"valeur": "Bonne"}, "Q5": {"valeur": "Court"}, "Q6": {"valeur": "Facile"}}
    client.put(f"/api/agent/entrees/{e1['id']}/reponses", headers=a1, json={"reponses": reponses,
                                                                           "contexte": {"region": "Bamako"}})
    r = client.post(f"/api/agent/entrees/{e1['id']}/issue", headers=a1, json={"issue": "sonde"})
    assert r.json()["statut"] == "sondee"

    # Refus confirmé → PERMANENT
    client.post(f"/api/agent/entrees/{e2['id']}/j-appelle", headers=a2)
    client.post(f"/api/agent/entrees/{e2['id']}/issue", headers=a2, json={"issue": "refus"})
    numero_refus = db.get(Entree, e2["id"]).numero
    db.expire_all()
    assert db.scalar(select(NumeroPermanent).where(NumeroPermanent.numero == numero_refus,
                                                   NumeroPermanent.statut == "actif"))

    # Rappel programmé : réservé à l'agent qui l'a promis
    e3 = client.post("/api/agent/suivant", headers=a1).json()
    client.post(f"/api/agent/entrees/{e3['id']}/j-appelle", headers=a1)
    rappel = (datetime.now() + timedelta(hours=1)).isoformat(timespec="seconds")
    r = client.post(f"/api/agent/entrees/{e3['id']}/issue", headers=a1,
                    json={"issue": "a_rappeler", "rappel_a": rappel, "note": "après 14 h", "rappel_par_moi": True})
    assert r.json()["statut"] == "a_rappeler"
    assert client.get("/api/agent/rappels", headers=a1).json()[0]["id"] == e3["id"]

    # Supervision : le lecteur n'a pas accès, le superviseur voit l'équipe
    lec = connecter(client, "lecteur")
    assert client.get(f"/api/lancements/{lancement['id']}/entrees", headers=lec).status_code == 403
    sup = connecter(client, "superviseur")
    eq = client.get("/api/supervision/equipe", headers=sup).json()
    assert {a["nom"] for a in eq["agents"]} == {"Ibrahim Coulibaly", "Mariam Sangaré"}
    av = client.get(f"/api/lancements/{lancement['id']}/avancement", headers=sup).json()
    assert sum(l["sondes"] for l in av["lignes"]) == 1


def test_trois_tentatives_injoignable(client, db):
    g = connecter(client, "gestionnaire")
    campagne = _ouvrir_heures(db)
    client.post("/api/sources/televerser", headers=g,
                files={"fichier": ("clotures.csv", _csv([_ligne("X1", "76555555", "EXPERT_N3")]))})
    client.post("/api/sources/televerser", headers=g,
                files={"fichier": ("creations.csv", _csv([_ligne("Y1", "76555556", "Plateau_7444")]))})
    l = client.post("/api/lancements", headers=g, json={"campagne_id": campagne.id}).json()
    assert client.post(f"/api/lancements/{l['id']}/valider", headers=g).status_code == 200

    from app.models import Utilisateur
    agent = db.scalar(select(Utilisateur).where(Utilisateur.login == "agent1"))
    now = datetime.now()
    servie = None
    for i in range(3):
        e = file_appel.servir_suivant(db, agent, now=now)
        assert e is not None
        servie = servie or e.id
        if e.id != servie:  # on suit la même entrée
            file_appel.liberer_reservations(db, now=now + timedelta(hours=1))
            e = db.get(Entree, servie)
        file_appel.j_appelle(db, e, agent)
        statut = file_appel.enregistrer_issue(db, e, agent, "pas_de_reponse", now=now + timedelta(seconds=30))
        if i < 2:
            assert statut == "non_joint"
            assert e.prochaine_tentative_a > now
            # pas servie avant le délai paramétré
            delai = campagne.delais_tentatives_min[i]
            assert e.prochaine_tentative_a == now + timedelta(seconds=30) + timedelta(minutes=delai)
            now = e.prochaine_tentative_a + timedelta(seconds=1)
            # on écarte l'autre entrée pour ne servir que celle-ci
            autre = db.scalar(select(Entree).where(Entree.lancement_id == l["id"], Entree.id != servie))
            autre.statut = "hors_cible"
            db.commit()
    assert statut == "injoignable"
    ds = db.scalar(select(DejaSonde).where(DejaSonde.entree_id == servie))
    assert ds.retire  # un client injoignable peut être repris (5.3)


def test_securite(client):
    r = client.get("/api/lancements", headers={"Authorization": "Bearer faux"})
    assert r.status_code == 401
    for _ in range(5):
        client.post("/api/auth/connexion", json={"login": "agent2", "mot_de_passe": "mauvais"})
    r = client.post("/api/auth/connexion", json={"login": "agent2", "mot_de_passe": "Sondoo2026!"})
    assert r.status_code == 423
    # Seul le responsable modifie le délai d'exclusion
    g = connecter(client, "gestionnaire")
    fiche = client.get("/api/campagnes/1", headers=g).json()
    fiche.pop("parametres_quota")
    fiche["delai_exclusion_jours"] = 30
    assert client.put("/api/campagnes/1", headers=g, json=fiche).status_code == 403
    resp = connecter(client, "responsable")
    assert client.put("/api/campagnes/1", headers=resp, json=fiche).status_code == 200
