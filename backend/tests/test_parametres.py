"""Paramètres modifiables dans l'outil (section 5 : « des paramètres, et non des constantes du code »)."""
import pytest

from app.services.audit import ParametreInvalide, valider_parametre

from .conftest import connecter


@pytest.mark.parametrize("cle,valeur", [
    ("alertes", {"projection_min": 0.9}),  # champs manquants
    ("controle", {"taux_relecture": 1.5}),  # une part dépasse 100 %
    ("regles_numero", {"prefixes_pays": ["223"], "longueur": 8, "prefixes_exclus": ["8a"]}),  # pas des chiffres
    ("regions", ["Kayes", "Kayes"]),  # doublon
    ("securite", {"echecs_avant_verrouillage": 0, "inactivite_minutes": 30}),  # hors bornes
    ("rafraichissement_s", 2.5),  # entier attendu
])
def test_valeurs_refusees(cle, valeur):
    with pytest.raises(ParametreInvalide):
        valider_parametre(cle, valeur)


def test_ecran_parametres(client):
    adm = connecter(client, "admin", "Admin123!")
    p = client.get("/api/admin/parametres", headers=adm).json()
    assert p["valeurs"]["controle"]["taux_relecture"] == 0.05 and p["modifies"] == []
    assert client.put("/api/admin/parametres/inconnu", headers=adm, json={"valeur": 1}).status_code == 404
    r = client.put("/api/admin/parametres/alertes", headers=adm, json={"valeur": {"projection_min": 2}})
    assert r.status_code == 400
    # Le seuil de verrouillage s'applique dès la modification
    assert client.put("/api/admin/parametres/securite", headers=adm,
                      json={"valeur": {"echecs_avant_verrouillage": 2, "inactivite_minutes": 45}}).status_code == 200
    for _ in range(2):
        client.post("/api/auth/connexion", json={"login": "agent1", "mot_de_passe": "faux"})
    assert client.post("/api/auth/connexion", json={"login": "agent1", "mot_de_passe": "Sondoo2026!"}).status_code == 423
    r = client.post("/api/auth/connexion", json={"login": "agent2", "mot_de_passe": "Sondoo2026!"}).json()
    assert r["inactivite_minutes"] == 45
    # Rétablir la valeur par défaut
    client.delete("/api/admin/parametres/securite", headers=adm)
    assert client.get("/api/admin/parametres", headers=adm).json()["valeurs"]["securite"]["echecs_avant_verrouillage"] == 5
    # Réservé à l'administrateur
    assert client.get("/api/admin/parametres", headers=connecter(client, "responsable")).status_code == 403


def test_seuil_majoration(client, db):
    adm = connecter(client, "admin", "Admin123!")
    client.put("/api/admin/parametres/majoration", headers=adm, json={"valeur": {"ecart_signale": 0.25, "jours_observation": 60}})
    v = client.get("/api/admin/parametres", headers=adm).json()["valeurs"]["majoration"]
    assert v == {"ecart_signale": 0.25, "jours_observation": 60}
    assert client.get("/api/campagnes/1/calculette", headers=adm).status_code == 200


def test_correspondance_colonnes(client):
    resp = connecter(client, "responsable")
    lignes = client.get("/api/sources/correspondances/cloture", headers=resp).json()
    numero = next(l for l in lignes if l["colonne"] == "numero")
    assert numero["libelle_export"] == numero["defaut"] == "Numéro Appelant"
    corps = [{"colonne": l["colonne"], "libelle_export": "Téléphone client" if l["colonne"] == "numero" else l["libelle_export"]}
             for l in lignes]
    lignes = client.put("/api/sources/correspondances/cloture", headers=resp, json=corps).json()
    assert next(l for l in lignes if l["colonne"] == "numero")["libelle_export"] == "Téléphone client"
    # Un fichier qui utilise le nouveau libellé est chargé sans modifier le code
    entetes = "Numéro du case;Téléphone client;Créé le;Modifier le;Groupe de traitement de l'agent;Motif;Service;Site;Créé par"
    contenu = (entetes + "\nC1;76123456;01/11/2026 10:00;01/11/2026 11:00;EXPERT_N3;Facture;7400;CM;A\n").encode()
    r = client.post("/api/sources/televerser", headers=resp, files={"fichier": ("x.csv", contenu)}, data={"type_source": "cloture"})
    assert r.json()["statut"] == "charge" and r.json()["nouvelles"] == 1
