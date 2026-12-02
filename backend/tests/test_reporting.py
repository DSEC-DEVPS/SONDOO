"""Lot 5 : indicateurs (11.1) comparés au calcul à la main, droits, exports, F-06, conservation (3.3)."""
import io
import zipfile
from datetime import date, datetime, timedelta

from openpyxl import load_workbook
from sqlalchemy import func, select

from app.models import (
    DejaSonde,
    Entree,
    Fichier,
    IndicateurMensuel,
    Lancement,
    NumeroPermanent,
    SrcTicketCloture,
    SuiviClient,
    Utilisateur,
)
from app.services import file_appel, reporting

from .conftest import connecter
from .test_parcours_froid import _csv, _ligne, _ouvrir_heures

# Q1 (CSAT) : rangs 5, 4, 3, 2, 1 → 2 favorables sur 5 = 40 %. Q2 (FCR) : Oui, Oui, Non, NSP, Oui → 3 sur 5 = 60 %.
Q1 = ["Très satisfait", "Satisfait", "Je ne sais pas / Je préfère ne pas répondre", "Insatisfait", "Très insatisfait"]
Q2 = ["Oui", "Oui", "Non", "NSP", "Oui"]
COMMUNES = {"Q3": {"valeur": "Oui"}, "Q4": {"valeur": "Bonne"}, "Q5": {"valeur": "Court"}, "Q6": {"valeur": "Facile"}}


def _jeu(client, db):
    """10 clients ; 5 sondés, 1 refus, 1 hors cible, 1 faux numéro, 2 non traités."""
    g = connecter(client, "gestionnaire")
    campagne = _ouvrir_heures(db)
    client.post("/api/sources/televerser", headers=g, files={"fichier": (
        "clotures.csv", _csv([_ligne(f"C{i}", f"7600{i:04d}", "BACKOFFICE_CM", motif="Facture") for i in range(10)]))})
    client.post("/api/sources/televerser", headers=g, files={"fichier": ("creations.csv", _csv([_ligne("F1", "76999999", "Plateau_7444")]))})
    l = client.post("/api/lancements", headers=g, json={"campagne_id": campagne.id}).json()
    client.post(f"/api/lancements/{l['id']}/valider", headers=g)
    agent = db.scalar(select(Utilisateur).where(Utilisateur.login == "agent1"))
    now = datetime.now()
    issues = ["sonde"] * 5 + ["refus", "hors_cible", "faux_numero"]
    for i, issue in enumerate(issues):
        e = file_appel.servir_suivant(db, agent, now=now)
        while e.ligne != "BACK OFFICE_CM":  # le client Plateau_7444 reste dans la file
            file_appel.liberer_reservations(db, now=now + timedelta(hours=1))
            e.attribuee_a = 999999
            db.commit()
            e = file_appel.servir_suivant(db, agent, now=now)
        file_appel.j_appelle(db, e, agent)
        if issue == "sonde":
            rep = {"Q1": {"valeur": Q1[i]}, "Q2": {"valeur": Q2[i]}, **COMMUNES}
            if i == 4:
                rep["Q7"] = {"valeur": "Appelez-moi au 76 12 34 56, la facture est fausse"}
            file_appel.sauvegarder(db, e, agent, rep, None, None)
        file_appel.enregistrer_issue(db, e, agent, issue, now=now + timedelta(minutes=3))
    return l["id"], campagne


def test_indicateurs_calcul_a_la_main(client, db):
    lid, campagne = _jeu(client, db)
    g = connecter(client, "gestionnaire")
    s = client.get("/api/reporting/synthese", headers=g).json()["indicateurs"]
    assert s["finales"] == 8 and s["sondees"] == 5
    assert abs(s["joignabilite"] - 7 / 8) < 1e-9  # sondées + refus + hors cible ÷ terminées
    assert abs(s["completion"] - 5 / 7) < 1e-9
    assert abs(s["reussite"] - 5 / 8) < 1e-9
    assert abs(s["taux_refus"] - 1 / 7) < 1e-9
    assert abs(s["csat"] - 0.4) < 1e-9
    assert abs(s["dsat"] - 0.4) < 1e-9  # Insatisfait + Très insatisfait : 2 sur 5, même dénominateur que le CSAT
    assert abs(s["fcr"] - 0.6) < 1e-9
    assert s["tentatives_par_sonde"] == 8 / 5
    # Filtre par axe (11.2) et par ligne
    assert client.get("/api/reporting/synthese", headers=g, params={"motif": "Autre motif"}).json()["indicateurs"]["finales"] == 0
    d = client.get("/api/reporting/dimension", headers=g, params={"dim": "agent"}).json()
    assert d[0]["valeur"] == "Ibrahim Coulibaly" and d[0]["sondees"] == 5
    # COPC : 5 sondés pour un objectif mensuel de 1 313 sur BACK OFFICE_CM
    copc = {x["ligne"]: x for x in client.get("/api/reporting/copc", headers=g).json() if x["campagne_id"] == campagne.id}
    assert copc["BACK OFFICE_CM"]["sondes"] == 5 and copc["BACK OFFICE_CM"]["objectif"] == 1313
    # F-06 : le client « Très insatisfait » est remonté au gestionnaire
    clients = client.get("/api/reporting/clients", headers=g).json()
    assert len(clients) == 1 and "Très insatisfait" in clients[0]["motif"]
    assert client.post(f"/api/reporting/clients/{clients[0]['id']}/traiter", headers=g, json={"action": "Rappel par le BO"}).status_code == 200


