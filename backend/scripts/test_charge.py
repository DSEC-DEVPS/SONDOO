"""Recette ENF-01 / ENF-04 : 100 agents qui cliquent « Suivant » en même temps reçoivent 100 entrées différentes.

À lancer contre une instance MySQL qui a un lancement validé d'au moins 100 entrées :
    python scripts/test_charge.py http://localhost:8080
Crée (si besoin) les comptes charge001 à charge100.
"""
import sys
import threading
import time

import httpx

BASE = sys.argv[1] if len(sys.argv) > 1 else "http://localhost:8080"
N = 100
MDP = "Charge2026!"


def jeton(client: httpx.Client, login: str, mdp: str) -> str:
    r = client.post(f"{BASE}/api/auth/connexion", json={"login": login, "mot_de_passe": mdp})
    r.raise_for_status()
    return r.json()["jeton"]


def main() -> None:
    with httpx.Client(timeout=30) as c:
        admin = {"Authorization": f"Bearer {jeton(c, 'admin', 'Admin123!')}"}
        existants = {u["login"] for u in c.get(f"{BASE}/api/admin/utilisateurs", headers=admin).json()}
        for i in range(1, N + 1):
            login = f"charge{i:03d}"
            if login not in existants:
                c.post(f"{BASE}/api/admin/utilisateurs", headers=admin,
                       json={"login": login, "nom": f"Agent charge {i}", "role": "agent", "mot_de_passe": MDP}).raise_for_status()
        # Comptes créés avec « doit changer le mot de passe » : sans effet sur l'API, seul le front l'impose
        jetons = [jeton(c, f"charge{i:03d}", MDP) for i in range(1, N + 1)]

    resultats: list = [None] * N
    durees: list = [0.0] * N
    depart = threading.Barrier(N)

    def agent(i: int) -> None:
        with httpx.Client(timeout=30) as c:
            depart.wait()
            t = time.perf_counter()
            r = c.post(f"{BASE}/api/agent/suivant", headers={"Authorization": f"Bearer {jetons[i]}"})
            durees[i] = time.perf_counter() - t
            resultats[i] = r.json()["id"] if r.status_code == 200 and r.json() else f"{r.status_code}:{r.text[:80]}"

    fils = [threading.Thread(target=agent, args=(i,)) for i in range(N)]
    for f in fils:
        f.start()
    for f in fils:
        f.join()
    ids = [r for r in resultats if isinstance(r, int)]
    erreurs = [r for r in resultats if not isinstance(r, int)]
    durees.sort()
    print(f"Entrées servies : {len(ids)} ; distinctes : {len(set(ids))} ; sans entrée ou en erreur : {len(erreurs)}")
    print(f"Temps de réponse : médiane {durees[N // 2] * 1000:.0f} ms, 95e centile {durees[int(N * .95)] * 1000:.0f} ms, max {durees[-1] * 1000:.0f} ms")
    if erreurs:
        print("Exemples :", erreurs[:3])
    if len(ids) != len(set(ids)):
        print("ÉCHEC : une entrée a été servie à deux agents.")
        sys.exit(1)
    # Rend les entrées à la file
    with httpx.Client(timeout=30) as c:
        for i, eid in enumerate(resultats):
            if isinstance(eid, int):
                c.post(f"{BASE}/api/agent/entrees/{eid}/liberer", headers={"Authorization": f"Bearer {jetons[i]}"})


if __name__ == "__main__":
    main()
