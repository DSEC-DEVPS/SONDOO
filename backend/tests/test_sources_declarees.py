"""Sources déclarées sans code et campagne créée par paramétrage seul (exemple « Max It »)."""
import io
import zipfile
from datetime import date, timedelta

from sqlalchemy import func, select

from app.models import Campagne, Entree, SrcGenerique

from .conftest import connecter

HIER = date.today() - timedelta(days=1)

SOURCE_MAXIT = {
    "code": "maxit_souscriptions",
    "nom": "Souscriptions Max It (exemple)",
    "description": "Export fictif des souscriptions Max It, pour la démonstration.",
    "colonnes": [
        {"cle": "numero_souscription", "libelle": "N° Souscription", "type": "texte"},
        {"cle": "msisdn", "libelle": "MSISDN", "type": "numero"},
        {"cle": "date_souscription", "libelle": "Date souscription", "type": "date"},
        {"cle": "offre", "libelle": "Offre", "type": "texte"},
        {"cle": "canal", "libelle": "Canal de souscription", "type": "texte"},
        {"cle": "statut", "libelle": "Statut", "type": "texte"},
    ],
    "colonne_numero": "msisdn",
    "colonnes_date": ["date_souscription"],
    "signature": ["N° Souscription", "MSISDN", "Offre"],
}

ENTETES = "N° Souscription;MSISDN;Date souscription;Offre;Canal de souscription;Statut;Agence"


def _ligne(i, numero, offre="Max It Pro", statut="Validée", jour=HIER, canal="USSD"):
    return f"MX{i:05d};{numero};{jour:%d/%m/%Y} 10:{i % 60:02d}:00;{offre};{canal};{statut};Bamako {i % 3}"


def _csv(lignes):
    return (ENTETES + "\n" + "\n".join(lignes)).encode("utf-8")


DEFINITION_MAXIT = {
    "sources": [{"source": "maxit_souscriptions", "fenetre": {"colonnes": ["date_souscription"], "jours": 1},
                 "recence": ["date_souscription"], "libelle": "souscriptions",
                 "absence": "Aucune souscription Max It chargée pour le {jour}."}],
    "completude": {"mode": "chaque"},
    "date_par_defaut": "veille",
    "decoupage": {"type": "regles", "regles": [], "defaut": {"champ": "canal", "rejet": "canal absent"}},
    "filtres": [{"action": "garder", "rejet": "souscription non validée",
                 "si": {"champ": "statut", "op": "dans", "valeur": {"param": "statuts_retenus"}}},
                {"action": "exclure", "rejet": "offre exclue",
                 "si": {"champ": "offre", "op": "contient", "valeur": {"param": "offre_exclue"}}}],
    "donnees": {"offre": {"colonne": "offre"}, "canal": {"colonne": "canal"},
                "date_ticket": {"date_jj": {"colonnes": ["date_souscription"]}}, "agence": {"colonne": "Agence"}},
    "dedoublonnage": "numero", "unicite": "numero",
    "dimensionnement": {"strategie": "volume"},
    "bases": None,
    "entonnoir": {"chargement": "Souscriptions chargées pour la date", "selection": "Après filtres Max It"},
    "parametres": [
        {"cle": "statuts_retenus", "libelle": "Statuts retenus", "type": "liste", "defaut": ["Validée"]},
        {"cle": "offre_exclue", "libelle": "Exclure les offres contenant", "type": "texte", "defaut": ""},
    ],
}

QUESTIONNAIRE = {
    "accroche": {"fr": "Bonjour, vous avez souscrit à {offre} le {date_ticket} par {canal}.", "bm": ""},
    "consentement": {"fr": "Acceptez-vous de répondre à deux questions ?", "bm": ""},
    "sections": [{"titre": "Satisfaction", "questions": [
        {"code": "Q1", "type": "oui_non", "texte": {"fr": "La souscription s'est-elle bien passée ?", "bm": ""},
         "obligatoire": True, "options": [{"valeur": "Oui", "libelle": "Oui"}, {"valeur": "Non", "libelle": "Non"}]}]}],
    "cloture": {"fr": "Merci.", "bm": ""},
}