def test_nps():
    t = reporting.taux({"nps_reponses": 10, "nps_promoteurs": 5, "nps_detracteurs": 2})
    assert t["nps"] == 30  # 50 % de 9-10 moins 20 % de 0-6


def test_droits_et_verbatims(client, db):
    _jeu(client, db)
    g = connecter(client, "gestionnaire")
    v = client.get("/api/reporting/verbatims", headers=g, params={"recherche": "facture"}).json()
    assert len(v) == 1 and "76 12 34 56" in v[0]["texte"] and v[0]["csat"] == "Très insatisfait"
    # Par défaut, le lecteur voit les numéros comme tout le monde
    lec = connecter(client, "lecteur")
    vl = client.get("/api/reporting/verbatims", headers=lec).json()
    assert vl and "76 12 34 56" in vl[0]["texte"]
    # Si l'administrateur retire « voir les numéros » au profil : plus aucun numéro, même cité, ni l'entrée
    adm = connecter(client, "admin", "Admin123!")
    assert client.put("/api/droits/profils/lecteur/permissions/reporting.voir_numeros", headers=adm,
                      json={"accorde": False}).status_code == 200
    vl = client.get("/api/reporting/verbatims", headers=connecter(client, "lecteur")).json()
    assert vl and "76 12" not in vl[0]["texte"] and vl[0]["entree_id"] is None
    assert client.get("/api/reporting/clients", headers=lec).status_code == 403
    assert client.get("/api/reporting/synthese", headers=lec).json()["indicateurs"]["sondees"] == 5
    # L'agent ne voit que ses chiffres
    a2 = connecter(client, "agent2")
    assert client.get("/api/reporting/synthese", headers=a2).json()["indicateurs"]["finales"] == 0
    # Exports Excel et CSV avec les filtres appliqués
    r = client.get("/api/reporting/export", headers=g, params={"vue": "dimension", "dim": "ligne"})
    assert r.status_code == 200
    wb = load_workbook(io.BytesIO(r.content))
    assert wb.active["A1"].value == "Ligne" and wb.active["A2"].value == "BACK OFFICE_CM"
    r = client.get("/api/reporting/export", headers=lec, params={"vue": "verbatims", "format": "csv"})
    assert r.content.decode("utf-8-sig").startswith("Date;Campagne") and "76 12" not in r.content.decode("utf-8-sig")
    # Plus de rapport mensuel : « Tout exporter » sur le mois le remplace, dans le périmètre de chacun
    assert client.post("/api/reporting/rapports", headers=g, json={"mois": f"{date.today():%Y-%m}"}).status_code in (404, 405)
    r = client.get("/api/reporting/export", headers=lec, params={"vue": "tout"})
    assert r.status_code == 200 and any(n.startswith("COPC") for n in load_workbook(io.BytesIO(r.content)).sheetnames)


def test_conservation(client, db):
    lid, campagne = _jeu(client, db)
    resp = connecter(client, "responsable")
    corps = {"campagnes": [c["id"] for c in client.get("/api/campagnes", headers=resp).json()],
             "debut": (date.today() - timedelta(days=5)).isoformat(), "fin": date.today().isoformat()}
    # Exporter seulement : rien n'est supprimé
    f = client.post("/api/conservation/exporter", headers=resp, json={**corps, "mode": "exporter"}).json()
    assert f["details"]["controle"] == "ok" and not f["details"]["supprime"]
    assert db.scalar(select(func.count()).select_from(Entree).where(Entree.lancement_id == lid)) == 11
    z = zipfile.ZipFile(io.BytesIO(client.get(f"/api/reporting/fichiers/{f['id']}", headers=resp).content))
    noms = z.namelist()
    assert any(n.startswith("lancements/") for n in noms) and "sources/source_cloture.xlsx" in noms
    feuilles = load_workbook(io.BytesIO(z.read(next(n for n in noms if n.startswith("lancements/"))))).sheetnames
    assert {"Tentatives", "Réponses", "Grille de quotas"} <= set(feuilles)
    # Un lancement encore ouvert empêche de libérer l'outil
    r = client.post("/api/conservation/exporter", headers=resp, json={**corps, "mode": "exporter_liberer"})
    assert r.status_code == 409
    db.get(Lancement, lid).statut = "cloture"
    permanents_avant = db.scalar(select(func.count()).select_from(NumeroPermanent))
    db.commit()
    serie_avant = client.get("/api/reporting/serie", headers=resp, params={"pas": "mois"}).json()
    f = client.post("/api/conservation/exporter", headers=resp, json={**corps, "mode": "exporter_liberer"}).json()
    assert f["details"]["supprime"] and f["details"]["sources_supprimees"]
    db.expire_all()
    assert db.get(Lancement, lid) is None
    assert db.scalar(select(func.count()).select_from(SrcTicketCloture)) == 0
    # Restent : DEJA SONDE récents (l'exclusion continue de fonctionner), PERMANENT, indicateurs mensuels
    assert db.scalar(select(func.count()).select_from(DejaSonde).where(DejaSonde.campagne_id == campagne.id)) == 11
    assert db.scalar(select(func.count()).select_from(NumeroPermanent)) == permanents_avant
    assert db.scalar(select(func.count()).select_from(IndicateurMensuel)) > 0
    assert client.get("/api/reporting/serie", headers=resp, params={"pas": "mois"}).json() == serie_avant
    assert db.scalar(select(func.count()).select_from(SuiviClient)) == 0
    # Le journal garde la trace de l'export ; un gestionnaire n'y a pas accès
    assert db.scalar(select(func.count()).select_from(Fichier).where(Fichier.type == "archive")) == 2
    assert client.get("/api/conservation/historique", headers=connecter(client, "gestionnaire")).status_code == 403


