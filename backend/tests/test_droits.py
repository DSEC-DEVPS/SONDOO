"""Matrice des droits : mêmes accès qu'avant pour les 6 rôles, dérogations, profils, et périmètre par site."""
import json
from datetime import datetime, timedelta
from pathlib import Path

from fastapi.routing import APIRoute
from sqlalchemy import select

from app.droits import CODES, FAMILLES, defauts
from app.models import DerogationPermission, ProfilPermission, Utilisateur
from app.routers import admin, agent, auth, campagnes, droits, lancements, modeles, referentiels, reporting, sources, supervision

from .conftest import connecter

REFERENCE = json.loads((Path(__file__).parent / "reference" / "droits_par_route.json").read_text())


def _routes():
    res = {}
    for m in (auth, admin, sources, modeles, campagnes, referentiels, lancements, agent, supervision, reporting, droits):
        for rt in [m.router] + ([reporting.conservation_router] if m is reporting else []):
            for r in rt.routes:
                if isinstance(r, APIRoute):
                    for meth in r.methods:
                        res[f"{meth} {r.path}"] = r
    return res


def _permissions(dependant, acc):
    for d in dependant.dependencies:
        if hasattr(d.call, "permissions"):
            acc.update(d.call.permissions)
        _permissions(d, acc)
    return acc


def test_memes_acces_qu_avant_pour_chaque_route_et_chaque_role():
    routes = _routes()
    ecarts = []
    for cle, attendu in REFERENCE.items():
        assert cle in routes, f"route disparue : {cle}"
        requises = _permissions(routes[cle].dependant, set())
        if attendu == "connecte":
            assert not requises, (cle, requises)
            continue
        for role in FAMILLES:
            autorise = role == "admin" or requises <= defauts(role)
            if autorise != (role in attendu):
                ecarts.append((cle, role, "autorisé" if autorise else "refusé", sorted(requises)))
    assert not ecarts, "\n".join(map(str, ecarts))


def test_toute_nouvelle_route_est_protegee():
    libres = {"POST /api/auth/connexion", "POST /api/auth/rafraichir", "POST /api/auth/deconnexion",
              "POST /api/auth/activite", "GET /api/auth/moi", "POST /api/auth/mot-de-passe", "GET /api/campagnes",
              "GET /api/admin/sites"}  # liste des sites : utile à tous les écrans de pilotage
    for cle, r in _routes().items():
        if cle not in libres:
            assert _permissions(r.dependant, set()), f"route sans permission : {cle}"


def test_profils_systeme_crees_avec_leurs_droits(client, db):
    for f in FAMILLES:
        accordees = set(db.scalars(select(ProfilPermission.permission).where(ProfilPermission.profil == f)))
        assert accordees == defauts(f), f


def test_derogations_et_matrice(client, db):
    adm = connecter(client, "admin", "Admin123!")
    g = connecter(client, "gestionnaire")
    gid = db.scalar(select(Utilisateur.id).where(Utilisateur.login == "gestionnaire"))
    # Le gestionnaire ne publie pas de questionnaire ; une dérogation le lui permet
    assert "questionnaires.publier" not in client.get("/api/auth/moi", headers=g).json()["permissions"]
    r = client.put(f"/api/droits/utilisateurs/{gid}/permissions/questionnaires.publier", headers=adm,
                   json={"effet": "autoriser", "motif": "Intérim du responsable"})
    assert r.status_code == 200, r.text
    assert "questionnaires.publier" in client.get("/api/auth/moi", headers=g).json()["permissions"]
    # Retrait d'un droit du profil
    client.put(f"/api/droits/utilisateurs/{gid}/permissions/lancements.valider", headers=adm, json={"effet": "refuser"})
    assert "lancements.valider" not in client.get("/api/auth/moi", headers=g).json()["permissions"]
    assert client.post("/api/lancements/1/valider", headers=g).status_code == 403
    # Une dérogation expirée ne compte plus
    d = db.scalar(select(DerogationPermission).where(DerogationPermission.utilisateur_id == gid,
                                                     DerogationPermission.permission == "lancements.valider"))
    d.expire_le = datetime.now() - timedelta(minutes=1)
    db.commit()
    assert "lancements.valider" in client.get("/api/auth/moi", headers=g).json()["permissions"]
    # Revenir au profil
    client.put(f"/api/droits/utilisateurs/{gid}/permissions/questionnaires.publier", headers=adm, json={"effet": "heriter"})
    assert "questionnaires.publier" not in client.get("/api/auth/moi", headers=g).json()["permissions"]
    fiche = client.get(f"/api/droits/utilisateurs/{gid}", headers=adm).json()
    assert fiche["profil"] == "gestionnaire" and fiche["expirees"] == 1

    # Matrice : retirer un droit à tout le profil, puis le rendre ; l'administrateur est verrouillé
    r = client.put("/api/droits/profils/gestionnaire/permissions/sources.charger", headers=adm, json={"accorde": False})
    assert r.status_code == 200
    assert client.post("/api/sources/scruter", headers=g).status_code == 403
    client.put("/api/droits/profils/gestionnaire/permissions/sources.charger", headers=adm, json={"accorde": True})
    assert client.post("/api/sources/scruter", headers=g).status_code == 200
    assert client.put("/api/droits/profils/admin/permissions/sources.charger", headers=adm,
                      json={"accorde": False}).status_code == 400
    # Seul l'administrateur modifie la matrice (droit « admin.droits »)
    resp = connecter(client, "responsable")
    assert client.put("/api/droits/profils/gestionnaire/permissions/sources.charger", headers=resp,
                      json={"accorde": False}).status_code == 403
    m = client.get("/api/droits/matrice", headers=adm).json()
    assert len(m["permissions"]) == len(CODES) and {p["code"] for p in m["profils"]} >= set(FAMILLES)


def test_profil_personnalise(client, db):
    adm = connecter(client, "admin", "Admin123!")
    r = client.post("/api/droits/profils", headers=adm, json={"libelle": "Superviseur qualité", "famille": "superviseur",
                                                              "copie_de": "superviseur"})
    assert r.status_code == 200, r.text
    code = r.json()["code"]
    # Le profil copié a les droits du superviseur ; on lui retire la correction des réponses
    client.put(f"/api/droits/profils/{code}/permissions/supervision.corriger", headers=adm, json={"accorde": False})
    sup = db.scalar(select(Utilisateur).where(Utilisateur.login == "superviseur"))
    r = client.put(f"/api/admin/utilisateurs/{sup.id}", headers=adm, json={
        "login": sup.login, "nom": sup.nom, "role": "superviseur", "profil": code, "equipe_id": sup.equipe_id,
        "site_id": sup.site_id})
    assert r.status_code == 200, r.text
    h = connecter(client, "superviseur")
    perms = client.get("/api/auth/moi", headers=h).json()["permissions"]
    assert "supervision.suivre" in perms and "supervision.corriger" not in perms
    # La famille d'un profil impose le rôle de l'utilisateur
    r = client.put(f"/api/admin/utilisateurs/{sup.id}", headers=adm, json={
        "login": sup.login, "nom": sup.nom, "role": "agent", "profil": code, "site_id": sup.site_id})
    assert r.status_code == 400