def _declarer(client, h):
    r = client.post("/api/sources/types", headers=h, json=SOURCE_MAXIT)
    assert r.status_code == 200, r.text
    return r.json()


def test_declaration_et_chargement(client, db):
    resp = connecter(client, "responsable")
    g = connecter(client, "gestionnaire")
    # Le gestionnaire ne déclare pas de source
    assert client.post("/api/sources/types", headers=g, json=SOURCE_MAXIT).status_code == 403
    t = _declarer(client, resp)
    assert t["systeme"] is False and t["code"] == "maxit_souscriptions"
    assert client.post("/api/sources/types", headers=resp, json=SOURCE_MAXIT).status_code == 409

    lignes = [_ligne(1, "0022376123456"), _ligne(2, "+223 76 12 34 57"), _ligne(3, "7600"),  # numéro invalide
              _ligne(4, "76000004", statut="Annulée"), _ligne(5, "76000005", jour=HIER - timedelta(days=3))]
    r = client.post("/api/sources/televerser", headers=g, files={"fichier": ("export_maxit.csv", _csv(lignes))})
    assert r.status_code == 200 and r.json()["statut"] == "charge", r.text
    assert r.json()["type_source"] == "maxit_souscriptions" and r.json()["nouvelles"] == 5
    ligne = db.scalar(select(SrcGenerique).where(SrcGenerique.empreinte.is_not(None)).order_by(SrcGenerique.id))
    assert ligne.numero == "76123456" and ligne.valeurs["offre"] == "Max It Pro"
    assert ligne.date_ref.date() == HIER and ligne.autres["Agence"] == "Bamako 1"
    invalide = db.scalar(select(SrcGenerique).where(SrcGenerique.valeurs["numero_souscription"].as_string() == "MX00003"))
    assert invalide.numero is None and invalide.motif_rejet_numero
    # Idempotent : même fichier, puis export qui chevauche
    r = client.post("/api/sources/televerser", headers=g, files={"fichier": ("export_maxit.csv", _csv(lignes))})
    assert r.json()["nouvelles"] == 5 and db.scalar(select(func.count()).select_from(SrcGenerique)) == 5
    r = client.post("/api/sources/televerser", headers=g,
                    files={"fichier": ("maxit_bis.csv", _csv(lignes[:2] + [_ligne(6, "76000006")]))})
    assert r.json()["nouvelles"] == 1 and r.json()["deja_presentes"] == 2
    # Volumes par jour de la source déclarée
    v = client.get("/api/sources/volumes", headers=g).json()
    assert v["maxit_souscriptions"]["total"] == 6
    # Une colonne ne se retire plus une fois des lignes chargées ; elle s'ajoute
    moins = {**SOURCE_MAXIT, "colonnes": SOURCE_MAXIT["colonnes"][:-1]}
    assert client.put("/api/sources/types/maxit_souscriptions", headers=resp, json=moins).status_code == 400
    plus = {**SOURCE_MAXIT, "colonnes": [*SOURCE_MAXIT["colonnes"], {"cle": "agence", "libelle": "Agence", "type": "texte"}]}
    assert client.put("/api/sources/types/maxit_souscriptions", headers=resp, json=plus).status_code == 200