def test_export_tout_le_tableau_de_bord(client, db):
    import io

    from openpyxl import load_workbook

    _jeu(client, db)
    g = connecter(client, "gestionnaire")
    r = client.get("/api/reporting/export", headers=g, params={"vue": "tout"})
    assert r.status_code == 200, r.text
    wb = load_workbook(io.BytesIO(r.content))
    noms = wb.sheetnames
    assert noms[:4] == ["Filtres", "Synthèse", "Jour par jour", "Mois par mois"]
    assert {"Par campagne", "Par ligne", "Par conseiller", "Par agent", "Agents", "Verbatims"} <= set(noms)
    assert any(n.startswith("COPC ") for n in noms)
    synth = {l[0]: l for l in wb["Synthèse"].iter_rows(min_row=2, values_only=True)}
    attendu = client.get("/api/reporting/synthese", headers=g).json()["indicateurs"]
    assert synth["Sondées"][1] == attendu["sondees"]
    # Les filtres sont appliqués et rappelés ; la série mensuelle s'explique quand elle ne peut pas suivre
    r = client.get("/api/reporting/export", headers=g, params={"vue": "tout", "ligne": "Facturation"})
    wb = load_workbook(io.BytesIO(r.content))
    assert ("Ligne", "Facturation") in list(wb["Filtres"].iter_rows(min_row=2, values_only=True))
    assert "ne se filtre que par campagne" in wb["Mois par mois"]["A2"].value
    assert client.get("/api/reporting/export", headers=g, params={"vue": "tout", "format": "csv"}).status_code == 400


def test_dsat_par_mois_et_dans_les_exports(client, db):
    _jeu(client, db)
    g = connecter(client, "gestionnaire")
    mois = datetime.now().strftime("%Y-%m")
    lignes = client.get("/api/reporting/serie", headers=g, params={"pas": "mois", "debut": f"{mois}-01"}).json()
    assert abs(lignes[-1]["dsat"] - 0.4) < 1e-9
    # Mois agrégé avant le DSAT et purgé : DSAT inconnu (et non 0 %)
    from app.models import IndicateurMensuel
    for i in db.scalars(select(IndicateurMensuel).where(IndicateurMensuel.mois == mois)):
        i.dsat_defavorables = None
    db.commit()
    assert reporting.taux({"csat_reponses": 5, "csat_favorables": 2, "dsat_inconnu": 5})["dsat"] is None
    import io
    from openpyxl import load_workbook
    wb = load_workbook(io.BytesIO(client.get("/api/reporting/export", headers=g, params={"vue": "tout"}).content))
    cellules = {v for ws in wb for r in ws.iter_rows(values_only=True) for v in r}
    assert "DSAT (%)" in cellules  # synthèse, jour par jour, mois par mois et axes ont leur colonne DSAT


def test_serie_par_semaine(client, db):
    _jeu(client, db)
    g = connecter(client, "gestionnaire")
    from datetime import date as d_
    aujourdhui = d_.today()
    debut = aujourdhui - timedelta(days=20)
    semaines = client.get("/api/reporting/serie", headers=g, params={"pas": "semaine", "debut": str(debut), "fin": str(aujourdhui)}).json()
    assert semaines[0]["debut"] == str(debut) and semaines[-1]["fin"] == str(aujourdhui)
    assert all(d_.fromisoformat(s["debut"]).weekday() == 0 for s in semaines[1:])  # chaque semaine commence un lundi
    assert sum(s["sondees"] for s in semaines) == 5 and sum(s["csat_reponses"] for s in semaines) == 5
    jours = client.get("/api/reporting/serie", headers=g, params={"pas": "jour", "debut": str(debut), "fin": str(aujourdhui)}).json()
    assert sum(j["sondees"] for j in jours) == 5 and len(jours) == 21
