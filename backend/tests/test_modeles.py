"""Modèles de campagne : les 5 modèles livrés reproduisent exactement l'ancien moteur, sur les mêmes données.

Pour chaque campagne, l'ancien moteur (copie figée dans `tests/reference/ancien_moteur.py`) et le nouveau tournent
sur les exports de démonstration : mêmes tickets retenus, même entonnoir, mêmes candidats, même grille de quotas,
mêmes blocages et alertes. Le tirage ne dépend que des candidats, des quotas et de la graine : il est donc identique.

Différences admises : l'ordre de lecture des tickets (voir `_retenus`), et l'entonnoir ne montre plus de motif de rejet à 0 (l'OE affichait « autre motif : 0 »),
ni de liste de rejets vide. La comparaison retire ces zéros des deux côtés.
"""
import importlib.util
import random
from datetime import date, datetime, timedelta
from pathlib import Path

import pytest
from sqlalchemy import select

from app.models import CorrespondanceLigne, ParametreQuota
from app.models import Campagne
from app.services import constitution as cons
from app.services import modeles as mod
from app.services import sources
from tests.reference import ancien_moteur as ancien

HIER = date.today() - timedelta(days=1)
LUNDI = HIER - timedelta(days=HIER.weekday() + (7 if HIER.weekday() < 6 else 0))


def _generateur():
    chemin = Path(__file__).resolve().parents[1] / "scripts" / "generer_demo.py"
    spec = importlib.util.spec_from_file_location("generer_demo", chemin)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


@pytest.fixture()
def demo(client, db, tmp_path):
    """Les exports de démonstration de la veille (et de la semaine précédente pour l'OE), chargés."""
    g = _generateur()
    import sys
    argv = sys.argv
    sys.argv = ["generer_demo", str(tmp_path), "1200", HIER.isoformat()]
    try:
        g.main()
    finally:
        sys.argv = argv
    for f in sorted(tmp_path.iterdir()):
        if f.name.startswith("souscriptions_maxit"):
            continue  # source de l'exemple Max It, déclarée par test_sources_declarees
        lot = sources.charger(db, f.name, f.read_bytes(), "televersement")
        assert lot.statut == "charge", (f.name, lot.erreurs)
    return db


def _normaliser(entonnoir):
    res = []
    for e in entonnoir:
        e = dict(e)
        rejets = {k: n for k, n in (e.pop("rejets", None) or {}).items() if n}
        if rejets:
            e["rejets"] = rejets
        res.append(e)
    return res


def _retenus(liste):
    """L'ancien moteur lisait les tickets sans ordre imposé (l'ordre dépendait de la base) ; le nouveau les lit par
    identifiant. Le contenu doit être identique ; les candidats, eux, sont comparés dans l'ordre."""
    return sorted((r.source_ref, r.numero, r.motif_rejet, r.date, r.ligne, repr(sorted(r.donnees.items())), r.tout_prendre,
                   r.cle) for r in liste)


def _lignes(res):
    return [(l.ligne, l.echantillon, l.disponible, l.quota_calcule, l.tout_prendre) for l in res.lignes]


def _comparer(db, campagne: Campagne, jour: date):
    definition, version = mod.definition_campagne(db, campagne)
    inst = cons._instantane(db, campagne, definition, version)
    # Ancien moteur
    a_ret, a_ent, a_bloc = ancien.SELECTIONS[campagne.type](db, inst, jour)
    a_cand = cons._nettoyer(db, campagne, inst, a_ret, a_ent)
    a_quotas = ancien._quotas(campagne.type, inst, a_cand)
    # Nouveau moteur (modèle)
    n_ret, n_ent, n_bloc = cons.selectionner(db, definition, inst, jour)
    n_cand = cons._nettoyer(db, campagne, inst, n_ret, n_ent)
    n_quotas = cons._quotas(definition, inst, n_cand)

    assert _retenus(n_ret) == _retenus(a_ret)
    assert _normaliser(n_ent) == _normaliser(a_ent)
    assert n_bloc == a_bloc
    assert n_cand == a_cand
    assert _lignes(n_quotas) == _lignes(a_quotas)
    assert n_quotas.capacite == a_quotas.capacite
    assert n_quotas.alertes == a_quotas.alertes
    assert n_quotas.blocages == a_quotas.blocages
    assert mod.completude(db, definition, jour) == ancien.completude(db, campagne.type, jour)
    return n_ret, n_cand, n_quotas


def _c(db, type_):
    return db.scalar(select(Campagne).where(Campagne.type == type_))


