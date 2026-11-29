"""Chantier 5 : filtres du reporting en cascade."""
from datetime import datetime, timedelta

from sqlalchemy import select

from app.models import Entree, Tentative, Utilisateur

from .conftest import connecter
from .test_supervision import _lancement_valide


def _terminer(db, e, agent, conseiller, motif, statut="sondee"):
    e.statut, e.final_le = statut, datetime.now() - timedelta(hours=1)
    e.donnees = {**(e.donnees or {}), "conseiller": conseiller, "motif": motif}
    db.add(Tentative(entree_id=e.id, agent_id=agent.id, debut=e.final_le - timedelta(minutes=3), fin=e.final_le,
                     issue="sonde" if statut == "sondee" else "refus"))


def _jeu(client, db):
    lid = _lancement_valide(client, db, n=12)
    a1, a2 = (db.scalar(select(Utilisateur).where(Utilisateur.login == l)) for l in ("agent1", "agent2"))
    es = list(db.scalars(select(Entree).where(Entree.lancement_id == lid).order_by(Entree.id)))
    _terminer(db, es[0], a1, "Conseiller A", "Facture")
    _terminer(db, es[1], a1, "Conseiller A", "Réseau")
    _terminer(db, es[2], a2, "Conseiller B", "Réseau")
    _terminer(db, es[3], a2, "Conseiller C", "Facture", statut="refus")
    db.commit()
    return lid, a1, a2


def test_listes_calculees_sur_les_autres_filtres(client, db):
    lid, a1, a2 = _jeu(client, db)
    g = connecter(client, "gestionnaire")
    tout = client.get("/api/reporting/axes", headers=g).json()
    assert tout["conseiller"] == ["Conseiller A", "Conseiller B", "Conseiller C"]
    assert {a["id"] for a in tout["agents"]} == {a1.id, a2.id}  # seulement les agents qui ont traité des entrées
    assert [l["id"] for l in tout["lancements"]] == [lid]
    assert tout["comptes"]["conseiller"] == {"Conseiller A": 2, "Conseiller B": 1, "Conseiller C": 1}
    # Agent 1 choisi : ses conseillers et ses motifs seulement ; la liste des agents ne se réduit pas à lui
    x = client.get("/api/reporting/axes", headers=g, params={"agent_id": a1.id}).json()
    assert x["conseiller"] == ["Conseiller A"] and x["motif"] == ["Facture", "Réseau"]
    assert {a["id"] for a in x["agents"]} == {a1.id, a2.id}
    # Motif « Réseau » : conseillers A et B, agents 1 et 2 ; avec le conseiller B en plus, il ne reste que l'agent 2
    x = client.get("/api/reporting/axes", headers=g, params={"motif": "réseau"}).json()
    assert x["conseiller"] == ["Conseiller A", "Conseiller B"]
    x = client.get("/api/reporting/axes", headers=g, params={"motif": "Réseau", "conseiller": "Conseiller B"}).json()
    assert [a["id"] for a in x["agents"]] == [a2.id] and x["motif"] == ["Réseau"]
    # Une valeur choisie qui ne donne plus rien reste dans sa liste (le filtre ne disparaît pas sous l'utilisateur)
    x = client.get("/api/reporting/axes", headers=g, params={"conseiller": "Conseiller Z"}).json()
    assert "Conseiller Z" in x["conseiller"] and x["agents"] == [] and x["motif"] == []
    # Période sans données : listes vides
    vieux = (datetime.now() - timedelta(days=90)).date()
    x = client.get("/api/reporting/axes", headers=g, params={"debut": vieux, "fin": vieux}).json()
    assert x["conseiller"] == [] and x["lancements"] == [] and x["campagnes"] == []


def test_perimetre_du_role(client, db):
    _, a1, a2 = _jeu(client, db)
    # L'agent ne voit que ses propres valeurs, et pas de liste d'agents
    x = client.get("/api/reporting/axes", headers=connecter(client, "agent1")).json()
    assert x["conseiller"] == ["Conseiller A"] and "agents" not in x
    # Un agent ne peut pas se faire passer pour un autre
    x = client.get("/api/reporting/axes", headers=connecter(client, "agent1"), params={"agent_id": a2.id}).json()
    assert x["conseiller"] == ["Conseiller A"]