def test_reconnaissance_la_plus_precise(client, db):
    """Un export qui reprend les en-têtes du CRM et en ajoute est reconnu comme la source déclarée, pas une création."""
    resp = connecter(client, "responsable")
    crm = ("Numéro du case;Numéro Appelant;Créé le;Groupe de traitement de l'agent;Motif;Service;Site;Offre souscrite")
    source = {"nom": "Créations avec offre", "colonnes": [
        {"cle": "numero_case", "libelle": "Numéro du case", "type": "texte"},
        {"cle": "numero", "libelle": "Numéro Appelant", "type": "numero"},
        {"cle": "cree_le", "libelle": "Créé le", "type": "date"},
        {"cle": "groupe", "libelle": "Groupe de traitement de l'agent", "type": "texte"},
        {"cle": "offre", "libelle": "Offre souscrite", "type": "texte"}],
        "colonne_numero": "numero", "colonnes_date": ["cree_le"],
        "signature": ["Numéro Appelant", "Groupe de traitement de l'agent", "Offre souscrite"]}
    t = client.post("/api/sources/types", headers=resp, json=source)
    assert t.status_code == 200 and t.json()["code"] == "creations_avec_offre"
    contenu = (crm + f"\nC1;76000001;{HIER:%d/%m/%Y} 09:00:00;PLATEAU_7400;Motif;7400;CM;Max It").encode()
    r = client.post("/api/sources/televerser", headers=resp, files={"fichier": ("creation_offres.csv", contenu)})
    assert r.json()["type_source"] == "creations_avec_offre"
    # Sans la colonne en plus, c'est toujours une création
    contenu = (crm.rsplit(";", 1)[0] + f"\nC2;76000002;{HIER:%d/%m/%Y} 09:00:00;PLATEAU_7400;Motif;7400;CM").encode()
    r = client.post("/api/sources/televerser", headers=resp, files={"fichier": ("creations.csv", contenu)})
    assert r.json()["type_source"] == "creation"


def test_analyse_fichier_exemple(client, db):
    resp = connecter(client, "responsable")
    contenu = _csv([_ligne(i, f"7600000{i}") for i in range(1, 6)])
    r = client.post("/api/sources/types/analyser", headers=resp, files={"fichier": ("maxit.csv", contenu)})
    assert r.status_code == 200, r.text
    a = r.json()
    types = {c["libelle"]: c["type"] for c in a["colonnes"]}
    assert types["MSISDN"] == "numero" and types["Date souscription"] == "date" and types["Offre"] == "texte"
    assert a["colonne_numero"] == "msisdn" and a["colonnes_date"] == ["date_souscription"]


def test_controle_du_modele(client, db):
    resp = connecter(client, "responsable")
    _declarer(client, resp)
    m = client.post("/api/modeles", headers=resp, json={"nom": "Max It"}).json()
    vid = m["brouillon"]["id"]
    mauvais = {**DEFINITION_MAXIT,
               "filtres": [{"action": "garder", "rejet": "x", "si": {"champ": "inconnu", "op": "egal", "valeur": "a"}},
                           {"action": "exclure", "rejet": "y", "si": {"champ": "offre", "op": "contient", "valeur": {"param": "absent"}}}],
               "dimensionnement": {"strategie": "capacite_planchers", "planchers": ["NULLE PART"]}}
    r = client.put(f"/api/modeles/versions/{vid}", headers=resp, json={"definition": mauvais}).json()
    erreurs = " ".join(r["erreurs"])
    assert "inconnu" in erreurs and "« absent » est utilisé" in erreurs and "NULLE PART" in erreurs
    assert client.post(f"/api/modeles/versions/{vid}/publier", headers=resp).status_code == 400


