"""Lot 3 : chaud, SVI, Dimelo et OE de bout en bout (sections 5.4, 5.8, 5.9 et critères de recette)."""
import csv
import io
from datetime import date, timedelta

from sqlalchemy import select

from app.models import Campagne, Entree, Questionnaire, QuestionnaireVersion

from .conftest import connecter

HIER = date.today() - timedelta(days=1)
CRM = ["Numéro du case", "Numéro Appelant (Connecté à) (Case)", "Créé par", "Créé le", "Groupe de traitement de l'agent",
       "Statut", "Motif", "Service", "Site", "Modifier le"]
DIGITAL = ["Canal Social", "Source", "ID Conversation", "Numéro du case", "Motif", "Créé le (Case)",
           "Groupe de traitement de l'agent", "Lignes du clients (Connecté de) (Réseau Social)"]
EMAIL = ["Canal Social", "Source", "ID de la conversation DIMELO", "Numéro du case", "Motif", "Créé le (Case)",
         "Groupe de traitement de l'agent", "Lignes du clients (Connecté de) (Courrier électronique)"]
DIMELO = ["created_at", "source_type", "source_name", "content_thread_id", "id", "status"]
SVI = ["RESOURCE_NAME", "SERVICE", "DIM_ATTRIBUTE_1", "DIM_ATTRIBUTE_2", "INTERACTION_ID", "DATE_DEBUT", "SOURCE_ADDRESS",
       "NUMERO", "STATUS"]


def _csv(entetes, lignes) -> bytes:
    f = io.StringIO()
    w = csv.writer(f, delimiter=";")
    w.writerow(entetes)
    w.writerows(lignes)
    return f.getvalue().encode("utf-8")


def _numero(i: int, prefixe: str = "7") -> str:
    return f"{prefixe}{i:07d}"


def _crm(i, numero, service, site, motif="Réclamation", jour=HIER):
    d = f"{jour:%d/%m/%Y} 10:{i % 60:02d}:00"
    return [f"C{i}", numero, "Conseiller", d, "PLATEAU_7400", "Ouvert", motif, service, site, d]


def _charger(client, h, nom, contenu, type_source=None):
    data = {"type_source": type_source} if type_source else {}
    r = client.post("/api/sources/televerser", headers=h, files={"fichier": (nom, contenu)}, data=data)
    assert r.status_code == 200 and r.json()["statut"] == "charge", r.text
    return r.json()


def _campagne(db, type_):
    c = db.scalar(select(Campagne).where(Campagne.type == type_))
    c.heure_debut, c.heure_fin, c.jours_appel = 0, 24, list(range(7))
    db.commit()
    return c


def _grille(client, h, lid):
    return {l["ligne"]: l for l in client.get(f"/api/lancements/{lid}", headers=h).json()["grille"]}