def test_cinq_campagnes_rattachees_a_leur_modele(client, db):
    for type_ in ("froid", "chaud", "svi", "dimelo", "oe"):
        c = _c(db, type_)
        assert c.modele_id is not None
        definition, v = mod.definition_campagne(db, c)
        assert v.statut == "publie"
        assert mod.verifier(db, definition) == [], type_


def test_froid_identique(demo):
    db = demo
    c = _c(db, "froid")
    ret, cand, quotas = _comparer(db, c, HIER)
    assert len(ret) > 500 and any(r.tout_prendre for r in ret)
    # Un groupe sans KCRP bloque le lancement, de la même façon
    db.query(CorrespondanceLigne).filter(CorrespondanceLigne.campagne_id == c.id,
                                         CorrespondanceLigne.valeur_source == "EXPERT_N3").delete()
    db.commit()
    ret2, _, _ = _comparer(db, c, HIER)
    # Filtre FO B2B désactivé : même résultat que l'ancien moteur
    c.filtres = {**c.filtres, "exclure_motif": {"groupes": [], "texte": ""}}
    db.commit()
    _comparer(db, c, HIER)


def test_chaud_identique(demo):
    db = demo
    c = _c(db, "chaud")
    ret, cand, quotas = _comparer(db, c, HIER)
    assert quotas.capacite and sum(l.quota_calcule for l in quotas.lignes) == quotas.capacite
    # Capacité absente, puis plus petite que les échantillons : mêmes blocages
    pq = db.get(ParametreQuota, c.id)
    pq.capacite = None
    db.commit()
    _comparer(db, c, HIER)
    pq.capacite = 5
    db.commit()
    _comparer(db, c, HIER)
    pq.capacite = 100000
    db.commit()
    _comparer(db, c, HIER)


def test_svi_identique(demo):
    db = demo
    c = _c(db, "svi")
    ret, cand, quotas = _comparer(db, c, HIER)
    assert {"ABANDON", "AVEC SORTIE"} <= {l.ligne for l in quotas.lignes}
    pq = db.get(ParametreQuota, c.id)
    for plancher in (0, 400, 2000):
        pq.plancher_abandon = pq.plancher_avec_sortie = plancher
        db.commit()
        _comparer(db, c, HIER)


def test_dimelo_identique(demo):
    db = demo
    c = _c(db, "dimelo")
    ret, cand, quotas = _comparer(db, c, HIER)
    assert all(l.tout_prendre for l in quotas.lignes)
    c.filtres = {**(c.filtres or {}), "renommer_canaux": {"dimelo_sdk": "Application", "facebook": "FB"}}
    db.commit()
    _comparer(db, c, HIER)


def test_oe_identique(demo):
    db = demo
    c = _c(db, "oe")
    pq = db.get(ParametreQuota, c.id) or ParametreQuota(campagne_id=c.id)
    pq.volume_oe = 40
    db.merge(pq)
    db.commit()
    ret, cand, quotas = _comparer(db, c, LUNDI)
    assert ret and all(r.ligne == "OE" for r in ret)
    pq.volume_oe = 100000  # plus que le disponible : même alerte
    db.commit()
    _comparer(db, c, LUNDI)
    c.filtres = {**(c.filtres or {}), "motif_contient": "Réclamation"}
    db.commit()
    _comparer(db, c, LUNDI)


def test_completude_sans_donnees(client, db):
    jour = date(2020, 1, 6)
    for type_ in ("froid", "chaud", "svi", "dimelo", "oe"):
        c = _c(db, type_)
        definition, _ = mod.definition_campagne(db, c)
        assert mod.completude(db, definition, jour) == ancien.completude(db, type_, jour), type_


def test_lancement_complet_meme_tirage(demo, client):
    """Calcul puis validation par l'API : le rejeu du tirage retrouve exactement les entrées créées."""
    from tests.conftest import connecter
    db = demo
    g = connecter(client, "gestionnaire")
    c = _c(db, "chaud")
    r = client.post("/api/lancements", headers=g, json={"campagne_id": c.id, "date_reference": HIER.isoformat()})
    assert r.status_code == 200, r.text
    lid = r.json()["id"]
    detail = client.get(f"/api/lancements/{lid}", headers=g).json()
    assert detail["instantane"]["modele"]["definition"]["dimensionnement"]["strategie"] == "capacite_prorata"
    assert detail["capacites"]["capacite"] is True
    assert client.post(f"/api/lancements/{lid}/valider", headers=g).status_code == 200
    rejeu = client.post(f"/api/lancements/{lid}/rejouer", headers=g).json()
    assert rejeu["identique"] is True and rejeu["entrees"] > 0