def test_campagne_max_it_sans_code(client, db):
    """De la déclaration de la source au premier appel : uniquement du paramétrage."""
    resp = connecter(client, "responsable")
    g = connecter(client, "gestionnaire")
    _declarer(client, resp)
    lignes = [_ligne(i, f"760000{i:02d}", canal="USSD" if i % 2 else "Application") for i in range(1, 21)]
    lignes += [_ligne(30, "76000030", statut="Annulée"), _ligne(31, "76000031", offre="Max It Test interne"),
               _ligne(32, "76000001")]  # doublon d'un numéro déjà présent
    assert client.post("/api/sources/televerser", headers=g,
                       files={"fichier": ("maxit.csv", _csv(lignes))}).json()["statut"] == "charge"

    # Modèle : copié de rien, défini, publié
    m = client.post("/api/modeles", headers=resp, json={"nom": "Souscriptions Max It",
                                                        "description": "Exemple à ajuster"}).json()
    r = client.put(f"/api/modeles/versions/{m['brouillon']['id']}", headers=resp, json={"definition": DEFINITION_MAXIT})
    assert r.json()["erreurs"] == [], r.json()
    assert client.post(f"/api/modeles/versions/{m['brouillon']['id']}/publier", headers=resp).status_code == 200

    # Campagne créée à partir du modèle, avec ses réglages
    c = client.post("/api/campagnes", headers=resp, json={"nom": "Max It", "modele_id": m["id"],
                                                          "reglages": {"offre_exclue": "Test interne"}})
    assert c.status_code == 200, c.text
    c = c.json()
    assert c["capacites"]["volume"] and not c["capacites"]["calculette"] and c["reglages"]["statuts_retenus"] == ["Validée"]
    camp = db.get(Campagne, c["id"])
    camp.heure_debut, camp.heure_fin, camp.jours_appel = 0, 24, list(range(7))
    db.commit()

    # Aperçu à blanc : rien n'est créé
    a = client.post("/api/modeles/apercu", headers=g, json={"version_id": m["brouillon"]["id"], "campagne_id": c["id"],
                                                            "date_reference": HIER.isoformat(), "volume": 5}).json()
    assert a["erreurs"] == [] and a["entonnoir"][1]["rejets"] == {"souscription non validée": 1, "offre exclue": 1}
    assert {l["ligne"] for l in a["grille"]} == {"USSD", "Application"} and sum(l["quota_calcule"] for l in a["grille"]) == 5
    assert client.get("/api/lancements", headers=g, params={"campagne_id": c["id"]}).json() == []

    # Questionnaire, lancement, validation
    q = client.post(f"/api/campagnes/{c['id']}/questionnaires", headers=resp, json={"nom": "Max It"}).json()
    v = client.get(f"/api/campagnes/{c['id']}/questionnaires", headers=resp).json()[0]["versions"][0]
    client.put(f"/api/campagnes/{c['id']}/questionnaires/versions/{v['id']}", headers=resp, json={"definition": QUESTIONNAIRE})
    assert client.post(f"/api/campagnes/{c['id']}/questionnaires/versions/{v['id']}/publier", headers=resp).status_code == 200
    l = client.post("/api/lancements", headers=g, json={"campagne_id": c["id"], "volume": 6})
    assert l.status_code == 200, l.text
    l = l.json()
    assert l["date_reference"] == HIER.isoformat() and not l["blocages"]
    assert l["entonnoir"][0] == {"etape": "Souscriptions chargées pour la date", "lignes": 23}
    assert client.post(f"/api/lancements/{l['id']}/valider", headers=g).json()["entrees"] == 6

    # Un agent reçoit une entrée avec les données de la souscription
    a1 = connecter(client, "agent1")
    e = client.post("/api/agent/suivant", headers=a1).json()
    assert e["campagne"] == "Max It" and e["donnees"]["offre"] == "Max It Pro" and e["donnees"]["agence"].startswith("Bamako")
    assert "{offre}" in e["questionnaire"]["accroche"]["fr"]
    assert db.scalar(select(func.count()).select_from(Entree).where(Entree.lancement_id == l["id"])) == 6

    # La conservation exporte la source déclarée
    corps = {"campagnes": [x["id"] for x in client.get("/api/campagnes", headers=resp).json()],
             "debut": (date.today() - timedelta(days=5)).isoformat(), "fin": date.today().isoformat(), "mode": "exporter"}
    f = client.post("/api/conservation/exporter", headers=resp, json=corps).json()
    assert f["details"]["controle"] == "ok", f
    z = zipfile.ZipFile(io.BytesIO(client.get(f"/api/reporting/fichiers/{f['id']}", headers=resp).content))
    assert "sources/source_maxit_souscriptions.xlsx" in z.namelist()