def test_chaud(client, db):
    g = connecter(client, "gestionnaire")
    c = _campagne(db, "chaud")
    # Brut du jour aux proportions de la procédure (7400 ≈ 73 %, CM ≈ 50 %), plus du 7400 HV et un service hors grille
    volumes = {("7400", "CM"): 368, ("7400", "TCC"): 366, ("7400", "HV"): 60, ("37070", "CM"): 80, ("37070", "TCC"): 79,
               ("37171", "CM"): 100, ("37171", "TCC"): 30, ("7414", "CM"): 41, ("7414", "TCC"): 41, ("9999", "CM"): 15,
               ("7414", "HV"): 5}
    lignes, i = [], 0
    for (service, site), n in volumes.items():
        for _ in range(n):
            i += 1
            lignes.append(_crm(i, _numero(i), service, site))
    _charger(client, g, "creations_chaud.csv", _csv(CRM, lignes))
    l = client.post("/api/lancements", headers=g, json={"campagne_id": c.id}).json()
    assert l["blocages"] == [], l
    etapes = {e["etape"]: e for e in l["entonnoir"]}
    assert etapes["Après filtre service × site"]["rejets"] == {"service × site hors grille": 20}
    grille = _grille(client, g, l["id"])
    assert sum(x["quota_final"] for x in grille.values()) == 700
    assert grille["7400 HV"]["quota_final"] == 36  # le site HV ne reçoit que son échantillon (5.8)
    assert all(x["quota_final"] >= x["echantillon"] for x in grille.values())
    # 37171 CM a 96 d'échantillon et 100 disponibles : son quota reste dans ces bornes
    assert 96 <= grille["37171 CM"]["quota_final"] <= 100
    # Ajustement qui fait dépasser la capacité : la validation est refusée
    cm = grille["7400 CM"]
    r = client.put(f"/api/lancements/{l['id']}/quotas/{cm['id']}", headers=g, json={"quota_final": cm["quota_final"] + 1})
    assert any("capacité" in e for e in r.json()["erreurs_grille"])
    assert client.post(f"/api/lancements/{l['id']}/valider", headers=g).status_code == 409
    tcc = grille["7400 TCC"]
    client.put(f"/api/lancements/{l['id']}/quotas/{tcc['id']}", headers=g, json={"quota_final": tcc["quota_final"] - 1})
    r = client.post(f"/api/lancements/{l['id']}/valider", headers=g)
    assert r.status_code == 200 and r.json()["entrees"] == 700, r.text
    # Rejeu à l'identique (A-13)
    rejeu = client.post(f"/api/lancements/{l['id']}/rejouer", headers=g).json()
    assert rejeu["identique"] and rejeu["entrees"] == 700


def test_chaud_capacite_du_jour(client, db):
    g = connecter(client, "gestionnaire")
    c = _campagne(db, "chaud")
    lignes = [_crm(i, _numero(i), s, k) for i, (s, k) in enumerate(
        [("7400", "CM"), ("7400", "TCC"), ("7400", "HV"), ("37070", "CM"), ("37070", "TCC"), ("37171", "CM"),
         ("37171", "TCC"), ("7414", "CM"), ("7414", "TCC")] * 120)]
    _charger(client, g, "creations_x.csv", _csv(CRM, lignes))
    l = client.post("/api/lancements", headers=g, json={"campagne_id": c.id, "capacite": 400}).json()
    assert sum(x["quota_final"] for x in _grille(client, g, l["id"]).values()) == 400
    # Capacité inférieure aux échantillons : le lancement est bloqué
    l = client.post("/api/lancements", headers=g, json={"campagne_id": c.id, "capacite": 300}).json()
    assert any("ne couvre pas" in b for b in l["blocages"])


def test_svi(client, db):
    g = connecter(client, "gestionnaire")
    c = _campagne(db, "svi")
    d = f"{HIER:%Y-%m-%d} 09:30:00"
    lignes, i = [], 0

    def appel(service, d1, d2):
        nonlocal i
        i += 1
        lignes.append(["SVI", service, d1, d2, f"I{i}", d, _numero(i, "9"), "7400", "OK"])

    for _ in range(120):
        appel("7400", "none", "none")  # ABANDON : la valeur texte « none »
    for _ in range(37):
        appel("37070", "PARLER_TELECONSEILLER", "1")  # AVEC SORTIE, moins que le plancher
    for service, n in (("7400", 640), ("37070", 140), ("37171", 90), ("7414", 80)):
        for _ in range(n):
            appel(service, "MENU", "2")
    lignes.append(["SVI", "7400", "none", "none", "I-doublon", d, _numero(1, "9"), "7400", "OK"])  # même client
    _charger(client, g, "export_svi.csv", _csv(SVI, lignes))
    l = client.post("/api/lancements", headers=g, json={"campagne_id": c.id}).json()
    assert l["blocages"] == [], l
    grille = _grille(client, g, l["id"])
    assert grille["ABANDON"]["quota_final"] == 50
    assert grille["AVEC SORTIE"]["quota_final"] == 37  # plancher ramené au disponible
    assert sum(x["quota_final"] for x in grille.values()) == 500  # les 13 manquants passent à la base GLOBALE
    assert client.post(f"/api/lancements/{l['id']}/valider", headers=g).status_code == 200
    # Chaque entrée reçoit le questionnaire de sa base (B-09)
    rows = db.execute(select(Entree.ligne, Questionnaire.base).join(
        QuestionnaireVersion, QuestionnaireVersion.id == Entree.questionnaire_version_id).join(
        Questionnaire, Questionnaire.id == QuestionnaireVersion.questionnaire_id).where(Entree.lancement_id == l["id"])).all()
    bases = {ligne: base for ligne, base in rows}
    assert bases["ABANDON"] == "ABANDON" and bases["AVEC SORTIE"] == "AVEC SORTIE" and bases["7400"] == "GLOBALE"


def test_dimelo(client, db):
    g = connecter(client, "gestionnaire")
    c = _campagne(db, "dimelo")
    d = f"{HIER:%d/%m/%Y} 11:00:00"
    digital = [
        ["Facebook", "Page Orange", "T1", "D1", "Facture", d, "SOCIAL", "76000001"],
        ["Facebook", "Page Orange", "T2", "D2", "Internet", d, "SOCIAL", "76000002"],
        ["Twitter", "Compte", "T3", "D3", "Réseau", d, "SOCIAL", "76000003"],
    ]
    email = [
        ["", "", "M1", "E1", "Facture", d, "MAIL", "76000001"],  # même numéro, autre canal : gardé
        ["", "", "M2", "E2", "Résiliation", d, "MAIL", "76000004"],
    ]
    interventions = [[f"{HIER:%Y-%m-%d} 11:05:00", "dimelo_sdk", "Appli Orange", "T2", "1", "closed"],
                     [f"{HIER:%Y-%m-%d} 11:04:00", "facebook", "Page", "T1", "3", "closed"],  # casse différente du CRM
                     [f"{HIER:%Y-%m-%d} 11:06:00", "email", "contact@", "M2", "2", "closed"]]
    _charger(client, g, "digital.csv", _csv(DIGITAL, digital))
    _charger(client, g, "email.csv", _csv(EMAIL, email))
    _charger(client, g, "interventions.csv", _csv(DIMELO, interventions))
    l = client.post("/api/lancements", headers=g, json={"campagne_id": c.id}).json()
    grille = _grille(client, g, l["id"])
    # dimelo_sdk est renommé WhatsApp ; sans intervention Dimelo, le canal du CRM est conservé
    assert grille["WhatsApp"]["disponible"] == 1 and grille["Facebook"]["disponible"] == 1
    assert grille["Twitter"]["disponible"] == 1 and all(x["tout_prendre"] for x in grille.values())
    assert "facebook" not in grille and grille["E-mail"]["disponible"] == 2
    r = client.post(f"/api/lancements/{l['id']}/valider", headers=g)
    assert r.json()["entrees"] == 5
    numeros = [e.numero for e in db.scalars(select(Entree).where(Entree.lancement_id == l["id"]))]
    assert numeros.count("76000001") == 2


def test_oe(client, db):
    g = connecter(client, "gestionnaire")
    c = _campagne(db, "oe")
    lundi = date.today() - timedelta(days=date.today().weekday() + 7)
    lignes = [_crm(i, _numero(i), "7400", "CM", motif=m, jour=lundi + timedelta(days=i % 7))
              for i, m in enumerate(["OE Facture énergie", "Souscription OE", "PHOENIX promo", "Résiliation"] * 5)]
    lignes.append(_crm(99, _numero(99), "7400", "CM", motif="OE hors semaine", jour=lundi + timedelta(days=8)))
    _charger(client, g, "creations_oe.csv", _csv(CRM, lignes))
    l = client.post("/api/lancements", headers=g, json={"campagne_id": c.id}).json()
    assert l["date_reference"] == lundi.isoformat()
    assert any("volume" in b for b in l["blocages"])  # le volume est choisi à la main
    l = client.post("/api/lancements", headers=g, json={"campagne_id": c.id, "volume": 4}).json()
    grille = _grille(client, g, l["id"])
    assert grille["OE"]["disponible"] == 10  # « OE » comme mot, pas dans « PHOENIX »
    assert grille["OE"]["quota_final"] == 4
    assert client.post(f"/api/lancements/{l['id']}/valider", headers=g).json()["entrees"] == 4
